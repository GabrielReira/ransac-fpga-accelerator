"""Pacotes de configuracao e perfil da demonstracao."""
import binascii
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from uart_image import CONFIGURE, READ_PROFILE, HEADER, PARAMETERS, PROFILE, ImageClient
from test_uart_image import FragmentedPort


def packet(command, data):
    body = HEADER.pack(command | 0x80, 1, len(data) + 1) + b"\0" + data
    return b"\x5a\xa5" + body + struct.pack("<H", binascii.crc_hqx(body, 0xffff))


class ProfileProtocolTest(unittest.TestCase):
    def test_configuration_echo(self):
        settings = PARAMETERS.pack(10, .5, 3, 7, 1)
        port = FragmentedPort(packet(CONFIGURE, struct.pack("<BI", 0, 50_000_000) + settings))
        result = ImageClient(port).configure(10, .5, 3, 7, 1)
        self.assertFalse(result["acceleration"])
        self.assertEqual(result["iterations"], 10)
        self.assertEqual(result["threshold"], .5)
        self.assertEqual(bytes(port.written)[7:-2], settings)

    def test_configuration_not_confirmed(self):
        settings = PARAMETERS.pack(11, .5, 3, 7, 1)
        port = FragmentedPort(packet(CONFIGURE, struct.pack("<BI", 1, 50_000_000) + settings))
        with self.assertRaisesRegex(RuntimeError, "nao confirmada"):
            ImageClient(port).configure(10, .5, 3, 7, 1)

    def test_64_bit_cycles(self):
        cycles = [9_000_000_123, 10, 20, 30, 40, 50, 60, 70]
        port = FragmentedPort(packet(READ_PROFILE, PROFILE.pack(1, 50_000_000, *cycles)))
        result = ImageClient(port).profile()
        self.assertEqual(result["cycles"], cycles)
        self.assertTrue(result["acceleration"])

    def test_invalid_profile(self):
        port = FragmentedPort(packet(READ_PROFILE, PROFILE.pack(1, 50_000_000, 1, 2, 0, 0, 0, 0, 0, 0)))
        with self.assertRaisesRegex(RuntimeError, "Perfil invalido"):
            ImageClient(port).profile()


if __name__ == "__main__":
    unittest.main()
