"""Compara o C original com o driver usando um modelo MMIO inteiro independente.
Nao substitui o testbench RTL nem os testes na placa.
"""
import ctypes as ct
from pathlib import Path
import random
import sys

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LIBRARIES = REPO / 'nios_software/build/accel-test'
READ = ct.CFUNCTYPE(ct.c_uint32, ct.c_uint)
WRITE = ct.CFUNCTYPE(None, ct.c_uint, ct.c_uint32)


def signed(value, bits):
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


class Board:
    def __init__(self, library):
        self.regs = [0] * 25
        self.points = {}
        self.mask = []
        self.loads = self.starts = 0
        self.mode = 'normal'
        self.errors = []
        self.read_hook, self.write_hook = READ(self.read), WRITE(self.write)
        library.test_set_io(self.read_hook, self.write_hook)

    def read(self, word):
        if word == 0:
            return 0 if self.mode == 'absent' else 0x52414e53
        if word == 24:
            i = self.regs[23]
            return 0 if self.mode == 'bad_mask' else 2 | self.mask[i]
        return self.regs[word]

    def fixed(self, word):
        return signed((self.regs[word + 1] << 32) | self.regs[word], 48)

    def write(self, word, value):
        if word != 1:
            self.regs[word] = value
            return
        if value == 2:
            self.regs[2] = self.regs[3] = 0
        elif value == 4:
            self.loads += 1
            self.points[self.regs[19]] = (self.fixed(20), signed(self.regs[22], 16))
        elif value == 1:
            self.starts += 1
            if self.mode == 'busy':
                self.regs[2] = 1
                return
            a, b, c, t, margin = [self.fixed(w) for w in (4, 6, 8, 10, 12)]
            count = self.regs[14]
            samples = set(self.regs[16:19]) if self.regs[15] else set()
            residuals = [x - ((a * y + b) * y + c)
                         for x, y in (self.points[i] for i in range(count))]
            self.mask = [int(i in samples or -t < dx < t)
                         for i, dx in enumerate(residuals)]
            uncertain = any(i not in samples and abs(abs(dx) - t) <= margin
                            for i, dx in enumerate(residuals))
            self.regs[2] = 2 | (4 if uncertain else 0)
            self.regs[3] = sum(self.mask)


def check_real(real):
    scalar = ct.c_float if real == 'float' else ct.c_double

    class Point(ct.Structure):
        _fields_ = [('x', scalar), ('y', scalar)]

    class Poly(ct.Structure):
        _fields_ = [('a', scalar), ('b', scalar), ('c', scalar)]

    class Config(ct.Structure):
        _fields_ = [('iterations', ct.c_size_t), ('threshold', scalar),
                    ('minimum', ct.c_size_t), ('seed', ct.c_uint32)]

    class Result(ct.Structure):
        _fields_ = [('found', ct.c_bool), ('poly', Poly), ('inliers', ct.c_size_t),
                    ('mse', scalar), ('low', scalar), ('high', scalar)]

    libraries = [ct.CDLL(str(LIBRARIES / real / f'{name}.dll')) for name in ('base', 'accel')]
    for lib in libraries:
        lib.test_set_io.argtypes = [READ, WRITE]
        lib.test_prepare.argtypes = [ct.POINTER(Point), ct.c_size_t]
        lib.test_model.argtypes = [ct.POINTER(Point), ct.c_size_t, ct.POINTER(Poly), scalar,
                                  ct.POINTER(ct.c_size_t), ct.POINTER(ct.c_size_t), ct.POINTER(ct.c_size_t)]
        lib.test_fit.argtypes = [ct.POINTER(Point), ct.c_size_t, ct.POINTER(Config),
                                ct.POINTER(ct.c_size_t), ct.POINTER(Result)]
        lib.test_image.argtypes = [ct.POINTER(ct.c_uint8), ct.c_size_t, ct.c_size_t,
                                  ct.POINTER(ct.c_uint8), ct.POINTER(Result), ct.POINTER(ct.c_size_t)]
        lib.test_hardware_models.restype = lib.test_software_models.restype = ct.c_size_t
    baseline, accelerated = libraries
    board = Board(accelerated)
    sample = (ct.c_size_t * 3)(2, 0, 1)

    def model_case(points, model, threshold, expected_path=None, prepare=True):
        n = len(points)
        array = (Point * n)(*(Point(*p) for p in points))
        if prepare:
            accelerated.test_prepare(array, n)
        outputs = []
        for lib in libraries:
            ids, count = (ct.c_size_t * n)(), ct.c_size_t()
            path = lib.test_model(array, n, ct.byref(Poly(*model)), threshold,
                                  sample, ids, ct.byref(count))
            outputs.append(list(ids)[:count.value])
        assert outputs[0] == outputs[1], (real, points, model, outputs)
        if expected_path is not None:
            assert path == expected_path, (real, model, path)
        return path

    pts = [(10, 0), (10, 1), (10, 2), (10.25, 3), (12, 4)]
    model_case(pts, (0, 0, 10), 1, 1)
    assert board.loads == 5
    model_case(pts, (0, 0, 10.1), 1, 1, prepare=False)
    assert board.loads == 5, 'Pontos recarregados por modelo'
    model_case(pts[:-1] + [(11, 4)], (0, 0, 10), 1, 0)  # limite estrito
    model_case(pts, (0, 0, 40000), 1, 0)  # coeficiente fora do formato
    model_case(pts, (0, 0, 10), 1e-12, 0)  # limiar vira zero
    model_case(pts[:-1] + [(12, 4.5)], (0, 0, 10), 1, 0)  # y fracionario
    model_case(pts * 820, (0, 0, 10), 1, 0)  # capacidade excedida
    for mode in ('absent', 'busy', 'bad_mask'):
        board.mode = mode
        model_case(pts, (0, 0, 10), 1, 0)
    board.mode = 'normal'
    rng = random.Random(42)
    paths = [0, 0]
    for _ in range(500):
        model = (rng.uniform(-0.01, 0.01), rng.uniform(-2, 2), rng.uniform(0, 950))
        points = [(rng.uniform(0, 960), rng.randrange(-540, 541)) for _ in range(40)]
        # Acrescenta pontos perto do limiar para exercitar uncertain/fallback.
        for i in range(3, 12 if _ % 2 else 3):
            y = points[i][1]
            points[i] = (((model[0] * y + model[1]) * y + model[2]) + 1 + rng.uniform(-0.002, 0.002), y)
        paths[model_case(points, model, 1)] += 1
    assert all(paths), paths
    print(real, 'modelos/bordas/limites/falhas: OK; caminhos software/hardware:', paths, flush=True)

    for image in sorted((REPO / 'python/test_images').glob('*.jpg')):
        original = cv2.cvtColor(cv2.imread(str(image)), cv2.COLOR_BGR2RGB)
        h, w, _ = original.shape
        results = []
        for lib in libraries:
            rgb = original.copy()
            mask = np.empty((h, w), dtype=np.uint8)
            result, count = Result(), ct.c_size_t()
            status = lib.test_image(rgb.ctypes.data_as(ct.POINTER(ct.c_uint8)), w, h,
                                    mask.ctypes.data_as(ct.POINTER(ct.c_uint8)),
                                    ct.byref(result), ct.byref(count))
            assert status == 0 and result.found
            results.append((rgb, mask, (result.poly.a, result.poly.b, result.poly.c,
                                       result.inliers, result.mse, result.low, result.high, count.value)))
        assert np.array_equal(results[0][0], results[1][0]), image.name
        assert np.array_equal(results[0][1], results[1][1]), image.name
        assert results[0][2] == results[1][2], (image.name, results[0][2], results[1][2])
        hardware, software = accelerated.test_hardware_models(), accelerated.test_software_models()
        assert hardware > 0
        print(real, image.stem, 'pipeline identico; modelos HW/SW:', hardware, software, flush=True)


if __name__ == '__main__':
    for kind in ('double', 'float'):
        check_real(kind)
