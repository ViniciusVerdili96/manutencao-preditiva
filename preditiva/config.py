"""Parâmetros do sistema, reunidos em um único lugar."""

from dataclasses import dataclass, field

from .customers import DEMO_CUSTOMERS, Customer


@dataclass(frozen=True)
class AcquisitionConfig:
    """Precisa estar de acordo com o firmware em `firmware/vibration_sensor`."""

    sample_rate_hz: int = 1000
    counts_per_g: float = 8192.0  # faixa de ±4 g do MPU-6050
    baud_rate: int = 921600


@dataclass(frozen=True)
class AnalysisConfig:
    window_size: int = 1024  # cerca de 1 s de sinal, com resolução de cerca de 1 Hz
    hop_size: int = 250  # uma nova análise a cada 0,25 s
    band_hz: tuple[float, float] = (5.0, 200.0)  # acima disso, o filtro do sensor já atenua


@dataclass(frozen=True)
class DiagnosisConfig:
    calibration_windows: int = 80  # cerca de 20 s

    # Um indicador só é anormal se passar dos dois critérios: o desvio estatístico
    # (em desvios-padrão) e a margem mínima, que evita alarmes em sinais muito estáveis.
    sigma_limit: float = 5.0
    min_rms_ratio: float = 1.2
    # No ventilador real, a velocidade 1 oscila até 8 %, e a velocidade 2 fica de 19 % a 50 %.
    min_spectral_distance: float = 0.12

    stopped_rms_ratio: float = 0.4

    # Uma pancada de 1 ms contamina até 5 janelas seguidas (1024 / 250), então o
    # alarme precisa de mais que isso para ignorar impactos isolados.
    windows_to_alarm: int = 6
    windows_to_recover: int = 8


@dataclass(frozen=True)
class AppConfig:
    acquisition: AcquisitionConfig = field(default_factory=AcquisitionConfig)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    diagnosis: DiagnosisConfig = field(default_factory=DiagnosisConfig)
    customers: tuple[Customer, ...] = DEMO_CUSTOMERS  # o primeiro recebe o sensor por padrão
