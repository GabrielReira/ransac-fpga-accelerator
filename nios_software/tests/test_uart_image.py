"""Testa a recepcao serial fragmentada e a rejeicao de respostas corrompidas."""
import binascii
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from uart_image import HEADER, HELLO, ImageClient


class FragmentedPort:
    def __init__(self, response):
        self.response = bytearray(response)
        self.written = bytearray()
        self.timeout = 0

    def write(self, data):
        count = min(3, len(data))
        self.written.extend(data[:count])
        return count

    def read(self, size):
        result = bytes(self.response[:min(size, 2)])
        del self.response[:len(result)]
        return result


def response(sequence=1, status=0):
    body = HEADER.pack(HELLO | 0x80, sequence, 3) + bytes([status]) + b"OK"
    return b"\x00\x5a\x5a\xa5" + body + struct.pack("<H", binascii.crc_hqx(body, 0xffff))


class SerialProtocolTest(unittest.TestCase):
    def test_fragmented_read_and_write(self):
        port = FragmentedPort(response())
        self.assertEqual(ImageClient(port).request(HELLO), b"OK")
        # Pacote HELLO seq=1 vazio; CRC calculado independentemente no teste C/placa.
        body = HEADER.pack(HELLO, 1, 0)
        self.assertEqual(port.written[:2], b"\xa5\x5a")
        self.assertEqual(port.written[2:-2], body)
        self.assertEqual(len(port.written), 9)

    def test_corrupt_crc(self):
        data = bytearray(response()); data[-1] ^= 1
        with self.assertRaisesRegex(RuntimeError, "CRC"):
            ImageClient(FragmentedPort(data)).request(HELLO)

    def test_wrong_sequence(self):
        with self.assertRaisesRegex(RuntimeError, "sequencia"):
            ImageClient(FragmentedPort(response(sequence=2))).request(HELLO)

    def test_device_error(self):
        with self.assertRaisesRegex(RuntimeError, "CRC invalido"):
            ImageClient(FragmentedPort(response(status=1))).request(HELLO)

    def test_truncated_packet_times_out(self):
        with self.assertRaises(TimeoutError):
            ImageClient(FragmentedPort(response()[:-1])).request(HELLO, timeout=0.01)


if __name__ == "__main__":
    unittest.main()
