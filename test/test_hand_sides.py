"""좌우 판정 연속성 테스트 (명세 01 §1.3). 직전 손 이어 받기, 거리 경계, 10프레임 불일치, 이어 받은 쪽 피하기."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from hand_math import SIDE_MISMATCH_LIMIT, assign_sides_continuous  # noqa: E402

W, H = 1000, 500


def pt(x, y, vis=1.0):
    return SimpleNamespace(x=x, y=y, visibility=vis)


def make_pose(lw=(0.3, 0.5), rw=(0.7, 0.5), sh_l=(0.4, 0.3), sh_r=(0.6, 0.3)):
    pts = [pt(0, 0) for _ in range(33)]       # 기본 어깨너비 200px, 한계 100px = x 0.1
    pts[11], pts[12] = pt(*sh_l), pt(*sh_r)
    pts[15], pts[16] = pt(*lw), pt(*rw)
    return pts


def make_result(*wrists, labels=None):
    lms = [[pt(x, y)] + [pt(0, 0) for _ in range(20)] for x, y in wrists]
    labels = labels or ["Left"] * len(wrists)
    return SimpleNamespace(hand_landmarks=lms, handedness=[[SimpleNamespace(category_name=n)] for n in labels])


def sides(result, pose, prev, mismatch=0):
    return assign_sides_continuous(result, pose, W, H, prev, mismatch)


SWAPPED = make_pose(lw=(0.9, 0.5), rw=(0.4, 0.5))     # (0.4, 0.5) 근처 손을 포즈는 오른손(False)으로 판정


class SideContinuityTest(unittest.TestCase):
    def test_keeps_side_when_pose_wrists_swapped(self):
        # 교차로 포즈 손목이 뒤바뀌어도 직전 왼손 근처 손은 왼손
        prev = {True: (0.3, 0.5), False: (0.7, 0.5)}
        s, mm, counts = sides(make_result((0.31, 0.5)), make_pose(lw=(0.7, 0.5), rw=(0.3, 0.5)), prev)
        self.assertEqual((s, mm, counts), ([True], 1, (1, 0)))

    def test_distance_boundary(self):
        prev = {True: (0.3, 0.5)}
        self.assertEqual(sides(make_result((0.3999, 0.5)), SWAPPED, prev)[0], [True])    # 99.9px 이어 받음
        self.assertEqual(sides(make_result((0.4001, 0.5)), SWAPPED, prev), ([False], 0, (0, 0)))   # 100.1px 포즈 판정

    def test_same_as_pose_counts_zero(self):
        prev = {True: (0.3, 0.5)}
        self.assertEqual(sides(make_result((0.3, 0.5)), make_pose(), prev, mismatch=4), ([True], 0, (0, 0)))

    def test_revert_after_limit(self):
        prev = {True: (0.4, 0.5)}
        result = make_result((0.4, 0.5))
        mm = 0
        for i in range(SIDE_MISMATCH_LIMIT):           # 불일치 10프레임: 계속 유지
            s, mm, counts = sides(result, SWAPPED, prev, mm)
            self.assertEqual((s, mm, counts), ([True], i + 1, (1, 0)))
        s, mm, counts = sides(result, SWAPPED, prev, mm)   # 11번째: 포즈로 되돌리고 카운트 0
        self.assertEqual((s, mm, counts), ([False], 0, (0, 1)))
        self.assertEqual(sides(result, SWAPPED, prev, mm)[1:], (1, (1, 0)))   # 다시 처음부터 셈

    def test_one_continued_other_avoids_taken_side(self):
        # 직전 왼손만 있음: 손A는 이어 받아 왼손, 손B는 포즈로는 왼손이지만 이미 이어 받은 쪽이라 오른손
        prev = {True: (0.3, 0.5)}
        pose = make_pose(lw=(0.7, 0.5), rw=(0.3, 0.5))
        self.assertEqual(sides(make_result((0.3, 0.5), (0.8, 0.5)), pose, prev), ([True, False], 1, (1, 0)))

    def test_two_hands_smaller_sum_pair(self):
        wide = dict(sh_l=(0.2, 0.3), sh_r=(0.8, 0.3))      # 어깨너비 600px, 한계 300px
        prev = {True: (0.4, 0.5), False: (0.6, 0.5)}
        pose = make_pose(lw=(0.9, 0.5), rw=(0.1, 0.5), **wide)   # 포즈 판정은 [False, True]
        s, _, counts = sides(make_result((0.45, 0.5), (0.55, 0.5)), pose, prev)
        self.assertEqual((s, counts), ([True, False], (1, 0)))

    def test_no_prev_follows_pose(self):
        self.assertEqual(sides(make_result((0.4, 0.5)), SWAPPED, {}, mismatch=5), ([False], 0, (0, 0)))
        self.assertEqual(sides(make_result((0.4, 0.5)), SWAPPED, None, mismatch=5), ([False], 0, (0, 0)))

    def test_no_pose_uses_label_and_resets(self):
        prev = {True: (0.4, 0.5)}
        s, mm, counts = sides(make_result((0.4, 0.5), labels=["Right"]), None, prev, mismatch=5)
        self.assertEqual((s, mm, counts), ([True], 0, (0, 0)))     # 모델 라벨 "Right" -> 왼손
        self.assertEqual(sides(make_result((0.4, 0.5), labels=["Left"]), None, prev, 5), ([False], 0, (0, 0)))

    def test_no_hands(self):
        self.assertEqual(sides(make_result(), make_pose(), {True: (0.3, 0.5)}, 3), ([], 0, (0, 0)))

    def test_stats_summary(self):
        from stats import TrackingStats
        st = TrackingStats()
        st.add_side(1, 0)
        st.add_side(2, 1)
        st.frames = 1
        self.assertIn("좌우 연속성 유지 3회(포즈 판정과 달랐던 손 결과 프레임), 포즈로 되돌림 1회", st.summary())


if __name__ == "__main__":
    unittest.main()
