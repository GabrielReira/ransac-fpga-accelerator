"""Testes das metricas e da fidelidade ao renderizador Python existente."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np

from compare import (ROOT, curve_metrics, fnv1a, horizontal_mask, load_fpga,
                     mask_metrics, python_reference)
from ransac import detect_lane

CONFIG = {"iterations": 1000, "threshold": 1.0, "min_inliers": 50,
          "seed": 42, "thickness": 3, "precision": "double"}


def model(x, ymin=2, ymax=6):
    return {"found": True, "poly": {"a": 0.0, "b": 0.0, "c": x},
            "y_min": ymin, "y_max": ymax}


class ComparisonTest(unittest.TestCase):
    def test_empty_and_identical_masks(self):
        empty = np.zeros((5, 5), np.uint8)
        self.assertEqual(mask_metrics(empty, empty)["iou"], 1)
        line = empty.copy(); line[:, 2] = 1
        self.assertEqual(mask_metrics(line, line)["differing_pixels"], 0)
        self.assertEqual(mask_metrics(line, line)["dice"], 1)
        self.assertEqual(mask_metrics(line, empty)["iou"], 0)

    def test_disjoint_masks(self):
        a, b = np.zeros((5, 5), np.uint8), np.zeros((5, 5), np.uint8)
        a[:, 1] = 1; b[:, 3] = 1
        self.assertEqual(mask_metrics(a, b)["iou"], 0)
        self.assertEqual(mask_metrics(a, b)["differing_pixels"], 10)
        with self.assertRaises(ValueError):
            mask_metrics(a, b[:2])

    def test_known_one_pixel_displacement(self):
        a, b = model(3), model(4)
        curve = curve_metrics(a, b)
        self.assertEqual(curve["max_error_px"], 1)
        self.assertEqual(curve["mean_error_px"], 1)
        self.assertEqual(curve["rmse_px"], 1)
        self.assertEqual(curve["common_rows"], 5)
        self.assertEqual(curve["vertical_iou"], 1)
        self.assertEqual(mask_metrics(horizontal_mask(a, 10, 10, 3),
                                      horizontal_mask(b, 10, 10, 3))["iou"], 0.5)

    def test_missing_or_disjoint_curves_have_no_measured_error(self):
        self.assertIsNone(curve_metrics({"found": False}, model(3))["max_error_px"])
        disjoint = curve_metrics(model(3, 1, 2), model(3, 4, 5))
        self.assertEqual(disjoint["common_rows"], 0)
        self.assertEqual(disjoint["vertical_iou"], 0)
        self.assertIsNone(disjoint["max_error_px"])

    def test_horizontal_mask_rounds_half_away_from_zero(self):
        positive = horizontal_mask(model(2.5), 10, 10, 1)
        self.assertEqual(int(positive[:, 3].sum()), 5)
        self.assertEqual(int(positive.sum()), 5)
        negative = horizontal_mask(model(-0.5), 10, 10, 1)
        self.assertEqual(int(negative.sum()), 0)

    def test_input_and_mask_integrity(self):
        image = np.zeros((4, 4, 3), np.uint8)
        info = dict(CONFIG, width=4, height=4, found=False, points=0, inliers=0,
                    poly=None, input_hash=fnv1a(image.tobytes()), mask_hash=fnv1a(bytes(16)))
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "blank"
            mask_path = Path(str(prefix) + "_mask.bin")
            json_path = Path(str(prefix) + "_model.json")
            mask_path.write_bytes(bytes(16))
            json_path.write_text(json.dumps(info))
            load_fpga(prefix, image)
            info["input_hash"] ^= 1; json_path.write_text(json.dumps(info))
            with self.assertRaisesRegex(ValueError, "outro RGB"):
                load_fpga(prefix, image)
            info["input_hash"] ^= 1; json_path.write_text(json.dumps(info))
            mask_path.write_bytes(bytes([2]) + bytes(15))
            with self.assertRaisesRegex(ValueError, "0/1"):
                load_fpga(prefix, image)
            mask_path.write_bytes(bytes([1]) + bytes(15))
            with self.assertRaisesRegex(ValueError, "hash da mascara"):
                load_fpga(prefix, image)
            info["mask_hash"] = fnv1a(mask_path.read_bytes())
            json_path.write_text(json.dumps(info))
            with self.assertRaisesRegex(ValueError, "nao corresponde"):
                load_fpga(prefix, image)

    def test_original_python_debug_is_preserved(self):
        image = cv2.resize(cv2.imread(str(ROOT / "python/test_images/solidWhiteCurve.jpg")),
                           (320, 180), interpolation=cv2.INTER_AREA)
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "input.png", Path(tmp) / "output.png"
            cv2.imwrite(str(source), image)
            with redirect_stdout(io.StringIO()):
                detect_lane(source, target)
            result, _, debug = python_reference(image, CONFIG)
            self.assertTrue(result["found"])
            np.testing.assert_array_equal(debug, cv2.imread(str(target)))


if __name__ == "__main__":
    unittest.main()
