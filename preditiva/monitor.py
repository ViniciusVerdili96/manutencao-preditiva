"""Liga as amostras à análise: é o núcleo do sistema, independente da interface."""

import logging
from collections.abc import Callable

import numpy as np

from .config import AppConfig
from .diagnosis import Baseline, ConditionClassifier, Diagnosis, MachineState
from .features import FeatureExtractor, VibrationFeatures

logger = logging.getLogger(__name__)

WINDOWS_PER_LOG_REPORT = 40  # cerca de 10 s
MG_PER_G = 1000.0


class VibrationMonitor:
    def __init__(
        self,
        config: AppConfig,
        on_fault: Callable[[], None] = lambda: None,
        on_calibrated: Callable[[Baseline], None] = lambda baseline: None,
    ) -> None:
        """`on_fault` é chamada cada vez que a máquina entra em falha, e não enquanto ela continua.

        `on_calibrated` é chamada quando uma calibração termina, com a referência aprendida.
        """
        self._window_size = config.analysis.window_size
        self._hop_size = config.analysis.hop_size
        self._extractor = FeatureExtractor(config.analysis, config.acquisition.sample_rate_hz)
        self._diagnosis_config = config.diagnosis
        self._classifier = ConditionClassifier(config.diagnosis)
        self._on_fault = on_fault
        self._on_calibrated = on_calibrated
        self._pending_samples = np.empty((0, 3))
        self._windows_since_report = 0

    @property
    def frequencies_hz(self) -> np.ndarray:
        return self._extractor.frequencies_hz

    @property
    def baseline(self) -> Baseline | None:
        return self._classifier.baseline

    @property
    def diagnosis(self) -> Diagnosis:
        return self._classifier.diagnosis

    def start_calibration(self) -> None:
        self._classifier.start_calibration()

    def restore_baseline(self, baseline: Baseline) -> None:
        """Retoma uma referência salva, a menos que ela tenha sido medida com outra análise."""
        if len(baseline.spectrum_g) != len(self.frequencies_hz):
            logger.warning("A referência salva não combina com a análise atual: calibre de novo")
            return
        self._classifier.restore_baseline(baseline)

    def reset(self) -> None:
        """Descarta a calibração: o padrão aprendido só vale para a máquina onde foi medido."""
        self._classifier = ConditionClassifier(self._diagnosis_config)

    def clear_fault(self) -> None:
        self._classifier.clear_fault()

    def process(self, samples: np.ndarray) -> list[VibrationFeatures]:
        """Recebe amostras novas e devolve os indicadores de cada janela que se completou."""
        self._pending_samples = np.concatenate((self._pending_samples, samples))

        results = []
        while len(self._pending_samples) >= self._window_size:
            features = self._extractor.extract(self._pending_samples[: self._window_size])
            self._classify(features)
            results.append(features)
            self._pending_samples = self._pending_samples[self._hop_size :]
        return results

    def _classify(self, features: VibrationFeatures) -> None:
        previous_state = self.diagnosis.state
        self._classifier.update(features)
        state = self.diagnosis.state
        self._log_reading(features, previous_state)
        if previous_state is MachineState.CALIBRATING and state is not MachineState.CALIBRATING:
            self._on_calibrated(self.baseline)
        if state is MachineState.BEARING_FAULT and previous_state is not MachineState.BEARING_FAULT:
            self._on_fault()

    def _log_reading(self, features: VibrationFeatures, previous_state: MachineState) -> None:
        """Deixa no registro o que a análise viu, para ajustar os limites depois de um ensaio real."""
        self._windows_since_report += 1
        state = self.diagnosis.state
        if state is previous_state and self._windows_since_report < WINDOWS_PER_LOG_REPORT:
            return
        self._windows_since_report = 0

        distance = self.diagnosis.spectral_distance
        change = "sem referência" if distance is None else f"{distance * 100:.0f} %"
        logger.info(
            "Condição %s | RMS %.1f mg | frequência dominante %.1f Hz | mudança no espectro %s",
            state.name,
            features.rms_g * MG_PER_G,
            features.dominant_hz,
            change,
        )
        if previous_state is MachineState.CALIBRATING and self.baseline is not None:
            logger.info(
                "Referência aprendida: RMS %.1f mg, limite %.1f mg, %.1f Hz, limite de mudança %.0f %%",
                self.baseline.rms_g * MG_PER_G,
                self.baseline.rms_limit_g * MG_PER_G,
                self.baseline.dominant_hz,
                self.baseline.spectral_distance_limit * 100,
            )
