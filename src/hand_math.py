import math
from dataclasses import dataclass

import numpy as np

from smoothing import WorldPoint

# 핸드 랜드마크 번호 (21점)
H_WRIST, H_INDEX_MCP, H_MIDDLE_MCP, H_PINKY_MCP = 0, 5, 9, 17
PALM_POINTS = (0, 5, 9, 13, 17)  # 손바닥 중심 계산용: 손목 + 손가락 뿌리 4개
MAX_WRIST_GAP = 0.5      # 손 손목-포즈 손목 화면 거리 한계 (어깨너비 배수, 명세 01 §1.7)
MIN_WRIST_VISIBILITY = 0.3   # 포즈 손목 가시성이 이보다 낮으면 오검출로 봄
SIDE_MISMATCH_LIMIT = 10     # 좌우 연속성이 포즈 판정과 이 프레임 수(손 결과 기준)를 넘게 다르면 포즈 판정으로 되돌림 (명세 01 §1.3)
SHIFT_FADE_SEC = 0.3         # 손을 놓친 뒤 옮긴 양을 0까지 줄이는 시간 (명세 01 §1.18)
ARM_POINTS = {True: (15, 17, 19, 21), False: (16, 18, 20, 22)}   # 왼/오른 포즈 손목(맨 앞)과 같은 팔 손끝


@dataclass
class HandState:
    is_left: bool            # 사람 기준 왼손이면 True
    landmarks: list          # 화면 좌표 (0~1), 21점
    world_landmarks: list    # 실제 거리 (미터, 손 중심 기준), 21점
    axes: tuple | None       # (X 옆, Y 손바닥, Z 손가락) 단위 벡터, 계산 불가면 None

    @property
    def palm_z(self):
        # 손바닥 축의 z (음수 = 카메라 쪽)
        return None if self.axes is None else float(self.axes[1][2])


def palm_axes(wrist_p, finger_p, index_p, pinky_p, is_left):
    forward = finger_p - wrist_p                   # 손목 -> 손가락 방향
    across = index_p - pinky_p                     # 새끼 -> 검지 방향 (손 폭)

    normal = np.cross(forward, across)             # 손바닥 쪽 수직 방향
    if not is_left:
        normal = -normal                           # 오른손은 부호가 반대

    if np.linalg.norm(forward) < 1e-6 or np.linalg.norm(normal) < 1e-6:
        return None
    f = forward / np.linalg.norm(forward)
    n = normal / np.linalg.norm(normal)
    s = np.cross(n, f)                             # 옆 방향 (f, n과 수직)
    return s, n, f


def assign_sides(hand_result, pose_pts):
    # 각 손이 사람 기준 왼손(True)인지 오른손(False)인지 정함
    # 포즈의 손목(15=왼, 16=오른)과 가까운 쪽으로 매칭
    hands = hand_result.hand_landmarks
    if not hands:
        return []
    if pose_pts is None:
        # 포즈가 없으면 handedness 라벨 사용
        # (반전 안 한 입력에서 라벨이 사람 기준 좌우와 같음. ONNX·MediaPipe 실측, 명세 01 §1.3)
        return [hand_result.handedness[k][0].category_name == "Left" for k in range(len(hands))]

    def d(k, pose_i):
        return math.hypot(hands[k][H_WRIST].x - pose_pts[pose_i].x,
                          hands[k][H_WRIST].y - pose_pts[pose_i].y)

    if len(hands) == 1:
        return [d(0, 15) < d(0, 16)]
    # 손 2개: 두 가지 짝 중 거리 합이 작은 쪽
    if d(0, 15) + d(1, 16) <= d(0, 16) + d(1, 15):
        return [True, False]
    return [False, True]


def assign_sides_continuous(hand_result, pose_pts, width, height, prev, mismatch):
    """좌우 연속성 (명세 01 §1.3). (손별 is_left 목록, 새 불일치 카운트, (유지 1/0, 되돌림 1/0))를 돌려줌.

    prev는 직전에 남은 손의 {is_left: 손목 (x, y)}(filter_hands가 돌려준 값), mismatch는 연속으로 포즈 판정과 달랐던 손 결과 수.
    직전 손이 없거나 포즈가 없으면 포즈 판정(없으면 모델 라벨) 그대로, 카운트 0.
    """
    pose_sides = assign_sides(hand_result, pose_pts)
    if not pose_sides or not prev or pose_pts is None:
        return pose_sides, 0, (0, 0)
    limit = math.hypot((pose_pts[11].x - pose_pts[12].x) * width,
                       (pose_pts[11].y - pose_pts[12].y) * height) * MAX_WRIST_GAP
    wrists = [hand_result.hand_landmarks[k][H_WRIST] for k in range(len(pose_sides))]

    def gap(k, side):
        # 직전 같은 쪽 손과의 픽셀 거리, 직전 손이 없거나 한계 밖이면 None
        if side not in prev:
            return None
        d = math.hypot((wrists[k].x - prev[side][0]) * width, (wrists[k].y - prev[side][1]) * height)
        return d if d <= limit else None

    taken = {}      # 손 번호 -> 이어 받은 쪽
    if len(wrists) == 2:
        # 두 손이 양쪽 직전 손에 모두 걸리면 거리 합이 작은 짝
        pairs = [(gap(0, a), gap(1, b), a, b) for a, b in ((True, False), (False, True))]
        pairs = [(d0 + d1, a, b) for d0, d1, a, b in pairs if d0 is not None and d1 is not None]
        if pairs:
            _, a, b = min(pairs)
            taken = {0: a, 1: b}
    if not taken:
        cands = sorted((d, k, s) for k in range(len(wrists)) for s in (True, False) if (d := gap(k, s)) is not None)
        for _, k, s in cands:
            if k not in taken and s not in taken.values():
                taken[k] = s
    sides = []
    for k, ps in enumerate(pose_sides):
        if k in taken:
            sides.append(taken[k])
        else:
            sides.append(not ps if ps in taken.values() else ps)    # 이어 받은 쪽은 피함
    if sides == pose_sides:
        return sides, 0, (0, 0)
    if mismatch + 1 > SIDE_MISMATCH_LIMIT:
        return pose_sides, 0, (0, 1)
    return sides, mismatch + 1, (1, 0)


def analyze_hands(hand_result, pose_pts, sides=None):
    """핸드 트래킹 결과를 좌우가 정해진 HandState 목록으로 변환. sides가 없으면 포즈로 좌우를 정함."""
    hands = []
    for k, is_left in enumerate(assign_sides(hand_result, pose_pts) if sides is None else sides):
        hw = hand_result.hand_world_landmarks[k]

        def v(i):
            return np.array([hw[i].x, hw[i].y, hw[i].z])

        axes = palm_axes(v(H_WRIST), v(H_MIDDLE_MCP), v(H_INDEX_MCP), v(H_PINKY_MCP), is_left)
        hands.append(HandState(is_left, hand_result.hand_landmarks[k], hw, axes))
    return hands


def filter_hands(hands, pose_pts, width, height, prev=None):
    """오검출 손을 버린다 (명세 01 §1.7).
    (남은 손 목록, (거리만, 가시성만, 둘 다, 연속성으로 살린 수), 새 prev)를 돌려줌.

    포즈가 없으면 버리지 않는다. 거리는 픽셀로 비교해 종횡비를 맞춘다.
    버린 수는 조건별로 겹치지 않게 센다(진단용, Track-29): 두 조건에 모두 걸리면 "둘 다"에만 센다.
    연속성 예외(Track-30): 거리에만 걸린 손도, 직전 손 결과에서 같은 쪽 손이 남았고 그 손목과 이번 손목이
    어깨너비 x MAX_WRIST_GAP 이내면 남긴다. prev는 직전에 남은 손의 {is_left: 손목 (x, y)}, 새 prev가 이번 결과.
    """
    prev = prev or {}
    if pose_pts is None:
        return hands, (0, 0, 0, 0), {h.is_left: _wrist_xy(h) for h in hands}
    shoulder = math.hypot((pose_pts[11].x - pose_pts[12].x) * width,
                          (pose_pts[11].y - pose_pts[12].y) * height)
    limit = shoulder * MAX_WRIST_GAP
    kept = []
    far_only = dim_only = both = saved = 0
    for hand in hands:
        wrist = pose_pts[15 if hand.is_left else 16]
        hx, hy = _wrist_xy(hand)
        far = math.hypot((hx - wrist.x) * width, (hy - wrist.y) * height) > limit
        dim = wrist.visibility < MIN_WRIST_VISIBILITY
        if far and dim:
            both += 1
        elif far:
            before = prev.get(hand.is_left)
            if before is not None and math.hypot((hx - before[0]) * width, (hy - before[1]) * height) <= limit:
                kept.append(hand)
                saved += 1
            else:
                far_only += 1
        elif dim:
            dim_only += 1
        else:
            kept.append(hand)
    return kept, (far_only, dim_only, both, saved), {h.is_left: _wrist_xy(h) for h in kept}


def _wrist_xy(hand):
    return hand.landmarks[H_WRIST].x, hand.landmarks[H_WRIST].y


def label_sides(hand_result):
    """손 모델 라벨로 좌우를 정함 (명세 01 §1.18, "Left" = 왼손). 손 2개가 같은 라벨이면 None (1.3 판정을 씀)."""
    sides = [h[0].category_name == "Left" for h in hand_result.handedness]
    return None if len(sides) == 2 and sides[0] == sides[1] else sides


class WristShift:
    """손 모델 손목(0번) 화면 위치로 포즈 월드 손목·같은 팔 손끝의 x, y를 옮긴다 (명세 01 §1.18).

    프레임마다 shift(t, pose_pts, pose_world, hands, width, height)로 부르고, 1.5 스무딩 전 원본 포즈 월드에 건다.
    손이 있는 쪽(hand.is_left)은 그 손목에 맞게 옮기고, 손을 놓친 쪽은 마지막으로 옮긴 양을
    SHIFT_FADE_SEC에 걸쳐 선형으로 0까지 줄인다. 손목 z와 팔꿈치는 그대로.
    """

    def __init__(self):
        self._last = {}     # is_left -> (dx, dy 미터, 마지막으로 손이 있던 시각)

    def __call__(self, t, pose_pts, pose_world, hands, width, height):
        """t: 프레임 시각(초). pose_pts: 포즈 화면 33점(0∼1), pose_world: 포즈 월드 33점, hands: HandState 목록.

        옮긴 WorldPoint 목록을 돌려준다(입력은 바꾸지 않음). 포즈가 없거나 옮길 것이 없으면 pose_world 그대로.
        """
        if not pose_world or pose_pts is None:
            return pose_world
        screen = math.hypot((pose_pts[11].x - pose_pts[12].x) * width, (pose_pts[11].y - pose_pts[12].y) * height)
        if screen > 0:
            scale = math.hypot(pose_world[11].x - pose_world[12].x, pose_world[11].y - pose_world[12].y) / screen
            for hand in hands:
                wrist = pose_pts[ARM_POINTS[hand.is_left][0]]
                hx, hy = _wrist_xy(hand)
                self._last[hand.is_left] = ((hx - wrist.x) * width * scale, (hy - wrist.y) * height * scale, t)
        shifts = {}
        for side, (dx, dy, seen) in list(self._last.items()):
            k = 1.0 - (t - seen) / SHIFT_FADE_SEC
            if k <= 0:
                del self._last[side]
            else:
                shifts[side] = (dx * min(k, 1.0), dy * min(k, 1.0))
        if not shifts:
            return pose_world
        out = [WorldPoint(p.x, p.y, p.z, p.visibility) for p in pose_world]
        for side, (dx, dy) in shifts.items():
            for i in ARM_POINTS[side]:
                p = out[i]
                out[i] = WorldPoint(p.x + dx, p.y + dy, p.z, p.visibility)
        return out
