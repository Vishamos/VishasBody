"""손 오검출 버리기 테스트 (명세 01 §1.7). 거리 절반 경계, visibility 0.3 경계, 포즈 없음, 어깨너비 0."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from hand_math import filter_hands  # noqa: E402

W, H = 1000, 500


def pt(x, y, vis=1.0):
    return SimpleNamespace(x=x, y=y, visibility=vis)


def make_pose(lw=(0.3, 0.5), rw=(0.7, 0.5), lvis=1.0, rvis=1.0, sh_l=(0.4, 0.3), sh_r=(0.6, 0.3)):
    pts = [pt(0, 0) for _ in range(33)]
    pts[11], pts[12] = pt(*sh_l), pt(*sh_r)     # 어깨너비 = 0.2 * 1000 = 200px
    pts[15], pts[16] = pt(*lw, lvis), pt(*rw, rvis)
    return pts


def make_hand(is_left, x, y):
    lm = [pt(0, 0) for _ in range(21)]
    lm[0] = pt(x, y)
    return SimpleNamespace(is_left=is_left, landmarks=lm)


def filt(*args):
    # (남은 손, 버린 총수)로 줄여 돌려줌
    kept, d, _ = filter_hands(*args)
    return kept, sum(d[:3])


class FilterHandsTest(unittest.TestCase):
    def test_no_pose_keeps(self):
        hands = [make_hand(True, 0.9, 0.9)]
        self.assertEqual(filter_hands(hands, None, W, H)[:2], (hands, (0, 0, 0, 0)))

    def test_close_hand_kept(self):
        hands = [make_hand(True, 0.3, 0.5), make_hand(False, 0.7, 0.5)]
        kept, n = filt(hands, make_pose(), W, H)
        self.assertEqual((len(kept), n), (2, 0))

    def test_distance_boundary(self):
        # 어깨너비 200px, 한계 100px = x 0.1. 99.99px는 유지, 그보다 크면 버림
        kept, n = filt([make_hand(True, 0.3999, 0.5)], make_pose(), W, H)
        self.assertEqual(n, 0)
        kept, n = filt([make_hand(True, 0.4001, 0.5)], make_pose(), W, H)
        self.assertEqual((kept, n), ([], 1))

    def test_distance_uses_pixels_not_normalized(self):
        # y로 0.2 떨어짐 = 100px(유지), x로 0.2 떨어짐 = 200px(버림). 정규화 거리는 같음
        _, n = filt([make_hand(True, 0.3, 0.7)], make_pose(), W, H)
        self.assertEqual(n, 0)
        _, n = filt([make_hand(True, 0.5, 0.5)], make_pose(), W, H)
        self.assertEqual(n, 1)

    def test_visibility_boundary(self):
        hand = [make_hand(False, 0.7, 0.5)]
        self.assertEqual(filt(hand, make_pose(rvis=0.3), W, H)[1], 0)
        self.assertEqual(filt(hand, make_pose(rvis=0.29), W, H)[1], 1)

    def test_uses_paired_wrist(self):
        # 왼손은 15번 기준: 오른쪽 손목 가시성이 낮아도 왼손은 유지
        kept, n = filt([make_hand(True, 0.3, 0.5)], make_pose(rvis=0.0), W, H)
        self.assertEqual(n, 0)

    def test_only_bad_hand_dropped(self):
        hands = [make_hand(True, 0.3, 0.5), make_hand(False, 0.7, 0.5)]
        kept, n = filt(hands, make_pose(rvis=0.1), W, H)
        self.assertEqual((kept, n), ([hands[0]], 1))

    def test_zero_shoulder_width(self):
        # 어깨너비 0이면 한계 0: 손목과 정확히 겹칠 때만 유지
        pose = make_pose(sh_l=(0.5, 0.3), sh_r=(0.5, 0.3))
        self.assertEqual(filt([make_hand(True, 0.3, 0.5)], pose, W, H)[1], 0)
        self.assertEqual(filt([make_hand(True, 0.301, 0.5)], pose, W, H)[1], 1)

    def test_breakdown_by_condition(self):
        # 거리만 / 가시성만 / 둘 다가 서로 겹치지 않게 센다 (Track-29)
        far = make_hand(True, 0.5, 0.5)            # 왼손: 200px 떨어짐(15번 가시성 1.0)
        dim = make_hand(False, 0.7, 0.5)           # 오른손: 가까움, 16번 가시성 낮음
        pose = make_pose(rvis=0.1)
        self.assertEqual(filter_hands([far], pose, W, H)[:2], ([], (1, 0, 0, 0)))
        self.assertEqual(filter_hands([dim], pose, W, H)[:2], ([], (0, 1, 0, 0)))
        self.assertEqual(filter_hands([make_hand(False, 0.9, 0.5)], pose, W, H)[:2], ([], (0, 0, 1, 0)))
        self.assertEqual(filter_hands([far, dim], pose, W, H)[:2], ([], (1, 1, 0, 0)))

    def test_stats_summary_breakdown(self):
        from stats import TrackingStats
        st = TrackingStats()
        st.add_dropped(1, 2, 3)
        st.add_dropped(1, 0, 0)
        self.assertEqual(st.dropped_hands, 7)
        st.frames = 1
        self.assertIn("오검출로 버린 손 검출 7개 (거리 2, 가시성 2, 둘 다 3)", st.summary())

    def test_empty_hands(self):
        self.assertEqual(filt([], make_pose(), W, H), ([], 0))

class ContinuityTest(unittest.TestCase):
    # 연속성 예외 (Track-30): 어깨너비 200px, 한계 100px = x 0.1. 왼손 포즈 손목 (0.3, 0.5)
    def first(self, x=0.3, y=0.5, pose=None):
        # 직전 결과로 왼손 하나를 남긴다
        _, _, prev = filter_hands([make_hand(True, x, y)], pose or make_pose(), W, H)
        return prev

    def test_far_hand_saved_when_prev_close(self):
        prev = self.first(0.3, 0.5)
        far = make_hand(True, 0.5, 0.5)            # 포즈 손목에서 200px(버림 대상), 직전과도 200px -> 버림
        self.assertEqual(filter_hands([far], make_pose(), W, H, prev)[:2], ([], (1, 0, 0, 0)))
        prev = self.first(0.45, 0.5, make_pose(lw=(0.45, 0.5)))    # 직전 손목 x 0.45
        kept, d, new_prev = filter_hands([far], make_pose(), W, H, prev)  # 직전과 50px
        self.assertEqual((kept, d), ([far], (0, 0, 0, 1)))
        self.assertEqual(new_prev, {True: (0.5, 0.5)})

    def test_prev_distance_boundary(self):
        pose = make_pose(lw=(0.0, 0.5))            # 손목 0.0, 손은 멀리 (모두 포즈 손목에서 > 100px)
        prev = {True: (0.5, 0.5)}
        self.assertEqual(filter_hands([make_hand(True, 0.4001, 0.5)], pose, W, H, prev)[1], (0, 0, 0, 1))      # 99.9px
        self.assertEqual(filter_hands([make_hand(True, 0.3999, 0.5)], pose, W, H, prev)[1], (1, 0, 0, 0))

    def test_dim_has_no_exception(self):
        pose = make_pose(lw=(0.0, 0.5), lvis=0.1)
        prev = {True: (0.5, 0.5)}
        self.assertEqual(filter_hands([make_hand(True, 0.5, 0.5)], pose, W, H, prev)[:2], ([], (0, 0, 1, 0)))
        pose = make_pose(lvis=0.1)                 # 가까워도 가시성만이면 버림
        self.assertEqual(filter_hands([make_hand(True, 0.3, 0.5)], pose, W, H, {True: (0.3, 0.5)})[1], (0, 1, 0, 0))

    def test_no_prev_or_other_side_no_exception(self):
        pose = make_pose(lw=(0.0, 0.5))
        far = make_hand(True, 0.5, 0.5)
        self.assertEqual(filter_hands([far], pose, W, H, None)[1], (1, 0, 0, 0))
        self.assertEqual(filter_hands([far], pose, W, H, {})[1], (1, 0, 0, 0))
        self.assertEqual(filter_hands([far], pose, W, H, {False: (0.5, 0.5)})[1], (1, 0, 0, 0))

    def test_dropped_hand_not_prev(self):
        # 버려진 손은 prev에 남지 않아 다음 프레임에 예외 근거가 되지 않는다
        pose = make_pose(lw=(0.0, 0.5))
        far = make_hand(True, 0.5, 0.5)
        _, _, prev = filter_hands([far], pose, W, H, None)
        self.assertEqual(prev, {})
        self.assertEqual(filter_hands([far], pose, W, H, prev)[1], (1, 0, 0, 0))

    def test_chain(self):
        # 손이 포즈 손목에서 멀어진 채 프레임마다 80px씩 움직이면 계속 남는다
        pose = make_pose(lw=(0.0, 0.5))
        prev = {True: (0.3, 0.5)}
        for x in (0.38, 0.46, 0.54):
            kept, d, prev = filter_hands([make_hand(True, x, 0.5)], pose, W, H, prev)
            self.assertEqual((len(kept), d), (1, (0, 0, 0, 1)))

    def test_no_pose_frame_records_prev(self):
        hand = make_hand(True, 0.5, 0.5)
        _, d, prev = filter_hands([hand], None, W, H, None)
        self.assertEqual((d, prev), ((0, 0, 0, 0), {True: (0.5, 0.5)}))
        pose = make_pose(lw=(0.0, 0.5))
        self.assertEqual(filter_hands([make_hand(True, 0.55, 0.5)], pose, W, H, prev)[1], (0, 0, 0, 1))

    def test_stats_summary_saved(self):
        from stats import TrackingStats
        st = TrackingStats()
        st.add_dropped(1, 2, 3, 4)
        st.add_dropped(0, 0, 0, 1)
        self.assertEqual(st.dropped_hands, 6)
        st.frames = 1
        self.assertIn("오검출로 버린 손 검출 6개 (거리 1, 가시성 2, 둘 다 3), 연속성으로 살린 손 5개", st.summary())


if __name__ == "__main__":
    unittest.main()
