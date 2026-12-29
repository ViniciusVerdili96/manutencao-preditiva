"""Aprende o padrão normal de vibração e classifica a condição da máquina.

O classificador compara dois indicadores com a referência aprendida na calibração:
- a energia (RMS): a máquina está vibrando mais do que o normal?
- a forma do espectro: a vibração mudou de frequência, mesmo sem ficar mais forte?
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto

import numpy as np

from .config import DiagnosisConfig
from .features import VibrationFeatures


MAD_TO_SIGMA = 1.4826  # converte o desvio mediano no desvio-padrão de uma distribuição normal


class MachineState(Enum):
    UNCALIBRATED = auto()
    CALIBRATING = auto()
    NORMAL = auto()
    BEARING_FAULT = auto()
    STOPPED = auto()


@dataclass(frozen=True)
class Baseline:
    """O padrão normal aprendido na calibração e os limites derivados dele."""

    rms_g: float
    rms_limit_g: float
    stopped_rms_g: float
    dominant_hz: float
    spectrum_g: np.ndarray
    spectral_distance_limit: float


@dataclass(frozen=True)
class Diagnosis:
    state: MachineState
    calibration_progress: float = 0.0  # de 0 a 1
    spectral_distance: float | None = None


def spectral_distance(spectrum: np.ndarray, reference: np.ndarray) -> float:
    """Compara só a forma dos espectros: 0 é igual e 1 é sem nada em comum."""
    magnitude = np.linalg.norm(spectrum) * np.linalg.norm(reference)
    if magnitude == 0:
        return 1.0
    return float(1.0 - np.dot(spectrum, reference) / magnitude)


def robust_limit(values: np.ndarray, sigma_limit: float) -> float:
    """Mediana mais `sigma_limit` desvios. Medidos assim, algumas janelas ruins não inflam o limite."""
    median = float(np.median(values))
    deviation = MAD_TO_SIGMA * float(np.median(np.abs(values - median)))
    return median + sigma_limit * deviation


def build_baseline(windows: Sequence[VibrationFeatures], config: DiagnosisConfig) -> Baseline:
    rms_values = np.array([window.rms_g for window in windows])
    spectra = np.array([window.spectrum_g for window in windows])

    rms_g = float(np.median(rms_values))
    reference_spectrum = np.median(spectra, axis=0)
    distances = np.array([spectral_distance(spectrum, reference_spectrum) for spectrum in spectra])

    return Baseline(
        rms_g=rms_g,
        rms_limit_g=max(robust_limit(rms_values, config.sigma_limit), rms_g * config.min_rms_ratio),
        stopped_rms_g=rms_g * config.stopped_rms_ratio,
        dominant_hz=float(np.median([window.dominant_hz for window in windows])),
        spectrum_g=reference_spectrum,
        spectral_distance_limit=max(
            robust_limit(distances, config.sigma_limit),
            config.min_spectral_distance,
        ),
    )


class ConditionClassifier:
    def __init__(self, config: DiagnosisConfig) -> None:
        self._config = config
        self._state = MachineState.UNCALIBRATED
        self._baseline: Baseline | None = None
        self._calibration_windows: list[VibrationFeatures] = []
        self._spectral_distance: float | None = None
        self._pending_state: MachineState | None = None
        self._pending_count = 0

    @property
    def baseline(self) -> Baseline | None:
        return self._baseline

    @property
    def diagnosis(self) -> Diagnosis:
        progress = len(self._calibration_windows) / self._config.calibration_windows
        return Diagnosis(self._state, progress, self._spectral_distance)

    def start_calibration(self) -> None:
        self._state = MachineState.CALIBRATING
        self._baseline = None
        self._calibration_windows = []
        self._spectral_distance = None
        self._pending_state = None
        self._pending_count = 0

    def restore_baseline(self, baseline: Baseline) -> None:
        """Retoma uma referência aprendida antes, sem medir de novo."""
        self.start_calibration()
        self._baseline = baseline
        self._state = MachineState.NORMAL

    def clear_fault(self) -> None:
        """Volta ao normal sem esquecer a referência: uma falha seguinte conta como nova entrada."""
        if self._state is MachineState.BEARING_FAULT:
            self._state = MachineState.NORMAL
        self._pending_state = None
        self._pending_count = 0

    def update(self, features: VibrationFeatures) -> None:
        if self._state is MachineState.UNCALIBRATED:
            return
        if self._state is MachineState.CALIBRATING:
            self._collect_calibration_window(features)
            return

        self._spectral_distance = spectral_distance(features.spectrum_g, self._baseline.spectrum_g)
        self._settle(self._classify(features.rms_g, self._spectral_distance))

    def _collect_calibration_window(self, features: VibrationFeatures) -> None:
        self._calibration_windows.append(features)
        if len(self._calibration_windows) >= self._config.calibration_windows:
            self._baseline = build_baseline(self._calibration_windows, self._config)
            self._calibration_windows = []
            self._state = MachineState.NORMAL

    def _classify(self, rms_g: float, distance: float) -> MachineState:
        baseline = self._baseline
        if rms_g < baseline.stopped_rms_g:
            return MachineState.STOPPED
        if rms_g > baseline.rms_limit_g or distance > baseline.spectral_distance_limit:
            return MachineState.BEARING_FAULT
        return MachineState.NORMAL

    def _settle(self, observed: MachineState) -> None:
        """Só troca de estado depois de várias janelas seguidas com o novo resultado."""
        if observed is self._state:
            self._pending_state = None
            self._pending_count = 0
            return

        if observed is not self._pending_state:
            self._pending_state = observed
            self._pending_count = 0
        self._pending_count += 1

        required = (
            self._config.windows_to_recover
            if observed is MachineState.NORMAL
            else self._config.windows_to_alarm
        )
        if self._pending_count >= required:
            self._state = observed
            self._pending_state = None
            self._pending_count = 0
