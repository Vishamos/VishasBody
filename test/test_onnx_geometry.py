"""ONNX 트래커의 좌표 계산 테스트 (모델 없이). 기대값은 MediaPipe 그래프 설정과 모델 출력 크기에서 가져온다."""
import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from onnx_trackers import (HAND_ANCHOR_STRIDES, HAND_DETECT_SIZE, POSE_ANCHOR_STRIDES,  # noqa: E402
                           POSE_DETECT_SIZE, OneEuro, crop, hand_rect_from_landmarks, rect_from_points,
                           rect_iou, roi_points, same_hand, ssd_anchors, transform_rect, weighted_nms)


class AnchorTest(unittest.TestCase):
    def test_counts_match_model_outputs(self):
        # 검출 모델 출력: 포즈 (1, 2254, 12), 손 (1, 2016, 18)
        self.assertEqual(len(ssd_anchors(POSE_DETECT_SIZE, POSE_ANCHOR_STRIDES)), 2254)
        self.assertEqual(len(ssd_anchors(HAND_DETECT_SIZE, HAND_ANCHOR_STRIDES)), 2016)

    def test_first_anchors(self):
        a = ssd_anchors(POSE_DETECT_SIZE, POSE_ANCHOR_STRIDES)
        np.testing.assert_allclose(a[0], [0.5 / 28, 0.5 / 28])      # 첫 칸, 앵커 2개가 같은 중심
        np.testing.assert_allclose(a[1], a[0])
        np.testing.assert_allclose(a[2], [1.5 / 28, 0.5 / 28])
        np.testing.assert_allclose(a[-1], [6.5 / 7, 6.5 / 7])


class RectTest(unittest.TestCase):
    def test_upright_points_have_no_rotation(self):
        # 크기 기준점이 중심 바로 위면 회전 0, 한 변 = 2 x 거리 x 배율
        cx, cy, w, h, rot = rect_from_points((100, 200), (100, 150), 1.25)
        self.assertEqual((cx, cy), (100, 200))
        self.assertAlmostEqual(w, 125)
        self.assertAlmostEqual(rot, 0)

    def test_right_pointing_is_plus_90(self):
        *_, rot = rect_from_points((0, 0), (10, 0), 1.0)
        self.assertAlmostEqual(rot, math.pi / 2)

    def test_roi_points_corners_and_rotation(self):
        rect = (50, 40, 20, 20, math.pi / 2)
        pts = roi_points(rect, np.array([[0.5, 0.5], [0.5, 0.0]]))
        np.testing.assert_allclose(pts[0], [50, 40])
        np.testing.assert_allclose(pts[1], [60, 40], atol=1e-9)   # 영역의 위쪽이 이미지 오른쪽을 향함

    def test_transform_shift_follows_rotation(self):
        # 회전 0: shift_y는 아래로(음수면 위로) h 비율만큼, 그다음 긴 변 정사각 + 배율
        cx, cy, w, h, _ = transform_rect((100, 100, 20, 10, 0.0), scale=2.0, shift_y=-0.5)
        self.assertAlmostEqual(cy, 95)
        self.assertEqual((w, h), (40, 40))
        cx, cy, *_ = transform_rect((100, 100, 20, 10, math.pi / 2), scale=1.0, shift_y=-0.5)
        self.assertAlmostEqual(cx, 105)   # 90도 회전이면 위쪽 = 이미지 오른쪽
        self.assertAlmostEqual(cy, 100)

    def test_crop_then_project_round_trip(self):
        # 크롭한 패치의 한 픽셀 위치를 roi_points로 되돌리면 원본의 같은 점이 나와야 함
        img = np.zeros((120, 160, 3), np.uint8)
        img[30, 90] = 255
        rect = (80, 40, 64, 64, 0.3)
        patch = crop(img, rect, 64, 0)[0, :, :, 0]
        r, c = np.unravel_index(np.argmax(patch), patch.shape)
        back = roi_points(rect, np.array([[(c + 0.5) / 64, (r + 0.5) / 64]]))[0]
        self.assertLess(np.hypot(back[0] - 90, back[1] - 30), 1.5)

    def test_hand_rect_upright_hand(self):
        # 손목 아래, 손가락 위로 곧게 선 손: 회전 0, 중심은 뿌리점들의 외접 사각형 중심
        pix = np.zeros((21, 2))
        pix[0] = (100, 200)
        for i, x in zip((1, 5, 9, 13, 17), (70, 85, 100, 115, 130)):
            for k in range(4):
                pix[i + k] = (x, 170 - 15 * k)
        cx, cy, w, h, rot = hand_rect_from_landmarks(pix)
        self.assertAlmostEqual(rot, 0, places=6)
        self.assertAlmostEqual(cx, 100)
        self.assertAlmostEqual(w, 60)

    def test_rect_iou(self):
        self.assertAlmostEqual(rect_iou((0, 0, 10, 10, 0), (0, 0, 10, 10, 1.0)), 1.0)   # 회전 무시
        self.assertAlmostEqual(rect_iou((0, 0, 10, 10, 0), (5, 0, 10, 10, 0)), 50 / 150)
        self.assertEqual(rect_iou((0, 0, 10, 10, 0), (20, 0, 10, 10, 0)), 0.0)


def upright_hand(wrist_x, wrist_y=200.0, flip=False):
    # 손목 아래, 손가락 위로 선 손 (손바닥 길이 = 손목~9번 = 30 + 15 = 45px). flip이면 엄지가 반대쪽
    pix = np.zeros((21, 2))
    pix[0] = (wrist_x, wrist_y)
    xs = (-30, -15, 0, 15, 30)
    for i, dx in zip((1, 5, 9, 13, 17), xs[::-1] if flip else xs):
        for k in range(4):
            pix[i + k] = (wrist_x + dx, wrist_y - 30 - 15 * k)
    return pix


class SameHandTest(unittest.TestCase):
    def test_two_tracks_on_one_hand(self):
        a = upright_hand(100)
        self.assertTrue(same_hand(a, a + 3.0))                 # 몇 px 차이 = 같은 손

    def test_overlapping_different_hands(self):
        # 손바닥 반쯤 겹친 두 손 (손목 20px 차이, 엄지 방향 반대): 다른 손
        self.assertFalse(same_hand(upright_hand(100), upright_hand(120, flip=True)))
        self.assertFalse(same_hand(upright_hand(100), upright_hand(300)))

    def test_boxes_overlap_but_points_apart(self):
        # 팔짱처럼 외접 박스 IoU는 0.33으로 겹치지만 점이 하나도 일치하지 않는 서로 다른 손
        self.assertFalse(same_hand(upright_hand(100), upright_hand(130)))

    def test_matched_point_count_boundary(self):
        # 기준 거리 45 × 0.2 = 9px. 21점 중 n점만 일치, 나머지는 30px 어긋남 (박스 IoU는 충분히 큼)
        a = upright_hand(100)
        for n, expected in ((10, True), (9, False)):
            b = a.copy()
            b[n:, 0] += 30.0
            self.assertEqual(same_hand(a, b), expected, n)
        b = a + 9.0                                            # 거리 12.7px > 9px: 점별 거리는 미만이어야 일치
        self.assertFalse(same_hand(a, b))
        self.assertTrue(same_hand(a, a + 6.0))                 # 거리 8.5px < 9px

    def test_box_iou_boundary(self):
        # 점 5, 17로 기준 거리 14.1(허용 2.83px). 점 20만 b에서 멀리 보내 b 박스 폭을 늘린다 (20점 일치)
        a = np.zeros((21, 2))
        a[5] = (10, 0)
        a[17] = (0, 10)
        a[20] = (10, 10)
        for width, expected in ((45.0, True), (50.0, False), (55.0, False)):   # IoU 0.22 / 0.2(경계, 초과 아님) / 0.18
            b = a.copy()
            b[20] = (width, 10)
            self.assertEqual(same_hand(a, b), expected, width)


class NmsTest(unittest.TestCase):
    def test_weighted_merge_and_separate(self):
        boxes = np.array([[0, 0, 10, 10], [1, 0, 11, 10], [50, 50, 60, 60]], float)
        scores = np.array([0.9, 0.6, 0.8])
        kps = np.array([[[0, 0]], [[10, 0]], [[50, 50]]], float)
        out = weighted_nms(boxes, scores, kps)
        self.assertEqual(len(out), 2)
        score, box, kp = out[0]
        self.assertEqual(score, 0.9)                        # 점수는 가장 높은 것
        self.assertAlmostEqual(box[0], 0.6 / 1.5)           # 좌표는 점수 가중 평균
        self.assertAlmostEqual(kp[0, 0], 6 / 1.5)
        self.assertEqual(out[1][0], 0.8)


class OneEuroTest(unittest.TestCase):
    def test_constant_signal_unchanged_and_step_lags(self):
        f = OneEuro(0.05, 80.0)
        for k in range(5):
            np.testing.assert_allclose(f(k / 30, np.array([1.0])), [1.0])
        y = f(5 / 30, np.array([2.0]))[0]
        self.assertGreater(y, 1.0)      # 따라가되
        self.assertLess(y, 2.0)         # 한 번에 다 가지는 않음


if __name__ == "__main__":
    unittest.main()
