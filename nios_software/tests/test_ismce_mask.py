from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ismce_run import fnv1a, read_mask_words  # noqa: E402


class IsmceMaskTest(unittest.TestCase):
    def test_unpacks_little_endian_and_discards_padding(self):
        with tempfile.TemporaryDirectory() as directory:
            dump = Path(directory) / "mask_words.txt"
            dump.write_text("01010100\n00000001\n", encoding="ascii")
            expected = bytes((0, 1, 1, 1, 1))
            self.assertEqual(read_mask_words(dump, len(expected), fnv1a(expected)), expected)
            with self.assertRaisesRegex(ValueError, "hash"):
                read_mask_words(dump, len(expected), fnv1a(expected) ^ 1)

    def test_rejects_incomplete_dump(self):
        with tempfile.TemporaryDirectory() as directory:
            dump = Path(directory) / "mask_words.txt"
            dump.write_text("01010100\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "Tamanho"):
                read_mask_words(dump, 5, 0)


if __name__ == "__main__":
    unittest.main()
