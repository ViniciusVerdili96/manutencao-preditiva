"""Fontes de amostras de aceleração: o sensor real (via USB) e um simulador."""

import logging
import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import serial
from serial.tools import list_ports

from .config import AcquisitionConfig

logger = logging.getLogger(__name__)

RawSample = tuple[int, int, int]

INT16_MIN = -32768
INT16_MAX = 32767
READ_TIMEOUT_S = 0.2
BUFFERED_SECONDS = 10
RECONNECT_INTERVAL_S = 2.0
# O firmware nunca fica mudo: ele manda amostras ou, sem o sensor, um erro por segundo.
FIRMWARE_SILENCE_LIMIT_S = 5.0
BOARD_RESET_PULSE_S = 0.1
SAMPLE_REPORT_INTERVAL_S = 10.0

NO_CONSOLE_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
USB_DEVICE_ID = re.compile(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", re.IGNORECASE)

DISCONNECTED_LABEL = "ESP32 DESCONECTADO"
FLASHING_LABEL = "GRAVANDO FIRMWARE"

# Parte dos clones do MPU-6050 trava e só volta a responder depois de ficar sem energia.
FIRMWARE_SENSOR_SILENT = "nao responde"
SENSOR_SILENT_HINT = (
    "O sensor não responde. Tire o cabo USB, conte até 10 e conecte de novo. "
    "Se continuar, confira os fios VCC, GND, SDA (D21) e SCL (D22)."
)

# Conversores USB-serial usados nas placas ESP32: (fabricante, produto) -> nome
USB_SERIAL_CHIPS = {
    (0x10C4, 0xEA60): "CP210x",
    (0x1A86, 0x7523): "CH340",
    (0x1A86, 0x55D4): "CH9102",
    (0x0403, 0x6001): "FT232",
}


class SensorPortNotFound(Exception):
    """Não foi possível descobrir sozinho em qual porta está o ESP32."""


class SampleSource(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...

    def read(self) -> np.ndarray:
        """Devolve as amostras recebidas desde a última leitura, em g, no formato (n, 3)."""
        ...

    @property
    def error(self) -> str | None:
        """Descreve o problema atual da fonte, se houver."""
        ...

    @property
    def status_label(self) -> str:
        """Texto curto que diz de onde vêm os dados."""
        ...

    @property
    def connected_port(self) -> str | None:
        """Porta da placa que está respondendo, se houver."""
        ...


def find_chip_without_port() -> str | None:
    """Nome do conversor USB conectado que ainda não virou porta serial: falta o driver dele."""
    try:
        devices = subprocess.run(
            ["pnputil", "/enum-devices", "/connected"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            creationflags=NO_CONSOLE_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for vendor, product in USB_DEVICE_ID.findall(devices):
        chip = USB_SERIAL_CHIPS.get((int(vendor, 16), int(product, 16)))
        if chip:
            return chip
    return None


def is_usb_serial_chip(port_name: str) -> bool:
    return any(
        port.device == port_name and (port.vid, port.pid) in USB_SERIAL_CHIPS
        for port in list_ports.comports()
    )


def find_serial_port() -> str:
    ports = list(list_ports.comports())
    esp32_candidates = [port for port in ports if (port.vid, port.pid) in USB_SERIAL_CHIPS]

    if len(esp32_candidates) == 1:
        return esp32_candidates[0].device
    if len(esp32_candidates) > 1:
        names = ", ".join(port.device for port in esp32_candidates)
        raise SensorPortNotFound(f"Há mais de uma placa conectada ({names}). Escolha com --port.")
    if len(ports) == 1:
        return ports[0].device
    if not ports:
        chip = find_chip_without_port()
        if chip:
            raise SensorPortNotFound(
                f"A placa foi detectada, mas falta o driver {chip}. O Windows costuma instalá-lo "
                "sozinho em cerca de 1 minuto, com internet. Se demorar, veja a pasta drivers."
            )
        raise SensorPortNotFound(
            "ESP32 não conectado. Conecte a placa com um cabo USB de dados (alguns só carregam)."
        )
    names = ", ".join(port.device for port in ports)
    raise SensorPortNotFound(f"Não identifiquei o ESP32 entre as portas {names}. Escolha com --port.")


def parse_sample(line: bytes) -> RawSample | None:
    """Interpreta uma linha `ax,ay,az`. Devolve None se ela estiver corrompida."""
    fields = line.split(b",")
    if len(fields) != 3:
        return None
    try:
        ax, ay, az = (int(field) for field in fields)
    except ValueError:
        return None
    if not all(INT16_MIN <= value <= INT16_MAX for value in (ax, ay, az)):
        return None
    return ax, ay, az


class SensorStreamDecoder:
    """Separa os bytes recebidos da USB em amostras e mensagens do firmware."""

    def __init__(self) -> None:
        self._partial_line = b""
        self._synchronized = False

    def feed(self, data: bytes) -> tuple[list[RawSample], list[str]]:
        lines = (self._partial_line + data).split(b"\n")
        self._partial_line = lines.pop()

        # Ao abrir a porta com o firmware já rodando, a primeira linha chega cortada.
        if lines and not self._synchronized:
            lines.pop(0)
            self._synchronized = True

        samples: list[RawSample] = []
        messages: list[str] = []
        for line in lines:
            if line.startswith(b"#"):
                messages.append(line.decode("ascii", errors="replace").strip())
            elif (sample := parse_sample(line)) is not None:
                samples.append(sample)
        return samples, messages


class SerialSource:
    """Lê o ESP32 em uma thread própria, para a interface nunca atrasar a recepção.

    A thread procura a placa sozinha e volta a procurar se o cabo sair, então o programa
    pode ser aberto antes de a placa ser conectada. Com `install_firmware`, uma placa que
    não responde recebe o firmware. Essa função recebe a porta e diz se a gravação deu certo.
    """

    def __init__(
        self,
        config: AcquisitionConfig,
        port_name: str | None = None,
        install_firmware: Callable[[str], bool] | None = None,
    ) -> None:
        self._counts_per_g = config.counts_per_g
        self._baud_rate = config.baud_rate
        self._fixed_port = port_name
        self._install_firmware = install_firmware
        self._firmware_just_installed = False
        self._samples: deque[RawSample] = deque(maxlen=config.sample_rate_hz * BUFFERED_SECONDS)
        self._stop_requested = threading.Event()
        self._thread = threading.Thread(target=self._run, name="sensor-serial", daemon=True)
        self._connection: serial.SerialBase | None = None
        self._error: str | None = "Procurando o ESP32..."
        self._status_label = DISCONNECTED_LABEL
        self._connected_port: str | None = None

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def status_label(self) -> str:
        return self._status_label

    @property
    def connected_port(self) -> str | None:
        return self._connected_port

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop_requested.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2 * READ_TIMEOUT_S)

    def read(self) -> np.ndarray:
        raw_samples = [self._samples.popleft() for _ in range(len(self._samples))]
        return np.array(raw_samples, dtype=float).reshape(-1, 3) / self._counts_per_g

    def _run(self) -> None:
        while not self._stop_requested.is_set():
            try:
                self._serve_port(self._fixed_port or find_serial_port())
            except SensorPortNotFound as error:
                self._firmware_just_installed = False
                self._show_problem(str(error))
            except (serial.SerialException, OSError) as error:
                logger.warning("Conexão com o ESP32 perdida: %s", error)
                self._firmware_just_installed = False
                self._show_problem("A conexão com o ESP32 foi perdida. Confira o cabo USB.")
            self._stop_requested.wait(RECONNECT_INTERVAL_S)

    def _serve_port(self, port_name: str) -> None:
        try:
            connection = self._open_connection(port_name)
        except (serial.SerialException, OSError) as error:
            logger.warning("Não foi possível abrir %s: %s", port_name, error)
            self._show_problem(
                f"Não foi possível abrir a porta {port_name}. Confira o cabo e feche o Monitor "
                "Serial e outras janelas deste programa, que pode estar minimizado perto do relógio."
            )
            return

        self._connection = connection
        try:
            board_answered = self._read_connection(connection, port_name)
        finally:
            self._connection = None
            connection.close()
        if not board_answered:
            self._handle_silent_board(port_name)

    def _open_connection(self, port_name: str) -> serial.SerialBase:
        connection = serial.serial_for_url(
            port_name, baudrate=self._baud_rate, timeout=READ_TIMEOUT_S, do_not_open=True
        )
        # Com DTR e RTS em nível baixo, abrir a porta não reinicia o ESP32.
        connection.dtr = False
        connection.rts = False
        connection.open()
        connection.reset_input_buffer()
        return connection

    def _read_connection(self, connection: serial.SerialBase, port_name: str) -> bool:
        """Repassa as amostras até pedirem para parar. Devolve False se a placa nunca responder."""
        self._error = f"ESP32 encontrado na porta {port_name}. Aguardando a resposta da placa..."
        decoder = SensorStreamDecoder()
        board_answered = False
        board_was_reset = False
        waiting_since = last_report_at = time.monotonic()
        samples_since_report = 0
        while not self._stop_requested.is_set():
            samples, messages = decoder.feed(connection.read(connection.in_waiting or 1))
            samples_since_report += len(samples)
            if time.monotonic() - last_report_at >= SAMPLE_REPORT_INTERVAL_S:
                now = time.monotonic()
                logger.info("Leituras do sensor: %.0f por segundo", samples_since_report / (now - last_report_at))
                last_report_at = now
                samples_since_report = 0
            if (samples or messages) and not board_answered:
                board_answered = True
                self._firmware_just_installed = False
                self._status_label = f"ESP32 CONECTADO · {port_name}"
                self._connected_port = port_name
            if samples:
                self._samples.extend(samples)
                self._error = None
            for message in messages:
                self._handle_message(message)
            if not board_answered and time.monotonic() - waiting_since > FIRMWARE_SILENCE_LIMIT_S:
                if board_was_reset:
                    return False
                self._reset_board(connection)
                board_was_reset = True
                waiting_since = time.monotonic()
        return True

    @staticmethod
    def _reset_board(connection: serial.SerialBase) -> None:
        """Ao ligar o cabo, a placa às vezes entra no modo de gravação e fica muda até reiniciar."""
        connection.rts = True
        connection.dtr = False  # alguns drivers só aplicam o RTS quando o DTR também é escrito
        time.sleep(BOARD_RESET_PULSE_S)
        connection.rts = False
        connection.dtr = False

    def _handle_silent_board(self, port_name: str) -> None:
        can_install = self._install_firmware is not None and (
            self._fixed_port is not None or is_usb_serial_chip(port_name)
        )
        if not can_install:
            self._error = (
                f"A placa na porta {port_name} não respondeu. Grave o firmware com "
                "python -m preditiva.flash."
            )
        elif self._firmware_just_installed:
            self._error = (
                "O firmware foi gravado, mas a placa não respondeu. "
                "Desconecte o cabo USB e conecte de novo."
            )
        else:
            self._status_label = FLASHING_LABEL
            self._error = "Gravando o firmware no ESP32. Não desconecte o cabo: leva cerca de 30 s."
            self._firmware_just_installed = self._install_firmware(port_name)
            self._status_label = DISCONNECTED_LABEL
            if not self._firmware_just_installed:
                self._error = (
                    "Não foi possível gravar o firmware. Segure o botão BOOT da placa: "
                    "o programa vai tentar de novo em alguns segundos."
                )

    def _show_problem(self, description: str) -> None:
        self._error = description
        self._status_label = DISCONNECTED_LABEL
        self._connected_port = None

    def _handle_message(self, message: str) -> None:
        logger.info("Firmware: %s", message)
        if message.startswith("#ERRO"):
            description = message.removeprefix("#ERRO").strip()
            self._error = SENSOR_SILENT_HINT if FIRMWARE_SENSOR_SILENT in description else description
        elif message.startswith("#OK"):
            self._error = None


@dataclass(frozen=True)
class SimulatedSpeed:
    rotor_hz: float
    rotor_g: float
    electrical_g: float  # zumbido do motor, no dobro da frequência da rede


SIMULATED_SPEEDS = {
    0: SimulatedSpeed(rotor_hz=0.0, rotor_g=0.0, electrical_g=0.0),
    1: SimulatedSpeed(rotor_hz=18.5, rotor_g=0.030, electrical_g=0.012),
    2: SimulatedSpeed(rotor_hz=23.0, rotor_g=0.055, electrical_g=0.016),
}
ELECTRICAL_HZ = 120.0
SENSOR_NOISE_G = 0.007
AMPLITUDE_WANDER_HZ = 0.7
AMPLITUDE_WANDER_RATIO = 0.05


class SimulatedSource:
    """Imita o ventilador, para testar o programa sem nenhum hardware conectado."""

    def __init__(
        self,
        config: AcquisitionConfig,
        speed: int = 1,
        seed: int | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.speed = speed
        self._sample_rate_hz = config.sample_rate_hz
        self._clock = clock
        self._random = np.random.default_rng(seed)
        self._next_sample_index = 0
        self._last_read_at = clock()

    @property
    def error(self) -> str | None:
        return None

    @property
    def status_label(self) -> str:
        return "MODO SIMULADO"

    @property
    def connected_port(self) -> str | None:
        return None

    def start(self) -> None:
        self._last_read_at = self._clock()

    def stop(self) -> None:
        pass

    def read(self) -> np.ndarray:
        elapsed_s = self._clock() - self._last_read_at
        count = int(elapsed_s * self._sample_rate_hz)
        self._last_read_at += count / self._sample_rate_hz
        return self.generate(count)

    def generate(self, count: int) -> np.ndarray:
        """Gera as próximas `count` amostras, sem depender do tempo real."""
        profile = SIMULATED_SPEEDS[self.speed]
        indices = np.arange(self._next_sample_index, self._next_sample_index + count)
        self._next_sample_index += count
        t = indices / self._sample_rate_hz

        rotor_phase = 2 * np.pi * profile.rotor_hz * t
        wander = 1 + AMPLITUDE_WANDER_RATIO * np.sin(2 * np.pi * AMPLITUDE_WANDER_HZ * t)
        rotor = profile.rotor_g * wander
        electrical = profile.electrical_g * np.sin(2 * np.pi * ELECTRICAL_HZ * t)

        samples = np.column_stack(
            (
                rotor * np.sin(rotor_phase),
                0.8 * rotor * np.cos(rotor_phase),
                0.3 * rotor * np.sin(2 * rotor_phase) + electrical + 1.0,  # 1 g da gravidade
            )
        )
        return samples + self._random.normal(0.0, SENSOR_NOISE_G, samples.shape)
