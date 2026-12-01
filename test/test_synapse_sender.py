"""송신 스레드의 연결 시간 값·주소 오류·컨트롤러 메시지 테스트 (통합: 가짜 서버).
기대값은 명세 01 §3.1·3.6·3.7, §6.1·6.3·6.6에서 가져온다. 서버는 테스트 안에서 127.0.0.1 임의 포트로 띄운다.
"""
import contextlib
import io
import json
import queue
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from websockets.sync.server import serve

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from controller import ControllerConfig, log, take_logs  # noqa: E402
from synapse_sender import SynapseSender  # noqa: E402

REGISTERED = json.dumps({"to": 31, "from": 0, "type": "client.registered", "data": ""})
PACKET = b"\x01" * 16   # 더미 바이너리


class FakeSynapse:
    """서버 흉내. handler(ws, conn_no)를 연결마다 부른다. 받은 메시지는 self.received에 (연결 번호, 메시지)."""

    def __init__(self, handler):
        self.handler = handler
        self.received = queue.Queue()
        self.connect_times = []
        self._server = serve(self._handle, "127.0.0.1", 0)
        self.port = self._server.socket.getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}/"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def _handle(self, ws):
        self.connect_times.append(time.monotonic())
        no = len(self.connect_times)
        try:
            self.handler(self, ws, no)
        except Exception:
            pass

    def register(self, ws, no):
        msg = json.loads(ws.recv(timeout=3))
        self.received.put((no, msg))
        ws.send(REGISTERED)

    def pump(self, ws, no, until):
        # until 시각까지 받은 메시지를 기록
        while time.monotonic() < until:
            try:
                msg = ws.recv(timeout=0.05)
            except TimeoutError:
                continue
            self.received.put((no, msg if isinstance(msg, bytes) else json.loads(msg)))

    def collect(self, seconds, predicate=lambda item: True, count=None):
        # seconds 동안(또는 count개를 모을 때까지) 받은 것 중 predicate에 맞는 것
        end = time.monotonic() + seconds
        items = []
        while time.monotonic() < end and (count is None or len(items) < count):
            try:
                item = self.received.get(timeout=0.05)
            except queue.Empty:
                continue
            if predicate(item):
                items.append(item)
        return items

    def close(self):
        self._server.shutdown()


class SenderTestBase(unittest.TestCase):
    def setUp(self):
        out = contextlib.redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        take_logs()
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / "config.local.json"

    def start(self, handler, file_config=None):
        server = FakeSynapse(handler)
        self.addCleanup(server.close)
        file_config = dict(file_config or {}, server_url=server.url)
        self.path.write_text(json.dumps(file_config), encoding="utf-8")
        self.settings = ControllerConfig(self.path, file_config)
        return server

    def sender(self, url):
        s = SynapseSender(url, self.settings)
        self.addCleanup(s.close)
        return s


class TestRegisterAndControl(SenderTestBase):
    def test_register_then_config_and_ignored_messages(self):
        def handler(server, ws, no):
            server.register(ws, no)
            time.sleep(0.1)
            ws.send(json.dumps({"to": 31, "from": 0, "type": "error", "data": {"code": 404, "message": "dummy"}}))
            ws.send(json.dumps({"to": 31, "from": 40, "type": "config.set", "data": {"tracking_enabled": False}}))
            ws.send(b"\x00\x01\x02")
            ws.send("not json")
            ws.send(json.dumps([1, 2]))
            ws.send(json.dumps({"to": 31, "from": 41, "type": "config.get", "data": ""}))
            ws.send(json.dumps({"to": 31, "from": 41, "type": "config.set",
                                "data": {"camera_fps": 999, "reconnect_sec": 2, "tracking_enabled": False}}))
            server.pump(ws, no, time.monotonic() + 1.2)

        server = self.start(handler)
        log("info", "[카메라] dummy before")
        sender = self.sender(server.url)
        _, reg = server.received.get(timeout=3)
        self.assertEqual(reg, {"to": 0, "from": 31, "type": "client.register", "data": ""})
        time.sleep(0.3)
        sender.send(PACKET)
        items = [m for _, m in server.collect(1.0)]
        texts = [m for m in items if isinstance(m, dict)]

        replies = [m for m in texts if m.get("type") == "config.get"]
        self.assertEqual(len(replies), 2, texts)    # get 답 1 + set 답 1. 무시 대상에는 답 없음
        for r in replies:
            self.assertEqual((r["to"], r["from"]), (41, 31))
            self.assertNotIn("server_url", r["data"])
        self.assertTrue(replies[0]["data"]["tracking_enabled"])
        self.assertEqual(replies[1]["data"]["reconnect_sec"], 2)
        self.assertEqual(replies[1]["data"]["camera_fps"], 30)
        self.assertFalse(replies[1]["data"]["tracking_enabled"])   # 41의 set만 적용 (40의 것은 무시)

        log_msgs = [m["data"]["message"] for m in texts if m.get("type") == "log"]
        for m in texts:
            if m.get("type") == "log":
                self.assertEqual((m["to"], m["from"]), (41, 31))
        self.assertIn("[카메라] dummy before", log_msgs)
        self.assertIn("[설정] camera_fps 값이 잘못됨", log_msgs)
        self.assertTrue(any(m.startswith("[송신]") and "등록 완료" in m for m in log_msgs))
        self.assertLess(log_msgs.index("[카메라] dummy before"),
                        next(i for i, m in enumerate(log_msgs) if "등록 완료" in m))
        for m in log_msgs:
            self.assertNotIn("127.0.0.1", m)
        self.assertIn(PACKET, [m for m in items if isinstance(m, bytes)])

    def test_pending_logs_latest_20_in_order(self):
        def handler(server, ws, no):
            server.register(ws, no)
            server.pump(ws, no, time.monotonic() + 1.0)

        server = self.start(handler)
        for i in range(25):
            log("info", f"[카메라] dummy {i:02d}")
        self.sender(server.url)
        logs = [m["data"]["message"] for _, m in server.collect(0.8)
                if isinstance(m, dict) and m.get("type") == "log"]
        dummies = [m for m in logs if m.startswith("[카메라] dummy")]
        self.assertEqual(dummies, [f"[카메라] dummy {i:02d}" for i in range(5, 25)])

    def test_binary_dropped_before_register(self):
        # 등록 전에 넘긴 패킷은 보내지 않음 (§3.1)
        def handler(server, ws, no):
            msg = ws.recv(timeout=3)
            server.received.put((no, json.loads(msg)))
            time.sleep(0.3)
            ws.send(REGISTERED)
            server.pump(ws, no, time.monotonic() + 0.6)

        server = self.start(handler)
        sender = self.sender(server.url)
        sender.send(PACKET)
        items = server.collect(1.0)
        self.assertNotIn(PACKET, [m for _, m in items])


class TestConnectionTiming(SenderTestBase):
    def test_register_timeout_then_reconnect_interval(self):
        # 등록 답이 없으면 register_timeout_sec 뒤 실패, reconnect_sec 기다렸다 다시 접속 (§3.6)
        def handler(server, ws, no):
            ws.recv(timeout=3)
            time.sleep(1.0)

        server = self.start(handler, {"register_timeout_sec": 0.4, "reconnect_sec": 0.3})
        self.sender(server.url)
        deadline = time.monotonic() + 3
        while len(server.connect_times) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertGreaterEqual(len(server.connect_times), 2)
        gap = server.connect_times[1] - server.connect_times[0]
        self.assertGreater(gap, 0.6)    # 0.4 + 0.3
        self.assertLess(gap, 1.5)
        warns = [e for e in take_logs() if e["message"].startswith("[송신] 연결 안 됨")]
        self.assertTrue(warns)
        self.assertTrue(all(e["level"] == "warn" for e in warns))

    def test_reconnect_after_close_and_reregister(self):
        def handler(server, ws, no):
            server.register(ws, no)
            if no == 1:
                return      # 바로 끊음
            server.pump(ws, no, time.monotonic() + 0.5)

        server = self.start(handler, {"reconnect_sec": 0.2})
        self.sender(server.url)
        regs = server.collect(2.0, lambda item: isinstance(item[1], dict) and item[1].get("type") == "client.register",
                              count=2)
        self.assertGreaterEqual(len(regs), 2)


class TestBadAddress(SenderTestBase):
    def test_bad_address_stops_without_retry(self):
        # §3.7: 주소 형식 오류는 오류 1번, 송신 스레드 종료, 주소를 출력하지 않음
        self.settings = ControllerConfig(self.path, {"reconnect_sec": 0.1})
        for url in ("http://127.0.0.1:1/dummy", "127.0.0.1:1", "ws://127.0.0.1:notaport/"):
            with self.subTest(url=url):
                take_logs()
                sender = SynapseSender(url, self.settings)
                sender._thread.join(timeout=2)
                self.assertFalse(sender._thread.is_alive())
                logs = take_logs()
                self.assertEqual(len(logs), 1, logs)
                self.assertEqual(logs[0]["level"], "error")
                self.assertTrue(logs[0]["message"].startswith("[송신]"))
                self.assertNotIn("127.0.0.1", logs[0]["message"])
                sender.send(PACKET)     # 끝난 뒤에도 메인 루프가 막히지 않음
                sender.close()


if __name__ == "__main__":
    unittest.main()
