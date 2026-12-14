import time
T_START = time.perf_counter()   # 시작 단계 시간의 기준 (명세 01 §2.15). 다른 import보다 먼저 잼

import argparse
import ctypes
import json
import os
import re
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# MSMF 하드웨어 변환 끔이 기본 (Env-3, 명세 01 §2.17). 켜 두면 카메라 열기·cap.set마다 변환 경로를 다시 준비해
# C922 1280x720 60 FPS 시작이 약 34s 걸림 -> 끄면 약 3s, FPS·frame 시간 같음 (2026-12-03 실측).
# OpenCV가 읽기 전에 정해야 하므로 cv2 import 앞. 사용자가 환경 변수를 지정했으면 그 값을 따름
MSMF_HW_ENV = "OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS"
os.environ.setdefault(MSMF_HW_ENV, "0")

import cv2

from body_packet import encode_frame
from camera_reader import CameraReader
from controller import ControllerConfig, log
from hand_math import WristShift, analyze_hands, assign_sides_continuous, filter_hands, label_sides
from root_position import DEFAULT_FOV_DEG, RootTracker, focal_px, outside_seat
from smoothing import BodySmoother
from stats import TrackingStats
from synapse_sender import STATUS_NONE, STATUS_SERVER_WAIT, SynapseSender
from tray import STATUS_STARTING, TrayIcon, WindowControl

# 무거운 import(mediapipe, onnxruntime)는 아이콘을 띄운 뒤 import_heavy()에서 한다 (명세 01 §2.14).
# 테스트가 가짜로 바꿀 수 있게 모듈 이름은 미리 둠
mp = PoseTracker = HandTracker = Renderer = None

ROOT_DIR = Path(__file__).resolve().parent.parent   # 프로젝트 폴더. 어느 폴더에서 실행해도 찾도록
POSE_MODEL = ROOT_DIR / "models" / "pose_landmarker_full.task"
HAND_MODEL = ROOT_DIR / "models" / "hand_landmarker.task"
# --backend onnx: tools/convert_onnx.py로 변환한 모델, ONNX Runtime DirectML(GPU)로 실행
ONNX_MODELS = {name: ROOT_DIR / "models" / f"{name}.onnx"
               for name in ("pose_detector", "pose_landmarks_full", "hand_detector", "hand_landmarks")}
CONFIG_FILE = ROOT_DIR / "config" / "config.local.json"   # PC별 서버 주소·카메라 화각 (git 제외, config.example.json 참고)
SUMMARY_LOG = ROOT_DIR / "logs" / "tracker_summary.log"   # 종료 요약을 실행마다 덧붙임 (git 제외). 서버 주소는 쓰지 않음
SUMMARY_KEEP = 20       # 로그에 남길 최근 실행 수 (설정끼리 비교할 만큼만)
SUMMARY_MARK = "##### "   # 실행 하나의 시작 줄
ERROR_LOG = ROOT_DIR / "logs" / "tracker_error.log"   # 처리되지 않은 예외를 덧붙임 (git 제외). 설정 값은 쓰지 않음 (명세 01 §2.16)
ERROR_KEEP = 20
CAMERA_APIS = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF}   # config의 camera_api 값 -> OpenCV 캡처 API

def fourcc_name(cap):
    # 드라이버가 보고한 영상 형식(YUY2, MJPG 등). MSMF처럼 읽을 수 없는 값을 주면 16진수로 표시
    code = int(cap.get(cv2.CAP_PROP_FOURCC)) & 0xFFFFFFFF
    chars = [(code >> (8 * i)) & 0xFF for i in range(4)]
    if all(32 <= c < 127 for c in chars):
        return "".join(map(chr, chars))
    return f"0x{code:08X}"


MUTEX_NAME = "Local\\VishasBodyTracker"   # 이미 실행 중인지 확인하는 이름 있는 뮤텍스 (명세 01 §2.12)
ERROR_ALREADY_EXISTS = 183
_mutex = None
_kernel32 = None


def acquire_single_instance():
    # 이미 실행 중이면 False. 잡은 핸들은 프로세스가 끝나거나 release_single_instance()까지 들고 있음
    global _mutex, _kernel32
    if sys.platform != "win32":
        return True
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateMutexW.restype = ctypes.c_void_p     # 64비트 핸들이 잘리지 않게
    _kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    _kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = _kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if handle and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return False
    _mutex = handle
    return True


def release_single_instance():
    global _mutex
    if _mutex:
        _kernel32.CloseHandle(_mutex)
        _mutex = None


def show_error(message):
    # 시작을 못 할 때 알리는 Windows 메시지 상자 (명세 01 §2.11). 콘솔도 창도 없을 때 이유를 알 길이 이것뿐
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, message, "VishasBody", 0x10)   # MB_OK | MB_ICONERROR


_pending_box = None   # fail()이 남긴, 아직 띄우지 않은 메시지 상자 문구


def fail(args, message):
    # 시작 실패: 로그(컨트롤러로도 감)는 바로, 메시지 상자는 아이콘을 내린 뒤 flush_error_box()에서 (명세 01 §2.14).
    # 상자는 확인을 누를 때까지 멈추므로 먼저 띄우면 그동안 아이콘이 "시작 중"으로 남음. --console은 상자 없음
    global _pending_box
    log("error", message)
    if not args.console:
        _pending_box = message


def flush_error_box():
    global _pending_box
    if _pending_box is not None:
        message, _pending_box = _pending_box, None
        show_error(message)


def import_heavy(backend):
    # 시간이 걸리는 import. 아이콘이 뜬 뒤에 부름 (명세 01 §2.14). 이미 채워진 이름(테스트의 가짜)은 건드리지 않음
    global mp, PoseTracker, HandTracker, Renderer
    if mp is None:
        import mediapipe as mp
    if PoseTracker is None or HandTracker is None:
        from trackers import HandTracker, PoseTracker
    if Renderer is None:
        from renderer import Renderer
    if backend == "onnx":
        import onnx_trackers  # noqa: F401  (onnxruntime까지 여기서 불러 import 시간에 넣음)


class StartupTimer:
    """시작 단계별 걸린 시간 (명세 01 §2.15). 시작할 때만 쓴다"""

    def __init__(self, t0):
        self._last = t0
        self._t0 = t0
        self.steps = []

    def mark(self, name):
        now = time.perf_counter()
        self.steps.append((name, now - self._last))
        self._last = now

    def line(self):
        steps = ", ".join(f"{name} {sec:.1f}s" for name, sec in self.steps)
        return f"[시작] {steps}, 합계 {self._last - self._t0:.1f}s"


def startup_quit(ui, *closeables):
    # 시작 중 아이콘 메뉴의 "종료"를 단계 경계에서 처리: 지금까지 연 것을 닫고 True (명세 01 §2.14)
    if ui is None or not ui.quit_requested:
        return False
    for item in closeables:
        item.close()
    log("info", "[시작] 시작 중 종료 요청을 받아 끝냅니다")
    return True


def finish_startup(boot, run_info, tray, sender):
    # 첫 프레임을 받은 직후 한 번: 단계 시간을 남기고 툴팁을 송신 상태로 (명세 01 §2.9, §2.14, §2.15)
    boot.mark("첫 프레임")
    run_info.append(boot.line())
    log("info", run_info[-1])
    if tray:
        tray.set_status(sender.status if sender else STATUS_NONE)


def handle_window_key(renderer, ui, key):
    # False면 종료. 아이콘 모드에서는 q·Esc·닫기 버튼이 창 숨기기가 됨 (명세 01 §2.8)
    if not renderer.handle_key(key):
        return False
    if ui is not None and renderer.take_hide_request():
        ui.set_visible(False)   # 실제 창 닫기는 다음 프레임 앞의 동기화에서
    return True


def open_camera(args, config, camera_api, camera_fps, run_info, boot=None):
    # 카메라를 config 값으로 열어 cap을 돌려줌. 못 열면 None (알림은 부르는 쪽). 시작 때와 서버 대기 뒤 다시 열 때(명세 01 §3.8c) 같이 씀.
    # boot가 있으면 시작 단계 시간을 남김 (Env-3, 명세 01 §2.15)
    mark = boot.mark if boot else (lambda name: None)
    cap = cv2.VideoCapture(args.camera, CAMERA_APIS[camera_api])
    if not cap.isOpened():
        cap.release()
        return None
    # MSMF 열기가 약 32s 걸림(2026-12-02). 열기 / 해상도·FPS 재설정 중 어디인지 가르려고 단계를 나눔
    mark("카메라 열기")
    if "camera_width" in config and "camera_height" in config:
        # 카메라에 요청할 해상도. 드라이버가 가까운 모드를 고르므로 실제 크기는 아래 [카메라] 줄과 첫 프레임의 [루트] 줄에서 확인
        # (실행 PC RPC-20F: 960x540 요청 -> 1024x576 30 FPS, 1024x576을 그대로 요청하면 15 FPS)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, config["camera_width"])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config["camera_height"])
        mark("해상도")
        cap.set(cv2.CAP_PROP_FPS, camera_fps)
        mark("FPS")
        # MSMF HW 변환 환경 변수 값 (맨 위에서 기본 0으로 정함)
        hw = f", HW 변환 {os.environ.get(MSMF_HW_ENV, '기본')}" if camera_api == "msmf" else ""
        run_info.append(f"[카메라] 요청 {config['camera_width']}x{config['camera_height']} {camera_fps} FPS ({camera_api}{hw})")
        log("info", run_info[-1])
    run_info.append(f"[카메라] 실제 {int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))} "
                    f"형식 {fourcc_name(cap)} 드라이버 보고 {cap.get(cv2.CAP_PROP_FPS):.0f} FPS")
    log("info", run_info[-1] + " (실제 FPS는 종료 요약에서 확인)")
    mark("카메라 조회")
    return cap


def reopen_camera(args, config, camera_api, camera_fps):
    # 서버 대기 뒤 시작 때와 같은 값으로 다시 열기. 실패는 메시지 상자 없이 로그만 (명세 01 §3.8c)
    cap = open_camera(args, config, camera_api, camera_fps, [])
    if cap is None:
        log("error", "[카메라] 다시 열기 실패. 10초 뒤 다시 시도")
    return cap


def server_wait_due(sender, settings):
    # 메인 루프가 프레임마다 부름 (명세 01 §3.8a): 값 몇 개를 읽는 정도. 송신 없음(주소 오류로 송신 스레드가 끝남 포함)은 적용하지 않음
    minutes = settings.disconnect_pause_min
    return bool(minutes) and sender.status != STATUS_NONE and sender.unregistered_sec() >= minutes * 60


SERVER_WAIT_POLL_SEC = 0.1      # 서버 대기 중 등록 여부·종료 요청을 확인하고 창을 그리는 주기 (명세 01 §3.8b)
REOPEN_RETRY_SEC = 10.0         # 카메라 다시 열기 실패 뒤 재시도 간격 (명세 01 §3.8c)


def wait_for_server(ui, tray, sender, renderer, stats, shown, frame_shape, reopen):
    # 서버 대기 멈춤 (명세 01 §3.8b, §3.8c): 카메라를 닫은 채 등록될 때까지 기다렸다가 reopen()으로 카메라를 다시 엶.
    # (열린 cap, 창 표시 여부)를 돌려줌. 종료 요청이면 cap이 None. 바쁜 대기 없이 100ms 단위로 쉼
    if tray:
        tray.set_status(STATUS_SERVER_WAIT)
    next_try = 0.0
    announced = False
    while True:
        if ui is not None:
            if ui.quit_requested:
                return None, shown
            shown = sync_window(ui, renderer, shown)
        if sender.registered or sender.status == STATUS_NONE:
            if time.monotonic() >= next_try:
                if not announced:
                    announced = True
                    log("info", "[송신] 서버 다시 연결: 카메라 여는 중")
                cap = reopen()
                if cap is not None:
                    return cap, shown
                next_try = time.monotonic() + REOPEN_RETRY_SEC
        else:
            announced, next_try = False, 0.0    # 등록이 다시 풀렸다가 붙으면 바로 시도
        if shown:
            renderer.render(frame_shape, None, [], stats, None, waiting=True)
            if not handle_window_key(renderer, ui, cv2.waitKey(int(SERVER_WAIT_POLL_SEC * 1000)) & 0xFF):
                return None, shown
        else:
            time.sleep(SERVER_WAIT_POLL_SEC)


def sync_window(ui, renderer, shown):
    # 아이콘 스레드가 남긴 창 표시 요청을 반영 (OpenCV 창은 메인 스레드에서만). 새 표시 여부를 돌려줌
    if ui.window_visible != shown:
        shown = ui.window_visible
        renderer.show() if shown else renderer.hide()
    return shown


def stop_inference(hand_job, body_smoother, stats):
    # 추론 멈춤 공통 정리 (명세 01 §3.8, §6.7): 돌던 손 추론이 끝난 뒤에야 상태를 비울 수 있음.
    # 비운 (hands, hand_pose_pts, prev_hands, side_mismatch)를 돌려줌. 호출한 쪽이 hand_job을 None으로 둠
    if hand_job is not None:
        hand_job.result()
    body_smoother.reset()
    stats.pause()
    return [], None, {}, 0


def timed(fn, *args):
    # 작업 스레드 안에서 실행 시간까지 같이 잼
    t = time.perf_counter()
    result = fn(*args)
    return result, time.perf_counter() - t


def load_config():
    if not CONFIG_FILE.exists():
        return {}
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def save_summary(run_info, summary):
    # 실행 조건(백엔드·카메라)과 종료 요약을 로그 파일 끝에 덧붙이고 최근 SUMMARY_KEEP건만 남긴다.
    # 실패해도 트래커 종료는 막지 않음
    try:
        SUMMARY_LOG.parent.mkdir(exist_ok=True)
        old = SUMMARY_LOG.read_text(encoding="utf-8") if SUMMARY_LOG.exists() else ""
        blocks = [SUMMARY_MARK + b.strip() for b in old.split(SUMMARY_MARK) if b.strip()]
        blocks.append(f"{SUMMARY_MARK}{time.strftime('%Y-%m-%d %H:%M:%S')}\n" + "\n".join(run_info) + summary)
        SUMMARY_LOG.write_text("\n\n".join(blocks[-SUMMARY_KEEP:]) + "\n", encoding="utf-8")
        log("info", f"[요약] {SUMMARY_LOG.relative_to(ROOT_DIR)}에 저장 (최근 {SUMMARY_KEEP}건 유지)")
    except OSError as e:
        log("info", f"[요약] 로그 저장 실패: {type(e).__name__}")


_console_mode = True    # 아이콘 모드의 메인 스레드 예외만 메시지 상자로 알림 (명세 01 §2.16). main()이 정함
_error_lock = threading.Lock()


def record_error(thread_name, exc_type, exc, tb):
    # 처리되지 않은 예외를 로그 파일 끝에 덧붙이고(최근 ERROR_KEEP건) log error로도 보냄. 기록이 실패해도 조용히 (명세 01 §2.16)
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    text = re.sub(r"wss?://[^\s'\"]+", "<주소>", text)   # 예외 메시지에 서버 주소가 실려 올 수 있음
    try:
        with _error_lock:
            ERROR_LOG.parent.mkdir(exist_ok=True)
            old = ERROR_LOG.read_text(encoding="utf-8") if ERROR_LOG.exists() else ""
            blocks = [SUMMARY_MARK + b.strip() for b in old.split(SUMMARY_MARK) if b.strip()]
            blocks.append(f"{SUMMARY_MARK}{time.strftime('%Y-%m-%d %H:%M:%S')} 스레드 {thread_name}\n{text.strip()}")
            ERROR_LOG.write_text("\n\n".join(blocks[-ERROR_KEEP:]) + "\n", encoding="utf-8")
        log("error", f"[오류] 처리되지 않은 예외 {exc_type.__name__} (스레드 {thread_name}). "
            f"{ERROR_LOG.relative_to(ROOT_DIR)}에 기록")
    except Exception:
        pass


def excepthook(exc_type, exc, tb):
    # 메인 스레드. main()이 끝난 뒤(아이콘·뮤텍스는 이미 정리됨)에 불림
    if not issubclass(exc_type, KeyboardInterrupt):
        record_error("MainThread", exc_type, exc, tb)
        if not _console_mode:
            show_error(f"[오류] 처리되지 않은 오류로 종료합니다 ({exc_type.__name__}). "
                       f"로그: {ERROR_LOG.relative_to(ROOT_DIR).as_posix()}")   # 전체 경로는 사용자 이름이 방송에 보일 수 있음
    sys.__excepthook__(exc_type, exc, tb)


def thread_excepthook(hook_args):
    if not issubclass(hook_args.exc_type, SystemExit):
        thread = hook_args.thread.name if hook_args.thread else "?"
        record_error(thread, hook_args.exc_type, hook_args.exc_value, hook_args.exc_traceback)
    threading.__excepthook__(hook_args)


def main():
    # pythonw(콘솔 없음)에서는 sys.stdout·stderr가 None이라 print가 실패함 -> 출력 대상이 없으면 버리는 곳으로 (명세 01 §2.10)
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    # 출력을 다른 곳으로 넘길 때(! 실행 등)도 한글이 깨지지 않게 UTF-8로 고정
    sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="웹캠 상반신 + 손 트래킹 -> VishaSynapse 송신")
    parser.add_argument("--debug", action="store_true", help="디버그 화면으로 시작 (실행 중 d 키로 전환)")
    parser.add_argument("--camera", type=int, default=0, help="카메라 번호")
    parser.add_argument("--backend", choices=("mediapipe", "onnx"), default="onnx",
                        help="추론 방식: onnx(ONNX Runtime DirectML GPU, 기본) / mediapipe(CPU)")
    parser.add_argument("--console", action="store_true",
                        help="알림 영역 아이콘 없이 창을 보이며 시작 (q·Esc·닫기 버튼이 종료). BodyTracker.bat --console")
    args = parser.parse_args()
    global _console_mode
    _console_mode = args.console
    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook

    if not acquire_single_instance():
        fail(args, "[실행] 이미 실행 중입니다. 알림 영역(작업 표시줄 우측 하단)의 VishasBody 아이콘에서 창을 열거나 종료하세요")
        flush_error_box()   # 아이콘을 띄우기 전이라 바로
        return
    try:
        run(args)
    finally:
        release_single_instance()


def run(args):
    # 아이콘을 뮤텍스 확인 직후 가장 먼저 띄운다 (명세 01 §2.14). 시작 실패·종료 때도 여기서 내림
    boot = StartupTimer(T_START)
    ui = tray = None
    if not args.console:
        ui = WindowControl(visible=False)
        tray = TrayIcon(ui, STATUS_STARTING)
        tray.start()
    boot.mark("아이콘" if tray else "초기화")
    try:
        run_tracker(args, ui, tray, boot)
    finally:
        if tray:
            tray.stop()
        flush_error_box()   # 아이콘을 내린 뒤 (명세 01 §2.14)


def run_tracker(args, ui, tray, boot):
    missing = [p.name for p in (POSE_MODEL, HAND_MODEL) if not p.exists()]
    if missing:
        fail(args, f"[모델] models 폴더에 {', '.join(missing)}이 없습니다. README '실행 방법'의 명령으로 내려받으세요")
        return
    if args.backend == "onnx":
        missing = [p.name for p in ONNX_MODELS.values() if not p.exists()]
        if missing:
            fail(args, f"[모델] models 폴더에 {', '.join(missing)}이 없습니다. tools/convert_onnx.py로 변환하거나 "
                 "BodyTrackerCPU.bat(--backend mediapipe)으로 실행하세요")
            return
    import_heavy(args.backend)
    boot.mark("import")
    if startup_quit(ui):
        return
    if args.backend == "onnx":
        from onnx_trackers import OnnxHandTracker, OnnxPoseTracker
        pose_tracker = OnnxPoseTracker(ONNX_MODELS["pose_detector"], ONNX_MODELS["pose_landmarks_full"])
        hand_tracker = OnnxHandTracker(ONNX_MODELS["hand_detector"], ONNX_MODELS["hand_landmarks"])
        run_info = [f"[추론] ONNX Runtime: {pose_tracker.providers[0]}"]
    else:
        pose_tracker = PoseTracker(POSE_MODEL)
        hand_tracker = HandTracker(HAND_MODEL)
        run_info = ["[추론] MediaPipe (CPU)"]
    log("info", run_info[0])   # 컨트롤러로도 보냄 (명세 01 §2.10, §6.6)
    boot.mark("모델")
    if startup_quit(ui, pose_tracker, hand_tracker):
        return

    config = load_config()
    # 카메라 API. DirectShow는 C922에서 MJPG 요청을 무시해 1280x720이 YUY2 10 FPS로 잡힌다.
    # MSMF는 같은 요청에서 59.5 FPS (2026-11-29 실측). 항목이 없으면 예전과 같은 DirectShow
    camera_api = config.get("camera_api", "dshow")
    if camera_api not in CAMERA_APIS:
        fail(args, f"[카메라] camera_api '{camera_api}'는 지원하지 않습니다 ({', '.join(CAMERA_APIS)} 중 하나)")
        return
    camera_fps = config.get("camera_fps", 30)
    cap = open_camera(args, config, camera_api, camera_fps, run_info, boot)
    if cap is None:
        fail(args, f"[카메라] {args.camera}번 카메라를 열지 못했습니다. 다른 프로그램이 쓰는지, --camera 번호가 맞는지 확인하세요")
        return
    if startup_quit(ui, pose_tracker, hand_tracker):
        cap.release()
        return
    server_url = config.get("server_url") if config else None
    fov_deg = config.get("camera_fov_deg", DEFAULT_FOV_DEG)
    run_info.append(f"[설정] 화각 {fov_deg}°, 송신 {'켬' if server_url else '끔'}")
    root_tracker = RootTracker(log)   # 시작 직후 기준 자세를 잼 (명세 01 §5.10)
    body_smoother = BodySmoother()    # 송신하는 포즈 월드·루트 정지 떨림 줄이기 (명세 01 §1.5)
    wrist_shift = WristShift()        # 포즈 손목을 손 모델 손목 위치로 옮기기 (명세 01 §1.18)
    focal = None            # 첫 프레임 해상도로 한 번 계산 (명세 01 §5.3)
    if not server_url:
        log("info", "[송신] config.local.json이 없거나 server_url이 없어 보내지 않고 트래킹만 합니다 "
            "(config.example.json을 복사해 server_url을 고치면 송신)")
    settings = ControllerConfig(CONFIG_FILE, config)   # 컨트롤러 설정 (명세 01 §6).
    sender = SynapseSender(server_url, settings) if server_url else None
    seq = 0
    stats = TrackingStats()
    # 아이콘 모드(기본)는 run()에서 이미 띄움: 창 없이 시작하고 아이콘으로 열고 닫음 (명세 01 §2.6). --console은 예전처럼 창을 보이며 시작
    shown = args.console    # 지금 OpenCV 창이 떠 있는지. 메인 루프만 바꿈
    renderer = Renderer("capture", debug=args.debug, visible=shown, close_hides=not args.console)
    start = time.time()
    hand_job = None         # 실행 중인 손 추론 (C#의 Task)
    hand_pose_pts = None    # 손 추론에 넘긴 프레임의 포즈 (좌우 판정용)
    prev_hands = {}         # 직전 손 결과에서 남은 손의 손목 위치 (연속성 예외, 명세 01 §1.7)
    side_mismatch = 0       # 좌우 연속성이 포즈 판정과 연속으로 달랐던 손 결과 수 (명세 01 §1.3)
    hands = []              # 최신 완료 손 결과

    # Windows 기본 타이머 간격(약 15.6ms) 때문에 cv2.waitKey(1)이 최대 16ms를 기다려 60 FPS 예산을 잡아먹는다.
    # 실행 중에만 1ms로 낮춘다 (검은 화면 측정: waitKey 5.6∼14.6 -> 1.6∼1.9ms, 2026-11-29)
    timer_1ms = sys.platform == "win32" and ctypes.windll.winmm.timeBeginPeriod(1) == 0
    reader = CameraReader(cap).start()   # 카메라 읽기(MJPG 해제 포함)는 별도 스레드
    cam_seq = 0                          # 마지막으로 처리한 카메라 프레임 번호
    cam_frames_done = 0                  # 서버 대기로 닫은 카메라 스레드들의 읽은 프레임·cap.read 시간 합 (종료 요약용)
    cam_read_done = 0.0
    frame_shape = (480, 640, 3)          # 서버 대기 화면 크기용. 첫 프레임 뒤로는 마지막 프레임 크기
    running = True                       # False = 추론 멈춤 중 (빈 패킷은 멈추는 순간 1번만)
    starting = True                      # 첫 프레임 전 (시작 단계 시간을 남기는 한 번)
    try:
        with pose_tracker, hand_tracker, ThreadPoolExecutor(max_workers=2) as pool:
            while True:
                t_loop = time.perf_counter()
                if sender and server_wait_due(sender, settings):
                    # 서버 대기 멈춤 (명세 01 §3.8): 카메라를 닫고 추론을 멈춤. 빈 패킷은 보내지 않음(연결 없음)
                    log("info", f"[송신] 서버 연결 없음 {settings.disconnect_pause_min:g}분: 카메라·추론 멈춤")
                    reader.stop()
                    cam_frames_done += reader.frames
                    cam_read_done += reader.read_sec_sum
                    cap.release()
                    reader = cap = None
                    if running:     # tracking_enabled로 이미 멈춘 상태면 정리는 그때 끝남
                        running = False
                        hands, hand_pose_pts, prev_hands, side_mismatch = stop_inference(hand_job, body_smoother, stats)
                        hand_job = None
                    t_wait = time.time()
                    cap, shown = wait_for_server(
                        ui, tray, sender, renderer, stats, shown, frame_shape,
                        lambda: reopen_camera(args, config, camera_api, camera_fps))
                    stats.server_waits += 1
                    stats.server_wait_sec += time.time() - t_wait
                    if cap is None:
                        break
                    reader = CameraReader(cap).start()
                    cam_seq = 0
                    continue    # 추론 재개(ONNX reset 포함)는 아래 running 확인이 함. tracking_enabled false면 그대로 멈춤 (§3.8d)
                got = reader.next_frame(cam_seq)
                if got is None:
                    break
                if starting:
                    starting = False
                    finish_startup(boot, run_info, tray, sender)
                if ui is not None:
                    # 아이콘 스레드가 Lock으로 남긴 요청을 여기서만 처리 (OpenCV 창은 메인 루프에서만, 명세 01 §2.6∼2.9)
                    if ui.quit_requested:
                        break
                    shown = sync_window(ui, renderer, shown)
                    if sender:
                        tray.set_status(sender.status)
                new_seq, frame, frame_time = got
                frame_shape = frame.shape
                timestamp_ms = int((frame_time - start) * 1000)   # 프레임을 읽은 시각 (명세 01 §4, 카메라 스레드가 기록)

                # 추론 멈춤 (명세 01 §6.7): 카메라는 계속 읽고 추론·통계는 건너뜀. 통계는 추론한 프레임만 셈
                if not settings.tracking_enabled:
                    if running:
                        running = False
                        hands, hand_pose_pts, prev_hands, side_mismatch = stop_inference(hand_job, body_smoother, stats)
                        hand_job = None
                        if sender:
                            seq += 1
                            sender.send(encode_frame(seq, timestamp_ms, None, [], None))   # 빈 패킷 1번
                    cam_seq = new_seq
                    if shown:
                        renderer.render(frame.shape, None, [], stats, None, paused=True)
                        if not handle_window_key(renderer, ui, cv2.waitKey(1) & 0xFF):
                            break
                    continue
                if not running:
                    running = True
                    stats.resume()
                    for tracker in (pose_tracker, hand_tracker):
                        if hasattr(tracker, "reset"):   # ONNX만: 영역 추적·스무딩을 버리고 처음부터 검출
                            tracker.reset()

                stats.begin_frame()
                stats.add_time("read", time.perf_counter() - t_loop)   # 새 카메라 프레임을 기다린 시간
                stats.skipped_frames += new_seq - cam_seq - 1          # 처리가 늦어 덮어써진 카메라 프레임
                cam_seq = new_seq
                height, width = frame.shape[:2]
                if focal is None:
                    focal = focal_px(width, height, fov_deg)
                    log("info", f"[루트] 해상도 {width}x{height}, 대각선 화각 {fov_deg}°")

                t_prep = time.perf_counter()
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                stats.add_time("prep", time.perf_counter() - t_prep)

                # 추론: Pose는 매 프레임 기다리고, Hand는 기다리지 않음 (명세 01 §1.1)
                # 손 추론이 끝나 있으면 결과를 받고 이 프레임으로 다시 시작, 아니면 직전 손 결과를 그대로 씀
                t0 = time.perf_counter()
                pose_job = pool.submit(timed, pose_tracker.detect, image, timestamp_ms)
                hand_result = None
                if hand_job is not None and hand_job.done():
                    hand_result, hand_sec = hand_job.result()
                    stats.add_time("hand", hand_sec)
                    hand_job = None
                hand_started = hand_job is None
                if hand_started:
                    hand_job = pool.submit(timed, hand_tracker.detect, image, timestamp_ms)
                pose_result, pose_sec = pose_job.result()
                stats.add_time("pose", pose_sec)
                stats.add_time("infer", time.perf_counter() - t0)   # 프레임이 추론을 기다린 실제 시간

                pose_pts = pose_result.pose_landmarks[0] if pose_result.pose_landmarks else None
                if hand_result is not None:
                    # 좌우는 손 모델 라벨 (명세 01 §1.18). 손 2개가 같은 라벨일 때만 1.3 판정(포즈 거리·연속성)
                    sides = label_sides(hand_result)
                    if sides is None:
                        sides, side_mismatch, side_counts = assign_sides_continuous(
                            hand_result, hand_pose_pts, width, height, prev_hands, side_mismatch)
                        stats.add_side(*side_counts)
                    else:
                        side_mismatch = 0
                    hands, dropped, prev_hands = filter_hands(analyze_hands(hand_result, hand_pose_pts, sides), hand_pose_pts,
                                                              width, height, prev_hands)
                    stats.add_dropped(*dropped)
                if hand_started:
                    hand_pose_pts = pose_pts
                pose_world = pose_result.pose_world_landmarks[0] if pose_result.pose_world_landmarks else None
                if settings.take_calibrate_request():   # 컨트롤러의 기준 자세 다시 재기 (명세 01 §6.8)
                    root_tracker.start_calibration()
                root = root_tracker.update(pose_pts, pose_world, width, height, focal, frame_time)
                if not root_tracker.calibrating:
                    settings.finish_calibrate()
                # 자리 거르기 (명세 01 §5.11): 스무딩 전 루트가 기준 자리에서 seat_radius_m 밖이면 포즈 없음 프레임으로 처리
                seat_dist = root_tracker.seat_distance(root)
                seat_far = None
                if outside_seat(seat_dist, settings.seat_radius_m):
                    seat_far = seat_dist
                    stats.seat_ignored += 1
                    pose_world = root = None
                    hands, prev_hands, side_mismatch, hand_pose_pts = [], {}, 0, None   # 가짜 포즈 손목 기준 손 상태도 비움 (§5.11c)
                # 손목 옮기기는 루트 계산 뒤, 스무딩 전 원본 포즈 월드에 (명세 01 §1.18)
                pose_world = wrist_shift(frame_time, pose_pts, pose_world, hands, width, height)
                # 루트 계산(위)은 스무딩 전 값으로 하고, 보내는 값만 거름. 송신이 꺼져 있어도 돌림(측정 스크립트가 같은 값을 봄, 약 0.1ms)
                send_pose, send_root = body_smoother(frame_time, pose_world, root)   # 걸러지면 몸·루트 스무딩도 비움

                if sender:
                    # seq는 패킷을 만들 때마다 올림: 송신 스레드가 버린 프레임은 받는 쪽에서 건너뜀으로 보임
                    seq += 1
                    sender.send(encode_frame(seq, timestamp_ms, send_pose, hands, send_root))

                stats.update(pose_result, hands)

                # 화면 (그리기 + 창 갱신 + 키 입력 대기 시간 포함). 창이 숨겨진 동안은 그리지도 waitKey도 부르지 않음 (명세 01 §2.7)
                key = None
                if shown:
                    t3 = time.perf_counter()
                    renderer.render(frame.shape, pose_result, hands, stats, root,
                                    **({"seat_far": seat_far} if seat_far is not None else {}))   # 걸러진 프레임만 (§5.11d)
                    key = cv2.waitKey(1) & 0xFF
                    stats.add_time("draw", time.perf_counter() - t3)
                stats.add_time("frame", time.perf_counter() - t_loop)
                if shown and not handle_window_key(renderer, ui, key):
                    break
    finally:
        if timer_1ms:
            ctypes.windll.winmm.timeEndPeriod(1)
        if reader is not None:      # 서버 대기 중 종료하면 이미 닫혀 있음
            reader.stop()
            cam_frames_done += reader.frames
            cam_read_done += reader.read_sec_sum
        stats.set_camera(cam_frames_done, cam_read_done)
        if cap is not None:
            cap.release()
        cv2.destroyAllWindows()
        summary = stats.summary()
        print(summary)
        save_summary(run_info, summary)
        if sender:
            sender.close()      # [요약] 로그까지 보낸 뒤 닫음


if __name__ == "__main__":
    main()
