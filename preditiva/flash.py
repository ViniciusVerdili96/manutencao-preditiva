"""Compila e grava o firmware no ESP32: `python -m preditiva.flash`.

Usa o arduino-cli que vem com a Arduino IDE, mas mantém as ferramentas em uma pasta
própria: o compilador do ESP32 falha quando o caminho delas tem acentos, e a instalação
padrão da IDE fica dentro da pasta do usuário (como em "C:\\Users\\Usuário").
"""

import argparse
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .sources import NO_CONSOLE_WINDOW, SensorPortNotFound, find_serial_port

logger = logging.getLogger(__name__)

SKETCH_DIR = Path(__file__).resolve().parent.parent / "firmware" / "vibration_sensor"
SKETCH_FILE = SKETCH_DIR / "vibration_sensor.ino"
TOOLCHAIN_DIR = Path("C:/arduino-esp32")
BUILD_DIR = TOOLCHAIN_DIR / "build"
BUILD_BINARY = BUILD_DIR / "vibration_sensor.ino.bin"
CONFIG_FILE = TOOLCHAIN_DIR / "arduino-cli.yaml"

CORE = "esp32:esp32"
BOARD = "esp32:esp32:esp32"
# Com um cabo ruim, a gravação na velocidade padrão pode falhar e dar certo em uma mais baixa.
SLOW_UPLOAD_BOARD = f"{BOARD}:UploadSpeed=115200"
BOARD_INDEX_URL = "https://espressif.github.io/arduino-esp32/package_esp32_index.json"
IDE_CLI_PATH = Path("Programs/Arduino IDE/resources/app/lib/backend/resources/arduino-cli.exe")


class ArduinoCliNotFound(Exception):
    """A Arduino IDE (ou o arduino-cli avulso) não está instalada."""


def find_arduino_cli() -> str:
    bundled_with_ide = Path(os.environ.get("LOCALAPPDATA", "")) / IDE_CLI_PATH
    if bundled_with_ide.exists():
        return str(bundled_with_ide)
    standalone = shutil.which("arduino-cli")
    if standalone:
        return standalone
    raise ArduinoCliNotFound("arduino-cli não encontrado. Instale a Arduino IDE 2 e tente de novo.")


def write_config() -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        "board_manager:\n"
        "  additional_urls:\n"
        f"    - {BOARD_INDEX_URL}\n"
        "directories:\n"
        f"  data: '{TOOLCHAIN_DIR / 'data'}'\n"
        f"  downloads: '{TOOLCHAIN_DIR / 'downloads'}'\n"
        f"  user: '{TOOLCHAIN_DIR / 'user'}'\n",
        encoding="utf-8",
    )


def run_cli(cli: str, *arguments: str, silent: bool = False) -> None:
    """Com `silent`, não abre janelas nem escreve no terminal, para rodar por trás da interface."""
    options = (
        {"capture_output": True, "text": True, "errors": "replace", "creationflags": NO_CONSOLE_WINDOW}
        if silent
        else {}
    )
    subprocess.run([cli, *arguments, "--config-file", str(CONFIG_FILE)], check=True, **options)


def ensure_core_installed(cli: str, silent: bool = False) -> None:
    installed = subprocess.run(
        [cli, "core", "list", "--config-file", str(CONFIG_FILE)],
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
        creationflags=NO_CONSOLE_WINDOW,
    )
    if CORE in installed.stdout:
        return
    print("Instalando as ferramentas do ESP32 (só na primeira vez, baixa cerca de 2 GB)...")
    run_cli(cli, "core", "update-index", silent=silent)
    run_cli(cli, "core", "install", CORE, silent=silent)


def build_is_current() -> bool:
    return BUILD_BINARY.exists() and BUILD_BINARY.stat().st_mtime >= SKETCH_FILE.stat().st_mtime


def compile_firmware(cli: str, silent: bool = False) -> None:
    print("Compilando o firmware...")
    run_cli(cli, "compile", "--fqbn", BOARD, "--build-path", str(BUILD_DIR), str(SKETCH_DIR), silent=silent)


def upload_firmware(cli: str, port: str, silent: bool = False) -> None:
    print(f"Gravando na porta {port}...")
    upload = ("--port", port, "--input-dir", str(BUILD_DIR))
    try:
        run_cli(cli, "upload", "--fqbn", BOARD, *upload, silent=silent)
    except subprocess.CalledProcessError:
        print("A gravação falhou. Tentando de novo em uma velocidade menor...")
        run_cli(cli, "upload", "--fqbn", SLOW_UPLOAD_BOARD, *upload, silent=silent)


def install_firmware(port: str) -> bool:
    """Grava o firmware por trás da interface. Devolve False se não conseguir."""
    try:
        cli = find_arduino_cli()
        write_config()
        ensure_core_installed(cli, silent=True)
        if not build_is_current():
            compile_firmware(cli, silent=True)
        upload_firmware(cli, port, silent=True)
    except ArduinoCliNotFound as error:
        logger.error("%s", error)
        return False
    except subprocess.CalledProcessError as error:
        logger.error("Falha ao gravar o firmware na porta %s:\n%s", port, error.stdout)
        return False
    logger.info("Firmware gravado na porta %s", port)
    return True


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compila e grava o firmware no ESP32.")
    parser.add_argument("--port", help="porta serial do ESP32, como COM3 (padrão: detectar)")
    parser.add_argument("--compile-only", action="store_true", help="compila sem gravar na placa")
    return parser.parse_args()


def main() -> int:
    arguments = parse_arguments()
    try:
        cli = find_arduino_cli()
        # A porta é conferida antes porque compilar leva minutos.
        port = None if arguments.compile_only else arguments.port or find_serial_port()

        write_config()
        ensure_core_installed(cli)
        if arguments.compile_only or not build_is_current():
            compile_firmware(cli)
        if port is not None:
            try:
                upload_firmware(cli, port)
            except subprocess.CalledProcessError:
                print(
                    "Erro na gravação. Feche o Monitor Serial e o programa de monitoramento, que "
                    "pode estar minimizado perto do relógio, e tente de novo, segurando o botão "
                    "BOOT da placa até a gravação começar.",
                    file=sys.stderr,
                )
                return 1
    except (ArduinoCliNotFound, SensorPortNotFound) as error:
        print(f"Erro: {error}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"Erro ao executar o arduino-cli (código {error.returncode}).", file=sys.stderr)
        return 1

    print("Pronto." if port is None else "Firmware gravado com sucesso.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
