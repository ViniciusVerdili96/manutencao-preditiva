from datetime import datetime, timedelta, timezone

import numpy as np

from preditiva.config import AppConfig
from preditiva.fault_log import FaultLog
from preditiva.monitor import VibrationMonitor
from preditiva.sources import SimulatedSource

START = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        moment = self.now
        self.now += timedelta(minutes=10)
        return moment


def test_starts_empty_when_nothing_was_recorded(tmp_path):
    assert FaultLog(tmp_path / "faults.json").record is None


def test_first_error_never_changes_while_last_error_and_count_advance(tmp_path):
    log = FaultLog(tmp_path / "faults.json", clock=FakeClock())

    log.register_fault()
    log.register_fault()
    log.register_fault()

    assert log.record.first_at == START
    assert log.record.last_at == START + timedelta(minutes=20)
    assert log.record.occurrences == 3


def test_record_survives_closing_the_program(tmp_path):
    path = tmp_path / "faults.json"
    FaultLog(path, clock=FakeClock()).register_fault()

    reopened = FaultLog(path, clock=lambda: START + timedelta(days=30))
    assert reopened.record.first_at == START

    reopened.register_fault()
    assert FaultLog(path).record.first_at == START
    assert FaultLog(path).record.occurrences == 2


def test_folder_is_created_when_needed(tmp_path):
    path = tmp_path / "data" / "faults.json"

    FaultLog(path).register_fault()

    assert path.exists()
    assert not path.with_suffix(".tmp").exists()


def test_clear_erases_the_record_from_the_file(tmp_path):
    path = tmp_path / "faults.json"
    log = FaultLog(path)
    log.register_fault()

    log.clear()

    assert log.record is None
    assert FaultLog(path).record is None


def test_clear_without_a_file_is_harmless(tmp_path):
    log = FaultLog(tmp_path / "faults.json")

    log.clear()

    assert not log.save_failed


def test_unreadable_files_do_not_stop_the_program(tmp_path):
    path = tmp_path / "faults.json"
    for contents in (
        "isto não é json",
        "[]",
        '{"first_at": "2026-11-01T12:00:00+00:00"}',
        '{"first_at": "2026-11-01T12:00:00", "last_at": "2026-11-01T12:00:00", "occurrences": 1}',
    ):
        path.write_text(contents, encoding="utf-8")
        assert FaultLog(path).record is None


def test_save_failure_is_reported_and_keeps_the_record_in_memory(tmp_path):
    blocking_file = tmp_path / "not_a_folder"
    blocking_file.write_text("", encoding="utf-8")
    log = FaultLog(blocking_file / "faults.json", clock=FakeClock())

    log.register_fault()

    assert log.save_failed
    assert log.record.first_at == START


def test_monitor_reports_each_entry_into_fault_only_once():
    config = AppConfig()
    faults = []
    monitor = VibrationMonitor(config, on_fault=lambda: faults.append(True))
    source = SimulatedSource(config.acquisition, seed=3)

    def run(speed: int, seconds: float) -> None:
        source.speed = speed
        monitor.process(source.generate(int(seconds * config.acquisition.sample_rate_hz)))

    monitor.start_calibration()
    run(speed=1, seconds=23)
    assert not faults

    run(speed=2, seconds=10)
    assert len(faults) == 1

    run(speed=1, seconds=5)
    run(speed=2, seconds=5)
    assert len(faults) == 2


def test_monitor_works_without_a_fault_callback():
    monitor = VibrationMonitor(AppConfig())

    assert monitor.process(np.zeros((1024, 3)))
