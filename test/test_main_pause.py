"""추론 멈춤/재개 통합 테스트 (명세 01 §6.7). 가짜 카메라·가짜 트래커·가짜 송신으로 main()을 돌린다.
웹캠·모델 파일·서버를 쓰지 않는다. 컨트롤러의 config.set은 가짜 카메라가 정해진 프레임에서 settings.handle()로 넣는다.
"""
import contextlib
import io
import json
import shutil
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import controller  # noqa: E402
import main  # noqa: E402

SIZE = 1092         # 프로토콜 §2 패킷 크기
FRAMES = 60
PAUSE_AT, RESUME_AT = 15, 40
FRAME_SEC = 0.005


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
        if self.n in (PAUSE_AT, RESUME_AT):
            # 컨트롤러가 보낸 config.set (§6.1 처리 경로와 같은 handle 사용)
            Env.settings.handle({"to": 31, "from": 41, "type": "config.set",
                                 "data": {"tracking_enabled": self.n == RESUME_AT}})
            Env.events.append(("set", self.n == RESUME_AT))
        time.sleep(FRAME_SEC)
        return True, np.zeros((48, 64, 3), np.uint8)

    def release(self):
        pass


class FakeTracker:
    def __init__(self, *args):
        self.resets = 0

    def detect(self, image, timestamp_ms):
        Env.events.append(("detect", self.kind))
        return SimpleNamespace(pose_landmarks=[], pose_world_landmarks=[],
                               hand_landmarks=[], hand_world_landmarks=[], handedness=[])

    def reset(self):
        self.resets += 1
        Env.events.append(("reset", self.kind))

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
        Env.settings_from_sender = settings

    def send(self, packet):
        Env.events.append(("packet", packet))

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


class Env:
    events = []
    settings = None
    settings_from_sender = None


class TestPauseResume(unittest.TestCase):
    def setUp(self):
        Env.events = []
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        cfg = self.dir / "config.local.json"
        cfg.write_text(json.dumps({"server_url": "ws://127.0.0.1:1/dummy"}), encoding="utf-8")
        real_config = controller.ControllerConfig

        def make_config(path, file_config):
            Env.settings = real_config(path, file_config)
            return Env.settings

        existing = Path(__file__)   # 모델 파일 존재 검사만 통과시킴 (실제로 읽지 않음)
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
            mock.patch.object(main.cv2, "VideoCapture", FakeCap),
            mock.patch.object(main.cv2, "waitKey", lambda *a: -1),
            mock.patch.object(main.cv2, "destroyAllWindows", lambda: None),
            mock.patch.object(main, "acquire_single_instance", lambda: True),   # 실행 중인 트래커와 겹쳐도 테스트가 돌게
            mock.patch.object(sys, "argv", ["main.py", "--backend", "mediapipe", "--console"]),   # 창을 보이며 시작하는 경로(기본값은 아이콘 모드)
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        out = contextlib.redirect_stdout(QuietOut())   # 콘솔 출력 숨김. main()이 부르는 reconfigure를 받아 줌
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        controller.take_logs()
        self.addCleanup(controller.take_logs)

    def test_pause_sends_one_empty_packet_and_skips_inference(self):
        main.main()
        events = Env.events
        i_pause = events.index(("set", False))
        i_resume = events.index(("set", True))

        # 멈춤이 반영된 첫 프레임 ~ 재개 첫 프레임 사이
        first_paused = next(i for i, e in enumerate(events) if e == ("render", True))
        last_paused = max(i for i, e in enumerate(events) if e == ("render", True))
        self.assertGreater(first_paused, i_pause)
        self.assertGreater(last_paused, first_paused, "멈춤 구간 프레임이 2개 이상이어야 검증 의미가 있음")

        paused_window = events[first_paused:last_paused + 1]
        self.assertFalse([e for e in paused_window if e[0] == "detect"], "멈춤 중 추론 호출 없음")

        # 멈추기 전 마지막 정상 프레임 화면 뒤 ~ 멈춤 구간 끝: 패킷은 빈 패킷 1개뿐 (정상 프레임 패킷은 그 프레임 화면보다 먼저 나옴)
        packets_idx = [i for i, e in enumerate(events) if e[0] == "packet"]
        last_normal = max(i for i, e in enumerate(events[:first_paused]) if e == ("render", False))
        paused_packets = [events[i][1] for i in packets_idx if last_normal < i <= last_paused]
        self.assertEqual(len(paused_packets), 1, "멈출 때 1번만")
        empty = paused_packets[0]
        self.assertEqual(len(empty), SIZE)
        self.assertEqual(empty[:4], bytes([11, 31, 31, 2]))
        self.assertEqual(empty[4], 0, "flags 0")
        self.assertEqual(set(empty[16:]), {0}, "본문 값 모두 0")

        # seq는 끊김 없이 +1 (빈 패킷 포함), timestamp_ms는 증가
        seqs = [self._seq(events[i][1]) for i in packets_idx]
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
        stamps = [self._timestamp(events[i][1]) for i in packets_idx]
        self.assertEqual(stamps, sorted(stamps))

        # 재개 뒤 추론·정상 패킷 다시 나옴
        after = events[last_paused + 1:]
        self.assertTrue(any(e == ("detect", "pose") for e in after))
        self.assertTrue(any(e[0] == "packet" for e in after))
        self.assertGreater(i_resume, i_pause)
        self.assertTrue(Env.settings.tracking_enabled)
        self.assertIs(Env.settings_from_sender, Env.settings)

    def test_resume_resets_trackers_and_stats_exclude_pause(self):
        with mock.patch.object(main.TrackingStats, "summary", autospec=True,
                               side_effect=lambda s: Env.events.append(("frames", s.frames, s.paused_sec)) or ""):
            main.main()
        resets = [e for e in Env.events if e[0] == "reset"]
        self.assertEqual(sorted(resets), [("reset", "hand"), ("reset", "pose")], "재개 때 1번씩")
        inferred = sum(1 for e in Env.events if e == ("render", False))
        _, frames, paused_sec = next(e for e in Env.events if e[0] == "frames")
        self.assertEqual(frames, inferred, "통계 프레임 수 = 추론한 프레임 수")
        self.assertGreater(paused_sec, 0)

    def test_no_reset_without_pause(self):
        with mock.patch.object(sys.modules[__name__], "PAUSE_AT", -1), \
                mock.patch.object(sys.modules[__name__], "RESUME_AT", -1):
            main.main()
        self.assertFalse([e for e in Env.events if e[0] in ("reset", "set")])
        self.assertFalse([e for e in Env.events if e == ("render", True)])
        # §6.6: 시작·종료 줄이 로그로도 쌓이고, 종료 요약 본문은 보내지 않으며, 주소가 없다
        logs = controller.take_logs()
        prefixes = {e["message"].split("]")[0] + "]" for e in logs}
        self.assertTrue({"[카메라]", "[루트]", "[요약]"} <= prefixes, prefixes)
        for e in logs:
            self.assertIn(e["level"], ("error", "warn", "info"))
            self.assertNotIn("127.0.0.1", e["message"])
            self.assertNotIn("=====", e["message"])

    @staticmethod
    def _seq(packet):
        return struct.unpack_from("<I", packet, 8)[0]

    @staticmethod
    def _timestamp(packet):
        return struct.unpack_from("<I", packet, 12)[0]


if __name__ == "__main__":
    unittest.main()
