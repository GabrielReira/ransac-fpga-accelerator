"""Executa o teste na placa conforme demonstracao.json."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import struct
import sys
import time

import cv2
import numpy as np
import serial

from uart_image import ImageClient, PROCESS, fnv1a, metadata, save_png

ROOT = Path(__file__).resolve().parents[1]
CONFIG_FILE = Path(__file__).with_suffix(".json")
BUILD = ROOT / "nios_software/build/nios/demonstracao"
OUTPUT = ROOT / "nios_software/results/demonstracao"
SECTIONS = ["Total", "Pre-processamento", "Amostragem", "Modelo", "Consenso",
            "Refinamento", "Erro/selecao", "Renderizacao"]


def load_config(path):
    config = json.loads(path.read_text(encoding="utf-8"))
    fields = {"imagem", "aceleracao", "porta", "largura", "altura", "iteracoes",
              "threshold", "min_inliers", "seed", "espessura", "debug", "timeout", "quartus"}
    if not isinstance(config, dict) or set(config) != fields:
        raise ValueError("Confira os campos de demonstracao.json")
    for key in ("aceleracao", "debug"):
        if type(config[key]) is not bool:
            raise ValueError(f"{key} deve ser true ou false")
    bounds = {"largura": (1, 960), "altura": (1, 540), "iteracoes": (1, 0xffffffff),
              "min_inliers": (3, 4096), "seed": (0, 0xffffffff), "espessura": (1, 0x7fffffff)}
    for key, (low, high) in bounds.items():
        value = config[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} deve ser inteiro entre {low} e {high}")
    for key in ("threshold", "timeout"):
        value = config[key]
        try:
            valid = type(value) in (int, float) and math.isfinite(value) and value > 0
        except OverflowError:
            valid = False
        if not valid:
            raise ValueError(f"{key} deve ser positivo e finito")
    squared = float(config["threshold"]) * float(config["threshold"])
    if not math.isfinite(squared) or squared == 0:
        raise ValueError("threshold ao quadrado deve ser positivo e finito")
    for key in ("imagem", "porta", "quartus"):
        if not isinstance(config[key], str) or not config[key].strip():
            raise ValueError(f"{key} deve conter um texto")
    name = config["imagem"]
    if "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError("imagem deve conter somente o nome, sem pasta")
    return config


def firmware_paths():
    return {False: BUILD / "sem-acelerador/uart_image.elf",
            True: BUILD / "com-acelerador/uart_image.elf"}


def load_firmware(config, paths, log_path):
    quartus = Path(config["quartus"])
    objcopy = quartus.parent / "nios2eds/bin/gnu/H-x86_64-mingw32/bin/nios2-elf-objcopy.exe"
    loader = quartus / "bin64/nios2-gdb-server.exe"
    for path in (*paths.values(), objcopy, loader):
        if not path.is_file():
            raise FileNotFoundError(f"Arquivo nao encontrado: {path}. Veja docs/demonstracao.md.")
    pair_hash = hashlib.sha256()
    for mode in (False, True):
        pair_hash.update(paths[mode].read_bytes())
    elf = paths[config["aceleracao"]]
    srec = elf.with_suffix(".srec")
    commands = [[str(objcopy), "-O", "srec", str(elf), str(srec)],
                [str(loader), "--cable", "USB-Blaster [USB-0]", "--device", "1",
                 "--go", "--tcpport", "none", str(srec)]]
    with log_path.open("w", encoding="utf-8") as log:
        for command in commands:
            process = subprocess.run(command, capture_output=True, text=True,
                                     encoding="utf-8", errors="replace", timeout=120)
            log.write(process.stdout + process.stderr); log.flush()
            if process.returncode:
                raise RuntimeError(f"Falha na carga. Confira a placa, o .sof e {log_path}")
        if "Verified OK" not in process.stdout or "Starting processor" not in process.stdout:
            raise RuntimeError(f"Carga nao confirmada. Confira {log_path}")
    return pair_hash.hexdigest()


def comparison_key(config, info, rgb, firmware_hash):
    keys = ("largura", "altura", "iteracoes", "threshold", "min_inliers", "seed", "espessura")
    return {**{key: config[key] for key in keys}, "cpu_hz": info["cpu_hz"],
            "precision": info["precision"], "rgb_sha256": hashlib.sha256(rgb).hexdigest(),
            "firmware_pair_sha256": firmware_hash}


def wait_for_board(client):
    # O download inicia a CPU antes de a inicializacao da RAM e da UART terminar.
    deadline = time.monotonic() + 20
    while True:
        try:
            return client.hello()
        except TimeoutError:
            if time.monotonic() >= deadline:
                raise
            client.port.reset_input_buffer()


def compare_previous(current, prefix, other_prefix):
    other_file = Path(str(other_prefix) + "_model.json")
    if not other_file.exists():
        return None
    other = json.loads(other_file.read_text(encoding="utf-8"))
    if other.get("comparison_key") != current["comparison_key"]:
        return None
    if other.get("acceleration") != (not current["acceleration"]):
        return None
    same_fields = ("found", "points", "inliers", "poly", "mse", "y_min", "y_max")
    if any(other[key] != current[key] for key in same_fields):
        raise RuntimeError("Os modos produziram modelos ou contagens diferentes; confira os resultados salvos.")
    if Path(str(prefix) + "_mask.bin").read_bytes() != Path(str(other_prefix) + "_mask.bin").read_bytes():
        raise RuntimeError("Os modos produziram mascaras diferentes; confira os resultados salvos.")
    software, accelerated = (other, current) if current["acceleration"] else (current, other)
    if not accelerated["hardware_models"]:
        raise RuntimeError("Nenhum modelo usou o hardware; este teste nao demonstra uso do acelerador.")
    if not software["processing_cycles"] or not accelerated["processing_cycles"]:
        raise RuntimeError("Tempo de processamento invalido")
    return {"software_seconds": software["processing_seconds"],
            "accelerated_seconds": accelerated["processing_seconds"],
            "speedup": software["processing_cycles"] / accelerated["processing_cycles"]}


def run(config):
    image_path = ROOT / "python/test_images" / (config["imagem"] + ".jpg")
    image = cv2.imdecode(np.frombuffer(image_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Nao foi possivel abrir {image_path}")
    width, height = config["largura"], config["altura"]
    image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB).tobytes()
    mode = "com-acelerador" if config["aceleracao"] else "sem-acelerador"
    opposite = "sem-acelerador" if config["aceleracao"] else "com-acelerador"
    folder = OUTPUT / mode
    folder.mkdir(parents=True, exist_ok=True)
    prefix = folder / config["imagem"]
    print(f"Imagem: {config['imagem']} | {width}x{height}")
    print("Modo: " + ("com acelerador" if config["aceleracao"] else "sem acelerador"))
    print(f"Iteracoes: {config['iteracoes']} | Threshold: {config['threshold']} | Seed: {config['seed']}")
    print(f"Minimo de inliers: {config['min_inliers']} | Espessura: {config['espessura']}")
    print("Carregando programa na placa...", flush=True)
    firmware_hash = load_firmware(config, firmware_paths(), folder / "carregamento.log")
    print("Programa carregado e verificado.", flush=True)
    with serial.Serial(config["porta"], 9600, timeout=.25, write_timeout=3) as port:
        port.reset_input_buffer()
        client = ImageClient(port)
        max_width, max_height = wait_for_board(client)
        if width > max_width or height > max_height:
            raise ValueError("Imagem maior que o limite do firmware")
        info = client.configure(config["iteracoes"], config["threshold"], config["min_inliers"],
                                config["seed"], config["espessura"])
        if info["acceleration"] != config["aceleracao"]:
            raise RuntimeError("O firmware carregado nao corresponde ao modo escolhido")
        print(f"Nios II: {info['cpu_hz'] / 1_000_000:g} MHz | double | UART {config['porta']}, 9600 baud")
        client.upload(rgb, width, height,
                      progress_callback=lambda p: print(f"Enviando imagem: {p:3d}%", end="\r", flush=True))
        print("\nProcessando na placa...", flush=True)
        result = metadata(client.request(PROCESS, timeout=config["timeout"]), width, height)
        profile = client.profile()
        if (profile["acceleration"] != info["acceleration"] or profile["cpu_hz"] != info["cpu_hz"] or
                profile["cycles"][0] != result["processing_cycles"]):
            raise RuntimeError("Perfil e resultado do processamento divergem")
        result.update(info)
        result["processing_seconds"] = result["processing_cycles"] / info["cpu_hz"]
        result["profile_cycles"] = dict(zip(SECTIONS, profile["cycles"]))
        if result["input_hash"] != fnv1a(rgb):
            raise RuntimeError("RGB recebido pela placa diverge da entrada")
        print("Recebendo resultado...", flush=True)
        packed = client.download(0, (width * height + 7) // 8)
        mask = np.unpackbits(np.frombuffer(packed, np.uint8), bitorder="little")[:width * height]
        if fnv1a(mask.tobytes()) != result["mask_hash"]:
            raise RuntimeError("Mascara recebida com hash divergente")
        Path(str(prefix) + "_mask.bin").write_bytes(mask.tobytes())
        save_png(Path(str(prefix) + "_mask.png"), mask.reshape(height, width) * 255)
        if config["debug"]:
            print("Recebendo imagem de debug...", flush=True)
            debug = client.download(1, len(rgb))
            if fnv1a(debug) != result["debug_hash"]:
                raise RuntimeError("Debug recebido com hash divergente")
            pixels = np.frombuffer(debug, np.uint8).reshape(height, width, 3)
            save_png(Path(str(prefix) + "_debug.png"), cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR))
    result["comparison_key"] = comparison_key(config, info, rgb, firmware_hash)
    result_file = Path(str(prefix) + "_model.json")
    result_file.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"\nFaixa encontrada: {'sim' if result['found'] else 'nao'}")
    print(f"Pontos: {result['points']} | Inliers: {result['inliers']}")
    print(f"Modelos no hardware: {result['hardware_models']} | Em software: {result['software_models']}")
    print(f"Hash RGB: 0x{result['input_hash']:08x} | Mascara: 0x{result['mask_hash']:08x}")
    print("\nPerfil do processamento")
    for name, cycles in result["profile_cycles"].items():
        print(f"{name:<20} {cycles / info['cpu_hz']:>10.6f} s")
    print("\nIntegridade da entrada e da mascara: OK")
    paired = compare_previous(result, prefix, OUTPUT / opposite / config["imagem"])
    if paired:
        result["comparison"] = paired
        result_file.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        print(f"Comparando com a ultima execucao salva do modo {opposite.replace('-', ' ')}.")
        print("Resultados iguais entre os dois modos.")
        print(f"Sem acelerador: {paired['software_seconds']:.6f} s")
        print(f"Com acelerador: {paired['accelerated_seconds']:.6f} s")
        print(f"Ganho: {paired['speedup']:.3f}x")
    else:
        print(f"Nao ha execucao salva compativel do modo {opposite.replace('-', ' ')}.")
        print("Execute o outro modo com a mesma configuracao para calcular o ganho.")
    print(f"Resultados: {folder.relative_to(ROOT)}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG_FILE)
    args = parser.parse_args()
    run(load_config(args.config))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, TimeoutError, struct.error,
            subprocess.SubprocessError, serial.SerialException) as exc:
        raise SystemExit(f"ERRO: {exc}") from exc
