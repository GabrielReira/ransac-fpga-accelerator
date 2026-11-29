"""Cliente da ponte uart_bridge.c. Envia pontos/modelos, nao imagens RGB.

python python/uart_consensus.py --port COM3
python python/uart_consensus.py --port COM3 --vectors verilog/tb/vectors/solidWhiteCurve
"""

import argparse
import math
from pathlib import Path
import struct
import time


def crc8(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (0x07 if crc & 0x80 else 0)) & 0xFF
    return crc


def to_fixed(value):
    if not math.isfinite(value) or not -32768 <= value < 32768:
        raise ValueError("Valor nao finito ou fora da faixa de ponto fixo")
    scaled = round(value * (1 << 32))
    if not -(1 << 47) <= scaled < (1 << 47):
        raise ValueError("Valor fora do formato signed de 48 bits com 32 fracionarios")
    return scaled & ((1 << 48) - 1)


class ConsensusClient:
    def __init__(self, port, timeout=3.0):
        self.port = port
        self.timeout = timeout
        self.sequence = 0

    def _read_exact(self, count, deadline):
        result = bytearray()
        previous_timeout = self.port.timeout
        try:
            while len(result) < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("FPGA nao respondeu ao pacote completo")
                self.port.timeout = remaining
                part = self.port.read(count - len(result))
                if part:
                    result.extend(part)
            return bytes(result)
        finally:
            self.port.timeout = previous_timeout

    def _transfer(self, operation, word, value=0):
        if not 0 <= word <= 24 or not 0 <= value <= 0xFFFFFFFF:
            raise ValueError("Registro ou valor fora da faixa")
        self.sequence = (self.sequence + 1) & 0xFF
        packet = struct.pack("<BBBBI", 0xA5, self.sequence, operation, word, value)
        packet += bytes([crc8(packet)])
        sent = 0
        while sent < len(packet):
            size = self.port.write(packet[sent:])
            if size is None or size <= 0:
                raise TimeoutError("Falha ao enviar pacote serial")
            sent += size

        deadline = time.monotonic() + self.timeout
        while self._read_exact(1, deadline) != b"\x5a":
            pass
        response = b"\x5a" + self._read_exact(8, deadline)
        if crc8(response[:-1]) != response[-1]:
            raise RuntimeError("CRC invalido na resposta")
        _, sequence, status, returned_word, result = struct.unpack("<BBBBI", response[:-1])
        if sequence != self.sequence or returned_word != word:
            raise RuntimeError("Resposta pertence a outra transacao; reinicie a comunicacao")
        if status:
            meanings = {1: "CRC", 2: "operacao", 3: "registro"}
            raise RuntimeError(f"Firmware rejeitou o pacote: {meanings.get(status, status)}")
        if operation == 2 and result != value:
            raise RuntimeError("Confirmacao de escrita divergente")
        return result

    def read(self, word):
        return self._transfer(1, word)

    def write(self, word, value):
        self._transfer(2, word, value)

    def write_fixed(self, low_word, raw):
        if not 0 <= raw < (1 << 48):
            raise ValueError("Palavra de ponto fixo invalida")
        self.write(low_word, raw & 0xFFFFFFFF)
        self.write(low_word + 1, raw >> 32)

    def _wait(self, word, predicate, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = self.read(word)
            if word == 2 and value & 8:
                raise RuntimeError("Acelerador rejeitou o comando (command_error)")
            if predicate(value):
                return value
        raise TimeoutError("Acelerador nao concluiu a operacao")

    def evaluate(self, points, model):
        if len(points) > 4096 or len(model) != 4:
            raise ValueError("Capacidade maxima: 4096 pontos; modelo deve ter a,b,c,threshold")
        for raw_x, y in points:
            if not 0 <= raw_x < (1 << 48) or not -32768 <= y <= 32767 or int(y) != y:
                raise ValueError("Coordenada fora do formato do acelerador")
        if any(not 0 <= raw < (1 << 48) for raw in model) or not 0 < model[3] < (1 << 47):
            raise ValueError("Modelo invalido; threshold deve ser positivo")
        if self.read(0) != 0x52414E53:
            raise RuntimeError("Identificador do acelerador diferente de RANS")
        self.write(1, 2)  # CLEAR.
        for low_word, raw in zip((4, 6, 8, 10), model):
            self.write_fixed(low_word, raw)
        self.write_fixed(12, 0)  # Margem zero para esta validacao em ponto fixo.
        self.write(14, len(points))
        self.write(15, 0)  # Classifica todos os pontos, sem forcar as tres amostras.
        for index, (raw_x, y) in enumerate(points):
            self.write(19, index)
            self.write_fixed(20, raw_x)
            self.write(22, int(y) & 0xFFFF)
            self.write(1, 4)  # LOAD_POINT.
            if self.read(2) & 9:
                raise RuntimeError(f"Falha ao carregar o ponto {index}")

        self.write(1, 1)  # START.
        status = self._wait(2, lambda value: value & 2 and not value & 1, 10.0)
        count = self.read(3)
        decisions = []
        for index in range(len(points)):
            self.write(23, index)
            value = self._wait(24, lambda item: item & 2, 3.0)
            decisions.append(value & 1)
        if count != sum(decisions):
            raise RuntimeError("Contagem e decisoes do acelerador divergem")
        return count, decisions, bool(status & 4)


def load_case(directory=None):
    if directory is None:
        points = [(to_fixed(x), 2) for x in (10.5, 10.0, 11.0, 9.5, 11.5)]
        model = [to_fixed(value) for value in (0.5, -1.0, 10.5, 1.0)]
        return points, model, [1, 1, 1, 0, 0]
    directory = Path(directory)
    words = [int(line, 16) for line in (directory / "points.hex").read_text().split()]
    points = []
    for word in words:
        y = word & 0xFFFF
        points.append((word >> 16, y if y < 0x8000 else y - 0x10000))
    model = [int(line, 16) for line in (directory / "model.hex").read_text().split()]
    expected = [int(line, 16) for line in (directory / "expected_fixed.hex").read_text().split()]
    if len(expected) != len(points) or any(flag not in (0, 1) for flag in expected):
        raise ValueError("Vetores de referencia invalidos")
    return points, model, expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="Ex.: COM3")
    parser.add_argument("--baud", type=int, default=9600)
    parser.add_argument("--vectors", type=Path, help="Pasta com os vetores existentes do testbench")
    args = parser.parse_args()
    try:
        points, model, expected = load_case(args.vectors)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Erro ao carregar os vetores: {error}\n")
    try:
        import serial
    except ImportError:
        parser.exit(1, "Instale pySerial no Python do computador: python -m pip install pyserial\n")
    try:
        with serial.Serial(args.port, args.baud, bytesize=8, parity="N", stopbits=1,
                          timeout=3, write_timeout=3, xonxoff=False, rtscts=False,
                          dsrdtr=False) as port:
            port.reset_input_buffer()
            client = ConsensusClient(port)
            print(f"Enviando {len(points)} pontos a {args.baud} baud; aguarde...")
            count, decisions, uncertain = client.evaluate(points, model)
        mismatches = [i for i, (actual, reference) in enumerate(zip(decisions, expected))
                      if actual != reference]
        print(f"Inliers: {count} (esperado: {sum(expected)})")
        print(f"Decisoes divergentes: {len(mismatches)}")
        print(f"Sinal uncertain: {int(uncertain)}")
        if len(decisions) <= 32:
            print("Decisoes por indice:", " ".join(map(str, decisions)))
        if mismatches:
            parser.exit(1, f"FALHA nos primeiros indices: {mismatches[:8]}\n")
        print("OK: contagem e decisoes coincidem com a referencia em ponto fixo.")
        if uncertain:
            print("Ha decisoes na margem: uma aplicacao float/double deve reavalia-las em software.")
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        parser.exit(1, f"Erro: {error}. Confira cabo, porta e o firmware uart_bridge; "
                    "apos pacote interrompido, reinicie o firmware antes de tentar novamente.\n")


if __name__ == "__main__":
    main()
