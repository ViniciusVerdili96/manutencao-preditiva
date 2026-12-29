"""Ponto de entrada: `python -m preditiva` (sensor real) ou `--simulate` (sem hardware)."""

import argparse
import ctypes
import logging
import os
import sys
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from .config import AppConfig
from .flash import install_firmware
from .fleet import Fleet
from .monitor import VibrationMonitor
from .sources import SampleSource, SerialSource, SimulatedSource
from .theme import apply_theme
from .tray import TrayMonitor
from .ui import MonitorWindow

DATA_ROOT = Path(__file__).resolve().parent.parent / "data"
LOG_FILE = DATA_ROOT / "preditiva.log"
LOG_FILE_MAX_BYTES = 1_000_000


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Monitor de vibração em tempo real.")
    parser.add_argument("--port", help="porta serial do ESP32, como COM3 (padrão: detectar)")
    parser.add_argument("--simulate", action="store_true", help="usa dados simulados, sem hardware")
    parser.add_argument(
        "--auto-flash",
        action="store_true",
        help="grava o firmware sozinho em uma placa conectada que não responder",
    )
    return parser.parse_args()


def create_source(arguments: argparse.Namespace, config: AppConfig) -> SampleSource:
    if arguments.simulate:
        return SimulatedSource(config.acquisition)
    return SerialSource(
        config.acquisition, arguments.port, install_firmware if arguments.auto_flash else None
    )


def data_dir(simulated: bool) -> Path:
    # Pastas separadas: um erro de teste não pode virar o "primeiro erro" do sensor real.
    return DATA_ROOT / ("simulated" if simulated else "sensor")


def create_monitor(config: AppConfig, fleet: Fleet, simulated: bool) -> VibrationMonitor:
    # Só o sensor real guarda a referência: o ensaio simulado sempre começa pela calibração.
    if simulated:
        return VibrationMonitor(config, on_fault=fleet.register_fault)
    return VibrationMonitor(
        config, on_fault=fleet.register_fault, on_calibrated=fleet.save_reference
    )


def configure_logging() -> None:
    # O arquivo guarda o que o firmware disse, para investigar um problema depois de fechar a janela.
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(LOG_FILE, maxBytes=LOG_FILE_MAX_BYTES, backupCount=1, encoding="utf-8"),
        ],
    )


def main() -> int:
    arguments = parse_arguments()
    configure_logging()
    config = AppConfig()

    source = create_source(arguments, config)
    source.start()

    application = QApplication(sys.argv)
    apply_theme(application)
    pg.setConfigOptions(antialias=True)
    fleet = Fleet(config.customers, data_dir(arguments.simulate))
    monitor = create_monitor(config, fleet, arguments.simulate)
    window = MonitorWindow(source, monitor, config, fleet)
    if QSystemTrayIcon.isSystemTrayAvailable():
        TrayMonitor(window)
    window.showMaximized()
    try:
        return application.exec()
    finally:
        source.stop()


def end_process(exit_code: int) -> None:
    """Encerra sem a finalização normal, porque destruir os objetos do Qt às vezes derruba o processo.

    Sair por `sys.exit` ou `os._exit` passa por essa etapa, e o erro deixaria o console do
    `iniciar.bat` parado depois de fechar a janela. Os registros já estão gravados a esta altura.
    """
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), exit_code)
    os._exit(exit_code)


def run() -> None:
    end_process(main())


if __name__ == "__main__":
    run()
