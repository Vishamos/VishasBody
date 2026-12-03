"""앉은 자세 루트(RootTracker)와 컨트롤러 기준 자세 다시 재기(root_calibrate) 테스트.
기대값은 명세 01 §5.8∼5.10c, §6.2∼6.4·6.7·6.8에서 가져온다.
웹캠·모델 파일·실제 서버를 쓰지 않는다. 송신은 테스트 안에서 127.0.0.1 임의 포트로 띄운 가짜 서버, main()은 가짜 카메라·트래커.
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller  # noqa: E402
import main  # noqa: E402
import root_position  # noqa: E402
from controller import ControllerConfig, take_logs  # noqa: E402
from root_position import RootTracker, estimate_root, focal_px  # noqa: E402
from test_synapse_sender import SenderTestBase  # noqa: E402

W, H = 640, 480
F = 500.0
T = (0.1, -0.2, 1.5)                   # 카메라 기준 골반 위치 (더미)
MSG_START = "[루트] 기준 자세 재는 중 (3초 바르게 앉기)"          # §5.10c
MSG_FAIL = "[루트] 기준 자세를 재지 못함(포즈 부족). 이전 값 유지"    # §5.10a


def make_world(shoulder=(0.0, -0.5, 0.0)):
    # 골반 원점(23·24 중점 = 0), 미터. 어깨 11·12 중점 = shoulder
    pts = []
    for i in range(33):
        pts.append(SimpleNamespace(x=((i % 5) - 2) * 0.1, y=-0.6 + (i % 7) * 0.08,
                                   z=((i % 3) - 1) * 0.05, visibility=1.0))
    sx, sy, sz = shoulder
    pts[11].x, pts[11].y, pts[11].z = sx - 0.18, sy, sz + 0.01
    pts[12].x, pts[12].y, pts[12].z = sx + 0.18, sy, sz - 0.01
    pts[23].x, pts[23].y, pts[23].z = -0.1, 0.0, 0.02
    pts[24].x, pts[24].y, pts[24].z = 0.1, 0.0, -0.02
    return pts


def project(world, t, pelvis_vis=1.0, width=W, height=H, focal=F):
    # 핀홀 카메라 (§5.1). 골반 23·24의 visibility만 pelvis_vis로
    pts = []
    for i, w in enumerate(world):
        depth = w.z + t[2]
        u = focal * (w.x + t[0]) / depth + width / 2
        v = focal * (w.y + t[1]) / depth + height / 2
        vis = pelvis_vis if i in (23, 24) else 1.0
        pts.append(SimpleNamespace(x=u / width, y=v / height, visibility=vis))
    return pts


class Logs(list):
    def __call__(self, level, message):
        self.append((level, message))


class RootTrackerBase(unittest.TestCase):
    def setUp(self):
        self.logs = Logs()

    def feed(self, tracker, now, world=None, t=T, pelvis_vis=1.0, valid=True):
        world = world or make_world()
        if not valid:       # 포즈 없음 (§5.10a: 세지 않는 프레임)
            return tracker.update(None, None, W, H, F, now)
        return tracker.update(project(world, t, pelvis_vis), world, W, H, F, now)

    def calibrated(self, shoulder=(0.0, -0.5, 0.0)):
        tr = RootTracker(self.logs)
        for k in range(13):     # 0초 + 0.25초 × 12 = 3초
            self.feed(tr, k * 0.25, world=make_world(shoulder))
        self.assertFalse(tr.calibrating)
        return tr

    def assertVec(self, a, b, places=6):
        self.assertIsNotNone(a)
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places=places)


class TestCalibrationTiming(RootTrackerBase):
    def test_starts_on_create_with_log(self):
        tr = RootTracker(self.logs)
        self.assertTrue(tr.calibrating)
        self.assertIsNone(tr.offset)
        self.assertEqual(self.logs, [("info", MSG_START)])

    def test_three_seconds_exact_boundary(self):
        tr = RootTracker(self.logs)
        for k in range(12):     # 2.75초까지: 아직
            self.feed(tr, k * 0.25)
        self.assertTrue(tr.calibrating)
        self.assertIsNone(tr.offset)
        self.feed(tr, 3.0)      # 3.0초 정확히: 저장
        self.assertFalse(tr.calibrating)
        self.assertIsNotNone(tr.offset)

    def test_long_gap_counts_at_most_quarter_second(self):
        # 프레임 간격이 길어도(추론 멈춤 등) 한 간격은 0.25초까지만 (구현 현황 5.8∼5.10c)
        tr = RootTracker(self.logs)
        now = 0.0
        self.feed(tr, now)
        for _ in range(11):     # 0.5초 간격 11번 = 2.75초로 셈
            now += 0.5
            self.feed(tr, now)
        self.assertTrue(tr.calibrating)
        now += 0.5              # 12번째 = 3.0초 (실제 경과 6초)
        self.feed(tr, now)
        self.assertIsNotNone(tr.offset)
        self.assertFalse([m for m in self.logs if m[0] == "warn"])

    def test_invalid_frames_not_counted(self):
        # §5.10a: 포즈가 잡힌 프레임만 센다. 번갈아 오면 유효 시간은 절반
        tr = RootTracker(self.logs)
        for k in range(25):     # 0∼6초, 짝수 번째만 유효 → 유효 간격 12개 × 0.25 = 3초
            self.feed(tr, k * 0.25, valid=(k % 2 == 0))
            if k < 24:
                self.assertTrue(tr.calibrating, k)
        self.assertFalse(tr.calibrating)
        self.assertIsNotNone(tr.offset)

    def test_saved_log_three_decimals(self):
        tr = self.calibrated(shoulder=(0.01234, -0.45678, -0.0999))
        level, msg = self.logs[-1]
        self.assertEqual(level, "info")
        self.assertEqual(msg, "[루트] 기준 자세 저장 (골반→어깨 x, y, z 0.012, -0.457, -0.100 m, 자리 x, z -0.100, -1.500 m)")   # §5.11d
        self.assertVec(tr.offset, (0.01234, -0.45678, -0.0999))

    def test_offset_is_median(self):
        tr = RootTracker(self.logs)
        ys = [-0.5] * 10 + [-0.9, -0.1, -0.5]   # 튀는 값 둘은 중앙값에 영향 없음
        for k, y in enumerate(ys):
            self.feed(tr, k * 0.25, world=make_world((0.0, y, 0.0)))
        self.assertAlmostEqual(tr.offset[1], -0.5)


class TestCalibrationTimeout(RootTrackerBase):
    def test_ten_seconds_without_pose_fails_with_warn(self):
        tr = RootTracker(self.logs)
        for k in range(40):     # 0∼9.75초: 아직 재는 중
            self.feed(tr, k * 0.25, valid=False)
        self.assertTrue(tr.calibrating)
        self.feed(tr, 10.0, valid=False)
        self.assertFalse(tr.calibrating)
        self.assertIsNone(tr.offset)
        self.assertEqual(self.logs[-1], ("warn", MSG_FAIL))
        self.assertEqual(sum(1 for m in self.logs if m[0] == "warn"), 1)

    def test_not_enough_pose_within_ten_seconds(self):
        # 유효 2.5초 + 나머지 무효 → 10초에 실패
        tr = RootTracker(self.logs)
        for k in range(41):
            self.feed(tr, k * 0.25, valid=(k <= 10))
        self.assertFalse(tr.calibrating)
        self.assertIsNone(tr.offset)
        self.assertEqual(self.logs[-1], ("warn", MSG_FAIL))

    def test_failed_first_calibration_uses_t(self):
        # §5.10b: 처음 재기 실패 → 앉은 자세여도 t
        tr = RootTracker(self.logs)
        for k in range(41):
            self.feed(tr, k * 0.25, valid=False)
        self.assertVec(self.feed(tr, 10.25, pelvis_vis=0.0), T)

    def test_failed_recalibration_keeps_previous(self):
        tr = self.calibrated()
        old = tr.offset
        tr.start_calibration()
        for k in range(41):
            self.feed(tr, 100 + k * 0.25, valid=False)
        self.assertFalse(tr.calibrating)
        self.assertEqual(tr.offset, old)
        self.assertEqual(self.logs[-1], ("warn", MSG_FAIL))


class TestRootValue(RootTrackerBase):
    def test_before_offset_returns_t_even_when_seated(self):
        tr = RootTracker(self.logs)     # §5.10b: 시작 직후 재는 중
        self.assertVec(self.feed(tr, 0.0, pelvis_vis=0.0), T)

    def test_pelvis_visible_at_boundary_returns_t(self):
        tr = self.calibrated()
        lean = make_world((0.0, -0.45, -0.2))   # 숙인 자세 (오프셋과 다름)
        self.assertVec(self.feed(tr, 10.0, world=lean, pelvis_vis=0.5), T)     # §5.9: 0.5 이상

    def test_seated_below_boundary_uses_shoulder_minus_offset(self):
        tr = self.calibrated(shoulder=(0.0, -0.5, 0.0))
        lean = make_world((0.03, -0.45, -0.2))
        t = estimate_root(project(lean, T, 0.49), lean, W, H, F)
        expected = (t[0] + 0.03 - 0.0, t[1] - 0.45 + 0.5, t[2] - 0.2 - 0.0)   # §5.8
        self.assertVec(self.feed(tr, 10.0, world=lean, pelvis_vis=0.49), expected)

    def test_seated_upright_matches_t(self):
        # 기준 자세 그대로 앉아 있으면 어깨 중점 − 오프셋 = t
        tr = self.calibrated()
        self.assertVec(self.feed(tr, 10.0, pelvis_vis=0.0), T)

    def test_no_pose_returns_none(self):
        tr = self.calibrated()
        self.assertIsNone(self.feed(tr, 10.0, valid=False))

    def test_recalibration_keeps_previous_offset_until_saved(self):
        # §5.10b: 다시 재는 중에는 이전 값을 계속 쓴다
        tr = self.calibrated(shoulder=(0.0, -0.5, 0.0))
        tr.start_calibration()
        self.assertEqual(self.logs[-1], ("info", MSG_START))
        new_pose = make_world((0.0, -0.4, 0.0))
        for k in range(12):
            r = self.feed(tr, 100 + k * 0.25, world=new_pose, pelvis_vis=0.0)
            self.assertAlmostEqual(r[1], T[1] - 0.4 + 0.5)      # 아직 옛 오프셋
        self.feed(tr, 103.0, world=new_pose, pelvis_vis=0.0)
        self.assertAlmostEqual(tr.offset[1], -0.4)

    def test_restart_while_calibrating_starts_over(self):
        # §6.8: 재는 중이면 처음부터 다시
        tr = RootTracker(self.logs)
        for k in range(10):
            self.feed(tr, k * 0.25)
        tr.start_calibration()
        for k in range(12):     # 새로 2.75초 (이전 2.25초는 버림)
            self.feed(tr, 10 + k * 0.25)
        self.assertTrue(tr.calibrating)
        self.feed(tr, 13.0)
        self.assertFalse(tr.calibrating)


def get_msg():
    return {"to": 31, "from": 41, "type": "config.get", "data": ""}


def set_msg(data):
    return {"to": 31, "from": 41, "type": "config.set", "data": data}


class TestControllerKey(unittest.TestCase):
    def setUp(self):
        out = contextlib.redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        take_logs()
        self.addCleanup(take_logs)
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / "config.local.json"
        self.path.write_text(json.dumps({"camera_fps": 30}), encoding="utf-8")
        self.cfg = ControllerConfig(self.path, {"camera_fps": 30})

    def data(self, message):
        obj = json.loads(self.cfg.handle(message))
        self.assertEqual((obj["to"], obj["from"], obj["type"]), (41, 31, "config.get"))
        return obj["data"]

    def test_get_false_when_idle(self):
        self.assertIs(self.data(get_msg())["root_calibrate"], False)

    def test_set_true_requests_and_get_true(self):
        self.assertIs(self.data(set_msg({"root_calibrate": True}))["root_calibrate"], True)
        self.assertIs(self.data(get_msg())["root_calibrate"], True)
        self.assertTrue(self.cfg.take_calibrate_request())
        self.assertFalse(self.cfg.take_calibrate_request(), "요청은 1번만 넘김")
        self.assertIs(self.data(get_msg())["root_calibrate"], True, "재는 중")

    def test_set_false_ignored(self):
        self.assertIs(self.data(set_msg({"root_calibrate": False}))["root_calibrate"], False)
        self.assertFalse(self.cfg.take_calibrate_request())
        self.assertIsNone(self.cfg.take_done_reply())
        # 재는 중 false도 무시 (멈추지 않음)
        self.cfg.handle(set_msg({"root_calibrate": True}))
        self.cfg.handle(set_msg({"root_calibrate": False}))
        self.assertTrue(self.cfg.take_calibrate_request())
        self.assertIs(self.cfg.root_calibrate, True)

    def test_invalid_values_rejected_with_warn(self):
        for bad in (1, 0, "true", None, [True]):
            take_logs()
            d = self.data(set_msg({"root_calibrate": bad}))
            self.assertIs(d["root_calibrate"], False, bad)
            self.assertFalse(self.cfg.take_calibrate_request(), bad)
            msgs = [(e["level"], e["message"]) for e in take_logs()]
            self.assertIn(("warn", "[설정] root_calibrate 값이 잘못됨"), msgs, bad)

    def test_not_saved(self):
        self.cfg.handle(set_msg({"root_calibrate": True, "camera_fps": 60}))
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved.get("camera_fps"), 60)
        self.assertNotIn("root_calibrate", saved)

    def test_done_reply_once(self):
        self.cfg.handle(set_msg({"root_calibrate": True}))
        self.assertTrue(self.cfg.take_calibrate_request())
        self.assertIsNone(self.cfg.take_done_reply(), "끝나기 전에는 없음")
        self.cfg.finish_calibrate()
        reply = json.loads(self.cfg.take_done_reply())
        self.assertEqual((reply["to"], reply["from"], reply["type"]), (41, 31, "config.get"))
        self.assertIs(reply["data"]["root_calibrate"], False)
        self.assertNotIn("server_url", reply["data"])
        self.assertIsNone(self.cfg.take_done_reply(), "1번만")
        self.cfg.finish_calibrate()     # 메인 루프는 매 프레임 부름
        self.assertIsNone(self.cfg.take_done_reply())
        self.assertIs(self.data(get_msg())["root_calibrate"], False)

    def test_no_done_reply_without_request(self):
        # 시작 때 자동 재기 완료(요청 없음)에는 답을 보내지 않음
        self.cfg.finish_calibrate()
        self.assertIsNone(self.cfg.take_done_reply())

    def test_request_while_calibrating_restarts(self):
        self.cfg.handle(set_msg({"root_calibrate": True}))
        self.assertTrue(self.cfg.take_calibrate_request())
        self.cfg.handle(set_msg({"root_calibrate": True}))     # 재는 중 재요청
        self.cfg.finish_calibrate()     # 같은 프레임에 이전 재기가 끝나도 새 요청이 남아 있으면 계속 재는 중
        self.assertIsNone(self.cfg.take_done_reply())
        self.assertIs(self.cfg.root_calibrate, True)
        self.assertTrue(self.cfg.take_calibrate_request())
        self.cfg.finish_calibrate()
        self.assertIsNotNone(self.cfg.take_done_reply())
        self.assertIsNone(self.cfg.take_done_reply())


class TestSenderDoneReply(SenderTestBase):
    """가짜 서버: set true → 답(true), 메인 루프 대신 테스트가 요청을 가져가 끝냄 → 현재 설정 1번 더 (false)."""

    def test_done_reply_sent_once_over_connection(self):
        def handler(server, ws, no):
            server.register(ws, no)
            ws.send(json.dumps(set_msg({"root_calibrate": True})))
            server.pump(ws, no, time.monotonic() + 1.5)

        server = self.start(handler)
        self.sender(server.url)
        server.received.get(timeout=3)      # 등록
        first = server.collect(1.0, lambda it: isinstance(it[1], dict) and it[1].get("type") == "config.get",
                               count=1)
        self.assertEqual(len(first), 1)
        self.assertIs(first[0][1]["data"]["root_calibrate"], True)

        self.assertTrue(self.settings.take_calibrate_request())
        self.settings.finish_calibrate()
        done = server.collect(0.6, lambda it: isinstance(it[1], dict) and it[1].get("type") == "config.get")
        self.assertEqual(len(done), 1, "완료 답 1번")
        reply = done[0][1]
        self.assertEqual((reply["to"], reply["from"]), (41, 31))
        self.assertIs(reply["data"]["root_calibrate"], False)
        self.assertNotIn("server_url", reply["data"])


# ---- main() 통합: 가짜 카메라·트래커·송신 ----
FRAMES = 70
FW, FH = 64, 48
FOCAL = focal_px(FW, FH, 72.0)      # config에 camera_fov_deg 없음 → 72 (§5.3)
PAUSE_AT, REQUEST_AT, RESUME_AT = 30, 35, 45
FRAME_SEC = 0.005


class Env:
    events = []
    settings = None


class FakeCap:
    def __init__(self, *args):
        self.n = 0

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
        s = Env.settings
        if self.n == PAUSE_AT - 1:
            Env.events.append(("done_reply_before_request", s.take_done_reply()))
        if self.n in (PAUSE_AT, RESUME_AT):
            s.handle(set_msg({"tracking_enabled": self.n == RESUME_AT}))
            Env.events.append(("tracking", self.n == RESUME_AT))
        if self.n == REQUEST_AT:
            reply = json.loads(s.handle(set_msg({"root_calibrate": True})))
            Env.events.append(("request", reply["data"]["root_calibrate"]))
        if self.n == RESUME_AT - 1:
            Env.events.append(("get_while_paused", s.root_calibrate))
        time.sleep(FRAME_SEC)
        return True, np.zeros((FH, FW, 3), np.uint8)

    def release(self):
        pass


WORLD = make_world()
PTS = project(WORLD, T, pelvis_vis=0.0, width=FW, height=FH, focal=FOCAL)   # 앉은 자세


class FakeTracker:
    def __init__(self, *args):
        pass

    def detect(self, image, timestamp_ms):
        if self.kind == "pose":
            Env.events.append(("detect", "pose"))
            return SimpleNamespace(pose_landmarks=[PTS], pose_world_landmarks=[WORLD])
        return SimpleNamespace(hand_landmarks=[], hand_world_landmarks=[], handedness=[])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakePose(FakeTracker):
    kind = "pose"


class FakeHand(FakeTracker):
    kind = "hand"


class FakeSender:
    status = "연결됨"        # 서버 대기 멈춤(§3.8) 확인용: 항상 등록된 상태
    registered = True

    def unregistered_sec(self):
        return 0.0

    def __init__(self, url, settings):
        pass

    def send(self, packet):
        Env.events.append(("packet", packet[4]))    # flags

    def close(self):
        pass


class FakeRenderer:
    def __init__(self, *args, **kwargs):
        pass

    def render(self, frame_shape, pose_result, hands, stats, root, paused=False):
        Env.events.append(("render", paused))

    def handle_key(self, key):
        return True


class QuietOut(io.StringIO):
    def reconfigure(self, **kwargs):
        pass


class TestMainFlow(unittest.TestCase):
    def setUp(self):
        Env.events = []
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        cfg = self.dir / "config.local.json"
        cfg.write_text(json.dumps({"server_url": "ws://127.0.0.1:1/dummy"}), encoding="utf-8")
        real_config = controller.ControllerConfig
        real_log = main.log

        def make_config(path, file_config):
            Env.settings = real_config(path, file_config)
            return Env.settings

        def spy_log(level, message):
            if message.startswith("[루트] 기준"):
                Env.events.append(("log", level, message))
            real_log(level, message)

        existing = Path(__file__)
        patches = [
            mock.patch.object(root_position, "CALIBRATE_SEC", 0.05),    # 3초 대신 짧게 (테스트 시간)
            mock.patch.object(main, "log", spy_log),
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
            mock.patch.object(main.cv2, "VideoCapture", FakeCap),
            mock.patch.object(main.cv2, "waitKey", lambda *a: -1),
            mock.patch.object(main.cv2, "destroyAllWindows", lambda: None),
            mock.patch.object(main, "acquire_single_instance", lambda: True),   # 실행 중인 트래커와 겹쳐도 테스트가 돌게
            mock.patch.object(sys, "argv", ["main.py", "--backend", "mediapipe", "--console"]),   # 창을 보이며 시작하는 경로(기본값은 아이콘 모드)
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        out = contextlib.redirect_stdout(QuietOut())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        take_logs()
        self.addCleanup(take_logs)

    def test_startup_and_request_during_pause(self):
        main.main()
        ev = Env.events
        logs = [e for e in ev if e[0] == "log"]
        self.assertEqual([lv for _, lv, _ in logs], ["info", "info", "info", "info"], logs)
        self.assertEqual(logs[0][2], MSG_START)
        self.assertTrue(logs[1][2].startswith("[루트] 기준 자세 저장 (골반→어깨 x, y, z "))
        self.assertEqual(logs[2][2], MSG_START)

        # 시작 때 자동 재기 완료에는 완료 답 없음
        self.assertIn(("done_reply_before_request", None), ev)
        i_first_saved = ev.index(logs[1])
        self.assertLess(i_first_saved, ev.index(("tracking", False)), "시작 재기가 멈춤 전에 끝나야 의미 있음")

        # 멈춤 중 요청: 답 true, 멈춘 동안 get true, 재기 시작은 재개 뒤 첫 추론 프레임 (§6.8)
        self.assertIn(("request", True), ev)
        self.assertIn(("get_while_paused", True), ev)
        i_resume = ev.index(("tracking", True))
        i_restart = ev.index(logs[2], i_resume)
        self.assertGreater(i_restart, i_resume)
        first_detect_after = next(i for i in range(i_resume, len(ev)) if ev[i] == ("detect", "pose"))
        self.assertGreater(i_restart, first_detect_after)
        self.assertFalse([e for e in ev[first_detect_after + 1:i_restart] if e == ("detect", "pose")],
                         "재개 뒤 첫 프레임에서 시작")

        # 끝나면 get false, 완료 답 1번
        self.assertIs(Env.settings.root_calibrate, False)
        reply = Env.settings.take_done_reply()
        self.assertIsNotNone(reply)
        self.assertIs(json.loads(reply)["data"]["root_calibrate"], False)
        self.assertIsNone(Env.settings.take_done_reply())

        # 앉은 자세에서도 루트 유효(bit3)가 계속 나감
        flags = [e[1] for e in ev if e[0] == "packet"]
        self.assertTrue(all(f & 0x08 for f in flags if f), flags)


if __name__ == "__main__":
    unittest.main()
