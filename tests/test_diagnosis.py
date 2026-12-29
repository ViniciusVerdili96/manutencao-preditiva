import numpy as np
import pytest

from preditiva.config import AppConfig
from preditiva.diagnosis import MachineState, spectral_distance
from preditiva.monitor import VibrationMonitor
from preditiva.sources import SimulatedSource

CONFIG = AppConfig()
CALIBRATION_SECONDS = 23  # os 20 s da calibração, com folga para encher a primeira janela
SETTLE_SECONDS = 4


def run(monitor: VibrationMonitor, source: SimulatedSource, speed: int, seconds: float) -> MachineState:
    source.speed = speed
    monitor.process(source.generate(int(seconds * CONFIG.acquisition.sample_rate_hz)))
    return monitor.diagnosis.state


@pytest.fixture
def source() -> SimulatedSource:
    return SimulatedSource(CONFIG.acquisition, seed=42)


@pytest.fixture
def monitor() -> VibrationMonitor:
    return VibrationMonitor(CONFIG)


@pytest.fixture
def calibrated_monitor(monitor: VibrationMonitor, source: SimulatedSource) -> VibrationMonitor:
    monitor.start_calibration()
    run(monitor, source, speed=1, seconds=CALIBRATION_SECONDS)
    return monitor


def test_stays_uncalibrated_until_requested(monitor, source):
    assert run(monitor, source, speed=1, seconds=SETTLE_SECONDS) is MachineState.UNCALIBRATED
    assert monitor.baseline is None


def test_reports_progress_during_calibration(monitor, source):
    monitor.start_calibration()

    assert run(monitor, source, speed=1, seconds=5) is MachineState.CALIBRATING
    assert 0.0 < monitor.diagnosis.calibration_progress < 1.0


def test_learned_speed_is_normal(calibrated_monitor, source):
    assert run(calibrated_monitor, source, speed=1, seconds=60) is MachineState.NORMAL


def test_new_speed_is_reported_as_fault_and_recovers(calibrated_monitor, source):
    assert run(calibrated_monitor, source, speed=2, seconds=SETTLE_SECONDS) is MachineState.BEARING_FAULT
    assert run(calibrated_monitor, source, speed=1, seconds=SETTLE_SECONDS) is MachineState.NORMAL


def test_turning_the_machine_off_is_not_a_fault(calibrated_monitor, source):
    assert run(calibrated_monitor, source, speed=0, seconds=SETTLE_SECONDS) is MachineState.STOPPED


def test_detects_frequency_change_without_any_increase_in_energy(calibrated_monitor, source):
    baseline_rms_g = calibrated_monitor.baseline.rms_g
    t = np.arange(SETTLE_SECONDS * CONFIG.acquisition.sample_rate_hz) / CONFIG.acquisition.sample_rate_hz
    # Mesma energia da referência, concentrada em uma frequência diferente.
    samples = np.zeros((len(t), 3))
    samples[:, 0] = baseline_rms_g * np.sqrt(2) * np.sin(2 * np.pi * 60.0 * t)

    calibrated_monitor.process(samples)

    assert calibrated_monitor.diagnosis.state is MachineState.BEARING_FAULT


def test_brief_impact_does_not_trigger_alarm(calibrated_monitor, source):
    samples = source.generate(5 * CONFIG.acquisition.sample_rate_hz)
    samples[2500:2510] += 1.5  # uma batida no ventilador, de 10 ms

    states = []
    for start in range(0, len(samples), CONFIG.analysis.hop_size):
        calibrated_monitor.process(samples[start : start + CONFIG.analysis.hop_size])
        states.append(calibrated_monitor.diagnosis.state)

    assert set(states) == {MachineState.NORMAL}


def test_corrupted_readings_during_calibration_do_not_hide_a_later_fault(monitor, source):
    monitor.start_calibration()
    samples = source.generate(int(CALIBRATION_SECONDS * CONFIG.acquisition.sample_rate_hz))
    garbage_start = 4 * CONFIG.acquisition.sample_rate_hz
    samples[garbage_start : garbage_start + 100] = source._random.uniform(-4.0, 4.0, (100, 3))

    monitor.process(samples)

    baseline = monitor.baseline
    assert baseline.rms_limit_g == pytest.approx(baseline.rms_g * CONFIG.diagnosis.min_rms_ratio, rel=0.15)
    assert baseline.spectral_distance_limit < 2 * CONFIG.diagnosis.min_spectral_distance
    assert run(monitor, source, speed=1, seconds=SETTLE_SECONDS) is MachineState.NORMAL
    assert run(monitor, source, speed=2, seconds=SETTLE_SECONDS) is MachineState.BEARING_FAULT


def test_recalibration_learns_the_new_speed_as_normal(calibrated_monitor, source):
    run(calibrated_monitor, source, speed=2, seconds=SETTLE_SECONDS)

    calibrated_monitor.start_calibration()
    assert run(calibrated_monitor, source, speed=2, seconds=CALIBRATION_SECONDS) is MachineState.NORMAL


def test_spectral_distance_ignores_amplitude_but_not_shape():
    spectrum = np.array([0.0, 1.0, 0.0, 2.0])

    assert spectral_distance(spectrum * 10, spectrum) == pytest.approx(0.0)
    assert spectral_distance(np.array([1.0, 0.0, 2.0, 0.0]), spectrum) == pytest.approx(1.0)
