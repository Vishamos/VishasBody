import math
import time

JOINT_NAMES = {11: "L shoulder", 12: "R shoulder", 13: "L elbow",
               14: "R elbow", 15: "L wrist", 16: "R wrist",
               23: "L hip", 24: "R hip"}
PANEL_JOINTS = (11, 12, 13, 14, 15, 16, 23, 24)   # 가시성을 기록할 점
WRISTS = (15, 16)
# 단계별 처리 시간 (ms). hand는 pose와 동시에 돌지만 프레임이 기다리지 않음. infer는 프레임이 추론을 기다린 실제 시간
# read는 카메라 스레드의 새 프레임을 기다린 시간(해제는 카메라 스레드 쪽, 요약의 cap.read 평균), prep은 색 변환·이미지 객체 생성, frame은 read부터 draw까지 한 바퀴 전체
# (frame - read - prep - infer - draw = 송신 패킷 생성·통계 등 나머지)
TIMING_KEYS = ("read", "prep", "pose", "hand", "infer", "draw", "frame")
SLOW_FRAME_MS = 25.0   # 60 FPS 한 프레임(16.7ms)의 1.5배. 이보다 긴 바퀴를 순간 끊김으로 셈


def _ema(old, new, a=0.1):
    # 화면 표시용 평균 (최근 값에 가중치)
    return new if old == 0 else old * (1 - a) + new * a


class TrackingStats:
    """트래킹 점검용 통계: FPS, 가시성, 손목 이동량, 손 검출, 단계별 시간."""

    def __init__(self):
        self.start = time.time()
        self.frames = 0
        self.detected = 0
        self.fps = 0.0
        self._dt_ema = 0.0          # 프레임 간격(초)의 EMA
        self.vis_sum = {i: 0.0 for i in PANEL_JOINTS}
        self.move_sum = {i: 0.0 for i in WRISTS}   # 손목이 한 프레임에 움직인 거리 합 (mm)
        self.move_ema = {i: 0.0 for i in WRISTS}
        self.move_n = 0
        self.hand_found = {True: 0, False: 0}      # 손 검출된 프레임 수 (True=왼손)
        self.dropped_hands = 0                     # 오검출로 버린 손 검출 수 (명세 01 §1.7)
        self.dropped_far = 0                       # 그중 거리만 걸린 수 (Track-29 진단)
        self.dropped_dim = 0                       # 그중 가시성만 걸린 수
        self.dropped_both = 0                      # 그중 둘 다 걸린 수
        self.side_kept = 0                         # 좌우 연속성으로 포즈 판정과 달리 유지한 손 결과 수 (Track-31)
        self.side_reverted = 0                     # 불일치가 길어져 포즈 판정으로 되돌린 수
        self.saved_hands = 0                       # 거리에만 걸렸지만 연속성으로 살린 손 수 (Track-30)
        self.time_sum = {k: 0.0 for k in TIMING_KEYS}
        self.time_ema = {k: 0.0 for k in TIMING_KEYS}
        self.slow_frames = 0        # frame 시간이 SLOW_FRAME_MS를 넘은 바퀴 수
        self.max_frame_ms = 0.0
        self.skipped_frames = 0     # 처리가 늦어 메인 루프가 못 받은 카메라 프레임 수
        self.camera_frames = 0      # 카메라 스레드가 읽은 프레임 수
        self.camera_read_ms = 0.0   # 카메라 스레드의 cap.read() 평균 (MJPG 해제 포함)
        self._prev_t = time.time()
        self._pause_t = 0.0
        self.paused_sec = 0.0       # 추론 멈춤으로 쉰 시간 합
        self.seat_ignored = 0       # 자리 밖이라 빈 프레임으로 거른 수 (명세 01 §5.11d)
        self.server_waits = 0       # 서버 대기 멈춤 횟수 (명세 01 §3.8d)
        self.server_wait_sec = 0.0  # 서버 대기 멈춤 시간 합
        self._prev_wl = None
        self.first_t = self.last_t = None   # 첫·마지막 프레임 시각 (평균 FPS용)

    def pause(self):
        # 추론 멈춤 시작 (명세 01 §6.7): 멈춘 동안은 프레임으로 세지 않고 평균 FPS 구간에서도 뺌
        self._pause_t = time.time()

    def resume(self):
        now = time.time()
        self.paused_sec += now - self._pause_t
        self._prev_t = now      # 멈춘 시간이 FPS 평균에 섞이지 않게

    def begin_frame(self):
        self.frames += 1
        now = time.time()
        if self.first_t is None:
            self.first_t = now
        self.last_t = now
        dt = now - self._prev_t
        self._prev_t = now
        if dt > 0:
            # 간격의 EMA를 먼저 구하고 역수로 표시 (명세 01 §2.5). 1/dt의 EMA는 간격이 들쭉날쭉하면 크게 나옴
            self._dt_ema = _ema(self._dt_ema, dt)
            self.fps = 1.0 / self._dt_ema

    def add_time(self, key, seconds):
        ms = seconds * 1000
        self.time_sum[key] += ms
        self.time_ema[key] = _ema(self.time_ema[key], ms)
        if key == "frame" and self.frames > 1:   # 첫 바퀴는 카메라 시작·GPU 예열이 섞여 제외
            self.max_frame_ms = max(self.max_frame_ms, ms)
            if ms > SLOW_FRAME_MS:
                self.slow_frames += 1

    def add_dropped(self, far, dim, both, saved=0):
        self.dropped_far += far
        self.dropped_dim += dim
        self.dropped_both += both
        self.dropped_hands += far + dim + both
        self.saved_hands += saved

    def add_side(self, kept, reverted):
        self.side_kept += kept
        self.side_reverted += reverted

    def set_camera(self, frames, read_sec_sum):
        # 종료 때 카메라 스레드 기록을 받음 (스레드가 멈춘 뒤라 잠금 불필요)
        self.camera_frames = frames
        self.camera_read_ms = read_sec_sum * 1000 / frames if frames else 0.0

    def update(self, pose_result, hands):
        for hand in hands:
            self.hand_found[hand.is_left] += 1

        if not pose_result.pose_world_landmarks:
            self._prev_wl = None
            return

        pts = pose_result.pose_landmarks[0]
        wl = pose_result.pose_world_landmarks[0]
        self.detected += 1
        for i in PANEL_JOINTS:
            self.vis_sum[i] += pts[i].visibility

        # 손목 프레임 간 이동량 (가만히 있을 때 = 떨림)
        if self._prev_wl is not None:
            self.move_n += 1
            for i in WRISTS:
                d = math.dist((wl[i].x, wl[i].y, wl[i].z),
                              (self._prev_wl[i].x, self._prev_wl[i].y, self._prev_wl[i].z)) * 1000
                self.move_sum[i] += d
                self.move_ema[i] = _ema(self.move_ema[i], d)
        self._prev_wl = wl

    def summary(self):
        elapsed = time.time() - self.start
        # 평균 FPS는 첫 프레임~마지막 프레임 사이로 계산 (시작 준비·종료 처리 시간 제외)
        span = (self.last_t - self.first_t - self.paused_sec) if self.frames > 1 else 0.0
        fps = (self.frames - 1) / span if span > 0 else 0.0
        lines = ["", "===== 트래킹 요약 =====",
                 f"시간 {elapsed:.1f}s (프레임 구간 {span:.1f}s), 프레임 {self.frames}, 평균 FPS {fps:.1f}",
                 f"서버 대기 멈춤 {self.server_waits}회, 합계 {self.server_wait_sec:.1f}s"]
        if self.frames:
            lines.append(f"포즈 검출 {self.detected / self.frames * 100:.1f}%")
            lines.append(f"자리 밖으로 거른 프레임 {self.seat_ignored}개 ({self.seat_ignored / self.frames * 100:.1f}%)")
            lines.append(f"손 검출  왼손 {self.hand_found[True] / self.frames * 100:.1f}%, "
                         f"오른손 {self.hand_found[False] / self.frames * 100:.1f}%")
            lines.append(f"오검출로 버린 손 검출 {self.dropped_hands}개 "
                         f"(거리 {self.dropped_far}, 가시성 {self.dropped_dim}, 둘 다 {self.dropped_both}), "
                         f"연속성으로 살린 손 {self.saved_hands}개")
            lines.append(f"좌우 연속성 유지 {self.side_kept}회(포즈 판정과 달랐던 손 결과 프레임), "
                         f"포즈로 되돌림 {self.side_reverted}회")
            lines.append("평균 처리 시간  " + ", ".join(
                f"{k} {self.time_sum[k] / self.frames:.1f}ms" for k in TIMING_KEYS))
            lines.append(f"느린 프레임 ({SLOW_FRAME_MS:.0f}ms 초과) {self.slow_frames}개 "
                         f"({self.slow_frames / self.frames * 100:.1f}%), 가장 긴 프레임 {self.max_frame_ms:.1f}ms")
        if self.camera_frames:
            cam_fps = (self.camera_frames - 1) / span if span > 0 else 0.0
            lines.append(f"카메라 스레드  읽은 프레임 {self.camera_frames} (약 {cam_fps:.1f} FPS), "
                         f"cap.read 평균 {self.camera_read_ms:.1f}ms, 처리 못 하고 건너뛴 프레임 {self.skipped_frames}개")
        if self.detected:
            for i in PANEL_JOINTS:
                lines.append(f"  {JOINT_NAMES[i]:<11} 평균 가시성 {self.vis_sum[i] / self.detected:.2f}")
        if self.move_n:
            for i in WRISTS:
                lines.append(f"  {JOINT_NAMES[i]:<11} 평균 이동 {self.move_sum[i] / self.move_n:.1f} mm/frame")
        return "\n".join(lines)
