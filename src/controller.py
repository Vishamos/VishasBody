"""컨트롤러(VishasController, 시그니처 41) 연동. 기준: 명세 01 §6, VishaSynapse docs/protocol/README.md §5b.

log(): 콘솔 줄을 출력하고 컨트롤러로 보낼 로그로도 쌓는다(§6.6). 송신 스레드가 등록된 동안 꺼내 보낸다.
ControllerConfig: config.get·config.set 처리와 config.local.json 저장(§6.2∼6.5). handle()은 송신 스레드에서만 부른다.
"""
import collections
import json
import os
import threading
import time

from body_packet import SIG_BODY
from root_position import DEFAULT_FOV_DEG

SIG_CONTROLLER = 41
LOG_KEEP = 20   # 등록 전에 쌓아 둘 최근 로그 수. 넘으면 오래된 것부터 버림

_pending_logs = collections.deque(maxlen=LOG_KEEP)
_pending_lock = threading.Lock()


def log(level, message):
    # level: "error"·"warn"·"info". 목록에 붙이기만 해서 메인 루프에서 불러도 막히지 않음. 주소를 넣지 않는다
    print(message)
    with _pending_lock:
        _pending_logs.append({"level": level, "message": message, "time": int(time.time() * 1000)})


def take_logs():
    # 송신 스레드용. 쌓인 로그를 오래된 것부터 꺼낸다
    with _pending_lock:
        logs = list(_pending_logs)
        _pending_logs.clear()
    return logs


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)   # bool은 int의 하위형이라 뺌


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_sec(value):
    return _is_number(value) and 0 < value <= 60


def _valid_size(value):
    return value is None or (_is_int(value) and 1 <= value <= 7680)


# 키별 값 검사 (§6.4). server_url은 없음: 모르는 키처럼 무시하고 답에도 넣지 않는다 (§6.2)
VALIDATORS = {
    "reconnect_sec": _valid_sec,
    "register_timeout_sec": _valid_sec,
    "camera_api": lambda v: v in ("dshow", "msmf"),
    "camera_fps": lambda v: _is_int(v) and 1 <= v <= 240,
    "camera_width": _valid_size,
    "camera_height": _valid_size,
    "camera_fov_deg": lambda v: _is_number(v) and 10 <= v <= 170,
    "tracking_enabled": lambda v: isinstance(v, bool),
    "root_calibrate": lambda v: isinstance(v, bool),
    "disconnect_pause_min": lambda v: _is_number(v) and 0 <= v <= 60,   # 0은 끔 (§3.8)
    "seat_radius_m": lambda v: _is_number(v) and 0 <= v <= 5,           # 0은 끔 (§5.11e)
}
# 파일에 없을 때 답하는 값 (§6.3). None은 카메라 기본 해상도
DEFAULTS = {
    "reconnect_sec": 3,
    "register_timeout_sec": 10,
    "camera_api": "dshow",
    "camera_fps": 30,
    "camera_width": None,
    "camera_height": None,
    "camera_fov_deg": DEFAULT_FOV_DEG,
    "disconnect_pause_min": 1,
    "seat_radius_m": 1.4,
}
CONNECTION_KEYS = ("reconnect_sec", "register_timeout_sec")
LIVE_KEYS = CONNECTION_KEYS + ("disconnect_pause_min", "seat_radius_m")   # 저장 실패해도 이번 실행에 적용하고, 카메라 재시작 안내를 내지 않는 키


class ControllerConfig:
    def __init__(self, path, file_config):
        # path: config.local.json 경로(테스트에서 바꿀 수 있게 받음), file_config: 시작할 때 읽은 그 파일 내용
        self._path = path
        self._values = {}
        for key, default in DEFAULTS.items():
            value = file_config.get(key, default)
            if key in LIVE_KEYS and not VALIDATORS[key](value):
                value = default     # 연결 시간·서버 대기 값은 없거나 잘못되면 기본값 (§3.6, §3.8)
            self._values[key] = value
        self._tracking = threading.Event()   # 메인 루프와 송신 스레드가 함께 봄. 켜면 항상 true (§6.7)
        self._tracking.set()
        # root_calibrate (§6.8): 송신 스레드가 요청을 올리고 메인 루프가 RootTracker에 전달·완료를 알림
        self._calib_lock = threading.Lock()
        self._calib_request = False     # 재기 시작 요청 (메인 루프가 가져감)
        self._calib_active = False      # config.get이 돌려줄 값: 요청부터 끝날 때까지 true
        self._calib_done = False        # 끝났으니 현재 설정을 한 번 더 보내야 함

    @property
    def tracking_enabled(self):
        # 메인 루프용 (추론 멈춤은 Track-18)
        return self._tracking.is_set()

    @property
    def reconnect_sec(self):
        return self._values["reconnect_sec"]

    @property
    def register_timeout_sec(self):
        return self._values["register_timeout_sec"]

    @property
    def disconnect_pause_min(self):
        # 메인 루프용 (§3.8). config.set으로 바뀌면 다음 확인부터 바로 적용
        return self._values["disconnect_pause_min"]

    @property
    def seat_radius_m(self):
        # 메인 루프용 (§5.11e). config.set으로 바뀌면 다음 프레임부터 적용
        return self._values["seat_radius_m"]

    @property
    def root_calibrate(self):
        with self._calib_lock:
            return self._calib_active

    def take_calibrate_request(self):
        # 메인 루프용: 재기 시작 요청이 있으면 True를 한 번 돌려줌 (재는 중 또 받으면 처음부터 다시)
        with self._calib_lock:
            request, self._calib_request = self._calib_request, False
            return request

    def finish_calibrate(self):
        # 메인 루프용: 재기가 끝났을 때(저장 또는 실패) 부름. 그사이 새 요청이 왔으면 계속 재는 중으로 둠
        with self._calib_lock:
            if self._calib_request:
                return
            if self._calib_active:
                self._calib_active = False
                self._calib_done = True

    def take_done_reply(self):
        # 송신 스레드용: 재기가 끝났으면 현재 설정 답(§6.3 형식)을 한 번 돌려줌
        with self._calib_lock:
            done, self._calib_done = self._calib_done, False
        return self._reply() if done else None

    def _reply(self):
        data = {**self._values, "tracking_enabled": self.tracking_enabled, "root_calibrate": self.root_calibrate}
        return json.dumps({"to": SIG_CONTROLLER, "from": SIG_BODY, "type": "config.get", "data": data},
                          ensure_ascii=False)

    def handle(self, message):
        # 받은 JSON(dict)이 41의 config.get·config.set이면 답할 문자열, 아니면 None (§6.1)
        if message.get("from") != SIG_CONTROLLER or message.get("type") not in ("config.get", "config.set"):
            return None
        if message["type"] == "config.set":
            self._apply(message.get("data"))
        return self._reply()

    def _apply(self, data):
        # 잘못된 키만 빼고 나머지는 적용 (§6.4, §6.5)
        if not isinstance(data, dict):
            return
        changes = {}
        for key, value in data.items():
            if key not in VALIDATORS:
                continue
            if not VALIDATORS[key](value):
                log("warn", f"[설정] {key} 값이 잘못됨")
                continue
            if key == "tracking_enabled":
                if value:
                    self._tracking.set()
                else:
                    self._tracking.clear()
            elif key == "root_calibrate":
                if value:   # false는 무시 (§6.8)
                    with self._calib_lock:
                        self._calib_request = True
                        self._calib_active = True
                        self._calib_done = False
            elif self._values[key] != value:
                changes[key] = value
        if not changes:
            return
        try:
            self._save(changes)
        except (OSError, ValueError) as e:
            log("error", f"[설정] 설정 저장 실패: {type(e).__name__}")
            # 연결 시간·서버 대기 값만 이번 실행에 적용. 카메라 값은 저장되지 않았으니 답에도 원래 값
            self._values.update({k: v for k, v in changes.items() if k in LIVE_KEYS})
            return
        self._values.update(changes)
        if any(k not in LIVE_KEYS for k in changes):
            log("warn", "[설정] 카메라 설정 저장됨. 트래커를 다시 켜면 적용")

    def _save(self, changes):
        # 파일을 다시 읽어 다른 키(server_url 등)는 그대로 두고 바뀐 키만 고친다.
        # 임시 파일에 쓴 뒤 바꿔치기해 도중에 꺼져도 원래 파일이 깨지지 않게 함
        saved = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}
        if not isinstance(saved, dict):
            raise ValueError("config 파일이 객체가 아님")
        for key, value in changes.items():
            if value is None:
                saved.pop(key, None)    # null = 키 삭제 (카메라 기본 해상도)
            else:
                saved[key] = value
        temp = self._path.with_name(self._path.name + ".tmp")
        temp.write_text(json.dumps(saved, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
        os.replace(temp, self._path)
