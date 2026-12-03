"""자리 거르기(seat_radius_m) 테스트. 기대값은 명세 01 §5.11∼5.11f, §6.2∼6.4에서 가져온다.
웹캠·모델 파일·서버를 쓰지 않는다. main()은 가짜 카메라·트래커·송신으로 돌린다.
"""
import contextlib
import io
import json
import math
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
import test_root_calibrate as trc  # noqa: E402
from controller import ControllerConfig, take_logs  # noqa: E402
from root_position import RootTracker, outside_seat  # noqa: E402
from stats import TrackingStats  # noqa: E402

DUMMY_URL = "ws://127.0.0.1:1/dummy"


class TestOutsideSeat(unittest.TestCase):
    # §5.11: 반지름을 "넘으면" 거름, 0은 끔
    def test_boundary_is_not_ignored(self):
        self.assertFalse(outside_seat(1.4, 1.4))
        self.assertTrue(outside_seat(1.4 + 1e-9, 1.4))
        self.assertFalse(outside_seat(1.4 - 1e-9, 1.4))

    def test_zero_radius_is_off(self):
        self.assertFalse(outside_seat(100.0, 0))
        self.assertFalse(outside_seat(100.0, 0.0))

    def test_no_distance_is_not_ignored(self):
        # 기준 자리 없음·루트 무효는 거리가 None (§5.11b)
        self.assertFalse(outside_seat(None, 1.4))


class TestSeatReference(trc.RootTrackerBase):
    def test_none_before_first_calibration(self):
        tr = RootTracker(self.logs)
        self.assertIsNone(tr.seat)
        self.assertIsNone(tr.seat_distance((0.0, 0.0, 9.0)), "기준 자리 없으면 거르지 않음 (§5.11b)")

    def test_invalid_root_has_no_distance(self):
        tr = self.calibrated()
        self.assertIsNone(self.feed(tr, 10.0, valid=False))
        self.assertIsNone(tr.seat_distance(None), "루트 무효 프레임은 거르지 않음 (§5.11b)")

    def test_seat_is_root_xz_median_pelvis_visible(self):
        tr = self.calibrated()      # 골반 보임: 루트 = t (§5.9)
        self.assertEqual(len(tr.seat), 2)
        self.assertAlmostEqual(tr.seat[0], trc.T[0], places=6)
        self.assertAlmostEqual(tr.seat[1], trc.T[2], places=6)

    def test_seat_median_of_samples(self):
        tr = RootTracker(self.logs)
        for k in range(13):         # t.x = 0.0 ... 1.2 (13개, 중앙값 0.6), 앉은 자세
            self.feed(tr, k * 0.25, t=(0.1 * k, -0.2, 1.5), pelvis_vis=0.0)
        self.assertFalse(tr.calibrating)
        self.assertAlmostEqual(tr.seat[0], 0.6, places=6)
        self.assertAlmostEqual(tr.seat[1], 1.5, places=6)

    def test_seat_uses_new_offset_not_old(self):
        # 어깨가 샘플마다 흔들려도 새 오프셋(어깨 중앙값)으로 계산한 루트의 중앙값은 t (§5.11a)
        tr = RootTracker(self.logs)
        for k in range(13):
            world = trc.make_world(shoulder=(0.01 * k, -0.5, 0.0))
            self.feed(tr, k * 0.25, world=world, pelvis_vis=0.0)
        self.assertAlmostEqual(tr.seat[0], trc.T[0], places=6)
        self.assertAlmostEqual(tr.seat[1], trc.T[2], places=6)

    def test_distance_is_floor_plane_only(self):
        tr = self.calibrated()
        sx, sz = tr.seat
        self.assertAlmostEqual(tr.seat_distance((sx, 99.0, sz + 1.4)), 1.4, places=6, msg="높이(y)는 보지 않음")
        self.assertAlmostEqual(tr.seat_distance((sx + 3.0, 0.0, sz + 4.0)), 5.0, places=6)

    def test_seat_kept_while_recalibrating_and_on_failure(self):
        tr = self.calibrated()
        seat = tr.seat
        tr.start_calibration()
        self.assertEqual(tr.seat, seat, "재는 중에는 이전 값 (§5.11a)")
        self.feed(tr, 20.0, t=(2.0, 0.0, 4.0))
        self.assertEqual(tr.seat, seat)
        self.feed(tr, 31.0, valid=False)      # 10초 넘게 못 채워 실패 (§5.10a)
        self.assertFalse(tr.calibrating)
        self.assertEqual(tr.seat, seat, "재기 실패 때 이전 값")

    def test_first_calibration_failure_leaves_no_seat(self):
        tr = RootTracker(self.logs)
        self.feed(tr, 0.0, valid=False)
        self.feed(tr, 11.0, valid=False)
        self.assertFalse(tr.calibrating)
        self.assertIsNone(tr.seat)
        self.assertIsNone(tr.seat_distance((0.0, 0.0, 9.0)))

    def test_recalibration_replaces_seat(self):
        tr = self.calibrated()
        tr.start_calibration()
        for k in range(13):
            self.feed(tr, 20.0 + k * 0.25, t=(1.0, -0.2, 3.0))
        self.assertAlmostEqual(tr.seat[0], 1.0, places=6)
        self.assertAlmostEqual(tr.seat[1], 3.0, places=6)

    def test_saved_log_has_seat_in_unity_sign(self):
        self.calibrated()
        saved = [m for lv, m in self.logs if m.startswith("[루트] 기준 자세 저장")]
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0].endswith(", 자리 x, z -0.100, -1.500 m)"), saved[0])   # 패널과 같은 −x, −z (§5.11d)


class TestSeatRadiusConfig(unittest.TestCase):
    # §5.11e, §6.2∼6.4
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "config.local.json"
        self.addCleanup(shutil.rmtree, self.dir, True)
        out = contextlib.redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        take_logs()
        self.addCleanup(take_logs)

    def make(self, file_config):
        self.path.write_text(json.dumps(file_config), encoding="utf-8")
        return ControllerConfig(self.path, file_config)

    def set(self, cfg, data):
        return json.loads(cfg.handle({"to": 31, "from": 41, "type": "config.set", "data": data}))["data"]

    def test_default_and_file_value(self):
        self.assertEqual(self.make({}).seat_radius_m, 1.4)
        self.assertEqual(self.make({"seat_radius_m": 0}).seat_radius_m, 0)
        self.assertEqual(self.make({"seat_radius_m": 2.5}).seat_radius_m, 2.5)

    def test_invalid_file_value_falls_back(self):
        for bad in (-1, 5.001, "1.4", True, None, [1]):
            with self.subTest(bad=bad):
                self.assertEqual(self.make({"seat_radius_m": bad}).seat_radius_m, 1.4)

    def test_get_reply_includes_key(self):
        cfg = self.make({})
        data = json.loads(cfg.handle({"to": 31, "from": 41, "type": "config.get", "data": ""}))["data"]
        self.assertEqual(data["seat_radius_m"], 1.4)

    def test_set_valid_applies_next_read_and_saves(self):
        cfg = self.make({"server_url": DUMMY_URL})
        for value in (0, 1.4, 2, 5, 5.0):
            data = self.set(cfg, {"seat_radius_m": value})
            self.assertEqual(data["seat_radius_m"], value)
            self.assertEqual(cfg.seat_radius_m, value)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((saved["seat_radius_m"], saved["server_url"]), (5.0, DUMMY_URL))
        self.assertFalse([e for e in take_logs() if "카메라" in e["message"]], "카메라 재시작 안내 없음")

    def test_set_invalid_rejected(self):
        cfg = self.make({"seat_radius_m": 2})
        for bad in (-0.1, 5.001, "1", True, None):
            with self.subTest(bad=bad):
                take_logs()
                self.assertEqual(self.set(cfg, {"seat_radius_m": bad})["seat_radius_m"], 2)
                self.assertEqual(cfg.seat_radius_m, 2)
                self.assertIn(("warn", "[설정] seat_radius_m 값이 잘못됨"),
                              [(e["level"], e["message"]) for e in take_logs()])

    def test_save_failure_still_applies_this_run(self):
        cfg = self.make({})
        with mock.patch.object(ControllerConfig, "_save", side_effect=OSError):
            data = self.set(cfg, {"seat_radius_m": 3})
        self.assertEqual((data["seat_radius_m"], cfg.seat_radius_m), (3, 3))
        self.assertIn(("error", "[설정] 설정 저장 실패: OSError"), [(e["level"], e["message"]) for e in take_logs()])


class TestSummaryLine(unittest.TestCase):
    def test_line_printed_even_when_zero(self):
        stats = TrackingStats()
        stats.begin_frame()
        self.assertIn("자리 밖으로 거른 프레임 0개 (0.0%)", stats.summary())

    def test_line_counts(self):
        stats = TrackingStats()
        for _ in range(4):
            stats.begin_frame()
        stats.seat_ignored = 1
        self.assertIn("자리 밖으로 거른 프레임 1개 (25.0%)", stats.summary())


# ---------- main() 흐름: 가짜 카메라·트래커·송신 ----------

FW, FH = 64, 48
FOCAL = 50.0
FOV_DEG = math.degrees(2 * math.atan(math.hypot(FW, FH) / 2 / FOCAL))   # main이 쓰는 초점거리가 FOCAL이 되도록
FRAMES = 160
FAR_FROM, FAR_TO = 70, 120          # 이 카메라 프레임 사이에는 사용자가 자리에서 2m 떨어져 있음
NEAR_T, FAR_T = trc.T, (trc.T[0], trc.T[1], trc.T[2] + 2.0)
WORLD = trc.make_world()
PTS = {name: trc.project(WORLD, t, pelvis_vis=0.0, width=FW, height=FH, focal=FOCAL)   # 앉은 자세
       for name, t in (("near", NEAR_T), ("far", FAR_T))}


class Env:
    far = False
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
        Env.far = FAR_FROM <= self.n < FAR_TO
        time.sleep(0.004)
        return True, np.zeros((FH, FW, 3), np.uint8)

    def release(self):
        pass


class FakeTracker:
    def __init__(self, *args):
        pass

    def detect(self, image, timestamp_ms):
        if self.kind == "pose":
            pts = PTS["far" if Env.far else "near"]
            return SimpleNamespace(pose_landmarks=[pts], pose_world_landmarks=[WORLD])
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
    status = "연결됨"
    registered = True

    def unregistered_sec(self):
        return 0.0

    def __init__(self, url, settings):
        pass

    def send(self, packet):
        Env.events.append(("packet", packet))

    def close(self):
        pass


class FakeRenderer:
    def __init__(self, *args, **kwargs):
        pass

    def render(self, frame_shape, pose_result, hands, stats, root, paused=False, seat_far=None):
        Env.events.append(("render", seat_far))

    def handle_key(self, key):
        return True


class QuietOut(io.StringIO):
    def reconfigure(self, **kwargs):
        pass


class TestMainSeatFilter(unittest.TestCase):
    def run_main(self, file_config):
        Env.events, Env.far = [], False
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        cfg = d / "config.local.json"
        cfg.write_text(json.dumps({"server_url": DUMMY_URL, "camera_fov_deg": FOV_DEG, **file_config}), encoding="utf-8")
        real_config = controller.ControllerConfig

        def make_config(path, file_config):
            Env.settings = real_config(path, file_config)
            return Env.settings

        existing = Path(__file__)
        out = QuietOut()
        with contextlib.ExitStack() as stack:
            for p in (mock.patch.object(root_position, "CALIBRATE_SEC", 0.1),
                      mock.patch.object(main, "CONFIG_FILE", cfg),
                      mock.patch.object(main, "SUMMARY_LOG", d / "summary.log"),
                      mock.patch.object(main, "ROOT_DIR", d),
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
                      mock.patch.object(main, "acquire_single_instance", lambda: True),
                      mock.patch.object(sys, "argv", ["main.py", "--backend", "mediapipe", "--console"]),
                      contextlib.redirect_stdout(out)):
                stack.enter_context(p)
            take_logs()
            self.addCleanup(take_logs)
            main.main()
        return out.getvalue()

    def flags(self):
        return [e[1][4] for e in Env.events if e[0] == "packet"]

    def seat_fars(self):
        return [e[1] for e in Env.events if e[0] == "render" and e[1] is not None]

    def test_far_frames_sent_as_empty_packets(self):
        text = self.run_main({})
        flags = self.flags()
        self.assertTrue(flags[0] and flags[-1], "처음과 끝은 정상 패킷(포즈·루트 있음)")
        empty = [i for i, f in enumerate(flags) if f == 0]
        self.assertGreater(len(empty), 5, "자리 밖 프레임이 빈 패킷으로 나감")
        # 빈 패킷은 한 덩어리(자리 밖 구간)이고 그 앞뒤는 정상 패킷
        self.assertEqual(empty, list(range(empty[0], empty[-1] + 1)))
        body = [e[1] for e in Env.events if e[0] == "packet"][empty[0]]
        self.assertEqual(set(body[16:]), {0}, "몸·손·루트 모두 0")
        # 디버그 화면에 거리 전달: 약 2m
        fars = self.seat_fars()
        self.assertEqual(len(fars), len(empty), "걸러진 프레임마다 IGNORED 표시")
        for dist in fars:
            self.assertAlmostEqual(dist, 2.0, places=2)
        self.assertIn(f"자리 밖으로 거른 프레임 {len(empty)}개", text)

    def test_zero_radius_never_ignores(self):
        text = self.run_main({"seat_radius_m": 0})
        self.assertTrue(all(self.flags()), "0이면 거르지 않음")
        self.assertEqual(self.seat_fars(), [])
        self.assertIn("자리 밖으로 거른 프레임 0개 (0.0%)", text)

    def test_radius_larger_than_distance_never_ignores(self):
        self.run_main({"seat_radius_m": 2.5})
        self.assertTrue(all(self.flags()))


if __name__ == "__main__":
    unittest.main()
