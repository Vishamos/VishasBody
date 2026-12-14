"""명세 01 §1.5: 송신 직전 포즈 월드·루트 스무딩(BodySmoother)."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from smoothing import BODY_BETA, BODY_MIN_CUTOFF, ROOT_Z_BETA, BodySmoother, OneEuro, WorldPoint  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
