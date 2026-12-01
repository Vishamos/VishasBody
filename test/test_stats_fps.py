"""디버그 패널 FPS 테스트 (명세 01 §2.5): 프레임 간격 EMA의 역수."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import stats as stats_mod  # noqa: E402


def run(times):
    with mock.patch.object(stats_mod.time, "time", side_effect=[0.0, 0.0] + times):
        st = stats_mod.TrackingStats()
        for _ in times:
            st.begin_frame()
    return st


class FpsTest(unittest.TestCase):
    def test_steady(self):
        st = run([i * 0.02 for i in range(1, 30)])
        self.assertAlmostEqual(st.fps, 50.0, places=3)

    def test_uneven_not_inflated(self):
        # 간격 5ms와 75ms 교대(평균 40ms = 25 FPS). 1/dt의 EMA였다면 100 FPS 가까이 나옴
        t, times = 0.0, []
        for i in range(60):
            t += 0.005 if i % 2 else 0.075
            times.append(t)
        self.assertLess(run(times).fps, 40.0)

    def test_resume_excludes_pause(self):
        with mock.patch.object(stats_mod.time, "time",
                               side_effect=[0.0, 0.0, 0.02, 0.04, 5.0, 8.0, 8.02, 8.04]):
            st = stats_mod.TrackingStats()
            st.begin_frame(); st.begin_frame()   # 0.02, 0.04
            st.pause()                           # 5.0
            st.resume()                          # 8.0 (멈춘 3초)
            st.begin_frame(); st.begin_frame()   # 8.02, 8.04
        self.assertAlmostEqual(st.fps, 50.0, places=3)
        self.assertAlmostEqual(st.paused_sec, 3.0, places=6)


if __name__ == "__main__":
    unittest.main()
