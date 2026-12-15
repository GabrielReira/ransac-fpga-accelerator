"""Compara a referencia Python com mascaras/modelos recebidos pela UART."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import platform
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from ransac import RANSAC, PolynomialRegressor, extract_lane_points
from uart_image import fnv1a, save_png


def mask_metrics(reference, actual):
    if reference.shape != actual.shape:
        raise ValueError("Mascaras com dimensoes diferentes")
    reference, actual = reference != 0, actual != 0
    a, b = int(reference.sum()), int(actual.sum())
    intersection = int(np.count_nonzero(reference & actual))
    union = a + b - intersection
    return {"python_pixels": a, "fpga_pixels": b,
            "differing_pixels": int(np.count_nonzero(reference != actual)),
            "iou": intersection / union if union else 1.0,
            "dice": 2 * intersection / (a + b) if a + b else 1.0}


def predict(model, y):
    poly = model["poly"]
    return (poly["a"] * y + poly["b"]) * y + poly["c"]


def curve_metrics(reference, actual):
    if not reference["found"] or not actual["found"]:
        return {"common_rows": 0, "vertical_iou": None,
                "mean_error_px": None, "max_error_px": None, "rmse_px": None}
    low = int(np.ceil(max(reference["y_min"], actual["y_min"])))
    high = int(np.floor(min(reference["y_max"], actual["y_max"])))
    rows = np.arange(low, high + 1, dtype=np.float64)
    error = np.abs(predict(reference, rows) - predict(actual, rows))
    total_low = min(reference["y_min"], actual["y_min"])
    total_high = max(reference["y_max"], actual["y_max"])
    return {"common_rows": len(rows),
            "vertical_iou": len(rows) / (total_high - total_low + 1),
            "mean_error_px": float(error.mean()) if len(rows) else None,
            "max_error_px": float(error.max()) if len(rows) else None,
            "rmse_px": float(np.sqrt(np.mean(error ** 2))) if len(rows) else None}


def horizontal_mask(model, width, height, thickness):
    """Representacao comum para comparar a geometria, com largura horizontal fixa.

    Nao e a rasterizacao original do OpenCV usada em ransac.detect_lane.
    """
    mask = np.zeros((height, width), np.uint8)
    if model["found"]:
        for y in range(height):
            if not model["y_min"] <= y <= model["y_max"]:
                continue
            value = float(predict(model, y))
            center = int(np.floor(value + 0.5) if value >= 0 else np.ceil(value - 0.5))
            left = max(0, center - (thickness - 1) // 2)
            right = min(width - 1, center + thickness // 2)
            if left <= right:
                mask[y, left:right + 1] = 1
    return mask


def python_reference(bgr, config):
    _, _, points = extract_lane_points(bgr)
    ransac = RANSAC(n=3, k=config["iterations"], t=config["threshold"] ** 2,
                    d=config["min_inliers"], seed=config["seed"],
                    model=PolynomialRegressor())
    ransac.fit(points[:, [1]], points[:, 0])
    h, w = bgr.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    debug = bgr.copy()
    result = {"found": ransac.best_fit is not None, "points": len(points),
              "inliers": 0, "poly": None, "mse": None, "y_min": None, "y_max": None}
    if result["found"]:
        model = ransac.best_fit
        inliers = points[ransac.best_inliers]
        result.update(inliers=int(ransac.best_score), mse=float(ransac.best_error),
                      poly={k: float(getattr(model, k)) for k in ("a", "b", "c")},
                      y_min=float(inliers[:, 1].min()), y_max=float(inliers[:, 1].max()))
        # Mesma curva amostrada, arredondamento, circulos e polilinha de detect_lane.
        curve = np.rint(model.curve_from_inliers(inliers)).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(mask, [curve], False, 1, thickness=config["thickness"])
        for x, y in inliers:
            cv2.circle(debug, (int(round(x)), int(round(y))), 1, (0, 0, 255), -1)
        cv2.polylines(debug, [curve], False, (0, 0, 255), thickness=config["thickness"])
    return result, mask, debug


def load_fpga(prefix, bgr):
    model = json.loads(Path(str(prefix) + "_model.json").read_text(encoding="utf-8"))
    height, width = bgr.shape[:2]
    if (model["width"], model["height"]) != (width, height):
        raise ValueError(f"{prefix.name}: dimensoes do resultado divergentes")
    expected = {"iterations": 1000, "threshold": 1.0, "min_inliers": 50,
                "seed": 42, "thickness": 3, "precision": "double"}
    if any(model.get(key) != value for key, value in expected.items()):
        raise ValueError(f"{prefix.name}: use o firmware/configuracao da etapa 7")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()
    if fnv1a(rgb) != model["input_hash"]:
        raise ValueError(f"{prefix.name}: resultado pertence a outro RGB de entrada")
    raw = Path(str(prefix) + "_mask.bin").read_bytes()
    if len(raw) != width * height or any(byte > 1 for byte in raw):
        raise ValueError(f"{prefix.name}: mascara deve ter um byte 0/1 por pixel")
    if fnv1a(raw) != model["mask_hash"]:
        raise ValueError(f"{prefix.name}: hash da mascara divergente")
    mask = np.frombuffer(raw, dtype=np.uint8).reshape(height, width)
    if type(model["found"]) is not bool or not 0 <= model["inliers"] <= model["points"]:
        raise ValueError(f"{prefix.name}: contagens ou sinal found invalidos")
    if model["found"]:
        numbers = [*model["poly"].values(), model["mse"], model["y_min"], model["y_max"]]
        if not np.isfinite(numbers).all() or not 0 <= model["y_min"] <= model["y_max"] < height:
            raise ValueError(f"{prefix.name}: modelo invalido")
    if not np.array_equal(mask, horizontal_mask(model, width, height, expected["thickness"])):
        raise ValueError(f"{prefix.name}: mascara nao corresponde ao modelo recebido")
    return model, mask, expected


def caption(image, text):
    canvas = cv2.copyMakeBorder(image, 25, 0, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    cv2.putText(canvas, text, (5, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (0, 0, 0), 1, cv2.LINE_AA)
    return canvas


def compare(image_path, fpga_dir, output):
    prefix = fpga_dir / image_path.stem
    # As dimensoes vem do resultado, mas a imagem fonte e sempre relida e seu RGB verificado.
    info = json.loads(Path(str(prefix) + "_model.json").read_text(encoding="utf-8"))
    width, height = info["width"], info["height"]
    if type(width) is not int or type(height) is not int or not (1 <= width <= 960 and 1 <= height <= 540):
        raise ValueError(f"{image_path.name}: dimensoes invalidas")
    bgr = cv2.imdecode(np.frombuffer(image_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError(f"Nao foi possivel abrir {image_path}")
    bgr = cv2.resize(bgr, (width, height), interpolation=cv2.INTER_AREA)
    actual, actual_mask, config = load_fpga(prefix, bgr)
    reference, raw_mask, debug = python_reference(bgr, config)
    common_mask = horizontal_mask(reference, width, height, config["thickness"])
    raw_metrics = mask_metrics(raw_mask, actual_mask)
    common_metrics = mask_metrics(common_mask, actual_mask)
    geometry = curve_metrics(reference, actual)
    result = {"image": image_path.name, "width": width, "height": height,
              "source_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
              "config": config, "python": reference, "fpga": actual,
              "same_detection": reference["found"] == actual["found"],
              "point_count_difference": actual["points"] - reference["points"],
              "inlier_count_difference": actual["inliers"] - reference["inliers"],
              "original_mask": raw_metrics, "horizontal_mask": common_metrics, "curve": geometry}
    folder = output / image_path.stem
    folder.mkdir(parents=True, exist_ok=True)
    save_png(folder / "python_debug.png", debug)
    save_png(folder / "python_mask.png", raw_mask * 255)
    save_png(folder / "python_mask_horizontal.png", common_mask * 255)
    overlay = bgr.copy()
    only_python = (common_mask != 0) & (actual_mask == 0)
    only_fpga = (common_mask == 0) & (actual_mask != 0)
    shared = (common_mask != 0) & (actual_mask != 0)
    overlay[only_python] = (255, 0, 255)
    overlay[only_fpga] = (0, 255, 0)
    overlay[shared] = (255, 255, 255)
    left = caption(debug, image_path.stem + " | Python")
    right = caption(overlay, "Magenta: Python | Verde: FPGA | Branco: ambos")
    panel = np.hstack([left, right])
    save_png(folder / "comparison.png", panel)
    (folder / "metrics.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return result, panel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fpga-dir", type=Path, required=True, help="Pasta dos <imagem>_mask.bin e <imagem>_model.json")
    parser.add_argument("--images", type=Path, default=ROOT / "python/test_images")
    parser.add_argument("--output", type=Path, default=ROOT / "nios_software/results/comparator")
    args = parser.parse_args()
    images = sorted(args.images.glob("*.jpg"))
    if not images:
        parser.error("Nenhum JPEG encontrado na pasta de imagens")
    results, panels = [], []
    for image in images:
        result, panel = compare(image, args.fpga_dir, args.output)
        results.append(result); panels.append(panel)
        error = result["curve"]["max_error_px"]
        print(f"{image.stem}: inliers Python/FPGA={result['python']['inliers']}/{result['fpga']['inliers']}; "
              f"IoU original={result['original_mask']['iou']:.6f}; "
              f"IoU horizontal={result['horizontal_mask']['iou']:.6f}; erro maximo={error} px", flush=True)
    report = {"reference": "python/ransac.py, sem alterar sorteio ou ajuste",
              "python_version": platform.python_version(), "numpy_version": np.__version__,
              "opencv_version": cv2.__version__, "images": results}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "results.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    fields = ["image", "python_points", "fpga_points", "python_inliers", "fpga_inliers",
              "original_iou", "horizontal_iou", "mean_error_px", "max_error_px", "vertical_iou"]
    with (args.output / "results.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader()
        for r in results:
            writer.writerow(dict(image=r["image"], python_points=r["python"]["points"],
                fpga_points=r["fpga"]["points"], python_inliers=r["python"]["inliers"],
                fpga_inliers=r["fpga"]["inliers"], original_iou=r["original_mask"]["iou"],
                horizontal_iou=r["horizontal_mask"]["iou"],
                mean_error_px=r["curve"]["mean_error_px"],
                max_error_px=r["curve"]["max_error_px"], vertical_iou=r["curve"]["vertical_iou"]))
    # Todas as imagens do conjunto atual tem a mesma resolucao.
    if len({p.shape for p in panels}) == 1:
        save_png(args.output / "comparison.png", np.vstack(panels))
    print(f"Comparacao concluida: {len(results)} imagens. Resultados em {args.output}.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        raise SystemExit(f"ERRO: {exc}") from exc
