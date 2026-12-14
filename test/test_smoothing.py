"""명세 01 §1.5: 송신 직전 포즈 월드·루트 스무딩(BodySmoother)."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from smoothing import (BODY_BETA, BODY_MIN_CUTOFF, ROOT_Z_BETA, WRIST_LOW_BETA, BodySmoother, OneEuro,  # noqa: E402
                       WorldPoint, pose_beta, wrist_beta)

FPS = 60.0


def pose(offset=0.0, vis=0.9):
    return [WorldPoint(i * 0.01 + offset, -i * 0.01, 0.1, vis) for i in range(33)]


class BodySmootherTest(unittest.TestCase):
    def test_settings_from_spec(self):
        self.assertEqual((BODY_MIN_CUTOFF, BODY_BETA), (0.1, 25.0))

    def test_first_frame_passes_through_and_keeps_visibility(self):
        s = BodySmoother()
        p, r = s(0.0, pose(vis=0.42), (0.1, -0.2, 1.0))
        self.assertEqual(len(p), 33)
        self.assertAlmostEqual(p[5].x, 0.05)
        self.assertEqual(p[5].visibility, 0.42)
        self.assertEqual(r, (0.1, -0.2, 1.0))

    def test_still_jitter_is_reduced(self):
        rng = np.random.default_rng(1)
        s = BodySmoother()
        raw, out = [], []
        for k in range(300):
            root = (0.0, 0.0, 1.0 + rng.normal(0, 0.004))
            _, r = s(k / FPS, None, root)
            raw.append(root[2])
            out.append(r[2])
        self.assertLess(np.std(np.diff(out[30:])), np.std(np.diff(raw[30:])) * 0.5)

    def test_moving_signal_follows_with_small_lag(self):
        s = BodySmoother()
        speed = 0.2      # m/s, 보통 손짓
        for k in range(180):
            _, r = s(k / FPS, None, (speed * k / FPS, 0.0, 1.0))
        lag_ms = (speed * 179 / FPS - r[0]) / speed * 1000
        self.assertLess(lag_ms, 40)      # 시뮬레이션 31ms

    def test_missing_input_resets_that_filter(self):
        s = BodySmoother()
        s(0.0, pose(), (0.0, 0.0, 1.0))
        p, r = s(1 / FPS, None, None)
        self.assertIsNone(p)
        self.assertIsNone(r)
        p, r = s(2 / FPS, pose(offset=0.5), (0.3, 0.0, 1.0))   # 다시 잡히면 예전 위치에서 끌려오지 않음
        self.assertAlmostEqual(p[0].x, 0.5)
        self.assertEqual(r, (0.3, 0.0, 1.0))

    def test_reset(self):
        s = BodySmoother()
        s(0.0, pose(), (0.0, 0.0, 1.0))
        s.reset()
        _, r = s(1 / FPS, None, (0.5, 0.0, 1.0))
        self.assertEqual(r, (0.5, 0.0, 1.0))


class RootZBetaTest(unittest.TestCase):
    """명세 01 §1.15: 루트 z만 beta 5, x·y는 beta 25 그대로."""

    def test_z_beta_setting(self):
        self.assertEqual(ROOT_Z_BETA, 5.0)

    def test_z_lags_more_than_x_on_same_motion(self):
        s = BodySmoother()
        speed = 0.2
        for k in range(180):
            v = speed * k / FPS
            _, r = s(k / FPS, None, (v, 0.0, v))
        self.assertGreater(v - r[2], (v - r[0]) * 2)

    def test_xy_same_as_beta_25(self):
        s = BodySmoother()
        ref = OneEuro(BODY_MIN_CUTOFF, BODY_BETA)
        for k in range(180):
            root = (0.2 * k / FPS, -0.1 * k / FPS, 1.0 + 0.003 * (-1) ** k)
            _, r = s(k / FPS, None, root)
            e = ref(k / FPS, np.array(root))
            self.assertAlmostEqual(r[0], e[0], places=12)
            self.assertAlmostEqual(r[1], e[1], places=12)


class WristVisibilityBetaTest(unittest.TestCase):
    """명세 01 §1.16: 손목 visibility ≤0.5는 손목·손끝 beta 10, ≥0.8은 25, 사이는 선형. 다른 점은 25."""

    def test_low_beta_setting(self):
        self.assertEqual(WRIST_LOW_BETA, 10.0)

    def test_ramp(self):
        self.assertEqual(wrist_beta(0.2), WRIST_LOW_BETA)
        self.assertEqual(wrist_beta(0.5), WRIST_LOW_BETA)
        self.assertAlmostEqual(wrist_beta(0.65), (WRIST_LOW_BETA + BODY_BETA) / 2)
        self.assertEqual(wrist_beta(0.8), BODY_BETA)
        self.assertEqual(wrist_beta(1.0), BODY_BETA)
        self.assertEqual(wrist_beta(float("nan")), BODY_BETA)
        self.assertEqual(wrist_beta(None), BODY_BETA)

    def test_points_per_side(self):
        p = pose()
        p[15] = p[15]._replace(visibility=0.3)    # 왼 손목만 안 보임
        b = pose_beta(p)[:, 0]
        for i in (15, 17, 19, 21):
            self.assertEqual(b[i], WRIST_LOW_BETA)
        for i in (16, 18, 20, 22, 13, 14, 11, 0):
            self.assertEqual(b[i], BODY_BETA)

    def test_low_visibility_wrist_jitters_less(self):
        """같은 떨림 입력에서 안 보이는 손목은 덜 흔들리고, 팔꿈치는 그대로."""
        res = {}
        for vis in (0.3, 0.9):
            s = BodySmoother()
            out = []
            for k in range(120):
                p = pose(0.003 * (-1) ** k, vis)
                sp, _ = s(k / FPS, p, None)
                out.append((sp[15].x, sp[13].x))
            res[vis] = np.abs(np.diff(np.array(out[60:]), axis=0)).mean(axis=0)   # 프레임 사이 변화(느린 수렴은 빼고 빠른 떨림만)
        self.assertLess(res[0.3][0], res[0.9][0] * 0.7)
        self.assertAlmostEqual(res[0.3][1], res[0.9][1], places=12)


if __name__ == "__main__":
    unittest.main()
