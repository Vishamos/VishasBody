"""컨트롤러 설정·로그 테스트. 기대값은 명세 01 §3.6, §6.1∼6.6(docs/tech_spec/01_body_packet.md)에서 가져온다."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import controller  # noqa: E402
from controller import ControllerConfig, log, take_logs  # noqa: E402

KEYS = {"reconnect_sec", "register_timeout_sec", "camera_api", "camera_fps", "camera_width",
        "camera_height", "camera_fov_deg", "tracking_enabled", "root_calibrate", "disconnect_pause_min",
        "seat_radius_m"}   # §6.2
DUMMY_URL = "ws://127.0.0.1:1/dummy"   # 더미 값


def quiet(test):
    # log()의 콘솔 출력을 테스트 결과에 섞지 않음
    out = contextlib.redirect_stdout(io.StringIO())
    out.__enter__()
    test.addCleanup(out.__exit__, None, None, None)


def get_msg():
    return {"to": 31, "from": 41, "type": "config.get", "data": ""}


def set_msg(data):
    return {"to": 31, "from": 41, "type": "config.set", "data": data}


class ConfigTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "config.local.json"
        take_logs()     # 다른 테스트가 남긴 로그 비움 (모듈 전역)
        quiet(self)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        take_logs()

    def make(self, file_config):
        self.path.write_text(json.dumps(file_config), encoding="utf-8")
        return ControllerConfig(self.path, file_config)

    def reply_data(self, cfg, message):
        reply = cfg.handle(message)
        self.assertIsNotNone(reply)
        obj = json.loads(reply)
        self.assertEqual((obj["to"], obj["from"], obj["type"]), (41, 31, "config.get"))
        return obj["data"]

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def levels(self):
        return [(e["level"], e["message"]) for e in take_logs()]


class TestStartupValues(ConfigTestBase):
    # §3.6 선택 키: 없거나 잘못되면 기본값 3, 10
    def test_defaults_when_missing(self):
        cfg = self.make({"server_url": DUMMY_URL})
        self.assertEqual((cfg.reconnect_sec, cfg.register_timeout_sec), (3, 10))
        self.assertTrue(cfg.tracking_enabled)       # 켜면 항상 true (§6.7)

    def test_file_values_used(self):
        cfg = self.make({"reconnect_sec": 1.5, "register_timeout_sec": 0.5})
        self.assertEqual((cfg.reconnect_sec, cfg.register_timeout_sec), (1.5, 0.5))

    def test_invalid_values_fall_back(self):
        for bad in (0, -1, "3", None, True, [3]):
            with self.subTest(bad=bad):
                cfg = self.make({"reconnect_sec": bad, "register_timeout_sec": bad})
                self.assertEqual((cfg.reconnect_sec, cfg.register_timeout_sec), (3, 10))


class TestConfigGet(ConfigTestBase):
    # §6.3
    def test_defaults_and_no_server_url(self):
        cfg = self.make({"server_url": DUMMY_URL})
        data = self.reply_data(cfg, get_msg())
        self.assertEqual(set(data), KEYS)
        self.assertEqual(data, {"reconnect_sec": 3, "register_timeout_sec": 10, "camera_api": "dshow",
                                "camera_fps": 30, "camera_width": None, "camera_height": None,
                                "camera_fov_deg": 72, "tracking_enabled": True,
                                "root_calibrate": False, "disconnect_pause_min": 1,
                                "seat_radius_m": 1.4})
        self.assertNotIn("127.0.0.1", cfg.handle(get_msg()))

    def test_file_values(self):
        file = {"server_url": DUMMY_URL, "camera_api": "msmf", "camera_fps": 60, "camera_width": 1280,
                "camera_height": 720, "camera_fov_deg": 84, "reconnect_sec": 5}
        data = self.reply_data(self.make(file), get_msg())
        for key in ("camera_api", "camera_fps", "camera_width", "camera_height", "camera_fov_deg", "reconnect_sec"):
            self.assertEqual(data[key], file[key], key)


class TestIgnored(ConfigTestBase):
    # §6.1: 41의 config.get·config.set만 처리
    def test_other_messages_ignored(self):
        cfg = self.make({})
        for msg in ({"from": 40, "type": "config.get", "data": ""},
                    {"from": 0, "type": "error", "data": {"code": 404, "message": "dummy"}},
                    {"from": 41, "type": "log", "data": {}},
                    {"from": 41, "type": "client.registered", "data": ""},
                    {"type": "config.set", "data": {"tracking_enabled": False}},
                    {"from": 31, "type": "config.set", "data": {"tracking_enabled": False}}):
            with self.subTest(msg=msg):
                self.assertIsNone(cfg.handle(msg))
        self.assertTrue(cfg.tracking_enabled)


class TestConfigSetValidation(ConfigTestBase):
    # §6.4 범위 끝 (허용)
    VALID = {
        "reconnect_sec": [0.001, 60, 60.0, 1],
        "register_timeout_sec": [0.001, 60],
        "camera_api": ["dshow", "msmf"],
        "camera_fps": [1, 240],
        "camera_width": [1, 7680],
        "camera_height": [1, 7680],
        "camera_fov_deg": [10, 170, 84.5],
        "disconnect_pause_min": [0, 0.5, 1, 60, 60.0],
        "seat_radius_m": [0, 0.5, 1.4, 5, 5.0],   # §6.4
    }
    # §6.4 범위 밖·형식 오류 (거부)
    INVALID = {
        "reconnect_sec": [0, -1, 60.001, "3", True, None],
        "register_timeout_sec": [0, 61, "10", False],
        "camera_api": ["DSHOW", "any", 1, None],
        "camera_fps": [0, 241, 30.5, 60.0, "60", True],
        "camera_width": [0, 7681, 1280.0, "1280", -1],
        "camera_height": [0, 7681, 720.5, True],
        "camera_fov_deg": [9.99, 170.01, "84", None],
        "tracking_enabled": [0, 1, "false", None],
        "disconnect_pause_min": [-1, 60.001, "1", True, None],
        "seat_radius_m": [-0.001, 5.001, "1.4", True, None],
    }

    def test_valid_values_applied_and_saved(self):
        for key, values in self.VALID.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    cfg = self.make({"server_url": DUMMY_URL})
                    data = self.reply_data(cfg, set_msg({key: value}))
                    self.assertEqual(data[key], value)
                    if value != controller.DEFAULTS[key]:   # 지금 값과 같으면 바뀐 것이 없어 저장하지 않아도 됨
                        self.assertEqual(self.saved()[key], value)
                    self.assertEqual(self.saved()["server_url"], DUMMY_URL)
                    self.assertFalse(any("잘못됨" in m for _, m in self.levels()))

    def test_invalid_values_rejected_with_warn(self):
        for key, values in self.INVALID.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    cfg = self.make({"server_url": DUMMY_URL})
                    before = self.reply_data(cfg, get_msg())
                    data = self.reply_data(cfg, set_msg({key: value}))
                    self.assertEqual(data, before)
                    self.assertNotIn(key, self.saved())
                    self.assertIn(("warn", f"[설정] {key} 값이 잘못됨"), self.levels())

    def test_mixed_invalid_and_valid(self):
        # 잘못된 키만 빼고 나머지는 적용
        cfg = self.make({"server_url": DUMMY_URL})
        data = self.reply_data(cfg, set_msg({"camera_fps": 0, "reconnect_sec": 5, "camera_api": "msmf"}))
        self.assertEqual((data["camera_fps"], data["reconnect_sec"], data["camera_api"]), (30, 5, "msmf"))
        self.assertEqual(cfg.reconnect_sec, 5)
        saved = self.saved()
        self.assertEqual((saved.get("camera_fps"), saved["reconnect_sec"], saved["camera_api"]), (None, 5, "msmf"))
        logs = self.levels()
        self.assertIn(("warn", "[설정] camera_fps 값이 잘못됨"), logs)

    def test_unknown_keys_and_server_url_ignored(self):
        cfg = self.make({"server_url": DUMMY_URL})
        data = self.reply_data(cfg, set_msg({"foo": 1, "server_url": "ws://127.0.0.2:2/x"}))
        self.assertEqual(set(data), KEYS)
        self.assertEqual(self.saved(), {"server_url": DUMMY_URL})
        self.assertEqual(self.levels(), [])

    def test_non_dict_data_ignored(self):
        cfg = self.make({})
        for bad in ("", None, [1], 3):
            with self.subTest(data=bad):
                self.assertEqual(set(self.reply_data(cfg, set_msg(bad))), KEYS)


class TestConfigSetSave(ConfigTestBase):
    # §6.5
    def test_null_deletes_key(self):
        cfg = self.make({"server_url": DUMMY_URL, "camera_width": 1280, "camera_height": 720})
        data = self.reply_data(cfg, set_msg({"camera_width": None, "camera_height": None}))
        self.assertIsNone(data["camera_width"])
        self.assertIsNone(data["camera_height"])
        self.assertEqual(self.saved(), {"server_url": DUMMY_URL})

    def test_other_keys_kept(self):
        cfg = self.make({"server_url": DUMMY_URL, "extra": {"a": 1}, "camera_fps": 30})
        self.reply_data(cfg, set_msg({"camera_fps": 60}))
        self.assertEqual(self.saved(), {"server_url": DUMMY_URL, "extra": {"a": 1}, "camera_fps": 60})
        self.assertFalse(self.path.with_name(self.path.name + ".tmp").exists())

    def test_tracking_enabled_not_saved(self):
        cfg = self.make({"server_url": DUMMY_URL})
        data = self.reply_data(cfg, set_msg({"tracking_enabled": False}))
        self.assertFalse(data["tracking_enabled"])
        self.assertFalse(cfg.tracking_enabled)
        self.assertNotIn("tracking_enabled", self.saved())
        self.assertTrue(self.reply_data(cfg, set_msg({"tracking_enabled": True}))["tracking_enabled"])
        self.assertTrue(cfg.tracking_enabled)
        self.assertEqual(self.levels(), [])     # 카메라 알림·경고 없음

    def test_camera_change_warns_once(self):
        cfg = self.make({"server_url": DUMMY_URL})
        self.reply_data(cfg, set_msg({"camera_fps": 60, "camera_api": "msmf"}))
        logs = self.levels()
        self.assertEqual(logs.count(("warn", "[설정] 카메라 설정 저장됨. 트래커를 다시 켜면 적용")), 1)

    def test_connection_only_no_camera_warn(self):
        cfg = self.make({"server_url": DUMMY_URL})
        self.reply_data(cfg, set_msg({"reconnect_sec": 1, "register_timeout_sec": 2}))
        self.assertEqual((cfg.reconnect_sec, cfg.register_timeout_sec), (1, 2))
        self.assertEqual(self.saved()["register_timeout_sec"], 2)
        self.assertFalse(any("카메라" in m for _, m in self.levels()))

    def test_save_failure(self):
        # 파일이 객체가 아니면 저장 실패: log error, 연결 시간 값은 이번 실행에만, 카메라 값은 답에 원래 값
        cfg = self.make({"server_url": DUMMY_URL})
        self.path.write_text("[1, 2]", encoding="utf-8")
        data = self.reply_data(cfg, set_msg({"reconnect_sec": 7, "camera_fps": 60}))
        self.assertEqual(cfg.reconnect_sec, 7)
        self.assertEqual((data["reconnect_sec"], data["camera_fps"]), (7, 30))
        logs = self.levels()
        self.assertTrue(any(level == "error" and m.startswith("[설정]") for level, m in logs), logs)
        self.assertFalse(any("카메라 설정 저장됨" in m for _, m in logs))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "[1, 2]")

    def test_save_failure_unwritable_path(self):
        # 저장 경로가 폴더라 쓸 수 없는 경우
        cfg = ControllerConfig(self.dir, {})
        data = self.reply_data(cfg, set_msg({"register_timeout_sec": 4}))
        self.assertEqual(data["register_timeout_sec"], 4)
        self.assertTrue(any(level == "error" for level, _ in self.levels()))

    def test_messages_have_no_address(self):
        cfg = self.make({"server_url": DUMMY_URL})
        cfg.handle(set_msg({"camera_fps": 0, "camera_api": "msmf"}))
        for entry in take_logs():
            self.assertNotIn("127.0.0.1", entry["message"])


class TestLogBuffer(unittest.TestCase):
    # §6.6: 등록 전 최근 20건, 오래된 것부터
    def setUp(self):
        take_logs()
        quiet(self)

    def test_keeps_latest_20_in_order(self):
        for i in range(25):
            log("info", f"[카메라] dummy {i}")
        logs = take_logs()
        self.assertEqual([e["message"] for e in logs], [f"[카메라] dummy {i}" for i in range(5, 25)])
        self.assertEqual(take_logs(), [])

    def test_entry_format(self):
        log("warn", "[송신] dummy")
        entry, = take_logs()
        self.assertEqual(set(entry), {"level", "message", "time"})
        self.assertEqual(entry["level"], "warn")
        self.assertIsInstance(entry["time"], int)
        self.assertGreater(entry["time"], 1_600_000_000_000)    # Unix ms

    def test_limit_constant(self):
        self.assertEqual(controller.LOG_KEEP, 20)


if __name__ == "__main__":
    unittest.main()
