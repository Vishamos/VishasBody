"""명세 01 §1.5: 송신 직전 포즈 월드·루트 스무딩(BodySmoother)."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from smoothing import BODY_BETA, BODY_MIN_CUTOFF, BodySmoother, WorldPoint  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
