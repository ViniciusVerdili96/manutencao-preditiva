import socket
import subprocess
import time

import numpy as np
import pytest

from preditiva import sources
from preditiva.config import AcquisitionConfig
from preditiva.sources import (
    DISCONNECTED_LABEL,
    SENSOR_SILENT_HINT,
    SensorPortNotFound,
    SensorStreamDecoder,
    SerialSource,
    SimulatedSource,
    find_chip_without_port,
    find_serial_port,
    parse_sample,
)

CONFIG = AcquisitionConfig()


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (b"100,-200,8192", (100, -200, 8192)),
        (b"-32768,0,32767", (-32768, 0, 32767)),
        (b"100,200", None),
        (b"100,200,300,400", None),
        (b"1a0,200,300", None),
        (b"", None),
        (b"40000,0,0", None),
        (b"\xff\xfe,0,0", None),
    ],
)
def test_parse_sample(line, expected):
    assert parse_sample(line) == expected


def synchronized_decoder() -> SensorStreamDecoder:
    decoder = SensorStreamDecoder()
    decoder.feed(b"linha cortada\n")
    return decoder


def test_decoder_discards_the_first_cut_line():
    samples, _ = SensorStreamDecoder().feed(b"0,-200,8192\n1,2,3\n")

    assert samples == [(1, 2, 3)]


def test_decoder_joins_lines_split_between_usb_packets():
    decoder = synchronized_decoder()

    first, _ = decoder.feed(b"1,2,3\n4,")
    second, _ = decoder.feed(b"5,6\n")

    assert first == [(1, 2, 3)]
    assert second == [(4, 5, 6)]


def test_decoder_separates_messages_and_skips_corrupted_lines():
    samples, messages = synchronized_decoder().feed(b"#OK sensor iniciado\r\n1,2,3\nlixo\n7,8,9\n")

    assert samples == [(1, 2, 3), (7, 8, 9)]
    assert messages == ["#OK sensor iniciado"]


def wait_until(condition, timeout_s: float = 3.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    pytest.fail("A condição não foi atingida a tempo.")


@pytest.fixture
def fast_timing(monkeypatch):
    monkeypatch.setattr(sources, "RECONNECT_INTERVAL_S", 0.01)
    monkeypatch.setattr(sources, "FIRMWARE_SILENCE_LIMIT_S", 0.1)


@pytest.fixture
def start_source():
    started = []

    def start(*args, **kwargs) -> SerialSource:
        source = SerialSource(CONFIG, *args, **kwargs)
        source.start()
        started.append(source)
        return source

    yield start
    for source in started:
        source.stop()


@pytest.fixture
def loopback_source(start_source):
    # "loop://" é uma porta virtual do pyserial: o que é escrito nela volta para a leitura.
    source = start_source("loop://")
    wait_until(lambda: source._connection is not None)
    return source


def test_serial_source_delivers_samples_in_g_through_a_real_port(loopback_source):
    loopback_source._connection.write(b"descartada\n8192,-4096,0\n0,0,16384\n")

    received = []

    def collect() -> bool:
        received.extend(loopback_source.read())
        return len(received) == 2

    wait_until(collect)
    assert np.array(received) == pytest.approx(np.array([[1.0, -0.5, 0.0], [0.0, 0.0, 2.0]]))


def test_serial_source_exposes_firmware_errors_until_they_clear(loopback_source):
    loopback_source._connection.write(b"descartada\n#ERRO cabo de teste solto\r\n")
    wait_until(lambda: loopback_source.error == "cabo de teste solto")

    loopback_source._connection.write(b"#OK sensor iniciado\r\n")
    wait_until(lambda: loopback_source.error is None)


def test_silent_sensor_error_says_to_power_it_off_and_check_the_wires(loopback_source):
    loopback_source._connection.write(b"descartada\n#ERRO MPU-6050 nao responde: confira VCC\r\n")

    wait_until(lambda: loopback_source.error == SENSOR_SILENT_HINT)

    assert "cabo USB" in loopback_source.error
    assert "D21" in loopback_source.error


def test_samples_clear_the_waiting_message_even_if_the_ok_line_was_missed(loopback_source):
    assert "Aguardando" in loopback_source.error
    assert loopback_source.status_label == DISCONNECTED_LABEL
    assert loopback_source.connected_port is None

    loopback_source._connection.write(b"descartada\n1,2,3\n")

    wait_until(lambda: loopback_source.error is None)
    assert loopback_source.status_label == "ESP32 CONECTADO · loop://"
    assert loopback_source.connected_port == "loop://"


def test_board_without_sensor_counts_as_connected(loopback_source):
    loopback_source._connection.write(b"descartada\n#ERRO MPU-6050 nao responde\r\n")

    wait_until(lambda: loopback_source.connected_port == "loop://")

    assert loopback_source.error == SENSOR_SILENT_HINT


def test_serial_source_read_without_data_returns_an_empty_array(loopback_source):
    assert loopback_source.read().shape == (0, 3)


def test_source_waits_for_the_board_and_connects_when_it_appears(start_source, fast_timing, monkeypatch):
    board = {"port": None}

    def fake_find_port() -> str:
        if board["port"] is None:
            raise SensorPortNotFound("ESP32 não conectado.")
        return board["port"]

    monkeypatch.setattr(sources, "find_serial_port", fake_find_port)
    source = start_source()
    wait_until(lambda: source.error == "ESP32 não conectado.")
    assert source.status_label == DISCONNECTED_LABEL

    board["port"] = "loop://"
    wait_until(lambda: source._connection is not None)
    source._connection.write(b"descartada\n1,2,3\n")

    wait_until(lambda: source.error is None)
    assert source.status_label == "ESP32 CONECTADO · loop://"


def test_silent_board_is_reset_before_receiving_the_firmware(start_source, fast_timing, monkeypatch):
    installs = []
    resets = []

    def answer_after_the_reset(connection) -> None:
        resets.append(connection)
        connection.write(b"descartada\n1,2,3\n")

    monkeypatch.setattr(SerialSource, "_reset_board", staticmethod(answer_after_the_reset))
    source = start_source("loop://", install_firmware=lambda port: installs.append(port) or True)

    wait_until(lambda: source.error is None)

    assert len(resets) == 1
    assert not installs


class FakeBoard:
    """Imita o ESP32 do outro lado de uma conexão de rede, que pode cair como um cabo USB."""

    def __init__(self) -> None:
        self._server = socket.create_server(("127.0.0.1", 0))
        self._server.settimeout(3.0)
        self.url = f"socket://127.0.0.1:{self._server.getsockname()[1]}"
        self._client: socket.socket | None = None

    def plug_in(self) -> None:
        self._client, _ = self._server.accept()

    def send(self, data: bytes) -> None:
        self._client.sendall(data)

    def unplug(self) -> None:
        self._client.close()

    def close(self) -> None:
        self._server.close()


@pytest.fixture
def fake_board():
    board = FakeBoard()
    yield board
    board.close()


def test_source_reconnects_after_the_cable_comes_out(start_source, fast_timing, fake_board):
    def board_streams_until_source_is_connected() -> bool:
        # Como o firmware real, envia sem parar: o que chega no instante da conexão é descartado.
        fake_board.send(b"1,2,3\n")
        return source.error is None and source.status_label != DISCONNECTED_LABEL

    source = start_source(fake_board.url)
    fake_board.plug_in()
    wait_until(board_streams_until_source_is_connected)

    fake_board.unplug()
    wait_until(lambda: source.status_label == DISCONNECTED_LABEL)
    assert source.connected_port is None

    fake_board.plug_in()
    wait_until(board_streams_until_source_is_connected)


def test_busy_port_explains_what_to_close(start_source, fast_timing):
    source = start_source("COM99")

    wait_until(lambda: source.error is not None and "COM99" in source.error)

    assert "Monitor Serial" in source.error
    assert source.status_label == DISCONNECTED_LABEL


def test_silent_board_receives_the_firmware_only_once(start_source, fast_timing):
    installs = []

    def install(port: str) -> bool:
        installs.append(port)
        return True

    source = start_source("loop://", install_firmware=install)

    wait_until(lambda: source.error is not None and "foi gravado" in source.error)
    assert installs == ["loop://"]


def test_failed_installation_asks_for_the_boot_button_and_tries_again(start_source, fast_timing):
    installs = []

    def install(port: str) -> bool:
        installs.append(port)
        return False

    source = start_source("loop://", install_firmware=install)

    wait_until(lambda: len(installs) >= 2)
    wait_until(lambda: source.error is not None and "BOOT" in source.error)


def test_board_that_answers_never_receives_the_firmware(start_source, monkeypatch):
    monkeypatch.setattr(sources, "FIRMWARE_SILENCE_LIMIT_S", 0.2)
    installs = []
    source = start_source("loop://", install_firmware=lambda port: installs.append(port) or True)
    wait_until(lambda: source._connection is not None)

    source._connection.write(b"descartada\n#ERRO MPU-6050 nao responde\r\n")
    wait_until(lambda: source.error == SENSOR_SILENT_HINT)
    time.sleep(0.4)

    assert not installs


def test_without_permission_a_silent_board_is_only_reported(start_source, fast_timing):
    source = start_source("loop://")

    wait_until(lambda: source.error is not None and "preditiva.flash" in source.error)


def test_unknown_device_found_automatically_is_not_overwritten(start_source, fast_timing, monkeypatch):
    monkeypatch.setattr(sources, "find_serial_port", lambda: "loop://")
    monkeypatch.setattr(sources, "is_usb_serial_chip", lambda port: False)
    installs = []

    source = start_source(install_firmware=lambda port: installs.append(port) or True)

    wait_until(lambda: source.error is not None and "preditiva.flash" in source.error)
    assert not installs


def test_known_chip_found_automatically_receives_the_firmware(start_source, fast_timing, monkeypatch):
    monkeypatch.setattr(sources, "find_serial_port", lambda: "loop://")
    monkeypatch.setattr(sources, "is_usb_serial_chip", lambda port: True)
    installs = []

    start_source(install_firmware=lambda port: installs.append(port) or True)

    wait_until(lambda: bool(installs))
    assert installs[0] == "loop://"


PNPUTIL_OUTPUT = """
ID da Instância:                USB\\VID_0BDA&PID_57F9\\200901010001
Descrição do Dispositivo:       Dispositivo Composto USB
ID da Instância:                USB\\VID_10C4&PID_EA60\\0001
Descrição do Dispositivo:       CP2102 USB to UART Bridge Controller
Status:                         Com problema
"""


def fake_pnputil(output: str):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, stdout=output)

    return run


def test_finds_the_usb_chip_that_has_no_driver_yet(monkeypatch):
    monkeypatch.setattr(sources.subprocess, "run", fake_pnputil(PNPUTIL_OUTPUT))

    assert find_chip_without_port() == "CP210x"


def test_other_usb_devices_are_not_mistaken_for_the_board(monkeypatch):
    other_devices = "ID da Instância: USB\\VID_1532&PID_004D\\5&522380d&0&3"
    monkeypatch.setattr(sources.subprocess, "run", fake_pnputil(other_devices))

    assert find_chip_without_port() is None


def test_missing_pnputil_is_harmless(monkeypatch):
    def fail(*args, **kwargs):
        raise FileNotFoundError("pnputil")

    monkeypatch.setattr(sources.subprocess, "run", fail)

    assert find_chip_without_port() is None


def test_no_ports_asks_for_a_data_cable(monkeypatch):
    monkeypatch.setattr(sources.list_ports, "comports", lambda: [])
    monkeypatch.setattr(sources, "find_chip_without_port", lambda: None)

    with pytest.raises(SensorPortNotFound, match="cabo USB de dados"):
        find_serial_port()


def test_board_without_port_points_to_the_driver(monkeypatch):
    monkeypatch.setattr(sources.list_ports, "comports", lambda: [])
    monkeypatch.setattr(sources, "find_chip_without_port", lambda: "CH340")

    with pytest.raises(SensorPortNotFound, match="driver CH340"):
        find_serial_port()


def test_simulator_delivers_samples_at_the_sensor_rate():
    now = [0.0]
    source = SimulatedSource(CONFIG, clock=lambda: now[0])
    source.start()

    now[0] = 0.5
    first = source.read()
    now[0] = 1.0
    second = source.read()

    assert len(first) + len(second) == CONFIG.sample_rate_hz
    assert first.shape[1] == 3
