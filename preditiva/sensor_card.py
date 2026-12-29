"""Parâmetros que o sensor envia ao cliente vinculado: o caminho até a leitura e os valores medidos."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto

from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .icons import IconShape, draw_status_shape
from .theme import INK_MUTED, STATUS_GOOD, STATUS_WARNING

CHECK_ICON_SIZE_PX = 12


class CheckState(Enum):
    DONE = auto()
    WAITING = auto()
    PROBLEM = auto()


CHECK_ICONS = {
    CheckState.DONE: (IconShape.CIRCLE, STATUS_GOOD),
    CheckState.WAITING: (IconShape.CIRCLE, INK_MUTED),
    CheckState.PROBLEM: (IconShape.TRIANGLE, STATUS_WARNING),
}


@dataclass(frozen=True)
class SensorCheck:
    state: CheckState
    text: str


@dataclass(frozen=True)
class SensorReading:
    value: str
    caption: str


NO_READING = SensorReading("—", "Aguardando leituras")


@dataclass(frozen=True)
class SensorReadout:
    board: SensorCheck
    sensor: SensorCheck
    data_rate: SensorCheck
    reference: SensorCheck
    rms: SensorReading = NO_READING
    frequency: SensorReading = NO_READING
    spectrum_change: SensorReading = NO_READING
    gravity: SensorReading = NO_READING


class SampleRateMeter:
    """Mede quantas amostras chegam por segundo, o que revela perdas na conexão com a placa."""

    PERIOD_S = 1.0

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.restart()

    @property
    def samples_per_s(self) -> float | None:
        return self._samples_per_s

    def restart(self) -> None:
        self._samples_per_s: float | None = None
        self._count = 0
        self._period_started_at = self._clock()

    def add(self, count: int) -> None:
        self._count += count
        elapsed_s = self._clock() - self._period_started_at
        if elapsed_s >= self.PERIOD_S:
            self._samples_per_s = self._count / elapsed_s
            self._count = 0
            self._period_started_at += elapsed_s


class CheckItem(QWidget):
    def __init__(self, label: str) -> None:
        super().__init__()
        self._state: CheckState | None = None
        self._icon = QLabel()
        self._text = QLabel(objectName="checkValue")

        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(QLabel(label, objectName="fieldLabel"))
        text.addWidget(self._text)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self._icon)
        layout.addLayout(text, stretch=1)

    @property
    def text(self) -> str:
        return self._text.text()

    @property
    def state(self) -> CheckState | None:
        return self._state

    def show_check(self, check: SensorCheck) -> None:
        if check.state is not self._state:
            self._state = check.state
            shape, color = CHECK_ICONS[check.state]
            self._icon.setPixmap(draw_status_shape(shape, color, CHECK_ICON_SIZE_PX))
        self._text.setText(check.text)


class ReadingItem(QWidget):
    def __init__(self, label: str) -> None:
        super().__init__()
        self._value = QLabel(objectName="readingValue")
        self._caption = QLabel(objectName="fieldDetail")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(QLabel(label, objectName="fieldLabel"))
        layout.addWidget(self._value)
        layout.addWidget(self._caption)

    @property
    def value(self) -> str:
        return self._value.text()

    @property
    def caption(self) -> str:
        return self._caption.text()

    def show_reading(self, reading: SensorReading) -> None:
        self._value.setText(reading.value)
        self._caption.setText(reading.caption)


class SensorParameters(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.board = CheckItem("ESP32")
        self.sensor = CheckItem("MPU-6050")
        self.data_rate = CheckItem("Leituras")
        self.reference = CheckItem("Referência")
        self.rms = ReadingItem("Vibração RMS")
        self.frequency = ReadingItem("Frequência dominante")
        self.spectrum_change = ReadingItem("Mudança no espectro")
        self.gravity = ReadingItem("Gravidade medida")

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(6)
        checks = (self.board, self.sensor, self.data_rate, self.reference)
        readings = (self.rms, self.frequency, self.spectrum_change, self.gravity)
        for column, (check, reading) in enumerate(zip(checks, readings)):
            layout.addWidget(check, 0, column)
            layout.addWidget(reading, 1, column)
            layout.setColumnStretch(column, 1)

    def show_readout(self, readout: SensorReadout) -> None:
        self.board.show_check(readout.board)
        self.sensor.show_check(readout.sensor)
        self.data_rate.show_check(readout.data_rate)
        self.reference.show_check(readout.reference)
        self.rms.show_reading(readout.rms)
        self.frequency.show_reading(readout.frequency)
        self.spectrum_change.show_reading(readout.spectrum_change)
        self.gravity.show_reading(readout.gravity)
