"""qa 보강 테스트 (명세 01 §1.3·§1.5·§1.7·§2.9·§3.8∼3.8d·§6.3∼6.5 disconnect_pause_min).
기대값은 명세에서 가져온다. 웹캠·모델 파일·서버·GPU를 쓰지 않는다.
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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller  # noqa: E402
import main  # noqa: E402
import test_server_wait as sw  # noqa: E402  (같은 폴더의 가짜 카메라·송신 구성 재사용)
from hand_math import assign_sides_continuous, filter_hands  # noqa: E402
from smoothing import BodySmoother, WorldPoint  # noqa: E402
from synapse_sender import STATUS_CONNECTED, STATUS_CONNECTING, STATUS_NONE, STATUS_SERVER_WAIT  # noqa: E402
from tray import TrayIcon  # noqa: E402

DUMMY_URL = "ws://127.0.0.1:1/dummy"   # 더미 값


def quiet(test):
    out = contextlib.redirect_stdout(io.StringIO())
    out.__enter__()
    test.addCleanup(out.__exit__, None, None, None)
    controller.take_logs()
    test.addCleanup(controller.take_logs)


# ---------- §3.8a 멈출 때가 되었는지 ----------

class StubSender:
    def __init__(self, status=STATUS_CONNECTING, unreg=0.0):
        self.status, self.unreg = status, unreg

    @property
    def registered(self):
        return self.status == STATUS_CONNECTED

    def unregistered_sec(self):
        return 0.0 if self.registered else self.unreg


class ServerWaitDueTest(unittest.TestCase):
    def due(self, minutes, status=STATUS_CONNECTING, unreg=0.0):
        return main.server_wait_due(StubSender(status, unreg), SimpleNamespace(disconnect_pause_min=minutes))

    def test_default_one_minute_boundary(self):
        self.assertFalse(self.due(1, unreg=59.9))
        self.assertTrue(self.due(1, unreg=60.0))      # N분 이어지면 멈춤
        self.assertTrue(self.due(1, unreg=600.0))

    def test_fractional_minutes(self):
        self.assertFalse(self.due(0.5, unreg=29.9))
        self.assertTrue(self.due(0.5, unreg=30.0))

    def test_zero_never_pauses(self):
        self.assertFalse(self.due(0, unreg=10_000.0))

    def test_registered_never_pauses(self):
        self.assertFalse(self.due(1, status=STATUS_CONNECTED, unreg=10_000.0))

    def test_sender_ended_by_bad_address_not_applied(self):
        # §3.8a: 3.7로 송신 스레드가 끝났으면 적용하지 않음
        self.assertFalse(self.due(1, status=STATUS_NONE, unreg=10_000.0))


# ---------- §3.8b·3.8c 대기 루프 ----------

class FakeUI:
    def __init__(self, visible=False):
        self.quit_requested = False
        self.window_visible = visible

    def set_visible(self, v):
        self.window_visible = v


class FakeTray:
    def __init__(self):
        self.statuses = []

    def set_status(self, s):
        self.statuses.append(s)


class FakeRenderer:
    def __init__(self):
        self.calls = []

    def render(self, frame_shape, pose_result, hands, stats, root, paused=False, waiting=False):
        self.calls.append(("render", pose_result, tuple(hands), root, paused, waiting))

    def show(self):
        self.calls.append(("show",))

    def hide(self):
        self.calls.append(("hide",))

    def handle_key(self, key):
        return True

    def take_hide_request(self):
        return False


class WaitForServerTest(unittest.TestCase):
    def setUp(self):
        quiet(self)
        self.sleeps = 0

        def fake_sleep(sec):
            self.sleeps += 1
            self.tick()

        p1 = mock.patch.object(main.time, "sleep", fake_sleep)
        p2 = mock.patch.object(main.cv2, "waitKey", lambda ms=1: (self.tick(), -1)[1])
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)
        self.tick = lambda: None

    def run_wait(self, ui, sender, reopen, shown=False):
        self.tray, self.renderer = FakeTray(), FakeRenderer()
        return main.wait_for_server(ui, self.tray, sender, self.renderer, None, shown, (480, 640, 3), reopen)

    def test_tooltip_and_hidden_window_not_drawn(self):
        # §2.9 툴팁 "서버 대기(카메라 꺼짐)", §3.8b 숨김이면 그리지 않음
        ui, sender = FakeUI(visible=False), StubSender()
        steps = iter(range(100))

        def tick():
            if next(steps) == 5:
                sender.status = STATUS_CONNECTED
        self.tick = tick
        cap, shown = self.run_wait(ui, sender, lambda: "cap")
        self.assertEqual((cap, shown), ("cap", False))
        self.assertEqual(self.tray.statuses[0], STATUS_SERVER_WAIT)
        self.assertEqual(STATUS_SERVER_WAIT, "서버 대기(카메라 꺼짐)")
        self.assertEqual(TrayIcon._title(STATUS_SERVER_WAIT), "VishasBody - 서버 대기(카메라 꺼짐)")
        self.assertFalse([c for c in self.renderer.calls if c[0] == "render"])
        self.assertGreaterEqual(self.sleeps, 5)       # 바쁜 대기가 아님
        msgs = [e["message"] for e in controller.take_logs()]
        self.assertEqual(msgs.count("[송신] 서버 다시 연결: 카메라 여는 중"), 1)

    def test_shown_window_draws_waiting_text_without_camera(self):
        # §3.8b: 창이 열려 있으면 대기 글자만(영상·포즈·손 없음, 안전 규칙 1)
        ui, sender = FakeUI(visible=True), StubSender()
        steps = iter(range(100))

        def tick():
            if next(steps) == 3:
                sender.status = STATUS_CONNECTED
        self.tick = tick
        self.run_wait(ui, sender, lambda: "cap", shown=True)
        renders = [c for c in self.renderer.calls if c[0] == "render"]
        self.assertTrue(renders)
        for c in renders:
            self.assertEqual(c, ("render", None, (), None, False, True))

    def test_quit_while_waiting(self):
        # §3.8d: 멈춘 동안에도 종료(2.8)
        ui, sender = FakeUI(), StubSender()
        steps = iter(range(100))

        def tick():
            if next(steps) == 2:
                ui.quit_requested = True
        self.tick = tick
        reopen = mock.Mock()
        cap, _ = self.run_wait(ui, sender, reopen)
        self.assertIsNone(cap)
        reopen.assert_not_called()

    def test_window_toggle_while_waiting(self):
        ui, sender = FakeUI(visible=False), StubSender()
        steps = iter(range(100))

        def tick():
            n = next(steps)
            if n == 1:
                ui.window_visible = True
            if n == 4:
                sender.status = STATUS_CONNECTED
        self.tick = tick
        cap, shown = self.run_wait(ui, sender, lambda: "cap")
        self.assertEqual((cap, shown), ("cap", True))
        self.assertIn(("show",), self.renderer.calls)

    def test_no_reopen_while_unregistered(self):
        ui, sender = FakeUI(), StubSender()
        steps = iter(range(100))

        def tick():
            if next(steps) == 20:
                ui.quit_requested = True
        self.tick = tick
        reopen = mock.Mock(return_value="cap")
        self.assertIsNone(self.run_wait(ui, sender, reopen)[0])
        reopen.assert_not_called()

    def test_sender_ended_reopens_camera(self):
        # §3.8a: 멈춘 뒤 3.7로 송신 스레드가 끝나면(송신 없음) 기다릴 서버가 없으므로 카메라를 다시 엶
        cap, _ = self.run_wait(FakeUI(), StubSender(status=STATUS_NONE), lambda: "cap")
        self.assertEqual(cap, "cap")

    def test_reopen_retry_waits_interval_only_while_registered(self):
        # §3.8c: 실패하면 등록된 동안 REOPEN_RETRY_SEC마다 다시 시도
        ui, sender = FakeUI(), StubSender(status=STATUS_CONNECTED)
        clock = [1000.0]
        results = iter([None, None, "cap"])
        tries = []

        def reopen():
            tries.append(clock[0])
            return next(results)

        def tick():
            clock[0] += main.SERVER_WAIT_POLL_SEC
        self.tick = tick
        with mock.patch.object(main.time, "monotonic", lambda: clock[0]):
            cap, _ = self.run_wait(ui, sender, reopen)
        self.assertEqual(cap, "cap")
        self.assertEqual(len(tries), 3)
        for a, b in zip(tries, tries[1:]):
            self.assertAlmostEqual(b - a, main.REOPEN_RETRY_SEC, delta=main.SERVER_WAIT_POLL_SEC * 1.5)
        self.assertEqual(main.REOPEN_RETRY_SEC, 10.0)
        self.assertAlmostEqual(main.SERVER_WAIT_POLL_SEC, 0.1)


# ---------- §1.5 서버 대기 멈춤에서도 스무딩 비움 (main 통합) ----------

class SmoothingResetOnServerWaitTest(sw.ServerWaitBase):
    @classmethod
    def setUpClass(cls):
        # 첫 mediapipe import(수 초)가 run_main 안에서 일어나면 가짜 등록(0.5초)이 멈춤보다 먼저 와서
        # 서버 대기가 일어나지 않고 첫 가짜 카메라가 끝나지 않는다. 미리 불러 둔다
        import mediapipe  # noqa: F401

    def test_smoother_reset_when_server_wait_pauses(self):
        resets = []

        class SpySmoother(BodySmoother):
            def reset(self):
                sw.Env.events.append(("smooth_reset",))
                resets.append(1)
                super().reset()

        with mock.patch.object(main, "BodySmoother", SpySmoother):
            self.run_main()
        events = sw.Env.events
        i_release = self.index(("release", 1))
        i_open2 = self.index(("open", 2, True))
        self.assertTrue(any(e == ("smooth_reset",) for e in events[:i_open2]), "멈출 때 필터를 비움")
        self.assertLess(i_release, i_open2)

    def test_no_empty_packet_on_server_wait(self):
        # §3.8b: 연결이 없으므로 빈 패킷을 보내지 않음. 패킷을 만드는 encode_frame 호출로 확인
        made = []
        real = main.encode_frame

        def spy(seq, ts, pose, hands, root):
            made.append((pose, list(hands), root))
            sw.Env.events.append(("encode", pose is None and not hands and root is None))
            return real(seq, ts, pose, hands, root)

        with mock.patch.object(main, "encode_frame", spy):
            self.run_main()
        events = sw.Env.events
        i_open2 = self.index(("open", 2, True))
        i_release = self.index(("release", 1))
        around = [e for e in events[max(0, i_release - 3):i_open2] if e[0] == "encode"]
        self.assertFalse([e for e in around if e[1]], "서버 대기 멈춤 때 빈 패킷 없음")


# ---------- §1.5 스무딩 경계 ----------

def pose(offset=0.0, vis=0.9):
    return [WorldPoint(i * 0.01 + offset, -i * 0.01, 0.1, vis) for i in range(33)]


class BodySmootherQaTest(unittest.TestCase):
    def test_pose_and_root_filters_independent(self):
        # 루트만 없는 프레임은 루트 필터만 비우고, 포즈는 계속 거름
        s = BodySmoother()
        s(0.0, pose(0.0), (0.0, 0.0, 1.0))
        p, r = s(1 / 60, pose(0.1), None)
        self.assertIsNone(r)
        self.assertLess(p[0].x, 0.1)                     # 포즈는 이어서 걸러져 뒤따라옴
        p, r = s(2 / 60, pose(0.1), (0.5, 0.0, 1.0))
        self.assertEqual(r, (0.5, 0.0, 1.0))             # 루트는 다시 처음 값 그대로

    def test_visibility_not_smoothed(self):
        s = BodySmoother()
        s(0.0, pose(vis=0.9), None)
        p, _ = s(1 / 60, pose(vis=0.1), None)
        self.assertEqual({q.visibility for q in p}, {0.1})

    def test_d_cutoff_is_one(self):
        s = BodySmoother()
        self.assertEqual((s.pose.min_cutoff, s.pose.beta, s.pose.d_cutoff), (0.1, 25.0, 1.0))
        self.assertEqual((s.root.min_cutoff, list(s.root.beta), s.root.d_cutoff), (0.1, [25.0, 25.0, 5.0], 1.0))   # 명세 §1.15: z만 beta 5

    def test_empty_pose_list_resets(self):
        s = BodySmoother()
        s(0.0, pose(0.0), None)
        p, _ = s(1 / 60, [], None)
        self.assertIsNone(p)
        p, _ = s(2 / 60, pose(0.5), None)
        self.assertAlmostEqual(p[0].x, 0.5)


# ---------- §1.3 + §1.7 연결 (main과 같은 순서로) ----------

W, H = 1000, 500


def pt(x, y, vis=1.0):
    return SimpleNamespace(x=x, y=y, z=0.0, visibility=vis)


def make_pose(lw, rw, lvis=1.0, rvis=1.0):
    pts = [pt(0, 0) for _ in range(33)]
    pts[11], pts[12] = pt(0.4, 0.3), pt(0.6, 0.3)        # 어깨너비 200px, 한계 100px
    pts[15], pts[16] = pt(*lw, lvis), pt(*rw, rvis)
    return pts


def make_result(*wrists):
    lms = [[pt(x, y)] + [pt(0, 0) for _ in range(20)] for x, y in wrists]
    return SimpleNamespace(hand_landmarks=lms, hand_world_landmarks=[[pt(0, 0) for _ in range(21)] for _ in wrists],
                           handedness=[[SimpleNamespace(category_name="Left")] for _ in wrists])


def step(result, pose_pts, prev, mismatch):
    from hand_math import analyze_hands
    sides, mismatch, counts = assign_sides_continuous(result, pose_pts, W, H, prev, mismatch)
    hands, dropped, prev = filter_hands(analyze_hands(result, pose_pts, sides), pose_pts, W, H, prev)
    return hands, dropped, prev, mismatch, counts


class SideAndFilterChainTest(unittest.TestCase):
    def test_crossing_keeps_side_and_hand(self):
        # 정상 → 포즈 손목이 뒤바뀜(교차 때 튐): 좌우 유지 + 거리 조건만 걸린 손은 연속성 예외로 남음
        normal = make_pose((0.3, 0.5), (0.7, 0.5))
        hands, _, prev, mm, _ = step(make_result((0.3, 0.5), (0.7, 0.5)), normal, {}, 0)
        self.assertEqual(sorted(h.is_left for h in hands), [False, True])
        swapped = make_pose((0.7, 0.5), (0.3, 0.5))
        hands, dropped, prev, mm, counts = step(make_result((0.31, 0.5), (0.69, 0.5)), swapped, prev, mm)
        self.assertEqual([h.is_left for h in hands], [True, False])
        self.assertEqual(counts, (1, 0))
        self.assertEqual(dropped, (0, 0, 0, 2))         # 둘 다 거리에만 걸려 연속성으로 살림

    def test_new_far_hand_dropped_and_not_continued(self):
        # 직전에 왼손만 남음. 새로 나타난 오른쪽 먼 손(오검출)은 이어 받을 직전 손이 없어 거리로 버림
        normal = make_pose((0.3, 0.5), (0.7, 0.8))
        _, _, prev, mm, _ = step(make_result((0.3, 0.5)), normal, {}, 0)
        self.assertEqual(set(prev), {True})
        hands, dropped, prev, mm, _ = step(make_result((0.3, 0.5), (0.7, 0.3)), normal, prev, mm)
        self.assertEqual([h.is_left for h in hands], [True])
        self.assertEqual(dropped, (1, 0, 0, 0))
        self.assertEqual(set(prev), {True})

    def test_dim_wrist_dropped_even_with_continuity(self):
        # §1.7 (나)는 예외 없음: 이어 받은 손이라도 짝 포즈 손목 visibility < 0.3이면 버림
        normal = make_pose((0.3, 0.5), (0.7, 0.5))
        _, _, prev, mm, _ = step(make_result((0.3, 0.5)), normal, {}, 0)
        dim = make_pose((0.3, 0.5), (0.7, 0.5), lvis=0.29)
        hands, dropped, prev, _, _ = step(make_result((0.3, 0.5)), dim, prev, mm)
        self.assertEqual(hands, [])
        self.assertEqual(dropped, (0, 1, 0, 0))
        self.assertEqual(prev, {})          # 버려진 손은 다음 직전 손이 아님


# ---------- §6.3∼6.5 disconnect_pause_min ----------

class DisconnectPauseConfigTest(unittest.TestCase):
    def setUp(self):
        quiet(self)
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / "config.local.json"

    def make(self, file_config):
        self.path.write_text(json.dumps(file_config), encoding="utf-8")
        return controller.ControllerConfig(self.path, file_config)

    def get(self, cfg, msg):
        return json.loads(cfg.handle(msg))["data"]

    def test_default_and_invalid_file_value(self):
        for file_value, expected in ((None, 1), (-1, 1), ("2", 1), (61, 1), (0, 0), (2.5, 2.5)):
            fc = {"server_url": DUMMY_URL}
            if file_value is not None:
                fc["disconnect_pause_min"] = file_value
            cfg = self.make(fc)
            self.assertEqual(cfg.disconnect_pause_min, expected, file_value)

    def test_get_reports_value_without_server_url(self):
        cfg = self.make({"server_url": DUMMY_URL, "disconnect_pause_min": 5})
        data = self.get(cfg, {"to": 31, "from": 41, "type": "config.get", "data": ""})
        self.assertEqual(data["disconnect_pause_min"], 5)
        self.assertNotIn("server_url", data)

    def test_set_saves_applies_and_no_camera_warn(self):
        cfg = self.make({"server_url": DUMMY_URL})
        data = self.get(cfg, {"to": 31, "from": 41, "type": "config.set", "data": {"disconnect_pause_min": 0}})
        self.assertEqual((data["disconnect_pause_min"], cfg.disconnect_pause_min), (0, 0))
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved, {"server_url": DUMMY_URL, "disconnect_pause_min": 0})
        self.assertFalse(any("카메라" in e["message"] for e in controller.take_logs()))

    def test_invalid_set_warns_and_keeps(self):
        cfg = self.make({"server_url": DUMMY_URL, "disconnect_pause_min": 3})
        for bad in (-0.1, 60.5, "1", True, None):
            controller.take_logs()
            self.get(cfg, {"to": 31, "from": 41, "type": "config.set", "data": {"disconnect_pause_min": bad}})
            self.assertEqual(cfg.disconnect_pause_min, 3, bad)
            logs = controller.take_logs()
            self.assertIn(("warn", "[설정] disconnect_pause_min 값이 잘못됨"),
                          [(e["level"], e["message"]) for e in logs], bad)

    def test_save_failure_still_applies_this_run(self):
        cfg = self.make({"server_url": DUMMY_URL})
        self.path.write_text("[1, 2]", encoding="utf-8")     # 객체가 아니라 저장 실패
        data = self.get(cfg, {"to": 31, "from": 41, "type": "config.set", "data": {"disconnect_pause_min": 7}})
        self.assertEqual((data["disconnect_pause_min"], cfg.disconnect_pause_min), (7, 7))


if __name__ == "__main__":
    unittest.main()
