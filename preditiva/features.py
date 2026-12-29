"""Extração de indicadores de vibração a partir de uma janela de amostras."""

from dataclasses import dataclass

import numpy as np

from .config import AnalysisConfig


@dataclass(frozen=True)
class VibrationFeatures:
    rms_g: float  # energia total da vibração, somando os três eixos
    dominant_hz: float  # frequência do maior pico do espectro
    spectrum_g: np.ndarray  # amplitude por frequência, dentro da banda analisada


class FeatureExtractor:
    def __init__(self, config: AnalysisConfig, sample_rate_hz: int) -> None:
        self._hann = np.hanning(config.window_size)
        frequencies = np.fft.rfftfreq(config.window_size, d=1.0 / sample_rate_hz)
        low_hz, high_hz = config.band_hz
        self._band = (frequencies >= low_hz) & (frequencies <= high_hz)
        self.frequencies_hz = frequencies[self._band]

    def extract(self, window: np.ndarray) -> VibrationFeatures:
        """Recebe uma janela (n, 3) em g e calcula seus indicadores."""
        # Tirar a média de cada eixo remove a gravidade, deixando só a vibração.
        vibration = window - window.mean(axis=0)
        rms_g = np.sqrt(np.mean(np.sum(vibration**2, axis=1)))

        amplitudes = np.abs(np.fft.rfft(vibration * self._hann[:, np.newaxis], axis=0))
        amplitudes *= 2.0 / self._hann.sum()
        spectrum_g = np.sqrt(np.sum(amplitudes**2, axis=1))[self._band]

        return VibrationFeatures(
            rms_g=float(rms_g),
            dominant_hz=float(self.frequencies_hz[np.argmax(spectrum_g)]),
            spectrum_g=spectrum_g,
        )
