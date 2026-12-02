"""시작 순서·시작 단계 시간·예외 로그 테스트 (명세 01 §2.14∼2.16). 가짜 카메라·트래커·아이콘으로 main.run()을 돌린다.
웹캠·모델 파일·서버·실제 아이콘을 쓰지 않는다.
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import controller  # noqa: E402
import main  # noqa: E402
import tray as tray_module  # noqa: E402

FRAMES = 5


class FakeCap:
    opened = []

    def __init__(self, *args):
        self.n = 0
        self.released = False
        FakeCap.opened.append(self)

    def set(self, *args):
        return True

    def get(self, prop):
        return 0

    def isOpened(self):
        return self.n < FRAMES

    def read(self):
        if self.n >= FRAMES:
            return False, None
        self.n += 1
        return True, np.zeros((48, 64, 3), np.uint8)

    def release(self):
        self.released = True


class FakeTracker:
    closed = 0

    def __init__(self, *args):
        pass

    def detect(self, image, timestamp_ms):
        return SimpleNamespace(pose_landmarks=[], pose_world_landmarks=[],
                               hand_landmarks=[], hand_world_landmarks=[], handedness=[])

    def close(self):
        FakeTracker.closed += 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeRenderer:
    def __init__(self, *args, **kwargs):
        pass

    def render(self, *args, **kwargs):
        pass

    def handle_key(self, key):
        return True


class FakeTray:
    instances = []

    def __init__(self, control, status):
        self.control = control
        self.statuses = [status]
        self.started = self.stopped = False
        FakeTray.instances.append(self)

    def start(self):
        self.started = True

    def set_status(self, status):
        self.statuses.append(status)

    def stop(self):
        self.stopped = True


class QuietOut(io.StringIO):
    def reconfigure(self, **kwargs):
        pass


class TestStartup(unittest.TestCase):
    def setUp(self):
        FakeCap.opened = []
        FakeTray.instances = []
        FakeTracker.closed = 0
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "config.local.json").write_text(json.dumps({}), encoding="utf-8")
        existing = Path(__file__)
        self.summary = self.dir / "summary.log"
        self.args = ["main.py", "--backend", "mediapipe"]
        patches = [
            mock.patch.object(main, "CONFIG_FILE", self.dir / "config.local.json"),
            mock.patch.object(main, "SUMMARY_LOG", self.summary),
            mock.patch.object(main, "ROOT_DIR", self.dir),
            mock.patch.object(main, "POSE_MODEL", existing),
            mock.patch.object(main, "HAND_MODEL", existing),
            mock.patch.object(main, "PoseTracker", FakeTracker),
            mock.patch.object(main, "HandTracker", FakeTracker),
            mock.patch.object(main, "Renderer", FakeRenderer),
            mock.patch.object(main, "TrayIcon", FakeTray),
            mock.patch.object(main.cv2, "VideoCapture", FakeCap),
            mock.patch.object(main.cv2, "waitKey", lambda *a: -1),
            mock.patch.object(main.cv2, "destroyAllWindows", lambda: None),
            mock.patch.object(main, "acquire_single_instance", lambda: True),
            mock.patch.object(main, "show_error", mock.Mock()),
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
        with mock.patch.object(sys, "argv", self.args + list(extra)):
            main.main()

    def test_icon_first_then_ready_status_and_startup_line(self):
        self.run_main()
        tray = FakeTray.instances[0]
        self.assertTrue(tray.started and tray.stopped)
        self.assertEqual(tray.statuses[0], tray_module.STATUS_STARTING)
        self.assertEqual(tray.statuses[1], main.STATUS_NONE, "첫 프레임 뒤 2.9 상태로")
        line = next(e["message"] for e in controller.take_logs() if e["message"].startswith("[시작]"))
        for name in ("아이콘", "import", "모델", "카메라 열기", "첫 프레임", "합계"):
            self.assertIn(name, line)
        self.assertIn(line, self.summary.read_text(encoding="utf-8"), "종료 요약 실행 조건에도 들어감")

    def test_console_has_no_icon(self):
        self.run_main("--console")
        self.assertEqual(FakeTray.instances, [])

    def test_quit_during_startup_releases_only_opened(self):
        # 시작 중 "종료": 모델은 열렸지만 카메라는 아직 안 열린 경계에서 끝남
        real = main.WindowControl

        def quit_at_model_boundary(visible=False):
            ctl = real(visible)
            ctl.request_quit()
            return ctl

        with mock.patch.object(main, "WindowControl", quit_at_model_boundary):
            self.run_main()
        self.assertEqual(FakeCap.opened, [], "첫 경계(import 뒤)에서 끝나 카메라를 열지 않음")
        self.assertTrue(FakeTray.instances[0].stopped)

    def test_quit_after_camera_open_releases_everything(self):
        def quit_when_open(*a):
            cap = FakeCap(*a)
            FakeTray.instances[0].control.request_quit()
            return cap

        # 모델 경계 앞에서는 아직 요청이 없고, 카메라를 연 직후 요청이 들어온 경우
        with mock.patch.object(main.cv2, "VideoCapture", quit_when_open):
            self.run_main()
        self.assertTrue(FakeCap.opened[0].released)
        self.assertEqual(FakeTracker.closed, 2)
        self.assertTrue(FakeTray.instances[0].stopped)

    def test_failure_takes_icon_down(self):
        with mock.patch.object(main, "POSE_MODEL", self.dir / "none.task"):
            self.run_main()
        main.show_error.assert_called_once()
        self.assertTrue(FakeTray.instances[0].stopped)

    def test_startup_timer_line(self):
        timer = main.StartupTimer(100.0)
        with mock.patch.object(main.time, "perf_counter", side_effect=[101.2, 102.0]):
            timer.mark("import")
            timer.mark("모델")
        self.assertEqual(timer.line(), "[시작] import 1.2s, 모델 0.8s, 합계 2.0s")

    def test_msmf_hw_transforms_off_by_default(self):
        # 명세 01 §2.17: 사용자가 지정하지 않았으면 main import 때(cv2보다 먼저) 0으로 정해짐
        self.assertEqual(main.os.environ.get(main.MSMF_HW_ENV), "0")


class TestErrorLog(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.log = self.dir / "logs" / "tracker_error.log"
        for p in (mock.patch.object(main, "ERROR_LOG", self.log), mock.patch.object(main, "ROOT_DIR", self.dir)):
            p.start()
            self.addCleanup(p.stop)
        controller.take_logs()
        self.addCleanup(controller.take_logs)

    def raise_error(self, message="boom"):
        try:
            raise ValueError(message)
        except ValueError:
            return sys.exc_info()

    def test_record_writes_traceback_keeps_20_and_redacts_url(self):
        with contextlib.redirect_stdout(QuietOut()):
            for i in range(25):
                main.record_error("worker", *self.raise_error(f"fail {i} ws://host.invalid:9000/x"))
        text = self.log.read_text(encoding="utf-8")
        self.assertEqual(text.count(main.SUMMARY_MARK), 20)
        self.assertIn("스레드 worker", text)
        self.assertIn("Traceback", text)
        self.assertIn("fail 24", text)
        self.assertNotIn("fail 4 ", text)
        self.assertNotIn("host.invalid", text)
        errors = [e for e in controller.take_logs() if e["level"] == "error"]
        self.assertTrue(errors)   # 등록 전 로그는 최근 20건만 쌓임 (§6.6)
        self.assertNotIn("host.invalid", errors[0]["message"])

    def test_thread_exception_is_recorded(self):
        with contextlib.redirect_stdout(QuietOut()), \
                mock.patch.object(threading, "excepthook", main.thread_excepthook), \
                mock.patch.object(threading, "__excepthook__", lambda a: None):
            def boom():
                raise RuntimeError("thread boom")
            t = threading.Thread(target=boom, name="cam-test")
            t.start()
            t.join()
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("스레드 cam-test", text)
        self.assertIn("thread boom", text)

    def test_main_thread_hook_shows_box_only_in_icon_mode(self):
        info = self.raise_error()
        with contextlib.redirect_stdout(QuietOut()), mock.patch.object(main, "show_error") as box, \
                mock.patch.object(main.sys, "__excepthook__", lambda *a: None):
            with mock.patch.object(main, "_console_mode", True):
                main.excepthook(*info)
            box.assert_not_called()
            with mock.patch.object(main, "_console_mode", False):
                main.excepthook(*info)
            box.assert_called_once()
        self.assertTrue(self.log.exists())

    def test_keyboard_interrupt_and_system_exit_not_recorded(self):
        with contextlib.redirect_stdout(QuietOut()), mock.patch.object(main.sys, "__excepthook__", lambda *a: None):
            main.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
