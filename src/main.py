import argparse
import ctypes
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import mediapipe as mp

from body_packet import encode_frame
from camera_reader import CameraReader
from controller import ControllerConfig, log
from hand_math import analyze_hands, filter_hands
from renderer import Renderer
from root_position import DEFAULT_FOV_DEG, RootTracker, focal_px
from stats import TrackingStats
from synapse_sender import SynapseSender
from trackers import HandTracker, PoseTracker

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
CAMERA_APIS = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF}   # config의 camera_api 값 -> OpenCV 캡처 API


def fourcc_name(cap):
    # 드라이버가 보고한 영상 형식(YUY2, MJPG 등). MSMF처럼 읽을 수 없는 값을 주면 16진수로 표시
    code = int(cap.get(cv2.CAP_PROP_FOURCC)) & 0xFFFFFFFF
    chars = [(code >> (8 * i)) & 0xFF for i in range(4)]
    if all(32 <= c < 127 for c in chars):
        return "".join(map(chr, chars))
    return f"0x{code:08X}"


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


def main():
    # 출력을 다른 곳으로 넘길 때(! 실행 등)도 한글이 깨지지 않게 UTF-8로 고정
    sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="웹캠 상반신 + 손 트래킹 -> VishaSynapse 송신")
    parser.add_argument("--debug", action="store_true", help="디버그 화면으로 시작 (실행 중 d 키로 전환)")
    parser.add_argument("--camera", type=int, default=0, help="카메라 번호")
    parser.add_argument("--backend", choices=("mediapipe", "onnx"), default="onnx",
                        help="추론 방식: onnx(ONNX Runtime DirectML GPU, 기본) / mediapipe(CPU)")
    args = parser.parse_args()

    missing = [p.name for p in (POSE_MODEL, HAND_MODEL) if not p.exists()]
    if missing:
        log("error", f"[모델] models 폴더에 {', '.join(missing)}이 없습니다. README '실행 방법'의 명령으로 내려받으세요")
        return
    if args.backend == "onnx":
        missing = [p.name for p in ONNX_MODELS.values() if not p.exists()]
        if missing:
            log("error", f"[모델] models 폴더에 {', '.join(missing)}이 없습니다. tools/convert_onnx.py로 변환하거나 "
                "BodyTrackerCPU.bat(--backend mediapipe)으로 실행하세요")
            return
        from onnx_trackers import OnnxHandTracker, OnnxPoseTracker
        pose_tracker = OnnxPoseTracker(ONNX_MODELS["pose_detector"], ONNX_MODELS["pose_landmarks_full"])
        hand_tracker = OnnxHandTracker(ONNX_MODELS["hand_detector"], ONNX_MODELS["hand_landmarks"])
        run_info = [f"[추론] ONNX Runtime: {pose_tracker.providers[0]}"]
    else:
        pose_tracker = PoseTracker(POSE_MODEL)
        hand_tracker = HandTracker(HAND_MODEL)
        run_info = ["[추론] MediaPipe (CPU)"]
    print(run_info[0])

    config = load_config()
    # 카메라 API. DirectShow는 C922에서 MJPG 요청을 무시해 1280x720이 YUY2 10 FPS로 잡힌다.
    # MSMF는 같은 요청에서 59.5 FPS (2026-11-29 실측). 항목이 없으면 예전과 같은 DirectShow
    camera_api = config.get("camera_api", "dshow")
    if camera_api not in CAMERA_APIS:
        log("error", f"[카메라] camera_api '{camera_api}'는 지원하지 않습니다 ({', '.join(CAMERA_APIS)} 중 하나)")
        return
    camera_fps = config.get("camera_fps", 30)
    cap = cv2.VideoCapture(args.camera, CAMERA_APIS[camera_api])
    if "camera_width" in config and "camera_height" in config:
        # 카메라에 요청할 해상도. 드라이버가 가까운 모드를 고르므로 실제 크기는 아래 [카메라] 줄과 첫 프레임의 [루트] 줄에서 확인
        # (실행 PC RPC-20F: 960x540 요청 -> 1024x576 30 FPS, 1024x576을 그대로 요청하면 15 FPS)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, config["camera_width"])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config["camera_height"])
        cap.set(cv2.CAP_PROP_FPS, camera_fps)
        run_info.append(f"[카메라] 요청 {config['camera_width']}x{config['camera_height']} {camera_fps} FPS ({camera_api})")
        log("info", run_info[-1])
    run_info.append(f"[카메라] 실제 {int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))} "
                    f"형식 {fourcc_name(cap)} 드라이버 보고 {cap.get(cv2.CAP_PROP_FPS):.0f} FPS")
    log("info", run_info[-1] + " (실제 FPS는 종료 요약에서 확인)")
    server_url = config.get("server_url") if config else None
    fov_deg = config.get("camera_fov_deg", DEFAULT_FOV_DEG)
    run_info.append(f"[설정] 화각 {fov_deg}°, 송신 {'켬' if server_url else '끔'}")
    root_tracker = RootTracker(log)   # 시작 직후 기준 자세를 잼 (명세 01 §5.10)
    focal = None            # 첫 프레임 해상도로 한 번 계산 (명세 01 §5.3)
    if not server_url:
        log("info", "[송신] config.local.json이 없거나 server_url이 없어 보내지 않고 트래킹만 합니다 "
            "(config.example.json을 복사해 server_url을 고치면 송신)")
    settings = ControllerConfig(CONFIG_FILE, config)   # 컨트롤러 설정 (명세 01 §6).
    sender = SynapseSender(server_url, settings) if server_url else None
    seq = 0
    stats = TrackingStats()
    renderer = Renderer("capture", debug=args.debug)
    start = time.time()
    hand_job = None         # 실행 중인 손 추론 (C#의 Task)
    hand_pose_pts = None    # 손 추론에 넘긴 프레임의 포즈 (좌우 판정용)
    hands = []              # 최신 완료 손 결과

    # Windows 기본 타이머 간격(약 15.6ms) 때문에 cv2.waitKey(1)이 최대 16ms를 기다려 60 FPS 예산을 잡아먹는다.
    # 실행 중에만 1ms로 낮춘다 (검은 화면 측정: waitKey 5.6∼14.6 -> 1.6∼1.9ms, 2026-11-29)
    timer_1ms = sys.platform == "win32" and ctypes.windll.winmm.timeBeginPeriod(1) == 0
    reader = CameraReader(cap).start()   # 카메라 읽기(MJPG 해제 포함)는 별도 스레드
    cam_seq = 0                          # 마지막으로 처리한 카메라 프레임 번호
    running = True                       # False = 추론 멈춤 중 (빈 패킷은 멈추는 순간 1번만)
    try:
        with pose_tracker, hand_tracker, ThreadPoolExecutor(max_workers=2) as pool:
            while True:
                t_loop = time.perf_counter()
                got = reader.next_frame(cam_seq)
                if got is None:
                    break
                new_seq, frame, frame_time = got
                timestamp_ms = int((frame_time - start) * 1000)   # 프레임을 읽은 시각 (명세 01 §4, 카메라 스레드가 기록)

                # 추론 멈춤 (명세 01 §6.7): 카메라는 계속 읽고 추론·통계는 건너뜀. 통계는 추론한 프레임만 셈
                if not settings.tracking_enabled:
                    if running:
                        running = False
                        if hand_job is not None:
                            hand_job.result()       # 돌던 손 추론이 끝난 뒤에야 재개 때 상태를 비울 수 있음
                            hand_job = None
                        hands, hand_pose_pts = [], None
                        stats.pause()
                        if sender:
                            seq += 1
                            sender.send(encode_frame(seq, timestamp_ms, None, [], None))   # 빈 패킷 1번
                    cam_seq = new_seq
                    renderer.render(frame.shape, None, [], stats, None, paused=True)
                    if not renderer.handle_key(cv2.waitKey(1) & 0xFF):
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
                    hands, dropped = filter_hands(analyze_hands(hand_result, hand_pose_pts), hand_pose_pts, width, height)
                    stats.dropped_hands += dropped
                if hand_started:
                    hand_pose_pts = pose_pts
                pose_world = pose_result.pose_world_landmarks[0] if pose_result.pose_world_landmarks else None
                if settings.take_calibrate_request():   # 컨트롤러의 기준 자세 다시 재기 (명세 01 §6.8)
                    root_tracker.start_calibration()
                root = root_tracker.update(pose_pts, pose_world, width, height, focal, frame_time)
                if not root_tracker.calibrating:
                    settings.finish_calibrate()

                if sender:
                    # seq는 패킷을 만들 때마다 올림: 송신 스레드가 버린 프레임은 받는 쪽에서 건너뜀으로 보임
                    seq += 1
                    sender.send(encode_frame(seq, timestamp_ms, pose_world, hands, root))

                stats.update(pose_result, hands)

                # 화면 (그리기 + 창 갱신 + 키 입력 대기 시간 포함)
                t3 = time.perf_counter()
                renderer.render(frame.shape, pose_result, hands, stats, root)
                key = cv2.waitKey(1) & 0xFF
                stats.add_time("draw", time.perf_counter() - t3)
                stats.add_time("frame", time.perf_counter() - t_loop)
                if not renderer.handle_key(key):
                    break
    finally:
        if timer_1ms:
            ctypes.windll.winmm.timeEndPeriod(1)
        reader.stop()
        stats.set_camera(reader.frames, reader.read_sec_sum)
        cap.release()
        cv2.destroyAllWindows()
        summary = stats.summary()
        print(summary)
        save_summary(run_info, summary)
        if sender:
            sender.close()      # [요약] 로그까지 보낸 뒤 닫음


if __name__ == "__main__":
    main()
