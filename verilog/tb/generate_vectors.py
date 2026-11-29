from pathlib import Path
import argparse
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from ransac import (
    PolynomialRegressor,
    RANSAC,
    extract_lane_points,
    mean_square_error,
    square_error_loss,
)

WORD_BITS = 48
FRACTION_BITS = 32
SCALE = 1 << FRACTION_BITS
WORD_MASK = (1 << WORD_BITS) - 1


def to_fixed(value):
    scaled = round(float(value) * SCALE)
    minimum = -(1 << (WORD_BITS - 1))
    maximum = (1 << (WORD_BITS - 1)) - 1

    if not minimum <= scaled <= maximum:
        raise ValueError(f"Valor fora dos {WORD_BITS} bits: {value}")

    return scaled


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    args = parser.parse_args()

    image = cv2.imread(str(args.image))
    if image is None:
        raise FileNotFoundError(args.image)

    _, _, points = extract_lane_points(image)
    if not 3 <= len(points) <= 4096:
        raise ValueError(f"Quantidade de pontos invalida: {len(points)}")

    threshold = 1.0

    ransac = RANSAC(
        n=3,
        k=3000,
        t=threshold ** 2,
        d=50,
        model=PolynomialRegressor(),
        seed=42,
        loss=square_error_loss,
        metric=mean_square_error,
    )
    ransac.fit(points[:, [1]], points[:, 0])

    model = ransac.best_fit
    if model is None:
        raise ValueError("Nenhuma parabola encontrada")

    a = to_fixed(model.a)
    b = to_fixed(model.b)
    c = to_fixed(model.c)
    t = to_fixed(threshold)

    output = ROOT / "verilog" / "tb" / "vectors" / args.image.stem
    output.mkdir(parents=True, exist_ok=True)

    packed_points = []
    expected_reference = []
    expected_fixed = []
    mismatches = []
    max_prediction_error = 0.0

    for index, (x_value, y_value) in enumerate(points):
        y = int(y_value)
        if y != y_value or not 0 <= y <= 32767:
            raise ValueError(f"Coordenada y invalida: {y_value}")

        x = to_fixed(x_value)

        # Palavra de 64 bits: x nos 48 superiores, y nos 16 inferiores.
        packed = ((x & WORD_MASK) << 16) | y
        packed_points.append(f"{packed:016x}")

        reference_x = float(model.predict(np.array([[y]]))[0])
        reference_dx = float(x_value) - reference_x
        reference_accepts = reference_dx ** 2 < threshold ** 2

        fixed_prediction = (a * y + b) * y + c
        fixed_dx = x - fixed_prediction
        fixed_accepts = -t < fixed_dx < t

        expected_reference.append(str(int(reference_accepts)))
        expected_fixed.append(str(int(fixed_accepts)))

        if reference_accepts != fixed_accepts:
            mismatches.append(index)

        prediction_error = abs(fixed_prediction / SCALE - reference_x)
        max_prediction_error = max(max_prediction_error, prediction_error)

    (output / "points.hex").write_text(
        "\n".join(packed_points) + "\n", encoding="ascii"
    )
    (output / "model.hex").write_text(
        "\n".join(
            f"{value & WORD_MASK:012x}" for value in (a, b, c, t)
        ) + "\n",
        encoding="ascii",
    )
    (output / "expected_reference.hex").write_text(
        "\n".join(expected_reference) + "\n", encoding="ascii"
    )
    (output / "expected_fixed.hex").write_text(
        "\n".join(expected_fixed) + "\n", encoding="ascii"
    )

    print(f"Formato: {WORD_BITS} bits, {FRACTION_BITS} fracionarios")
    print(f"Pontos: {len(points)}")
    print(f"Modelo: a={model.a:.12g}, b={model.b:.12g}, c={model.c:.12g}")
    print(f"Inliers da referencia: {expected_reference.count('1')}")
    print(f"Inliers em ponto fixo: {expected_fixed.count('1')}")
    print(f"Decisoes divergentes: {len(mismatches)}")
    print(f"Maior erro na previsao: {max_prediction_error:.9g} px")

    if mismatches:
        print(f"Primeiros indices divergentes: {mismatches[:20]}")

    print(f"Arquivos gravados em: {output}")


if __name__ == "__main__":
    main()