"""VishaSynapse WebSocket 송신. 기준: 명세 01 §3·§6, VishaSynapse docs/protocol/README.md §3·§3a·§4·§5b·§7.

메인 루프는 send()로 최신 패킷만 넘기고, 접속·등록·송신·재접속, 컨트롤러 메시지 받기·로그 보내기는 송신 스레드가 한다.
서버 ping에는 websockets 라이브러리가 자동으로 pong을 보낸다.
"""
import json
import queue
import threading
import time

from websockets.exceptions import ConnectionClosed, InvalidURI, WebSocketException
from websockets.sync.client import connect

from body_packet import SIG_BODY
from controller import SIG_CONTROLLER, log, take_logs

REGISTER_MESSAGE = json.dumps({"to": 0, "from": SIG_BODY, "type": "client.register", "data": ""})
OPEN_TIMEOUT_SEC = 3.0   # WebSocket 접속 대기 (§3.6, 설정으로 바꾸지 않음)
STATUS_CONNECTED = "연결됨"      # 아이콘 툴팁 문구 (§2.9). "송신 없음"은 server_url이 없어 송신기가 없을 때 main이 씀
STATUS_CONNECTING = "연결 중"
STATUS_NONE = "송신 없음"
STATUS_SERVER_WAIT = "서버 대기(카메라 꺼짐)"   # 서버 대기 멈춤 중 (§3.8). 송신기가 아니라 main이 툴팁에 씀
POLL_SEC = 0.5          # 보낼 패킷이 없을 때 종료 요청·받은 메시지·로그를 확인하는 간격


class SynapseSender:
    def __init__(self, url, settings):
        # settings: controller.ControllerConfig (재접속 간격·등록 대기, 컨트롤러 설정 처리)
        self._url = url
        self._settings = settings
        self._latest = queue.Queue(maxsize=1)    # 최신 패킷 1개만 (C#의 크기 1 ConcurrentQueue)
        self._stop = threading.Event()
        self.status = STATUS_CONNECTING   # 아이콘 툴팁용 (§2.9). 문자열 하나를 바꿔 끼우는 것이라 읽는 쪽은 잠금 없이 봄
        self._unreg_since = time.monotonic()   # 등록되지 않은 상태가 시작된 시각 (§3.8a). 송신 스레드만 씀
        self._thread = threading.Thread(target=self._run, name="synapse-sender", daemon=True)
        self._thread.start()

    def send(self, packet):
        # 메인 루프용. 막히지 않고, 아직 안 보낸 이전 패킷은 버린다.
        try:
            self._latest.get_nowait()
        except queue.Empty:
            pass
        try:
            self._latest.put_nowait(packet)
        except queue.Full:
            pass    # 송신 스레드와 겹친 경우. 다음 프레임이 곧 온다.

    @property
    def registered(self):
        return self.status == STATUS_CONNECTED

    def unregistered_sec(self):
        # 메인 루프용 (§3.8a): 등록되지 않은 연속 시간. 등록된 동안은 0
        return 0.0 if self.registered else time.monotonic() - self._unreg_since

    def close(self):
        self._stop.set()
        self._thread.join(timeout=OPEN_TIMEOUT_SEC + POLL_SEC + 1)

    def _run(self):
        last_error = None
        while not self._stop.is_set():
            try:
                try:
                    # compression: float 데이터는 거의 줄지 않아 CPU만 씀. proxy: LAN 직결
                    ws = connect(self._url, open_timeout=OPEN_TIMEOUT_SEC, compression=None, proxy=None)
                except (InvalidURI, ValueError):
                    # 주소 형식 오류는 다시 시도해도 같음 (§3.7). 트래킹은 계속. 주소는 출력하지 않음
                    log("error", "[송신] 서버 주소 형식이 잘못됨 (ws:// 또는 wss://로 시작). 송신을 멈추고 트래킹만 합니다")
                    self.status = STATUS_NONE
                    return
                with ws:
                    self._register(ws)
                    self._send_logs(ws)     # 등록 전에 쌓인 로그부터 (등록 완료 줄이 20건 자리를 차지하지 않게)
                    log("info", "[송신] VishaSynapse 등록 완료")
                    last_error = None
                    self.status = STATUS_CONNECTED
                    self._send_loop(ws)
            except (OSError, WebSocketException, RegisterError) as e:
                if self.status == STATUS_CONNECTED:
                    self._unreg_since = time.monotonic()   # 등록이 풀린 때부터 다시 잼
                self.status = STATUS_CONNECTING
                error = describe(e)
                if error != last_error:     # 같은 실패를 재시도마다 반복 출력하지 않음
                    log("warn", f"[송신] 연결 안 됨: {error}. {self._settings.reconnect_sec:g}초마다 다시 시도")
                    last_error = error
            self._stop.wait(self._settings.reconnect_sec)   # 컨트롤러가 바꾼 값은 다음 재접속부터

    def _register(self, ws):
        ws.send(REGISTER_MESSAGE)   # 접속 바로 뒤 (규약 한도 5초)
        # 등록 대기를 넘기면 TimeoutError(OSError) -> 다시 접속 (§3.6)
        raw = ws.recv(timeout=self._settings.register_timeout_sec)
        try:
            reply = json.loads(raw)
        except ValueError:
            raise RegisterError(None) from None     # JSON이 아닌 답도 등록 실패로 보고 다시 접속
        if not isinstance(reply, dict):
            raise RegisterError(None)
        if reply.get("type") != "client.registered":
            raise RegisterError(reply.get("data"))
        # 등록 전에 쌓인 패킷은 버린다
        try:
            self._latest.get_nowait()
        except queue.Empty:
            pass

    def _send_loop(self, ws):
        while not self._stop.is_set():
            self._send_logs(ws)
            self._receive(ws)
            done_reply = self._settings.take_done_reply()   # 루트 기준 재기가 끝났을 때 (§6.8)
            if done_reply:
                ws.send(done_reply)
            try:
                packet = self._latest.get(timeout=POLL_SEC)
            except queue.Empty:
                continue
            ws.send(packet)
        self._send_logs(ws)     # 종료 직전에 남은 로그 ([요약] 등)

    def _send_logs(self, ws):
        for entry in take_logs():
            ws.send(json.dumps({"to": SIG_CONTROLLER, "from": SIG_BODY, "type": "log", "data": entry},
                               ensure_ascii=False))

    def _receive(self, ws):
        # 이미 와 있는 메시지만 꺼내고 기다리지 않는다. 41의 config.get·set 말고는 무시 (§6.1)
        while True:
            try:
                message = ws.recv(timeout=0)
            except TimeoutError:
                return
            if isinstance(message, bytes):
                continue
            try:
                message = json.loads(message)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            reply = self._settings.handle(message)
            if reply:
                ws.send(reply)


class RegisterError(Exception):
    pass


def describe(e):
    # 예외 종류와 종료 코드만 (받은 내용 전체는 남기지 않음)
    if isinstance(e, ConnectionClosed):
        rcvd = e.rcvd
        return f"연결 종료 (코드 {rcvd.code} {rcvd.reason})" if rcvd else "연결 종료 (종료 신호 없음)"
    if isinstance(e, RegisterError):
        data = e.args[0] if isinstance(e.args[0], dict) else {}
        return f"등록 실패 (에러 {data.get('code')} {data.get('message')})"
    return type(e).__name__
