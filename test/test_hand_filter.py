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


class FilterHandsTest(unittest.TestCase):
    def test_no_pose_keeps(self):
        hands = [make_hand(True, 0.9, 0.9)]
        self.assertEqual(filter_hands(hands, None, W, H), (hands, 0))

    def test_close_hand_kept(self):
        hands = [make_hand(True, 0.3, 0.5), make_hand(False, 0.7, 0.5)]
        kept, n = filter_hands(hands, make_pose(), W, H)
        self.assertEqual((len(kept), n), (2, 0))

    def test_distance_boundary(self):
        # 어깨너비 200px, 한계 100px = x 0.1. 99.99px는 유지, 그보다 크면 버림
        kept, n = filter_hands([make_hand(True, 0.3999, 0.5)], make_pose(), W, H)
        self.assertEqual(n, 0)
        kept, n = filter_hands([make_hand(True, 0.4001, 0.5)], make_pose(), W, H)
        self.assertEqual((kept, n), ([], 1))

    def test_distance_uses_pixels_not_normalized(self):
        # y로 0.2 떨어짐 = 100px(유지), x로 0.2 떨어짐 = 200px(버림). 정규화 거리는 같음
        _, n = filter_hands([make_hand(True, 0.3, 0.7)], make_pose(), W, H)
        self.assertEqual(n, 0)
        _, n = filter_hands([make_hand(True, 0.5, 0.5)], make_pose(), W, H)
        self.assertEqual(n, 1)

    def test_visibility_boundary(self):
        hand = [make_hand(False, 0.7, 0.5)]
        self.assertEqual(filter_hands(hand, make_pose(rvis=0.3), W, H)[1], 0)
        self.assertEqual(filter_hands(hand, make_pose(rvis=0.29), W, H)[1], 1)

    def test_uses_paired_wrist(self):
        # 왼손은 15번 기준: 오른쪽 손목 가시성이 낮아도 왼손은 유지
        kept, n = filter_hands([make_hand(True, 0.3, 0.5)], make_pose(rvis=0.0), W, H)
        self.assertEqual(n, 0)

    def test_only_bad_hand_dropped(self):
        hands = [make_hand(True, 0.3, 0.5), make_hand(False, 0.7, 0.5)]
        kept, n = filter_hands(hands, make_pose(rvis=0.1), W, H)
        self.assertEqual((kept, n), ([hands[0]], 1))

    def test_zero_shoulder_width(self):
        # 어깨너비 0이면 한계 0: 손목과 정확히 겹칠 때만 유지
        pose = make_pose(sh_l=(0.5, 0.3), sh_r=(0.5, 0.3))
        self.assertEqual(filter_hands([make_hand(True, 0.3, 0.5)], pose, W, H)[1], 0)
        self.assertEqual(filter_hands([make_hand(True, 0.301, 0.5)], pose, W, H)[1], 1)

    def test_empty_hands(self):
        self.assertEqual(filter_hands([], make_pose(), W, H), ([], 0))


if __name__ == "__main__":
    unittest.main()
