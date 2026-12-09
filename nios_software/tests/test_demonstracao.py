"""Configuração e comparação dos testes sem e com acelerador."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from demonstracao import CONFIG_FILE, compare_previous, load_config, wait_for_board


class DemonstracaoTest(unittest.TestCase):
    def test_valid_config(self):
        config = load_config(CONFIG_FILE)
        self.assertIsInstance(config["aceleracao"], bool)
        self.assertEqual(config["largura"], 320)

    def test_invalid_parameters(self):
        original = json.loads(CONFIG_FILE.read_text())
        cases = {"aceleracao": "false", "seed": -1, "iteracoes": 0,
                 "threshold": float("nan"), "imagem": "../fora", "largura": 0}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            for key, value in cases.items():
                config = dict(original, **{key: value})
                path.write_text(json.dumps(config))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    load_config(path)

    def test_bad_thresholds(self):
        original = json.loads(CONFIG_FILE.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            for value in (1e308, 1e-300, True, 10 ** 400):
                path.write_text(json.dumps(dict(original, threshold=value)))
                with self.subTest(value=str(value)), self.assertRaises(ValueError):
                    load_config(path)

    def test_waits_for_firmware_startup(self):
        client = Mock()
        client.hello.side_effect = [TimeoutError(), (960, 540)]
        self.assertEqual(wait_for_board(client), (960, 540))
        self.assertEqual(client.hello.call_count, 2)
        client.port.reset_input_buffer.assert_called_once()

    def fixture(self, folder):
        prefix, other = folder / "com", folder / "sem"
        fields = dict(found=True, points=5, inliers=3, poly=dict(a=0, b=0, c=1),
                      mse=0, y_min=0, y_max=4, comparison_key=dict(input="same", seed=42))
        current = dict(fields, acceleration=True, hardware_models=3, processing_cycles=100, processing_seconds=1)
        previous = dict(fields, acceleration=False, hardware_models=0, processing_cycles=300, processing_seconds=3)
        Path(str(prefix) + "_mask.bin").write_bytes(bytes([1, 1, 1, 0, 0]))
        Path(str(other) + "_mask.bin").write_bytes(bytes([1, 1, 1, 0, 0]))
        self.save(other, previous)
        return current, previous, prefix, other

    @staticmethod
    def save(prefix, result):
        Path(str(prefix) + "_model.json").write_text(json.dumps(result))

    def test_known_speedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            current, _, prefix, other = self.fixture(Path(tmp))
            result = compare_previous(current, prefix, other)
            self.assertEqual(result["speedup"], 3)

    def test_different_experiments_are_not_compared(self):
        with tempfile.TemporaryDirectory() as tmp:
            current, previous, prefix, other = self.fixture(Path(tmp))
            previous["comparison_key"] = dict(input="same", seed=43)
            self.save(other, previous)
            self.assertIsNone(compare_previous(current, prefix, other))

    def test_different_models_or_masks_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            current, previous, prefix, other = self.fixture(Path(tmp))
            changed = deepcopy(previous); changed["inliers"] = 4
            self.save(other, changed)
            with self.assertRaisesRegex(RuntimeError, "modelos ou contagens"):
                compare_previous(current, prefix, other)
            self.save(other, previous)
            Path(str(other) + "_mask.bin").write_bytes(bytes(5))
            with self.assertRaisesRegex(RuntimeError, "mascaras diferentes"):
                compare_previous(current, prefix, other)

    def test_no_hardware_models_is_not_evidence_of_acceleration(self):
        with tempfile.TemporaryDirectory() as tmp:
            current, _, prefix, other = self.fixture(Path(tmp))
            current["hardware_models"] = 0
            with self.assertRaisesRegex(RuntimeError, "Nenhum modelo"):
                compare_previous(current, prefix, other)


if __name__ == "__main__":
    unittest.main()
