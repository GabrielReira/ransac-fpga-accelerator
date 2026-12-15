"""Envia RGB ao Nios II e recebe mascara/modelo; requer nios/uart_image.c."""
import argparse
import binascii
import json
from pathlib import Path
import struct
import time

import cv2
import numpy as np
import serial

HEADER = struct.Struct("<BHH")
METADATA = struct.Struct("<B7I6dQ")
HELLO, BEGIN_IMAGE, IMAGE_DATA, PROCESS, READ_OUTPUT = range(1, 6)
CONFIGURE, READ_PROFILE = 6, 7
PARAMETERS = struct.Struct("<IdIII")
PROFILE = struct.Struct("<BI8Q")
ERRORS = {1: "CRC invalido", 2: "comando invalido", 3: "tamanho invalido",
          4: "imagem incompleta ou operacao fora de ordem", 5: "valor fora dos limites",
          6: "falha no processamento C", 7: "hash do RGB divergente",
          8: "acelerador nao identificado"}


def fnv1a(data):
    value = 2166136261
    for byte in data:
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return value


class ImageClient:
    """Uma requisicao por vez: confirma cada bloco para nao sobrecarregar a UART."""
    def __init__(self, port):
        self.port = port
        self.sequence = 0

    def read_exact(self, size, deadline):
        data = bytearray()
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Sem resposta completa. Confira o ELF uart_image, a COM e a ligacao UART.")
            self.port.timeout = min(remaining, 0.25)
            data.extend(self.port.read(size - len(data)))
        return bytes(data)

    def request(self, command, payload=b"", timeout=3):
        if len(payload) > 256:
            raise ValueError("Pacote maior que 256 bytes")
        self.sequence = (self.sequence + 1) & 0xffff
        body = HEADER.pack(command, self.sequence, len(payload)) + payload
        packet = b"\xa5\x5a" + body + struct.pack("<H", binascii.crc_hqx(body, 0xffff))
        deadline = time.monotonic() + timeout
        sent = 0
        while sent < len(packet):
            count = self.port.write(packet[sent:])
            if not count or time.monotonic() >= deadline:
                raise TimeoutError("Nao foi possivel enviar o pacote completo")
            sent += count
        # Procura o inicio sem assumir que uma leitura entrega um pacote inteiro.
        previous = b""
        while True:
            byte = self.read_exact(1, deadline)
            if previous == b"\x5a" and byte == b"\xa5":
                break
            previous = byte
        header = self.read_exact(HEADER.size, deadline)
        response, sequence, size = HEADER.unpack(header)
        if size == 0 or size > 256:
            raise RuntimeError("Tamanho de resposta invalido")
        payload = self.read_exact(size, deadline)
        crc, = struct.unpack("<H", self.read_exact(2, deadline))
        if crc != binascii.crc_hqx(header + payload, 0xffff):
            raise RuntimeError("CRC da resposta divergente")
        if response != (command | 0x80) or sequence != self.sequence:
            raise RuntimeError("Comando ou sequencia de resposta divergente")
        if payload[0]:
            detail = f" (LaneStatus={int.from_bytes(payload[1:], 'little')})" if payload[0] == 6 else ""
            raise RuntimeError(ERRORS.get(payload[0], f"status {payload[0]}") + detail)
        return payload[1:]

    def hello(self):
        data = self.request(HELLO)
        if len(data) != 12:
            raise RuntimeError("Identificacao de firmware invalida")
        magic, version, width, height, chunk, real_size = struct.unpack("<4sBHHHB", data)
        if magic != b"RIMG" or version != 1 or real_size != 8 or not 1 <= chunk <= 240:
            raise RuntimeError("Firmware incompativel com o protocolo de imagens versao 1")
        self.chunk = chunk
        return width, height

    def configure(self, iterations=1000, threshold=1.0, min_inliers=50, seed=42, thickness=3):
        packed = PARAMETERS.pack(iterations, threshold, min_inliers, seed, thickness)
        data = self.request(CONFIGURE, packed)
        if len(data) != 29 or data[0] not in (0, 1) or data[5:] != packed:
            raise RuntimeError("Configuracao nao confirmada pelo firmware")
        clock, = struct.unpack("<I", data[1:5])
        if not clock:
            raise RuntimeError("Clock do firmware invalido")
        return {"acceleration": bool(data[0]), "cpu_hz": clock, "iterations": iterations,
                "threshold": threshold, "min_inliers": min_inliers, "seed": seed,
                "thickness": thickness, "precision": "double"}

    def profile(self):
        data = self.request(READ_PROFILE)
        if len(data) != PROFILE.size:
            raise RuntimeError("Perfil incompleto")
        mode, clock, *cycles = PROFILE.unpack(data)
        if mode not in (0, 1) or not clock or any(c > cycles[0] for c in cycles[1:]):
            raise RuntimeError("Perfil invalido")
        return {"acceleration": bool(mode), "cpu_hz": clock, "cycles": cycles}

    def upload(self, rgb, width, height, progress_callback=None):
        answer = self.request(BEGIN_IMAGE, struct.pack("<HHI", width, height, fnv1a(rgb)))
        if answer != struct.pack("<I", len(rgb)):
            raise RuntimeError("Tamanho RGB nao confirmado pelo Nios II")
        last_progress = -1
        for offset in range(0, len(rgb), self.chunk):
            block = rgb[offset:offset + self.chunk]
            answer = self.request(IMAGE_DATA, struct.pack("<I", offset) + block)
            end = offset + len(block)
            if answer != struct.pack("<I", end):
                raise RuntimeError("Posicao RGB nao confirmada pelo Nios II")
            progress = end * 10 // len(rgb)
            if progress != last_progress:
                if progress_callback is None:
                    print(f"RGB enviado: {end * 100 // len(rgb)}%", flush=True)
                else:
                    progress_callback(end * 100 // len(rgb))
                last_progress = progress

    def download(self, kind, size):
        data = bytearray()
        while len(data) < size:
            count = min(self.chunk, size - len(data))
            block = self.request(READ_OUTPUT, struct.pack("<BIH", kind, len(data), count))
            if len(block) != count:
                raise RuntimeError("Bloco de saida incompleto")
            data.extend(block)
        return bytes(data)


def metadata(data, width, height):
    if len(data) != METADATA.size:
        raise RuntimeError("Metadados incompletos")
    found, points, inliers, hw, sw, rgb_hash, mask_hash, debug_hash, a, b, c, mse, ymin, ymax, cycles = METADATA.unpack(data)
    if found not in (0, 1) or inliers > points:
        raise RuntimeError("Metadados invalidos")
    return {"width": width, "height": height, "found": bool(found), "points": points,
            "inliers": inliers, "poly": {"a": a, "b": b, "c": c}, "mse": mse,
            "y_min": ymin, "y_max": ymax, "hardware_models": hw, "software_models": sw,
            "input_hash": rgb_hash, "mask_hash": mask_hash, "debug_hash": debug_hash,
            "processing_cycles": cycles, "processing_seconds": cycles / 50_000_000,
            "iterations": 1000, "threshold": 1.0, "min_inliers": 50,
            "seed": 42, "thickness": 3, "precision": "double"}


def save_png(path, image):
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError(f"Falha ao codificar {path}")
    path.write_bytes(encoded.tobytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="Ex.: COM3")
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--baud", type=int, default=9600)
    parser.add_argument("--width", type=int, default=320)
    parser.add_argument("--height", type=int, default=180)
    parser.add_argument("--debug", action="store_true", help="Recebe tambem o RGB de debug gerado na FPGA")
    parser.add_argument("--output", type=Path, help="Prefixo dos arquivos de saida")
    parser.add_argument("--timeout", type=float, default=900, help="Limite do processamento em segundos")
    args = parser.parse_args()
    if not (1 <= args.width <= 960 and 1 <= args.height <= 540) or args.baud <= 0 or args.timeout <= 0:
        parser.error("Use dimensoes entre 1x1 e 960x540, baud e timeout positivos")
    image = cv2.imdecode(np.frombuffer(args.image.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Nao foi possivel abrir a imagem")
    image = cv2.resize(image, (args.width, args.height), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB).tobytes()
    prefix = args.output or (Path(__file__).resolve().parents[1] / "nios_software/results/uart" /
                             f"{args.image.stem}_{args.width}x{args.height}")
    prefix.parent.mkdir(parents=True, exist_ok=True)
    def output(suffix):
        return prefix.parent / (prefix.name + suffix)

    with serial.Serial(args.port, args.baud, timeout=0.25, write_timeout=3) as port:
        port.reset_input_buffer()
        client = ImageClient(port)
        max_width, max_height = client.hello()
        config = client.configure()
        if args.width > max_width or args.height > max_height:
            raise ValueError(f"Firmware limitado a {max_width}x{max_height}")
        print(f"Nios II identificado. RGB: {args.width}x{args.height}, {len(rgb)} bytes.")
        print(f"Envio a {args.baud} baud: pelo menos {len(rgb) * 10 / args.baud:.0f} s; aguarde.", flush=True)
        client.upload(rgb, args.width, args.height)
        print("Processando no Nios II...", flush=True)
        result = metadata(client.request(PROCESS, timeout=args.timeout), args.width, args.height)
        result.update(config)
        result["processing_seconds"] = result["processing_cycles"] / config["cpu_hz"]
        if result["input_hash"] != fnv1a(rgb):
            raise RuntimeError("Hash do RGB processado divergente")
        pixels = args.width * args.height
        packed = client.download(0, (pixels + 7) // 8)
        mask = np.unpackbits(np.frombuffer(packed, dtype=np.uint8), bitorder="little")[:pixels]
        if fnv1a(mask.tobytes()) != result["mask_hash"]:
            raise RuntimeError("Hash da mascara recebida divergente")
        output("_mask.bin").write_bytes(mask.tobytes())
        save_png(output("_mask.png"), mask.reshape(args.height, args.width) * 255)
        if args.debug:
            print("Recebendo RGB de debug; aguarde...", flush=True)
            debug = client.download(1, len(rgb))
            if fnv1a(debug) != result["debug_hash"]:
                raise RuntimeError("Hash do debug recebido divergente")
            debug = np.frombuffer(debug, dtype=np.uint8).reshape(args.height, args.width, 3)
            save_png(output("_debug.png"), cv2.cvtColor(debug, cv2.COLOR_RGB2BGR))
    output("_model.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Modelo encontrado: {result['found']}; pontos: {result['points']}; inliers: {result['inliers']}.")
    print(f"Modelos no hardware: {result['hardware_models']}; em software: {result['software_models']}.")
    print(f"Processamento: {result['processing_seconds']:.6f} s (sem transferencia UART).")
    print(f"OK: integridade do RGB e da mascara conferida. Saidas: {prefix}_*")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TimeoutError, serial.SerialException) as exc:
        raise SystemExit(f"ERRO: {exc}") from exc
