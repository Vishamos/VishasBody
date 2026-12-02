"""qa: 백그라운드 실행·알림 영역 아이콘·아이콘 먼저·시작 단계 시간·예외 로그·MSMF HW 변환 기본값.
기대값은 명세 01 §2.6∼2.17에서 가져온다 (Track-23∼26, Env-3).
웹캠·모델 파일·실제 서버·실제 아이콘·실제 OpenCV 창을 쓰지 않는다. 송신 상태는 127.0.0.1 임의 포트의 가짜 서버로 본다.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import controller  # noqa: E402
import main  # noqa: E402
import renderer as renderer_module  # noqa: E402
import synapse_sender  # noqa: E402
import tray as tray_module  # noqa: E402
from controller import ControllerConfig  # noqa: E402

FRAMES = 6
ESC = 27


class QuietOut(io.StringIO):
    def reconfigure(self, **kwargs):
        pass


# ---------- main()을 돌리는 가짜 구성 ----------

class Env:
    """테스트 하나 동안의 기록. 가짜들이 여기에 남긴다"""
    events = []
    caps = []
    renderers = []
    trays = []
    closed = 0
    open_ok = True
    on_read = None          # (cap, n) -> None. 프레임 n을 읽을 때 부름
    detect_error = None


class FakeCap:
    def __init__(self, *args):
        self.n = 0
        self.released = False
        self.sets = []
        Env.caps.append(self)
        Env.events.append("camera_open")

    def set(self, prop, value):
        self.sets.append((prop, value))
        return True

    def get(self, prop):
        return 0

    def isOpened(self):
        return Env.open_ok and self.n < FRAMES

    def read(self):
        if self.n >= FRAMES:
            return False, None
        self.n += 1
        if Env.on_read:
            Env.on_read(self, self.n)
        time.sleep(0.003)
        return True, np.zeros((48, 64, 3), np.uint8)

    def release(self):
        self.released = True


class FakeTracker:
    def __init__(self, *args):
        Env.events.append("model")

    def detect(self, image, timestamp_ms):
        if Env.detect_error:
            raise Env.detect_error
        return SimpleNamespace(pose_landmarks=[], pose_world_landmarks=[],
                               hand_landmarks=[], hand_world_landmarks=[], handedness=[])

    def close(self):
        Env.closed += 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeRenderer:
    KEYS = {}   # render 횟수 -> 그 뒤 handle_key에서 "hide"(숨기기 요청) 또는 "quit"(종료)

    def __init__(self, name, debug=False, visible=True, close_hides=False):
        self.visible_at_start = visible
        self.close_hides = close_hides
        self.calls = []
        self.keys = dict(self.KEYS)
        self._hide = False
        Env.renderers.append(self)

    def show(self):
        self.calls.append("show")

    def hide(self):
        self.calls.append("hide")

    def render(self, *args, **kwargs):
        self.calls.append("render")

    def handle_key(self, key):
        n = self.calls.count("render")
        action = self.keys.get(n)
        if action == "quit":
            return False
        if action == "hide":
            self._hide = True
        return True

    def take_hide_request(self):
        request, self._hide = self._hide, False
        return request


class FakeTray:
    def __init__(self, control, status):
        self.control = control
        self.statuses = [status]
        self.stopped = False
        Env.trays.append(self)
        Env.events.append("tray_create")

    def start(self):
        Env.events.append("tray_start")

    def set_status(self, status):
        self.statuses.append(status)

    def stop(self):
        self.stopped = True
        Env.events.append("tray_stop")


def heavy_import(backend):
    Env.events.append("import_heavy")


class MainTestBase(unittest.TestCase):
    config = {}

    def setUp(self):
        Env.events, Env.caps, Env.renderers, Env.trays = [], [], [], []
        Env.closed, Env.open_ok, Env.on_read, Env.detect_error = 0, True, None, None
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.config_file = self.dir / "config.local.json"
        self.config_file.write_text(json.dumps(self.config), encoding="utf-8")
        self.summary = self.dir / "logs" / "tracker_summary.log"
        self.box = mock.Mock(side_effect=lambda msg: Env.events.append("message_box"))
        self.released = mock.Mock()
        existing = Path(__file__)
        patches = [
            mock.patch.object(main, "CONFIG_FILE", self.config_file),
            mock.patch.object(main, "SUMMARY_LOG", self.summary),
            mock.patch.object(main, "ERROR_LOG", self.dir / "logs" / "tracker_error.log"),
            mock.patch.object(main, "ROOT_DIR", self.dir),
            mock.patch.object(main, "POSE_MODEL", existing),
            mock.patch.object(main, "HAND_MODEL", existing),
            mock.patch.object(main, "PoseTracker", FakeTracker),
            mock.patch.object(main, "HandTracker", FakeTracker),
            mock.patch.object(main, "Renderer", FakeRenderer),
            mock.patch.object(main, "TrayIcon", FakeTray),
            mock.patch.object(main, "import_heavy", heavy_import),
            mock.patch.object(main, "mp", SimpleNamespace(Image=lambda **k: None, ImageFormat=SimpleNamespace(SRGB=1))),
            mock.patch.object(main.cv2, "VideoCapture", FakeCap),
            mock.patch.object(main.cv2, "waitKey", lambda *a: -1),
            mock.patch.object(main.cv2, "destroyAllWindows", lambda: None),
            mock.patch.object(main, "acquire_single_instance", lambda: True),
            mock.patch.object(main, "release_single_instance", self.released),
            mock.patch.object(main, "show_error", self.box),
            # main()이 설치하는 예외 훅이 다른 테스트에 남지 않게
            mock.patch.object(sys, "excepthook", sys.excepthook),
            mock.patch.object(threading, "excepthook", threading.excepthook),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        out = contextlib.redirect_stdout(QuietOut())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        controller.take_logs()
        self.addCleanup(controller.take_logs)

    def run_main(self, *extra):
        with mock.patch.object(sys, "argv", ["main.py", "--backend", "mediapipe", *extra]):
            main.main()
        self.logs = controller.take_logs()

    def messages(self, level=None):
        return [e["message"] for e in self.logs if level is None or e["level"] == level]


# ---------- 2.6·2.7·2.8·2.14: 아이콘 모드의 창 ----------

class TestIconModeWindow(MainTestBase):
    def test_starts_hidden_and_never_draws_while_hidden(self):
        # 2.6 시작할 때 숨김, 2.7 숨긴 동안 render 없음
        self.run_main()
        r = Env.renderers[0]
        self.assertFalse(r.visible_at_start)
        self.assertTrue(r.close_hides, "2.8 아이콘 모드에서는 닫기가 숨기기")
        self.assertNotIn("render", r.calls)
        self.assertNotIn("show", r.calls)

    def test_open_requested_during_startup_opens_after_ready(self):
        # 2.14 시작 중 "창 열기"는 준비가 끝난 뒤 창을 연다
        real = main.WindowControl

        def open_early(visible=False):
            ctl = real(visible)
            ctl.toggle()        # 아이콘 왼쪽 클릭 = 창 열기/숨기기
            return ctl

        with mock.patch.object(main, "WindowControl", open_early):
            self.run_main()
        r = Env.renderers[0]
        self.assertFalse(r.visible_at_start)
        self.assertEqual(r.calls[0], "show")
        self.assertIn("render", r.calls)

    def test_esc_hides_then_icon_reopens(self):
        # 2.8 Esc·q·닫기 버튼 = 창 숨기기 (종료 아님). 2.7 숨기면 그리기 멈춤, 다시 열면 그림
        def on_read(cap, n):
            ctl = Env.trays[0].control
            if n == 2:
                ctl.set_visible(True)
            if n == 5:
                ctl.toggle()    # 숨겨진 창을 아이콘으로 다시 엶

        Env.on_read = on_read
        with mock.patch.object(FakeRenderer, "KEYS", {1: "hide"}):
            self.run_main()
        r = Env.renderers[0]
        self.assertEqual([c for c in r.calls if c != "render"], ["show", "hide", "show"], r.calls)
        # 숨긴 동안(hide와 다음 show 사이)에는 render 없음
        i_hide, i_show = r.calls.index("hide"), len(r.calls) - 1 - r.calls[::-1].index("show")
        self.assertNotIn("render", r.calls[i_hide:i_show])
        self.assertEqual(Env.caps[0].n, FRAMES, "숨기기로는 트래커가 끝나지 않음")

    def test_icon_quit_ends_with_normal_shutdown(self):
        # 2.8 아이콘 메뉴 "종료": 카메라 해제, 요약 저장, [요약] 로그
        Env.on_read = lambda cap, n: n == 3 and Env.trays[0].control.request_quit()
        self.run_main()
        self.assertLess(Env.caps[0].n, FRAMES)
        self.assertTrue(Env.caps[0].released)
        self.assertTrue(self.summary.exists())
        self.assertTrue(any(m.startswith("[요약]") for m in self.messages()))
        self.assertTrue(Env.trays[0].stopped)
        self.released.assert_called_once()

    def test_quit_button_ends_tracker_in_icon_mode(self):
        # 2.8 창의 QUIT 버튼은 종료
        def on_read(cap, n):
            if n == 1:
                Env.trays[0].control.set_visible(True)

        Env.on_read = on_read
        with mock.patch.object(FakeRenderer, "KEYS", {1: "quit"}):
            self.run_main()
        self.assertLess(Env.caps[0].n, FRAMES)
        self.assertTrue(self.summary.exists())


class TestConsoleMode(MainTestBase):
    def test_console_shows_window_and_esc_quits(self):
        # 2.13 --console: 아이콘 없이 창을 보이며 시작
        with mock.patch.object(FakeRenderer, "KEYS", {2: "quit"}):
            self.run_main("--console")
        self.assertEqual(Env.trays, [])
        r = Env.renderers[0]
        self.assertTrue(r.visible_at_start)
        self.assertFalse(r.close_hides)
        self.assertLess(Env.caps[0].n, FRAMES)


# ---------- 2.9·2.14: 툴팁 상태 ----------

class TestTooltipFlow(MainTestBase):
    def test_starting_then_no_sender(self):
        self.run_main()
        t = Env.trays[0]
        self.assertEqual(t.statuses[0], "시작 중")
        self.assertEqual(t.statuses[-1], "송신 없음")
        self.assertLess(Env.events.index("tray_start"), Env.events.index("import_heavy"))


# ---------- 2.10: 콘솔 없음 ----------

class TestNoConsole(MainTestBase):
    def test_stdout_none_does_not_crash_and_inference_line_goes_to_log(self):
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            self.run_main()
            sys.stdout.close()
            sys.stderr.close()
        self.assertTrue(any(m.startswith("[추론]") for m in self.messages("info")), "2.10 [추론]은 컨트롤러 로그로")
        self.assertTrue(any(m.startswith("[카메라] 실제") for m in self.messages("info")))
        self.assertTrue(self.summary.exists())


# ---------- 2.11·2.12·2.14: 시작 실패 ----------

class TestStartupFailure(MainTestBase):
    def assert_failed_with_box(self, prefix):
        errors = self.messages("error")
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith(prefix), errors[0])
        self.box.assert_called_once()
        self.assertEqual(self.box.call_args[0][0], errors[0], "상자와 로그는 같은 문구")
        self.assertFalse(self.summary.exists(), "시작 실패는 트래킹 요약을 남기지 않음")

    def test_model_missing(self):
        with mock.patch.object(main, "POSE_MODEL", self.dir / "none.task"):
            self.run_main()
        self.assert_failed_with_box("[모델]")
        self.assertNotIn("model", Env.events)

    def test_onnx_model_missing(self):
        with mock.patch.object(main, "ONNX_MODELS", {"pose_detector": self.dir / "none.onnx"}):
            self.run_main("--backend", "onnx")
        self.assert_failed_with_box("[모델]")

    def test_wrong_camera_api(self):
        self.config_file.write_text(json.dumps({"camera_api": "v4l2"}), encoding="utf-8")
        self.run_main()
        self.assert_failed_with_box("[카메라]")
        self.assertEqual(Env.caps, [])

    def test_camera_open_failure_releases_capture(self):
        Env.open_ok = False
        self.run_main()
        self.assert_failed_with_box("[카메라]")
        self.assertTrue(Env.caps[0].released)

    def test_console_failure_logs_without_box(self):
        Env.open_ok = False
        self.run_main("--console")
        self.assertEqual(len(self.messages("error")), 1)
        self.box.assert_not_called()

    def test_already_running(self):
        # 2.12: 두 번째 실행은 알리고 종료. 아이콘·카메라를 건드리지 않음
        with mock.patch.object(main, "acquire_single_instance", lambda: False):
            self.run_main()
        self.assert_failed_with_box("[실행]")
        self.assertEqual(Env.trays, [])
        self.assertEqual(Env.caps, [])
        self.released.assert_not_called()

    def test_icon_taken_down_before_message_box(self):
        # 2.14 "시작 실패(2.11)면 아이콘을 내리고 메시지 상자를 띄운다" (이슈 #12)
        for case in ("model", "camera_api", "camera_open"):
            with self.subTest(case=case):
                Env.events, Env.caps, Env.trays = [], [], []
                self.box.reset_mock()
                Env.open_ok = case != "camera_open"
                cfg = {"camera_api": "v4l2"} if case == "camera_api" else {}
                self.config_file.write_text(json.dumps(cfg), encoding="utf-8")
                pose = self.dir / "none.task" if case == "model" else main.POSE_MODEL
                with mock.patch.object(main, "POSE_MODEL", pose):
                    self.run_main()
                self.box.assert_called_once()
                self.assertTrue(Env.trays[0].stopped)
                self.assertLess(Env.events.index("tray_stop"), Env.events.index("message_box"), Env.events)

    def test_no_box_left_over_after_console_failure(self):
        # --console 실패가 남긴 상자 문구가 없어 다음 실행에서 상자가 뜨지 않음
        Env.open_ok = False
        self.run_main("--console")
        Env.open_ok = True
        self.run_main()
        self.box.assert_not_called()


class TestSingleInstanceMutex(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows 이름 있는 뮤텍스")
    def test_second_acquire_fails_until_released(self):
        # 실제 트래커와 겹치지 않게 테스트 전용 이름
        with mock.patch.object(main, "MUTEX_NAME", f"Local\\VishasBodyQa-{uuid.uuid4().hex}"), \
                mock.patch.object(main, "_mutex", None):
            self.assertTrue(main.acquire_single_instance())
            first = main._mutex
            self.assertFalse(main.acquire_single_instance())
            self.assertEqual(main._mutex, first, "실패한 두 번째 확인이 잡은 핸들을 바꾸지 않음")
            main.release_single_instance()
            self.assertIsNone(main._mutex)
            self.assertTrue(main.acquire_single_instance())
            main.release_single_instance()


# ---------- 2.15·2.17: 시작 단계 시간, MSMF HW 변환 ----------

class TestStartupSteps(MainTestBase):
    config = {"camera_api": "msmf", "camera_width": 64, "camera_height": 48, "camera_fps": 60}

    def startup_line(self):
        lines = [m for m in self.messages("info") if m.startswith("[시작]")]
        self.assertEqual(len(lines), 1, "시작할 때 한 번만")
        return lines[0]

    def test_step_names_in_order_and_saved_in_summary(self):
        self.run_main()
        line = self.startup_line()
        names = ["아이콘", "import", "모델", "카메라 열기", "해상도", "FPS", "카메라 조회", "첫 프레임", "합계"]
        positions = [line.find(n + " ") for n in names]
        self.assertNotIn(-1, positions, line)
        self.assertEqual(positions, sorted(positions), line)
        self.assertRegex(line, r"^\[시작\] (\S+( \S+)? \d+\.\ds, )+합계 \d+\.\ds$")
        self.assertIn(line, self.summary.read_text(encoding="utf-8"), "run_info(종료 요약)에도")

    def test_icon_shown_before_heavy_import_model_and_camera(self):
        self.run_main()
        e = Env.events
        self.assertLess(e.index("tray_start"), e.index("import_heavy"))
        self.assertLess(e.index("import_heavy"), e.index("model"))
        self.assertLess(e.index("model"), e.index("camera_open"))

    def test_request_line_shows_hw_value(self):
        for env, expected in (("0", "HW 변환 0"), ("1", "HW 변환 1"), (None, "HW 변환 기본")):
            with self.subTest(env=env):
                Env.caps = []
                values = {} if env is None else {main.MSMF_HW_ENV: env}
                with mock.patch.dict(os.environ, values):
                    if env is None:
                        os.environ.pop(main.MSMF_HW_ENV, None)
                    self.run_main()
                req = [m for m in self.messages("info") if m.startswith("[카메라] 요청")]
                self.assertEqual(len(req), 1)
                self.assertIn("msmf", req[0])
                self.assertIn(expected, req[0])

    def test_dshow_has_no_hw_value(self):
        self.config_file.write_text(json.dumps(dict(self.config, camera_api="dshow")), encoding="utf-8")
        self.run_main()
        req = [m for m in self.messages("info") if m.startswith("[카메라] 요청")]
        self.assertEqual(len(req), 1)
        self.assertNotIn("HW 변환", req[0])

    def test_console_first_step_is_not_icon(self):
        self.run_main("--console")
        self.assertTrue(self.startup_line().startswith("[시작] "))
        self.assertNotIn("아이콘", self.startup_line())


class TestMsmfDefaultAtImport(unittest.TestCase):
    # 2.17: cv2 import 전에, 지정이 없으면 0. 사용자가 지정했으면 그 값 (별도 프로세스에서 확인)
    SCRIPT = (
        "import os, sys, importlib.abc\n"
        "seen = []\n"
        "class Spy(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name == 'cv2' and not seen:\n"
        "            seen.append(os.environ.get('OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS'))\n"
        "        return None\n"
        "sys.meta_path.insert(0, Spy())\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import main\n"
        "print(repr(seen[0]), repr(os.environ.get('OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS')))\n"
    )

    def run_import(self, value):
        env = {k: v for k, v in os.environ.items() if k != main.MSMF_HW_ENV}
        if value is not None:
            env[main.MSMF_HW_ENV] = value
        out = subprocess.run([sys.executable, "-B", "-c", self.SCRIPT, str(ROOT / "src")], env=env,
                             capture_output=True, text=True, timeout=60, cwd=tempfile.gettempdir())
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        return out.stdout.strip().splitlines()[-1]

    def test_default_zero_before_cv2(self):
        self.assertEqual(self.run_import(None), "'0' '0'")

    def test_user_value_kept(self):
        self.assertEqual(self.run_import("1"), "'1' '1'")


# ---------- 2.16: 처리되지 않은 예외 ----------

class TestUnhandledException(MainTestBase):
    def test_main_installs_both_hooks(self):
        self.run_main()
        self.assertIs(sys.excepthook, main.excepthook)
        self.assertIs(threading.excepthook, main.thread_excepthook)

    def test_crash_in_loop_still_takes_icon_down_and_releases(self):
        Env.detect_error = RuntimeError("dummy crash")
        with self.assertRaises(RuntimeError):
            self.run_main()
        self.assertTrue(Env.trays[0].stopped)
        self.released.assert_called_once()
        self.assertTrue(Env.caps[0].released)

    def test_icon_mode_box_names_log_path_and_console_writes_file(self):
        try:
            raise ValueError("dummy wss://example.invalid/path")
        except ValueError:
            info = sys.exc_info()
        with mock.patch.object(main.sys, "__excepthook__", lambda *a: None):
            with mock.patch.object(main, "_console_mode", False):
                main.excepthook(*info)
            self.box.assert_called_once()
            self.assertIn("tracker_error.log", self.box.call_args[0][0])
            message = self.box.call_args[0][0]
            self.assertIn("logs/tracker_error.log", message, "§2.16 상대 경로")
            self.assertNotIn(str(self.dir), message, "전체 경로(사용자 이름) 없음")
            self.assertNotIn(str(main.ERROR_LOG), message)
            with mock.patch.object(main, "_console_mode", True):
                main.excepthook(*info)
            self.box.assert_called_once()   # 콘솔에서는 상자 없음
        text = main.ERROR_LOG.read_text(encoding="utf-8")
        self.assertEqual(text.count(main.SUMMARY_MARK), 2, "--console에서도 파일에 남김")
        self.assertIn("스레드 MainThread", text)
        self.assertNotIn("example.invalid", text)
        self.assertRegex(text, r"##### \d{4}-\d\d-\d\d \d\d:\d\d:\d\d 스레드 MainThread")

    def test_record_failure_is_silent(self):
        # 로그 파일을 쓸 수 없어도 훅이 또 예외를 내지 않음
        with mock.patch.object(main, "ERROR_LOG", self.dir), \
                mock.patch.object(main.sys, "__excepthook__", lambda *a: None):
            main.record_error("x", ValueError, ValueError("dummy"), None)


# ---------- tray.py (2.6·2.9·2.14) ----------

class FakeIcon:
    def __init__(self, name, image, title, menu):
        self.image, self.menu = image, menu
        self.titles = [title]
        self.visible = False
        self._stop = threading.Event()

    @property
    def title(self):
        return self.titles[-1]

    @title.setter
    def title(self, value):
        self.titles.append(value)

    def run(self, setup):
        setup(self)
        self._stop.wait(5)

    def stop(self):
        self._stop.set()


class TestTray(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(tray_module.pystray, "Icon", FakeIcon)
        p.start()
        self.addCleanup(p.stop)

    def make(self, status="시작 중"):
        self.control = tray_module.WindowControl()
        t = tray_module.TrayIcon(self.control, status)
        return t, t._icon

    def test_window_control_defaults(self):
        c = tray_module.WindowControl()
        self.assertFalse(c.window_visible)
        self.assertFalse(c.quit_requested)
        c.toggle()
        self.assertTrue(c.window_visible)
        c.toggle()
        self.assertFalse(c.window_visible)
        c.request_quit()
        self.assertTrue(c.quit_requested)

    def test_menu_items_and_left_click(self):
        t, icon = self.make()
        items = list(icon.menu.items)
        self.assertEqual([i.text for i in items], ["창 열기/숨기기", "종료"])
        self.assertTrue(items[0].default, "왼쪽 클릭 = 기본 항목 = 창 열기/숨기기")
        self.assertFalse(items[1].default)
        items[0](icon)
        self.assertTrue(self.control.window_visible)
        items[0](icon)
        self.assertFalse(self.control.window_visible)
        self.assertFalse(self.control.quit_requested)
        items[1](icon)
        self.assertTrue(self.control.quit_requested)

    def test_icon_image_drawn_in_code(self):
        _, icon = self.make()
        self.assertEqual(icon.image.size, (tray_module.ICON_SIZE, tray_module.ICON_SIZE))

    def test_tooltip_updates_only_on_change(self):
        t, icon = self.make()
        t.start()
        self.assertEqual(icon.titles, ["VishasBody - 시작 중"])
        for s in ("송신 없음", "송신 없음", "연결 중", "연결 중", "연결됨", "연결됨", "연결 중"):
            t.set_status(s)
        self.assertEqual(icon.titles, ["VishasBody - 시작 중", "VishasBody - 송신 없음", "VishasBody - 연결 중",
                                       "VishasBody - 연결됨", "VishasBody - 연결 중"])
        self.assertTrue(icon.visible)
        t.stop()
        self.assertFalse(t._thread.is_alive())


# ---------- renderer.py (2.7·2.8) ----------

class TestRendererShowHide(unittest.TestCase):
    def setUp(self):
        self.cv = {}
        self.win_visible = 1.0
        names = ("namedWindow", "setMouseCallback", "destroyWindow", "imshow", "setWindowProperty")
        for n in names:
            p = mock.patch.object(renderer_module.cv2, n, mock.Mock())
            self.cv[n] = p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(renderer_module.cv2, "getWindowProperty", lambda *a: self.win_visible)
        p.start()
        self.addCleanup(p.stop)

    def make(self, close_hides=True):
        return renderer_module.Renderer("qa", debug=False, visible=False, close_hides=close_hides)

    def paused_render(self, r):
        r.render((48, 64, 3), None, [], None, None, paused=True)

    def raises(self):
        return sum(1 for c in self.cv["setWindowProperty"].call_args_list if c[0][2] == 1)

    def test_hidden_start_creates_no_window(self):
        self.make()
        self.cv["namedWindow"].assert_not_called()

    def test_keys_hide_in_icon_mode(self):
        r = self.make()
        r.show()
        for key in (ord("q"), ESC):
            with self.subTest(key=key):
                self.assertTrue(r.handle_key(key), "종료가 아님")
                self.assertTrue(r.take_hide_request())
                self.assertFalse(r.take_hide_request(), "요청은 한 번만")
        self.win_visible = 0.0     # 닫기(X) 버튼
        self.assertTrue(r.handle_key(-1 & 0xFF))
        self.assertTrue(r.take_hide_request())

    def test_quit_button_still_quits(self):
        r = self.make()
        r.show()
        self.paused_render(r)
        x1, y1, x2, y2 = r._rects["quit"]
        r._on_mouse(renderer_module.cv2.EVENT_LBUTTONDOWN, (x1 + x2) // 2, (y1 + y2) // 2, 0, None)
        self.assertFalse(r.handle_key(-1 & 0xFF))

    def test_console_keys_quit(self):
        r = renderer_module.Renderer("qa", visible=True, close_hides=False)
        self.assertFalse(r.handle_key(ESC))
        self.assertFalse(r.take_hide_request())

    def test_state_kept_and_raised_on_every_open(self):
        r = self.make()
        r.show()
        self.paused_render(r)
        self.paused_render(r)
        self.assertEqual(self.raises(), 1, "열 때 한 번만 맨 앞으로")
        r.handle_key(ord("d"))
        r.handle_key(ord("m"))
        before = dict(r.state)
        r.hide()
        self.cv["destroyWindow"].assert_called_once()
        r.show()
        self.assertEqual(r.state, before, "숨기기 전 간단/디버그·거울 유지")
        self.paused_render(r)
        self.assertEqual(self.raises(), 2, "다시 열 때도 맨 앞으로")

    def test_hide_after_window_already_closed_is_safe(self):
        r = self.make()
        self.cv["destroyWindow"].side_effect = renderer_module.cv2.error("dummy")
        r.hide()


# ---------- synapse_sender.status (2.9) ----------

class TestSenderStatus(unittest.TestCase):
    def setUp(self):
        out = contextlib.redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        controller.take_logs()
        self.addCleanup(controller.take_logs)
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def wait_for(self, sender, status, seconds=3.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end and sender.status != status:
            time.sleep(0.02)
        return sender.status

    def test_connecting_connected_then_connecting_after_close(self):
        from test_synapse_sender import FakeSynapse
        gate = threading.Event()

        def handler(server, ws, no):
            if no == 1:
                gate.wait(3)
                server.register(ws, no)
                time.sleep(0.5)
                return          # 끊음
            time.sleep(1)       # 두 번째 연결은 등록 답 없이 붙잡아 둠

        server = FakeSynapse(handler)
        self.addCleanup(server.close)
        settings = ControllerConfig(self.dir / "c.json", {"reconnect_sec": 0.2, "register_timeout_sec": 2})
        sender = synapse_sender.SynapseSender(server.url, settings)
        self.addCleanup(sender.close)
        self.assertEqual(sender.status, "연결 중")
        gate.set()
        self.assertEqual(self.wait_for(sender, "연결됨"), "연결됨")
        self.assertEqual(self.wait_for(sender, "연결 중"), "연결 중")

    def test_bad_address_is_no_send(self):
        settings = ControllerConfig(self.dir / "c.json", {"reconnect_sec": 0.1})
        sender = synapse_sender.SynapseSender("http://127.0.0.1:1/dummy", settings)
        self.addCleanup(sender.close)
        sender._thread.join(timeout=2)
        self.assertEqual(sender.status, "송신 없음")


# ---------- 2.13: bat ----------

class TestLaunchers(unittest.TestCase):
    def test_body_tracker_bat(self):
        text = (ROOT / "BodyTracker.bat").read_text(encoding="utf-8").lower()
        self.assertIn("pythonw.exe", text)
        self.assertIn('start "" %pyw% src\\main.py %*', text, "기본은 pythonw로 띄우고 콘솔은 닫힘")
        self.assertIn("--console", text)
        self.assertIn("%py% src\\main.py %*", text, "--console은 python.exe")
        self.assertIn("pip install -r requirements.txt", text)
        self.assertIn("pause", text)
        self.assertIn("pystray", text)

    def test_cpu_bat_delegates(self):
        text = (ROOT / "BodyTrackerCPU.bat").read_text(encoding="utf-8").lower()
        self.assertIn("bodytracker.bat", text)
        self.assertIn("--backend mediapipe %*", text)


if __name__ == "__main__":
    unittest.main()
