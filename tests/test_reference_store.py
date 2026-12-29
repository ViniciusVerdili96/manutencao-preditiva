from datetime import datetime, timezone

import numpy as np
import pytest

from preditiva.config import AppConfig
from preditiva.customers import DEMO_CUSTOMERS
from preditiva.diagnosis import Baseline, MachineState
from preditiva.fleet import Fleet
from preditiva.monitor import VibrationMonitor
from preditiva.reference_store import ReferenceStore
from preditiva.sources import SimulatedSource

CONFIG = AppConfig()
CALIBRATION_SECONDS = 23  # os 20 s da calibração, com folga para encher a primeira janela
BY_ID = {customer.id: customer for customer in DEMO_CUSTOMERS}
MAHATIMA = BY_ID["mahatima"]
ANA = BY_ID["ana-souza"]
LEARNED_AT = datetime(2026, 11, 2, 20, 0, tzinfo=timezone.utc)
BASELINE = Baseline(
    rms_g=0.03,
    rms_limit_g=0.04,
    stopped_rms_g=0.012,
    dominant_hz=18.5,
    spectrum_g=np.array([0.1, 0.2, 0.3]),
    spectral_distance_limit=0.05,
)


def run(monitor: VibrationMonitor, source: SimulatedSource, speed: int, seconds: float) -> MachineState:
    source.speed = speed
    monitor.process(source.generate(int(seconds * CONFIG.acquisition.sample_rate_hz)))
    return monitor.diagnosis.state


@pytest.fixture
def source() -> SimulatedSource:
    return SimulatedSource(CONFIG.acquisition, seed=42)


def test_starts_empty_when_nothing_was_saved(tmp_path):
    assert ReferenceStore(tmp_path / "reference.json").reference is None


def test_reference_survives_closing_the_program(tmp_path):
    path = tmp_path / "reference.json"
    ReferenceStore(path, clock=lambda: LEARNED_AT).save(BASELINE)

    reopened = ReferenceStore(path).reference

    assert reopened.learned_at == LEARNED_AT
    assert reopened.baseline.rms_g == BASELINE.rms_g
    assert reopened.baseline.rms_limit_g == BASELINE.rms_limit_g
    assert reopened.baseline.stopped_rms_g == BASELINE.stopped_rms_g
    assert reopened.baseline.dominant_hz == BASELINE.dominant_hz
    assert reopened.baseline.spectral_distance_limit == BASELINE.spectral_distance_limit
    assert np.array_equal(reopened.baseline.spectrum_g, BASELINE.spectrum_g)


@pytest.mark.parametrize(
    "contents",
    ("isto não é json", "[]", "{}", '{"spectrum_g": "abc"}', '{"spectrum_g": [[1, 2], [3, 4]]}'),
)
def test_unreadable_reference_is_ignored(tmp_path, contents):
    path = tmp_path / "reference.json"
    path.write_text(contents, encoding="utf-8")

    assert ReferenceStore(path).reference is None


def test_save_failure_is_reported_and_the_reference_still_works_until_closing(tmp_path):
    blocked_folder = tmp_path / "ocupado"
    blocked_folder.write_text("um arquivo no lugar da pasta", encoding="utf-8")
    store = ReferenceStore(blocked_folder / "reference.json")

    store.save(BASELINE)

    assert store.save_failed
    assert store.reference.baseline is BASELINE


def test_each_customer_keeps_its_own_reference(tmp_path):
    fleet = Fleet(DEMO_CUSTOMERS, tmp_path)
    fleet.save_reference(BASELINE)

    reopened = Fleet(DEMO_CUSTOMERS, tmp_path)

    assert reopened.reference_store(MAHATIMA).reference.baseline.rms_g == BASELINE.rms_g
    assert reopened.reference_store(ANA).reference is None


def test_finishing_a_calibration_reports_the_reference_only_once(source):
    learned = []
    monitor = VibrationMonitor(CONFIG, on_calibrated=learned.append)

    run(monitor, source, speed=1, seconds=4)
    assert not learned

    monitor.start_calibration()
    run(monitor, source, speed=1, seconds=CALIBRATION_SECONDS)
    run(monitor, source, speed=2, seconds=4)

    assert learned == [monitor.baseline]


def test_restored_reference_detects_a_fault_without_calibrating_again(tmp_path, source):
    path = tmp_path / "reference.json"
    first_session = VibrationMonitor(CONFIG, on_calibrated=ReferenceStore(path).save)
    first_session.start_calibration()
    run(first_session, source, speed=1, seconds=CALIBRATION_SECONDS)

    second_session = VibrationMonitor(CONFIG)
    second_session.restore_baseline(ReferenceStore(path).reference.baseline)

    assert second_session.diagnosis.state is MachineState.NORMAL
    assert run(second_session, source, speed=1, seconds=4) is MachineState.NORMAL
    assert run(second_session, source, speed=2, seconds=4) is MachineState.BEARING_FAULT


def test_log_records_each_change_of_condition_and_the_learned_reference(source, caplog):
    monitor = VibrationMonitor(CONFIG)
    monitor.start_calibration()

    with caplog.at_level("INFO", logger="preditiva.monitor"):
        run(monitor, source, speed=1, seconds=CALIBRATION_SECONDS)
        run(monitor, source, speed=2, seconds=4)

    assert "Referência aprendida" in caplog.text
    assert "Condição NORMAL" in caplog.text
    assert "Condição BEARING_FAULT" in caplog.text


def test_reference_measured_with_another_analysis_is_refused():
    monitor = VibrationMonitor(CONFIG)

    monitor.restore_baseline(BASELINE)

    assert monitor.baseline is None
    assert monitor.diagnosis.state is MachineState.UNCALIBRATED
