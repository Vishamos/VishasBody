"""서버 대기 멈춤 통합 테스트 (명세 01 §3.8∼3.8d). 가짜 카메라·가짜 트래커·가짜 송신으로 main()을 돌린다.
웹캠·모델 파일·서버를 쓰지 않는다. 등록 여부는 가짜 송신의 플래그로 정한다.
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import controller  # noqa: E402
import main  # noqa: E402

PAUSE_MIN = 0.002       # 0.12초. 테스트용으로 짧게
REGISTER_AFTER = 0.5    # 시작 뒤 이 시간에 등록된 것으로 바꿈


class Env:
    events = []
    caps = []
    registered = False
    t0 = 0.0
    settings = None
    open_ok = []        # n번째 다시 열기가 성공할지 (없으면 성공)
    last_frames = 25    # 마지막 카메라가 주는 프레임 수


class FakeCap:
    def __init__(self, *args):
        Env.caps.append(self)
        self.index = len(Env.caps)
        self.n = 0
        self.released = False
        self.ok = self.index == 1 or (Env.open_ok[self.index - 2] if self.index - 2 < len(Env.open_ok) else True)
        Env.events.append(("open", self.index, self.ok))

    def set(self, *args):
        return True

    def get(self, prop):
        return 0

    def isOpened(self):
        return self.ok and not self.released

    def read(self):
        if self.released:
            return False, None
        if self.index > 1 and self.n >= Env.last_frames:
            return False, None
        self.n += 1
        Env.events.append(("read", self.index))
        time.sleep(0.005)
        return True, np.zeros((48, 64, 3), np.uint8)

    def release(self):
        if self.ok and not self.released:
            Env.events.append(("release", self.index))
        self.released = True


class FakeTracker:
    def detect(self, image, timestamp_ms):
        Env.events.append(("detect", self.kind))
        return SimpleNamespace(pose_landmarks=[], pose_world_landmarks=[],
                               hand_landmarks=[], hand_world_landmarks=[], handedness=[])

    def reset(self):
        Env.events.append(("reset", self.kind))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakePose(FakeTracker):
    kind = "pose"

    def __init__(self, *args):
        pass


class FakeHand(FakeTracker):
    kind = "hand"

    def __init__(self, *args):
        pass


class FakeSender:
    status = "연결 중"

    def __init__(self, url, settings):
        pass

    @property
    def registered(self):
        return Env.registered

    def unregistered_sec(self):
        return 0.0 if Env.registered else time.monotonic() - Env.t0

    def send(self, packet):
        Env.events.append(("packet",))

    def close(self):
        pass


class FakeRenderer:
    def __init__(self, *args, **kwargs):
        pass

    def render(self, frame_shape, pose_result, hands, stats, root, paused=False, waiting=False):
        Env.events.append(("render", paused, waiting))

    def handle_key(self, key):
        return True


class QuietOut(io.StringIO):
    def reconfigure(self, **kwargs):
        pass


def fake_wait_key(ms=1):
    time.sleep(0.01)    # 진짜 waitKey처럼 쉼 (바쁜 대기 테스트 방지)
    return -1


class ServerWaitBase(unittest.TestCase):
    config = {"server_url": "ws://127.0.0.1:1/dummy", "disconnect_pause_min": PAUSE_MIN}
    register_after = REGISTER_AFTER

    def setUp(self):
        Env.events, Env.caps, Env.open_ok = [], [], []
        Env.registered = False
        Env.last_frames = 25
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        cfg = self.dir / "config.local.json"
        cfg.write_text(json.dumps(self.config), encoding="utf-8")
        real_config = controller.ControllerConfig

        def make_config(path, file_config):
            Env.settings = real_config(path, file_config)
            return Env.settings

        existing = Path(__file__)
        patches = [
            mock.patch.object(main, "CONFIG_FILE", cfg),
            mock.patch.object(main, "SUMMARY_LOG", self.dir / "summary.log"),
            mock.patch.object(main, "ROOT_DIR", self.dir),
            mock.patch.object(main, "POSE_MODEL", existing),
            mock.patch.object(main, "HAND_MODEL", existing),
            mock.patch.object(main, "PoseTracker", FakePose),
            mock.patch.object(main, "HandTracker", FakeHand),
            mock.patch.object(main, "SynapseSender", FakeSender),
            mock.patch.object(main, "Renderer", FakeRenderer),
            mock.patch.object(main, "ControllerConfig", make_config),
            mock.patch.object(main, "REOPEN_RETRY_SEC", 0.3),
            mock.patch.object(main.cv2, "VideoCapture", FakeCap),
            mock.patch.object(main.cv2, "waitKey", fake_wait_key),
            mock.patch.object(main.cv2, "destroyAllWindows", lambda: None),
            mock.patch.object(main, "acquire_single_instance", lambda: True),
            mock.patch.object(sys, "argv", ["main.py", "--backend", "mediapipe", "--console"]),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.out = QuietOut()
        out = contextlib.redirect_stdout(self.out)
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        controller.take_logs()
        self.addCleanup(controller.take_logs)

    def run_main(self):
        Env.t0 = time.monotonic()
        timer = threading.Timer(self.register_after, lambda: setattr(Env, "registered", True))
        timer.start()
        self.addCleanup(timer.cancel)
        main.main()

    def index(self, event):
        return Env.events.index(event)

    def messages(self):
        return [e["message"] for e in controller.take_logs()]


class TestServerWait(ServerWaitBase):
    def test_pause_then_reopen_and_resume(self):
        self.run_main()
        events = Env.events
        i_release = self.index(("release", 1))
        i_open2 = self.index(("open", 2, True))
        self.assertLess(i_release, i_open2)
        # (1) 멈춘 동안 추론·읽기·패킷 없음, 대기 글자만 그림
        between = events[i_release:i_open2]
        self.assertFalse([e for e in between if e[0] in ("detect", "read", "packet")])
        self.assertTrue(any(e == ("render", False, True) for e in between), "대기 화면(waiting)을 그림")
        self.assertFalse([e for e in events[:i_release] if e[0] == "render" and e[2]])
        # (2) 재개: 카메라 재오픈, ONNX reset 1번씩, 추론·패킷 다시
        after = events[i_open2:]
        self.assertEqual(sorted(e for e in after if e[0] == "reset"), [("reset", "hand"), ("reset", "pose")])
        self.assertTrue(any(e == ("detect", "pose") for e in after))
        self.assertTrue(any(e[0] == "packet" for e in after))
        self.assertEqual(len([e for e in events if e[0] == "open"]), 2)
        messages = self.messages()
        self.assertTrue(any("서버 연결 없음" in m and "카메라·추론 멈춤" in m for m in messages))
        self.assertTrue(any("서버 다시 연결: 카메라 여는 중" in m for m in messages))
        self.assertIn("서버 대기 멈춤 1회", self.out.getvalue())
        # 통계 프레임 수 = 추론한 프레임 수 (멈춘 구간 제외)
        inferred = sum(1 for e in events if e == ("render", False, False))
        self.assertIn(f"프레임 {inferred},", self.out.getvalue())

    def test_tracking_disabled_stays_after_resume(self):
        orig_read = FakeCap.read

        def read(cap):
            if cap.index == 1 and cap.n == 3:
                Env.settings.handle({"to": 31, "from": 41, "type": "config.set", "data": {"tracking_enabled": False}})
            return orig_read(cap)

        with mock.patch.object(FakeCap, "read", read):
            self.run_main()
        i_open2 = self.index(("open", 2, True))
        after = Env.events[i_open2:]
        self.assertTrue(any(e[0] == "read" for e in after), "카메라는 다시 열림")
        self.assertFalse([e for e in after if e[0] in ("detect", "reset")], "tracking_enabled false는 풀리지 않음")
        self.assertFalse(Env.settings.tracking_enabled)

    def test_reopen_failure_retries(self):
        Env.open_ok = [False, True]      # 2번째 열기 실패, 3번째 성공
        self.run_main()
        self.assertEqual([e for e in Env.events if e[0] == "open"], [("open", 1, True), ("open", 2, False), ("open", 3, True)])
        self.assertTrue(any(e == ("detect", "pose") for e in Env.events[self.index(("open", 3, True)):]))
        messages = self.messages()
        self.assertEqual(sum("[카메라] 다시 열기 실패. 10초 뒤 다시 시도" in m for m in messages), 1)

    def test_pause_time_follows_config_set(self):
        # 3.8a: 값이 바뀌면 지금까지 잰 시간에 바로 적용 (60분으로 늘리면 멈추지 않음)
        orig_read = FakeCap.read

        def read(cap):
            if cap.index == 1 and cap.n == 2:
                Env.settings.handle({"to": 31, "from": 41, "type": "config.set", "data": {"disconnect_pause_min": 60}})
            if cap.index == 1 and cap.n >= 120:
                return False, None
            return orig_read(cap)

        with mock.patch.object(FakeCap, "read", read):
            self.run_main()
        self.assertEqual(len([e for e in Env.events if e[0] == "open"]), 1)
        self.assertNotIn("서버 대기 멈춤 1회", self.out.getvalue())


class TestNoPause(ServerWaitBase):
    def finish_cap1(self):
        orig_read = FakeCap.read

        def read(cap):
            if cap.n >= 100:    # 약 0.5초(시작 대기 시간보다 훨씬 긺)
                return False, None
            return orig_read(cap)
        return mock.patch.object(FakeCap, "read", read)

    def test_zero_disables(self):
        self.config = {"server_url": "ws://127.0.0.1:1/dummy", "disconnect_pause_min": 0}
        (self.dir / "config.local.json").write_text(json.dumps(self.config), encoding="utf-8")
        self.register_after = 99
        with self.finish_cap1():
            self.run_main()
        self.assertEqual(len([e for e in Env.events if e[0] == "open"]), 1)

    def test_no_server_url_not_applied(self):
        self.config = {"disconnect_pause_min": PAUSE_MIN}
        (self.dir / "config.local.json").write_text(json.dumps(self.config), encoding="utf-8")
        self.register_after = 99
        with self.finish_cap1():
            self.run_main()
        self.assertEqual(len([e for e in Env.events if e[0] == "open"]), 1)
        self.assertFalse([e for e in Env.events if e[0] == "render" and e[2]])


class TestSenderRegistrationTime(unittest.TestCase):
    """실제 송신 스레드의 '등록되지 않은 연속 시간'(§3.8a)을 가짜 서버로 확인"""

    def test_clock_resets_on_register_and_restarts_on_drop(self):
        import json as _json
        from websockets.sync.server import serve
        from synapse_sender import SynapseSender
        registered = _json.dumps({"to": 31, "from": 0, "type": "client.registered", "data": ""})
        state = {"drop": threading.Event(), "accept": threading.Event()}

        def handler(ws):
            ws.recv(timeout=3)
            if not state["accept"].is_set():
                return              # 등록 답 없이 닫음 -> 등록 실패
            ws.send(registered)
            state["drop"].wait(5)   # 신호가 오면 끊음

        server = serve(handler, "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        out = contextlib.redirect_stdout(QuietOut())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        controller.take_logs()
        self.addCleanup(controller.take_logs)
        settings = controller.ControllerConfig(Path(tempfile.mkdtemp()) / "c.json", {"reconnect_sec": 0.1})
        sender = SynapseSender(f"ws://127.0.0.1:{server.socket.getsockname()[1]}/", settings)
        self.addCleanup(sender.close)
        time.sleep(0.4)
        self.assertFalse(sender.registered)
        self.assertGreaterEqual(sender.unregistered_sec(), 0.35)    # 시작 때부터 잼 (첫 등록 전 포함)
        state["accept"].set()
        for _ in range(50):
            if sender.registered:
                break
            time.sleep(0.05)
        self.assertTrue(sender.registered)
        self.assertEqual(sender.unregistered_sec(), 0.0)
        state["accept"].clear()
        state["drop"].set()         # 끊김
        for _ in range(50):
            if not sender.registered:
                break
            time.sleep(0.05)
        self.assertFalse(sender.registered)
        time.sleep(0.2)
        self.assertTrue(0.15 <= sender.unregistered_sec() < 1.0, sender.unregistered_sec())   # 끊긴 때부터 다시


if __name__ == "__main__":
    unittest.main()
