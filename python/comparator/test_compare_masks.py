import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

from compare_masks import compare_masks, read_mask


class CompareMasksTest(unittest.TestCase):
    def test_horizontal_tolerance_does_not_match_another_row(self):
        reference = np.zeros((4, 7), dtype=bool)
        reference[1:3, 2] = True
        actual = np.zeros_like(reference)
        actual[1:3, 3] = True
        metrics = compare_masks(reference, actual, tolerance=1)
        self.assertEqual(metrics["exact_iou"], 0)
        self.assertEqual(metrics["tolerant_f1"], 1)
        self.assertEqual(metrics["mean_horizontal_error_px"], 1)

        metrics = compare_masks(reference, np.roll(actual, 1, axis=0), tolerance=1)
        self.assertEqual(metrics["tolerant_f1"], 0.5)
        self.assertEqual(metrics["shared_rows"], 1)

    def test_empty_masks(self):
        blank = np.zeros((2, 3), dtype=bool)
        actual = blank.copy()
        actual[0, 0] = True
        self.assertEqual(compare_masks(blank, blank, 2)["tolerant_f1"], 1)
        for reference, candidate in ((actual, blank), (blank, actual)):
            metrics = compare_masks(reference, candidate, 2)
            self.assertEqual(metrics["tolerant_f1"], 0)
            self.assertIsNone(metrics["mean_horizontal_error_px"])

    def test_malformed_mask(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mask.bin"
            path.write_bytes(b"\x00")
            with self.assertRaisesRegex(ValueError, "2 bytes"):
                read_mask(path, 2, 1)
            path.write_bytes(b"\x00\xff")
            with self.assertRaisesRegex(ValueError, "0 e 1"):
                read_mask(path, 2, 1)

    def test_cli_detects_a_synthetic_lane_and_writes_report(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            rgb = np.zeros((80, 100, 3), dtype=np.uint8)
            rgb[48:78, 49:52] = 255
            rgb.tofile(work / "frame.rgb")
            actual = np.zeros(rgb.shape[:2], dtype=np.uint8)
            actual[48:78, 50:53] = 1
            actual.tofile(work / "mask.bin")
            command = [
                sys.executable, "-X", "utf8", str(Path(__file__).with_name("compare_masks.py")),
                str(work / "frame.rgb"), str(work / "mask.bin"), "--width", "100",
                "--height", "80", "--min-inliers", "20", "--iterations", "10",
                "--tolerance", "1", "--out", str(work / "compare"),
            ]
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads((work / "compare_report.json").read_text(encoding="utf-8"))
            self.assertTrue(report["passed"])
            self.assertEqual(report["exact_iou"], 0.5)
            self.assertEqual(report["mean_horizontal_error_px"], 1)
            self.assertTrue((work / "compare_overlay.png").is_file())

            actual[:] = 0
            actual.tofile(work / "mask.bin")
            result = subprocess.run(command, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
