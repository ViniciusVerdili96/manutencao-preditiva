import numpy as np
import pytest

from preditiva.config import AnalysisConfig
from preditiva.features import FeatureExtractor

SAMPLE_RATE_HZ = 1000
CONFIG = AnalysisConfig()


def sine_window(frequency_hz: float, amplitude_g: float) -> np.ndarray:
    t = np.arange(CONFIG.window_size) / SAMPLE_RATE_HZ
    window = np.zeros((CONFIG.window_size, 3))
    window[:, 0] = amplitude_g * np.sin(2 * np.pi * frequency_hz * t)
    return window


def test_measures_rms_amplitude_and_frequency_of_a_known_sine():
    features = FeatureExtractor(CONFIG, SAMPLE_RATE_HZ).extract(sine_window(50.0, 0.1))

    assert features.rms_g == pytest.approx(0.1 / np.sqrt(2), rel=0.01)
    assert features.dominant_hz == pytest.approx(50.0, abs=1.0)
    assert features.spectrum_g.max() == pytest.approx(0.1, rel=0.05)


def test_gravity_does_not_count_as_vibration():
    extractor = FeatureExtractor(CONFIG, SAMPLE_RATE_HZ)
    still_with_gravity = np.tile([0.0, 0.0, 1.0], (CONFIG.window_size, 1))

    assert extractor.extract(still_with_gravity).rms_g == pytest.approx(0.0)


def test_vibration_on_any_axis_gives_the_same_rms():
    extractor = FeatureExtractor(CONFIG, SAMPLE_RATE_HZ)
    on_x = sine_window(50.0, 0.1)
    on_z = np.roll(on_x, 2, axis=1)

    assert extractor.extract(on_z).rms_g == pytest.approx(extractor.extract(on_x).rms_g)
