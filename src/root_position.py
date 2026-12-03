"""카메라 기준 골반 중심 위치(루트 위치) 추정. 기준: 명세 01 §5.

월드 좌표(골반 원점, 미터)를 t만큼 옮겨 카메라로 투영했을 때 화면 좌표와 맞도록 t를 최소제곱으로 구한다.
MediaPipe 월드 좌표 축은 카메라와 나란하므로(x 오른쪽, y 아래, z 카메라에서 멀어짐) 모르는 값은 t뿐이다.
점 15개 이하, 미지수 3개라 표준 라이브러리로 충분하다(body_packet.py와 같이 테스트를 어느 PC에서나 돌리기 위해).
"""
import math

DEFAULT_FOV_DEG = 72.0     # 실행 PC 웹캠 RPC-20F 스펙 화각(대각선으로 해석, 명세 01 §5.3)
# 몸통 점만 쓴다: 얼굴 0~12(어깨 11·12 포함), 골반 23·24 (§5.1)
# 팔(13~22)은 카메라 쪽으로 뻗을 때 깊이 추정이 틀려 위치를 끌고 가고(실측 1.4m에서 최대 0.4m), 다리는 앉으면 추측값
ROOT_POINTS = (*range(13), 23, 24)
VIS_THRESHOLD = 0.5
MIN_POINTS = 4


def focal_px(width, height, fov_deg):
    """대각선 화각(도) -> 초점거리(픽셀)."""
    return (math.hypot(width, height) / 2) / math.tan(math.radians(fov_deg) / 2)


def _det3(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
            - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def estimate_root(pose_pts, pose_world, width, height, focal):
    """(tx, ty, tz) 미터, MediaPipe 카메라 축. 계산할 수 없으면 None (§5.2).

    pose_pts: pose_landmarks[0] (화면 좌표 0~1, visibility)
    pose_world: pose_world_landmarks[0] (미터, 골반 원점)
    """
    if not pose_pts or not pose_world:
        return None
    cx, cy = width / 2, height / 2
    m = [[0.0] * 3 for _ in range(3)]   # 정규방정식 A^T A
    b = [0.0] * 3                       # A^T y
    count = 0
    for i in ROOT_POINTS:
        if pose_pts[i].visibility < VIS_THRESHOLD:
            continue
        count += 1
        du = pose_pts[i].x * width - cx
        dv = pose_pts[i].y * height - cy
        w = pose_world[i]
        # f·tx − du·tz = du·Z − f·X,  f·ty − dv·tz = dv·Z − f·Y
        for row, rhs in (((focal, 0.0, -du), du * w.z - focal * w.x),
                         ((0.0, focal, -dv), dv * w.z - focal * w.y)):
            for r in range(3):
                b[r] += row[r] * rhs
                for c in range(3):
                    m[r][c] += row[r] * row[c]
    if count < MIN_POINTS:
        return None

    det = _det3(m)
    if abs(det) < 1e-12:
        return None
    t = []
    for k in range(3):   # 크라메르 공식
        mk = [[b[r] if c == k else m[r][c] for c in range(3)] for r in range(3)]
        t.append(_det3(mk) / det)
    if t[2] <= 0:        # 카메라 뒤
        return None
    return tuple(t)


PELVIS = (23, 24)
CALIBRATE_SEC = 3.0         # 기준 자세를 재는 시간 (§5.10)
CALIBRATE_TIMEOUT_SEC = 10.0   # 이 안에 못 채우면 그만둠 (§5.10a)
MAX_FRAME_DT = 0.25         # 프레임 간격이 이보다 길면(추론 멈춤 등) 잰 시간에 이만큼만 더함


def _shoulder_mid(pose_world):
    a, b = pose_world[11], pose_world[12]
    return ((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2)


def _median(values):
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def outside_seat(distance, radius):
    """자리 거르기 판정 (§5.11): 거리가 반지름을 **넘으면** True. 반지름 0은 끔, 거리 None(기준 자리·루트 없음)은 거르지 않음."""
    return distance is not None and radius > 0 and distance > radius


def _root_from(t, pelvis_seen, shoulder, offset):
    # 골반이 보이면 t 그대로 (§5.9), 앉은 자세면 어깨 중점 - 기준 오프셋 (§5.8). 오프셋이 없으면 t (§5.10b)
    if pelvis_seen or offset is None:
        return t
    sx, sy, sz = shoulder
    return (t[0] + sx - offset[0], t[1] + sy - offset[1], t[2] + sz - offset[2])


class RootTracker:
    """루트 위치. 골반이 보이면 5.1의 t, 앉은 자세면 어깨 중점 - 기준 오프셋 (§5.8∼5.10).

    기준 오프셋 = 골반→어깨 중점 월드 벡터의 3초 중앙값. 저장하지 않는다.
    start_calibration()을 부르면 다시 잰다(컨트롤러 요청 6.8이 쓸 진입점).
    log: log(level, message) 함수 (controller.log. 순환 import를 피하려 받아서 씀)
    """

    def __init__(self, log):
        self._log = log
        self.offset = None          # 기준 오프셋 (x, y, z), 한 번도 못 정했으면 None (§5.10b)
        self.seat = None            # 기준 자리 (x, z), 한 번도 못 정했으면 None (§5.11a, §5.11b)
        self.calibrating = False
        self.start_calibration()

    def start_calibration(self):
        """재기를 (처음부터 다시) 시작한다. 시계는 다음 update 호출에서 시작."""
        self.calibrating = True
        self._started = None
        self._last = None
        self._valid_sec = 0.0
        self._samples = ([], [], [])
        self._seat_samples = []     # (t, 골반 둘 다 보임)을 샘플마다 남김. 새 오프셋은 끝나야 알아 그때 루트를 계산 (§5.11a)
        self._log("info", "[루트] 기준 자세 재는 중 (3초 바르게 앉기)")

    def update(self, pose_pts, pose_world, width, height, focal, now):
        """루트 (tx, ty, tz) 또는 None. now: 초(time.perf_counter)."""
        t = estimate_root(pose_pts, pose_world, width, height, focal)
        pelvis_seen = t is not None and all(pose_pts[i].visibility >= VIS_THRESHOLD for i in PELVIS)
        if self.calibrating:
            self._calibrate(t, pelvis_seen, pose_world, now)
        if t is None:
            return None
        return _root_from(t, pelvis_seen, _shoulder_mid(pose_world), self.offset)

    def seat_distance(self, root):
        """루트와 기준 자리의 바닥 평면 거리(m). 기준 자리가 없거나 루트가 없으면 None이라 거르지 않음 (§5.11, §5.11b)."""
        if self.seat is None or root is None:
            return None
        return math.hypot(root[0] - self.seat[0], root[2] - self.seat[1])

    def _calibrate(self, t, pelvis_seen, pose_world, now):
        if self._started is None:
            self._started = now
        dt = 0.0 if self._last is None else min(now - self._last, MAX_FRAME_DT)
        self._last = now
        if t is not None:       # 포즈가 잡힌 프레임만 셈 (§5.10a)
            self._valid_sec += dt
            shoulder = _shoulder_mid(pose_world)
            for lst, v in zip(self._samples, shoulder):
                lst.append(v)
            self._seat_samples.append((t, pelvis_seen, shoulder))
        if self._valid_sec >= CALIBRATE_SEC:
            self.offset = tuple(_median(lst) for lst in self._samples)
            roots = [_root_from(s_t, seen, shoulder, self.offset) for s_t, seen, shoulder in self._seat_samples]
            self.seat = (_median([r[0] for r in roots]), _median([r[2] for r in roots]))
            self.calibrating = False
            # 자리는 화면 패널과 같은 Unity 부호(−x, −z)로 적어 패널 값과 바로 비교 (§5.11d)
            self._log("info", "[루트] 기준 자세 저장 (골반→어깨 x, y, z "
                              f"{self.offset[0]:.3f}, {self.offset[1]:.3f}, {self.offset[2]:.3f} m, "
                              f"자리 x, z {0.0 - self.seat[0]:.3f}, {0.0 - self.seat[1]:.3f} m)")
        elif now - self._started >= CALIBRATE_TIMEOUT_SEC:
            self.calibrating = False
            self._log("warn", "[루트] 기준 자세를 재지 못함(포즈 부족). 이전 값 유지")
