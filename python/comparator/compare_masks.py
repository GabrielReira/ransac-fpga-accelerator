"""Compara a máscara 0/1 da placa com a referência RANSAC em Python."""

import argparse
import json
import math
from pathlib import Path
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ransac import PolynomialRegressor, RANSAC, extract_lane_points  # noqa: E402


def read_frame(path, width, height):
    rgb = np.fromfile(path, dtype=np.uint8)
    if rgb.size != 3 * width * height:
        raise ValueError(f"{path}: esperados {3 * width * height} bytes RGB888, lidos {rgb.size}")
    return cv2.cvtColor(rgb.reshape(height, width, 3), cv2.COLOR_RGB2BGR)


def read_mask(path, width, height):
    pixels = np.fromfile(path, dtype=np.uint8)
    if pixels.size != width * height:
        raise ValueError(f"{path}: esperados {width * height} bytes de máscara, lidos {pixels.size}")
    if np.any(pixels > 1):
        raise ValueError(f"{path}: a máscara deve conter somente bytes 0 e 1")
    return pixels.reshape(height, width).astype(bool)


def reference_mask(image, iterations, threshold, min_inliers, seed, thickness):
    _, _, points = extract_lane_points(image)
    search = RANSAC(n=PolynomialRegressor.degree + 1, k=iterations, t=threshold ** 2,
                    d=min_inliers, seed=seed, model=PolynomialRegressor())
    search.fit(points[:, [1]], points[:, 0])
    mask = np.zeros(image.shape[:2], dtype=bool)
    if search.best_fit is not None:
        heights = points[search.best_inliers, 1]
        rows = np.arange(int(heights.min()), int(heights.max()) + 1)
        # Mesmo arredondamento e espessura horizontal da máscara do C.
        for row, x in zip(rows, search.best_fit.predict(rows)):
            if not math.isfinite(x):
                continue
            column = int(math.copysign(math.floor(abs(x) + 0.5), x))
            left = max(0, column - (thickness - 1) // 2)
            right = min(mask.shape[1] - 1, column + thickness // 2)
            if left <= right:
                mask[row, left:right + 1] = True
    return mask, len(points), max(0, int(search.best_score))


def compare_masks(reference, actual, tolerance):
    expected_pixels = int(np.count_nonzero(reference))
    actual_pixels = int(np.count_nonzero(actual))
    intersection = int(np.count_nonzero(reference & actual))
    union = expected_pixels + actual_pixels - intersection
    shared_rows = reference.any(axis=1) & actual.any(axis=1)
    row_count = int(np.count_nonzero(shared_rows))
    mean_error = None
    if row_count:
        columns = np.arange(reference.shape[1])
        expected_center = reference[shared_rows] @ columns / reference[shared_rows].sum(axis=1)
        actual_center = actual[shared_rows] @ columns / actual[shared_rows].sum(axis=1)
        mean_error = float(np.abs(expected_center - actual_center).mean())

    if expected_pixels and actual_pixels:
        # Dilatação só na horizontal. Um pixel em outra linha não conta como acerto.
        radius = min(tolerance, reference.shape[1] - 1)
        kernel = np.ones((1, 2 * radius + 1), dtype=np.uint8)
        nearby_reference = cv2.dilate(reference.astype(np.uint8), kernel)
        nearby_actual = cv2.dilate(actual.astype(np.uint8), kernel)
        precision = int(np.count_nonzero(actual & nearby_reference)) / actual_pixels
        recall = int(np.count_nonzero(reference & nearby_actual)) / expected_pixels
    else:
        precision = recall = float(union == 0)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "reference_pixels": expected_pixels,
        "actual_pixels": actual_pixels,
        "different_pixels": union - intersection,
        "exact_iou": intersection / union if union else 1.0,
        "tolerant_precision": precision,
        "tolerant_recall": recall,
        "tolerant_f1": f1,
        "shared_rows": row_count,
        "mean_horizontal_error_px": mean_error,
    }


def save_results(prefix, image, reference, actual, report):
    prefix.parent.mkdir(parents=True, exist_ok=True)
    overlay = image.copy()
    overlay[reference] = (255, 0, 255)  # Magenta: só Python.
    overlay[actual] = (255, 255, 0)     # Ciano: só a máscara recebida.
    overlay[reference & actual] = (0, 255, 0)
    for suffix, data in (
        ("reference.png", reference.astype(np.uint8) * 255),
        ("actual.png", actual.astype(np.uint8) * 255),
        ("overlay.png", overlay),
    ):
        path = f"{prefix}_{suffix}"
        if not cv2.imwrite(path, data):
            raise OSError(f"Não foi possível gravar {path}")
    Path(f"{prefix}_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rgb", type=Path, help="Frame RGB888 enviado à placa, sem cabeçalho")
    parser.add_argument("mask", type=Path, help="Máscara recebida, um byte 0/1 por pixel")
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--height", type=int, required=True)
    parser.add_argument("--iterations", type=int, default=1000)
    parser.add_argument("--threshold", type=float, default=1.0, help="Limiar RANSAC, em pixels")
    parser.add_argument("--min-inliers", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--thickness", type=int, default=3)
    parser.add_argument("--tolerance", type=int, default=2, help="Deslocamento horizontal aceito em px")
    parser.add_argument("--min-f1", type=float, default=0.95, help="F1 tolerante mínimo para PASS")
    parser.add_argument("--out", type=Path, help="Prefixo de saída das máscaras, overlay e JSON")
    args = parser.parse_args()
    threshold_squared = args.threshold * args.threshold
    if (min(args.width, args.height, args.iterations, args.thickness) < 1
            or args.min_inliers < 3 or not 0 <= args.seed <= 0xFFFFFFFF
            or args.threshold <= 0 or not 0 < threshold_squared < math.inf
            or args.tolerance < 0 or not 0 < args.min_f1 <= 1):
        parser.error("Dimensões ou parâmetros fora da faixa. Consulte --help.")

    try:
        image = read_frame(args.rgb, args.width, args.height)
        actual = read_mask(args.mask, args.width, args.height)
        reference, point_count, inliers = reference_mask(
            image, args.iterations, args.threshold, args.min_inliers, args.seed, args.thickness,
        )
        metrics = compare_masks(reference, actual, args.tolerance)
        passed = metrics["tolerant_f1"] >= args.min_f1
        report = {
            "passed": passed,
            "width": args.width,
            "height": args.height,
            "reference_points": point_count,
            "reference_inliers": inliers,
            "iterations": args.iterations,
            "threshold_px": args.threshold,
            "min_inliers": args.min_inliers,
            "seed": args.seed,
            "thickness_px": args.thickness,
            "tolerance_px": args.tolerance,
            "min_f1": args.min_f1,
            **metrics,
        }
        if args.out:
            save_results(args.out, image, reference, actual, report)
    except (OSError, ValueError, cv2.error) as error:
        parser.error(str(error))

    print(f"{'PASS' if passed else 'FAIL'} | IoU exata: {metrics['exact_iou']:.3f} | "
          f"F1 (±{args.tolerance} px): {metrics['tolerant_f1']:.3f}")
    print(f"Pixels diferentes: {metrics['different_pixels']} | "
          f"Linhas com faixa nas duas máscaras: {metrics['shared_rows']}")
    if metrics["mean_horizontal_error_px"] is not None:
        print(f"Desvio horizontal médio: {metrics['mean_horizontal_error_px']:.3f} px")
    if not metrics["reference_pixels"] and not metrics["actual_pixels"]:
        print("As duas máscaras estão vazias.")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
