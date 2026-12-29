import os
import subprocess

import pytest

from preditiva import flash


@pytest.fixture
def commands(monkeypatch):
    """Registra os comandos do arduino-cli sem executar nada."""
    calls = []

    def fake_run_cli(cli, *arguments, silent=False):
        calls.append(arguments)

    monkeypatch.setattr(flash, "run_cli", fake_run_cli)
    monkeypatch.setattr(flash, "find_arduino_cli", lambda: "arduino-cli")
    monkeypatch.setattr(flash, "write_config", lambda: None)
    monkeypatch.setattr(flash, "ensure_core_installed", lambda cli, silent=False: None)
    monkeypatch.setattr(flash, "build_is_current", lambda: True)
    return calls


def test_install_uploads_without_compiling_when_the_build_is_current(commands):
    assert flash.install_firmware("COM5")

    assert [call[0] for call in commands] == ["upload"]
    assert "COM5" in commands[0]


def test_install_compiles_first_when_the_build_is_old(commands, monkeypatch):
    monkeypatch.setattr(flash, "build_is_current", lambda: False)

    assert flash.install_firmware("COM5")

    assert [call[0] for call in commands] == ["compile", "upload"]


def test_failed_upload_tries_again_at_a_slower_speed(commands, monkeypatch):
    attempts = []

    def fail_first(cli, *arguments, silent=False):
        attempts.append(arguments)
        if len(attempts) == 1:
            raise subprocess.CalledProcessError(1, "upload")

    monkeypatch.setattr(flash, "run_cli", fail_first)

    assert flash.install_firmware("COM5")

    assert flash.BOARD in attempts[0]
    assert flash.SLOW_UPLOAD_BOARD in attempts[1]


def test_install_reports_failure_when_every_upload_fails(commands, monkeypatch):
    def always_fail(cli, *arguments, silent=False):
        raise subprocess.CalledProcessError(1, "upload", output="could not open port")

    monkeypatch.setattr(flash, "run_cli", always_fail)

    assert not flash.install_firmware("COM5")


def test_install_reports_failure_without_the_arduino_tools(commands, monkeypatch):
    def not_found():
        raise flash.ArduinoCliNotFound("arduino-cli não encontrado")

    monkeypatch.setattr(flash, "find_arduino_cli", not_found)

    assert not flash.install_firmware("COM5")


def test_build_is_current_compares_the_binary_with_the_sketch(tmp_path, monkeypatch):
    sketch = tmp_path / "vibration_sensor.ino"
    binary = tmp_path / "vibration_sensor.ino.bin"
    sketch.write_text("codigo")
    monkeypatch.setattr(flash, "SKETCH_FILE", sketch)
    monkeypatch.setattr(flash, "BUILD_BINARY", binary)
    assert not flash.build_is_current()

    binary.write_text("binario")
    os.utime(sketch, (1000, 1000))
    os.utime(binary, (2000, 2000))
    assert flash.build_is_current()

    os.utime(sketch, (3000, 3000))
    assert not flash.build_is_current()


def test_paths_point_to_the_files_of_the_project():
    assert flash.SKETCH_FILE.exists()
