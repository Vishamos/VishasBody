"""손 모델 위치로 포즈 손목 옮기기 테스트 (명세 01 §1.18). 라벨 쪽 손목만 이동, 배율, 놓친 뒤 0.3초 감쇠, 손 없으면 그대로."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from hand_math import SHIFT_FADE_SEC, HandState, WristShift, label_sides  # noqa: E402

W, H = 1000, 500
LEFT_ARM, RIGHT_ARM = (15, 17, 19, 21), (16, 18, 20, 22)


def pt(x, y, z=0.0, vis=1.0):
    return SimpleNamespace(x=x, y=y, z=z, visibility=vis)


def make_pose():
    # 화면 어깨너비 200px, 월드 어깨 x,y 거리 0.4m -> 배율 0.002 m/px
    pts = [pt(0.5, 0.5) for _ in range(33)]
    pts[11], pts[12] = pt(0.4, 0.3), pt(0.6, 0.3)
    pts[15], pts[16] = pt(0.3, 0.5), pt(0.7, 0.5)
    world = [pt(0.01 * i, -0.01 * i, 0.1 * i, 0.5) for i in range(33)]
    world[11], world[12] = pt(0.2, -0.3, 0.0), pt(-0.2, -0.3, 0.05)   # z는 배율에 안 들어감
    return pts, world


def hand(is_left, x, y):
    return HandState(is_left, [pt(x, y)] + [pt(0, 0) for _ in range(20)], [], None)


class WristShiftTest(unittest.TestCase):
    def setUp(self):
        self.pts, self.world = make_pose()

    def assert_moved(self, out, points, dx, dy):
        for i in points:
            self.assertAlmostEqual(out[i].x, self.world[i].x + dx, msg=i)
            self.assertAlmostEqual(out[i].y, self.world[i].y + dy, msg=i)
            self.assertEqual(out[i].z, self.world[i].z)
            self.assertEqual(out[i].visibility, self.world[i].visibility)

    def test_only_labeled_side_moves_with_scale(self):
        # 왼손 손목 화면 (0.35, 0.55): 포즈 15에서 50px, 25px -> 0.1m, 0.05m (가로세로 비 반영)
        out = WristShift()(0.0, self.pts, self.world, [hand(True, 0.35, 0.55)], W, H)
        self.assert_moved(out, LEFT_ARM, 0.1, 0.05)
        for i in set(range(33)) - set(LEFT_ARM):     # 오른팔, 팔꿈치(13·14), 나머지 그대로
            self.assertEqual((out[i].x, out[i].y, out[i].z), (self.world[i].x, self.world[i].y, self.world[i].z), i)
        self.assertEqual(self.world[15].x, 0.15)     # 입력은 바꾸지 않음

    def test_right_hand_moves_right_arm(self):
        out = WristShift()(0.0, self.pts, self.world, [hand(False, 0.6, 0.5)], W, H)
        self.assert_moved(out, RIGHT_ARM, -0.2, 0.0)
        self.assert_moved(out, LEFT_ARM, 0.0, 0.0)

    def test_fade_after_lost(self):
        shift = WristShift()
        shift(0.0, self.pts, self.world, [hand(True, 0.35, 0.55)], W, H)
        self.assert_moved(shift(SHIFT_FADE_SEC / 2, self.pts, self.world, [], W, H), LEFT_ARM, 0.05, 0.025)
        self.assert_moved(shift(SHIFT_FADE_SEC * 0.9, self.pts, self.world, [], W, H), LEFT_ARM, 0.01, 0.005)
        self.assertIs(shift(SHIFT_FADE_SEC, self.pts, self.world, [], W, H), self.world)
        self.assertIs(shift(SHIFT_FADE_SEC + 0.1, self.pts, self.world, [], W, H), self.world)

    def test_hand_back_restarts_full_shift(self):
        shift = WristShift()
        shift(0.0, self.pts, self.world, [hand(True, 0.35, 0.55)], W, H)
        shift(0.2, self.pts, self.world, [], W, H)
        out = shift(0.25, self.pts, self.world, [hand(True, 0.3, 0.6)], W, H)
        self.assert_moved(out, LEFT_ARM, 0.0, 0.1)

    def test_no_hand_or_no_pose_unchanged(self):
        shift = WristShift()
        self.assertIs(shift(0.0, self.pts, self.world, [], W, H), self.world)
        self.assertIsNone(shift(0.0, self.pts, None, [hand(True, 0.35, 0.55)], W, H))
        self.assertIs(shift(0.0, None, self.world, [hand(True, 0.35, 0.55)], W, H), self.world)


class LabelSidesTest(unittest.TestCase):
    def result(self, *labels):
        return SimpleNamespace(handedness=[[SimpleNamespace(category_name=n)] for n in labels])

    def test_labels(self):
        self.assertEqual(label_sides(self.result()), [])
        self.assertEqual(label_sides(self.result("Left")), [True])
        self.assertEqual(label_sides(self.result("Right", "Left")), [False, True])

    def test_same_labels_fall_back(self):
        self.assertIsNone(label_sides(self.result("Left", "Left")))
        self.assertIsNone(label_sides(self.result("Right", "Right")))


if __name__ == "__main__":
    unittest.main()
