"""OneEuro 스무딩. ONNX 백엔드의 전후 처리(onnx_trackers)와 송신 직전 몸 스무딩(명세 01 §1.5)이 함께 쓴다.

onnxruntime을 import하지 않아 MediaPipe 백엔드에서도 쓸 수 있다.
"""
from collections import namedtuple

import numpy as np

BODY_MIN_CUTOFF = 0.1      # 명세 01 §1.5 (Track-2 시뮬레이션, 2026-12-03)
BODY_BETA = 25.0
ROOT_Z_BETA = 5.0          # 명세 01 §1.15: 루트 떨림은 거의 z에서 나와 z만 더 세게 거른다 (x·y는 BODY_BETA)
# 명세 01 §1.16: 손목 visibility가 낮을수록 그 팔의 손목·손끝 점만 더 세게 거른다
WRIST_LOW_BETA = 10.0      # visibility ≤ WRIST_VIS_LOW일 때 beta(5는 팔 들어 올릴 때 늦어 10으로). WRIST_VIS_HIGH 이상은 BODY_BETA, 사이는 선형
WRIST_VIS_LOW = 0.5
WRIST_VIS_HIGH = 0.8
WRIST_POINTS = ((15, (15, 17, 19, 21)), (16, (16, 18, 20, 22)))   # (visibility를 보는 손목, 같은 beta를 쓸 점)

# 패킷 인코딩(body_packet._pose_values)이 쓰는 속성만 가진 월드 점
WorldPoint = namedtuple("WorldPoint", "x y z visibility")


class OneEuro:
    """MediaPipe OneEuroFilter (배열 단위). value_scale은 값 크기에 맞춘 속도 정규화."""

    def __init__(self, min_cutoff, beta, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self):
        self.t = None
        self.raw = self.x = self.dx = None

    @staticmethod
    def _alpha(cutoff, freq):
        # te = 1/freq, tau = 1/(2*pi*cutoff), alpha = 1/(1 + tau/te). cutoff는 숫자나 배열
        return 1.0 / (1.0 + freq / (2 * np.pi * cutoff))

    def __call__(self, t, value, value_scale=1.0):
        if self.t is None:
            self.t, self.raw, self.x, self.dx = t, value, value, np.zeros_like(value)
            return value
        dt = t - self.t
        if dt <= 0:
            return self.x
        freq = 1.0 / dt
        dvalue = (value - self.raw) * value_scale * freq
        a_d = self._alpha(self.d_cutoff, freq)
        self.dx = a_d * dvalue + (1 - a_d) * self.dx
        cutoff = self.min_cutoff + self.beta * np.abs(self.dx)
        a = self._alpha(cutoff, freq)
        self.x = a * value + (1 - a) * self.x
        self.t, self.raw = t, value
        return self.x


def wrist_beta(visibility, body_beta=BODY_BETA):
    """손목 visibility에 따른 beta (명세 01 §1.16). 값이 없으면 body_beta."""
    if visibility is None or not np.isfinite(visibility):
        return body_beta
    k = min(1.0, max(0.0, (visibility - WRIST_VIS_LOW) / (WRIST_VIS_HIGH - WRIST_VIS_LOW)))
    return WRIST_LOW_BETA + (body_beta - WRIST_LOW_BETA) * k


def pose_beta(pose_world, body_beta=BODY_BETA):
    """포즈 월드 점마다의 beta, 모양 (점 수, 1). 손목·손끝 외의 점은 body_beta."""
    beta = np.full((len(pose_world), 1), float(body_beta))
    if len(pose_world) == 33:
        for wrist, points in WRIST_POINTS:
            beta[list(points), 0] = wrist_beta(pose_world[wrist].visibility, body_beta)
    return beta


class BodySmoother:
    """송신하는 포즈 월드 33점과 루트에 OneEuro를 한 번 더 건다 (명세 01 §1.5).

    포즈나 루트가 없는 프레임은 그쪽 필터를 비워, 다시 잡힐 때 예전 위치에서 끌려오지 않게 한다.
    """

    def __init__(self, min_cutoff=BODY_MIN_CUTOFF, beta=BODY_BETA):
        self.body_beta = beta
        self.pose = OneEuro(min_cutoff, beta)
        self.root = OneEuro(min_cutoff, np.array([beta, beta, ROOT_Z_BETA]))   # beta가 배열이면 축마다 따로 적용(브로드캐스트)

    def reset(self):
        self.pose.reset()
        self.root.reset()

    def __call__(self, t, pose_world, root):
        """t: 프레임 시각(초). pose_world: 33점(.x .y .z .visibility) 또는 None. root: (x, y, z) 또는 None.

        (스무딩한 WorldPoint 목록 또는 None, 스무딩한 (x, y, z) 또는 None)을 돌려준다.
        """
        out_pose = out_root = None
        if pose_world:
            self.pose.beta = pose_beta(pose_world, self.body_beta)
            xyz = self.pose(t, np.array([(p.x, p.y, p.z) for p in pose_world]))
            out_pose = [WorldPoint(float(a), float(b), float(c), p.visibility) for (a, b, c), p in zip(xyz, pose_world)]
        else:
            self.pose.reset()
        if root is not None:
            out_root = tuple(float(v) for v in self.root(t, np.array(root, dtype=float)))
        else:
            self.root.reset()
        return out_pose, out_root
