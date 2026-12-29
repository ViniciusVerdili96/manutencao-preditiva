"""Interface em tempo real. Só apresenta os dados: a lógica fica em `monitor` e `diagnosis`."""

import math
import time
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGraphicsItem,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .clients_panel import ClientsPanel
from .config import AppConfig
from .customers import Customer
from .diagnosis import Diagnosis, MachineState
from .features import VibrationFeatures
from .fleet import Fleet
from .globe import GlobeWidget
from .icons import IconShape, create_brand_icon, create_status_icon, draw_brand_mark
from .monitor import VibrationMonitor
from .sensor_card import CheckState, SampleRateMeter, SensorCheck, SensorReading, SensorReadout
from .site_time import format_clock, format_zone
from .sources import FLASHING_LABEL, SampleSource, SimulatedSource
from .theme import (
    ACCENT,
    AXIS_COLORS,
    AXIS_LINE,
    INK_MUTED,
    INK_ON_WARNING,
    INK_PRIMARY,
    INK_SECONDARY,
    STATUS_CRITICAL,
    STATUS_GOOD_QUIET,
    STATUS_WARNING,
    STYLESHEET,
    SURFACE,
    SURFACE_RAISED,
    WHITE,
)

FRAME_INTERVAL_MS = 50
CLOCK_INTERVAL_MS = 500
READOUT_INTERVAL_MS = 500  # mais rápido que isso, os números mudam antes de dar tempo de ler
MIN_SAMPLE_RATE_RATIO = 0.9
NO_REFERENCE_CAPTION = "Sem referência"
WAVEFORM_SECONDS = 1.0
TREND_SECONDS = 60.0
NO_DATA_TIMEOUT_S = 2.0
AXIS_SHRINK_DELAY_S = 15.0
MG_PER_G = 1000.0
LINE_WIDTH = 2
WAVEFORM_LINE_WIDTH = 1  # com 2 px, as 3 curvas densas estouram o tempo disponível por quadro
AREA_FILL_ALPHA = 20  # menos de 10 % de opacidade: sobre o fundo escuro, mais que isso pesa
GRID_ALPHA = 0.45
AXIS_WIDTH_PX = 42
BRAND_MARK_SIZE_PX = 30
PULSE_INTERVAL_MS = 40
PULSE_PERIOD_S = 1.4
PULSE_DARKEN_PERCENT = 35


@dataclass(frozen=True)
class BannerStyle:
    title: str
    hint: str
    background: str
    foreground: str = INK_PRIMARY
    pulse: bool = False


STATE_BANNERS = {
    MachineState.UNCALIBRATED: BannerStyle(
        "●  AGUARDANDO CALIBRAÇÃO",
        "Com o equipamento em operação normal, clique em “Calibrar referência”.",
        SURFACE_RAISED,
    ),
    MachineState.CALIBRATING: BannerStyle(
        "…  CALIBRANDO",
        "Mantenha o equipamento em operação normal.",
        STATUS_WARNING,
        INK_ON_WARNING,
    ),
    MachineState.NORMAL: BannerStyle(
        "✔  ROLAMENTO NORMAL",
        "A vibração está dentro do padrão aprendido.",
        STATUS_GOOD_QUIET,
    ),
    MachineState.BEARING_FAULT: BannerStyle(
        "⚠  ROLAMENTO DANIFICADO",
        "A vibração saiu do padrão aprendido.",
        STATUS_CRITICAL,
        WHITE,
        pulse=True,
    ),
    MachineState.STOPPED: BannerStyle(
        "■  MÁQUINA PARADA",
        "A vibração está muito abaixo da referência.",
        SURFACE_RAISED,
    ),
}
NO_DATA_TITLE = "✖  SEM DADOS DO SENSOR"
NO_DATA_STYLE = BannerStyle(NO_DATA_TITLE, "", AXIS_LINE)
SPEED_LABELS = {0: "Desligado", 1: "Velocidade 1", 2: "Velocidade 2"}
SIMULATED_NORMAL_SPEED = 1
SIMULATED_FAULT_SPEED = 2


@dataclass(frozen=True)
class MonitorStatus:
    state: MachineState
    receiving_data: bool

    @property
    def title(self) -> str:
        return STATE_BANNERS[self.state].title if self.receiving_data else NO_DATA_TITLE


def format_number(value: float, decimals: int = 1) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def format_signed(value: float, decimals: int = 2) -> str:
    return f"{value:+.{decimals}f}".replace(".", ",").replace("-", "−")


def format_thousands(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


class StableAxisLimit:
    """Sobe na hora, mas só desce depois de o sinal ficar pequeno por um bom tempo.

    Com a escala automática comum, o gráfico se reajustaria a cada instante e um
    aumento de vibração pareceria igual ao sinal anterior. Manter a escala parada
    também poupa processamento, porque redesenhar os eixos é a parte mais cara.
    """

    HEADROOM = 1.25
    SHRINK_BELOW_RATIO = 0.6

    def __init__(self, minimum: float, updates_to_shrink: int) -> None:
        self._minimum = minimum
        self._updates_to_shrink = updates_to_shrink
        self._limit = minimum
        self._small_signal_updates = 0

    def update(self, peak: float) -> float:
        target = max(peak * self.HEADROOM, self._minimum)
        if target > self._limit:
            self._limit = target
            self._small_signal_updates = 0
        elif target < self._limit * self.SHRINK_BELOW_RATIO:
            self._small_signal_updates += 1
            if self._small_signal_updates >= self._updates_to_shrink:
                self._limit = target
                self._small_signal_updates = 0
        else:
            self._small_signal_updates = 0
        return self._limit


class StatusBanner(QFrame):
    """Faixa com a condição da máquina. Em um alarme, a cor pulsa devagar para chamar a atenção."""

    def __init__(self) -> None:
        super().__init__()
        self._current_style: BannerStyle | None = None
        self._color = QColor(SURFACE_RAISED)
        self._title = QLabel(objectName="bannerTitle")
        self._hint = QLabel(objectName="bannerHint")
        self._pulse_timer = QTimer(self, timeout=self._advance_pulse, interval=PULSE_INTERVAL_MS)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 8, 20, 8)
        layout.setSpacing(0)
        layout.addWidget(self._title)
        layout.addWidget(self._hint)

    @property
    def title(self) -> str:
        return self._title.text()

    def preload_symbols(self) -> None:
        """Achar a fonte de um símbolo trava a tela por quase 1 s: melhor na abertura que no meio do uso."""
        self._title.ensurePolished()
        titles = [style.title for style in STATE_BANNERS.values()] + [NO_DATA_TITLE]
        canvas = QPixmap(1, 1)
        with QPainter(canvas) as painter:
            painter.setFont(self._title.font())
            painter.drawText(0, 0, "".join(title[0] for title in titles))

    def show_style(self, style: BannerStyle) -> None:
        # Reaplicar uma folha de estilo é caro, e esta função roda a cada quadro.
        if style == self._current_style:
            return
        self._current_style = style

        self._title.setText(style.title)
        self._hint.setText(style.hint)
        self.setStyleSheet(f"QLabel {{ color: {style.foreground}; }}")
        self._pulse_timer.stop()
        self._set_color(QColor(style.background))
        self._start_pulse_if_needed()

    def _start_pulse_if_needed(self) -> None:
        if self.isVisible() and self._current_style and self._current_style.pulse:
            self._pulse_timer.start()

    def _advance_pulse(self) -> None:
        # Vai da cor base a uma versão mais escura e volta, em um ciclo suave.
        cycle = 0.5 - 0.5 * math.cos(2 * math.pi * time.monotonic() / PULSE_PERIOD_S)
        base = QColor(self._current_style.background)
        self._set_color(base.darker(100 + round(PULSE_DARKEN_PERCENT * cycle)))

    def _set_color(self, color: QColor) -> None:
        self._color = color
        self.update()

    def showEvent(self, event) -> None:
        self._start_pulse_if_needed()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._pulse_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._color)
            painter.drawRoundedRect(self.rect(), 10, 10)


class LevelBar(QWidget):
    """Mostra quanto falta para o limite. A marca do limite fica sempre no mesmo lugar da barra."""

    LIMIT_POSITION = 0.8
    HEIGHT_PX = 6

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(self.HEIGHT_PX + 4)
        self._ratio: float | None = None

    def set_ratio(self, ratio: float | None) -> None:
        if ratio != self._ratio:
            self._ratio = ratio
            self.update()

    def paintEvent(self, _event) -> None:
        top = (self.height() - self.HEIGHT_PX) / 2
        radius = self.HEIGHT_PX / 2
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)

            painter.setBrush(QColor(SURFACE_RAISED))
            painter.drawRoundedRect(QRectF(0, top, self.width(), self.HEIGHT_PX), radius, radius)
            if self._ratio is None:
                return

            filled = min(self._ratio * self.LIMIT_POSITION, 1.0) * self.width()
            painter.setBrush(QColor(STATUS_CRITICAL if self._ratio >= 1.0 else ACCENT))
            painter.drawRoundedRect(QRectF(0, top, filled, self.HEIGHT_PX), radius, radius)

            painter.setBrush(QColor(INK_PRIMARY))
            painter.drawRect(int(self.width() * self.LIMIT_POSITION) - 1, 0, 2, self.height())


class StatTile(QFrame):
    def __init__(self, label: str, with_level_bar: bool = False) -> None:
        super().__init__(objectName="tile")
        self._value = QLabel("—", objectName="tileValue")
        self._caption = QLabel("Sem referência", objectName="tileCaption")
        self._level_bar = LevelBar() if with_level_bar else None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(2)
        layout.addWidget(QLabel(label, objectName="tileLabel"))
        layout.addWidget(self._value)
        if self._level_bar:
            layout.addWidget(self._level_bar)
        layout.addStretch()
        layout.addWidget(self._caption)

    def show_reading(self, value: str, caption: str, level_ratio: float | None = None) -> None:
        self._value.setText(value)
        self._caption.setText(caption)
        if self._level_bar:
            self._level_bar.set_ratio(level_ratio)


def create_legend_item(label: str, color: str) -> QHBoxLayout:
    swatch = QFrame()
    swatch.setFixedSize(14, 3)
    swatch.setStyleSheet(f"background: {color}; border-radius: 1px;")

    item = QHBoxLayout()
    item.setSpacing(5)
    item.addWidget(swatch, alignment=Qt.AlignmentFlag.AlignVCenter)
    item.addWidget(QLabel(label, objectName="legendLabel"))
    return item


def create_chart_card(
    title: str, subtitle: str, plot: pg.PlotWidget, legend: dict[str, str] | None = None
) -> QFrame:
    """A legenda fica no cabeçalho, onde nunca cobre as curvas."""
    header = QHBoxLayout()
    header.setSpacing(8)
    header.addWidget(QLabel(title, objectName="chartTitle"))
    header.addWidget(QLabel(subtitle, objectName="cardSubtitle"))
    header.addStretch()
    for label, color in (legend or {}).items():
        header.addLayout(create_legend_item(label, color))
        header.addSpacing(6)

    card = QFrame(objectName="card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(12, 8, 12, 6)
    layout.setSpacing(2)
    layout.addLayout(header)
    layout.addWidget(plot, stretch=1)
    return card


def create_plot() -> pg.PlotWidget:
    plot = pg.PlotWidget(background=SURFACE)
    plot.setFrameShape(QFrame.Shape.NoFrame)
    plot.showGrid(x=False, y=True, alpha=GRID_ALPHA)
    plot.setMouseEnabled(x=False, y=False)
    plot.setMenuEnabled(False)
    plot.hideButtons()

    tick_font = QFont()
    tick_font.setPixelSize(11)
    for side in ("left", "bottom"):
        axis = plot.getAxis(side)
        axis.setPen(AXIS_LINE)
        axis.setTextPen(INK_SECONDARY)
        axis.setTickFont(tick_font)
        # Sem cache, os textos dos eixos seriam redesenhados a cada quadro da curva.
        axis.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
    plot.getAxis("left").setWidth(AXIS_WIDTH_PX)
    return plot


def create_labeled_level(plot: pg.PlotWidget, label: str, color: str, label_above: bool) -> pg.InfiniteLine:
    anchor = (0.5, 1) if label_above else (0.5, 0)
    level = pg.InfiniteLine(
        angle=0,
        pen=pg.mkPen(color, width=1),
        label=label,
        labelOpts={"position": 0.08, "color": INK_SECONDARY, "anchors": [anchor, anchor]},
    )
    level.hide()
    plot.addItem(level)
    return level


class MonitorWindow(QMainWindow):
    status_changed = Signal()

    def __init__(
        self,
        source: SampleSource,
        monitor: VibrationMonitor,
        config: AppConfig,
        fleet: Fleet,
    ) -> None:
        super().__init__()
        self._source = source
        self._monitor = monitor
        self._fleet = fleet
        self._status: MonitorStatus | None = None

        acquisition = config.acquisition
        self._nominal_sample_rate_hz = acquisition.sample_rate_hz
        self._sample_rate = SampleRateMeter()
        self._latest_features: VibrationFeatures | None = None
        self._waveform_times_s = (
            np.arange(-int(WAVEFORM_SECONDS * acquisition.sample_rate_hz) + 1, 1)
            / acquisition.sample_rate_hz
        )
        self._waveform_g = np.empty((0, 3))
        self._seconds_per_analysis = config.analysis.hop_size / acquisition.sample_rate_hz
        self._calibration_sample_count = (
            config.analysis.window_size
            + (config.diagnosis.calibration_windows + 1) * config.analysis.hop_size
        )
        self._rms_history_mg: deque[float] = deque(
            maxlen=int(TREND_SECONDS / self._seconds_per_analysis)
        )
        self._shown_baseline = None

        frames_to_shrink = int(AXIS_SHRINK_DELAY_S * 1000 / FRAME_INTERVAL_MS)
        analyses_to_shrink = int(AXIS_SHRINK_DELAY_S / self._seconds_per_analysis)
        self._waveform_limit = StableAxisLimit(30.0, frames_to_shrink)
        self._spectrum_limit = StableAxisLimit(10.0, analyses_to_shrink)
        self._trend_limit = StableAxisLimit(30.0, analyses_to_shrink)

        self._build_window()
        self._use_saved_reference()
        self._show_linked_customer()
        self._update_fleet_summary(in_alert=False)

        self._clock_timer = QTimer(self, timeout=self._update_clocks, interval=CLOCK_INTERVAL_MS)
        self._clock_timer.start()

        self._readout_timer = QTimer(
            self, timeout=self._update_sensor_parameters, interval=READOUT_INTERVAL_MS
        )
        self._readout_timer.start()

        self._timer = QTimer(self, timeout=self.refresh, interval=FRAME_INTERVAL_MS)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.start()
        # Só agora: montar a janela leva tempo, e isso não pode contar como silêncio do sensor.
        self._last_sample_at = time.monotonic()
        self.refresh()
        self._update_sensor_parameters()

    @property
    def banner_title(self) -> str:
        return self._banner.title

    @property
    def linked_customer(self) -> Customer:
        return self._fleet.linked

    @property
    def status(self) -> MonitorStatus:
        return self._status

    @property
    def simulated_speed(self) -> int | None:
        """Velocidade simulada atual, ou `None` quando os dados vêm do sensor real."""
        return self._source.speed if self._is_simulated else None

    @property
    def _is_simulated(self) -> bool:
        return isinstance(self._source, SimulatedSource)

    def select_simulated_speed(self, speed: int) -> None:
        self._speed_selector.setCurrentIndex(self._speed_selector.findData(speed))

    def _build_window(self) -> None:
        self.resize(1280, 720)
        self.setStyleSheet(STYLESHEET)
        self.setWindowIcon(create_brand_icon())
        simulated = self._is_simulated
        self.setWindowTitle(
            "Manutenção Preditiva — MODO SIMULADO" if simulated else "Manutenção Preditiva"
        )

        self._banner = StatusBanner()

        content = QHBoxLayout()
        content.setSpacing(12)
        content.addWidget(self._build_globe_card(), stretch=5)
        content.addWidget(self._build_tabs(), stretch=9)

        page = QWidget(objectName="page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(10)
        layout.addLayout(self._build_top_bar(simulated))
        layout.addWidget(self._banner)
        layout.addLayout(content, stretch=1)
        self.setCentralWidget(page)
        self._banner.preload_symbols()

    def _build_top_bar(self, simulated: bool) -> QHBoxLayout:
        brand_mark = QLabel()
        brand_mark.setPixmap(draw_brand_mark(BRAND_MARK_SIZE_PX))

        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_text.addWidget(QLabel("Manutenção Preditiva", objectName="brandTitle"))
        brand_text.addWidget(QLabel("Monitoramento global de vibração", objectName="brandSubtitle"))

        self._calibrate_button = QPushButton("Calibrar referência")
        self._calibrate_button.clicked.connect(self._monitor.start_calibration)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        bar.addWidget(brand_mark)
        bar.addLayout(brand_text)
        bar.addStretch()
        self._source_chip = QLabel(
            self._source.status_label, objectName="warningChip" if simulated else "neutralChip"
        )
        bar.addWidget(self._source_chip, alignment=Qt.AlignmentFlag.AlignVCenter)
        if simulated:
            bar.addLayout(self._build_simulation_controls())
        bar.addWidget(self._calibrate_button)
        return bar

    def _build_simulation_controls(self) -> QHBoxLayout:
        self._speed_selector = QComboBox()
        for speed, label in SPEED_LABELS.items():
            self._speed_selector.addItem(label, speed)
        self._speed_selector.setCurrentIndex(self._speed_selector.findData(self._source.speed))

        def apply_selected_speed() -> None:
            self._source.speed = self._speed_selector.currentData()
            self._update_globe_condition()

        self._speed_selector.currentIndexChanged.connect(apply_selected_speed)

        row = QHBoxLayout()
        row.addWidget(QLabel("Dados simulados:", objectName="simulationNotice"))
        row.addWidget(self._speed_selector, alignment=Qt.AlignmentFlag.AlignRight)
        return row

    def _build_globe_card(self) -> QFrame:
        self._globe = GlobeWidget(self._fleet.customers, self._fleet.linked)
        self._fleet_summary = QLabel(objectName="cardSubtitle")
        self._fleet_summary.setContentsMargins(14, 10, 14, 0)
        self._linked_machine = QLabel(objectName="siteName")
        self._linked_place = QLabel(objectName="cardSubtitle")
        self._site_clock = QLabel(objectName="siteClock")
        self._site_zone_label = QLabel(objectName="cardSubtitle")

        asset = QVBoxLayout()
        asset.setSpacing(0)
        asset.addWidget(QLabel("SENSOR VINCULADO A", objectName="cardTitle"))
        asset.addWidget(self._linked_machine)
        asset.addWidget(self._linked_place)

        clock = QVBoxLayout()
        clock.setSpacing(0)
        clock.addWidget(
            QLabel("AGORA NO CLIENTE", objectName="cardTitle"), alignment=Qt.AlignmentFlag.AlignRight
        )
        clock.addWidget(self._site_clock, alignment=Qt.AlignmentFlag.AlignRight)
        clock.addWidget(self._site_zone_label, alignment=Qt.AlignmentFlag.AlignRight)

        caption = QHBoxLayout()
        caption.setContentsMargins(14, 0, 14, 10)
        caption.addLayout(asset)
        caption.addStretch()
        caption.addLayout(clock)

        card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._fleet_summary)
        layout.addWidget(self._globe, stretch=1)
        layout.addLayout(caption)
        return card

    def _build_tabs(self) -> QTabWidget:
        self._alarm_icon = create_status_icon(IconShape.TRIANGLE, STATUS_CRITICAL)
        self._clients_panel = ClientsPanel(self._fleet, simulation_enabled=self._is_simulated)
        self._clients_panel.clear_requested.connect(self._confirm_clear_fault_log)
        self._clients_panel.link_requested.connect(self._confirm_link_sensor)
        self._clients_panel.simulation_requested.connect(self.simulate_fault)
        self._clients_panel.simulation_stop_requested.connect(self.stop_simulation)

        self._tabs = QTabWidget()
        self._tabs.setDocumentMode(True)
        self._tabs.addTab(self._build_vibration_tab(), "Vibração")
        self._tabs.addTab(self._clients_panel, "Clientes")
        return self._tabs

    def _build_vibration_tab(self) -> QWidget:
        self._rms_tile = StatTile("Vibração RMS", with_level_bar=True)
        self._frequency_tile = StatTile("Frequência dominante")
        self._change_tile = StatTile("Mudança no espectro", with_level_bar=True)

        readings = QHBoxLayout()
        readings.setSpacing(10)
        readings.addWidget(self._rms_tile, stretch=1)
        readings.addWidget(self._frequency_tile, stretch=1)
        readings.addWidget(self._change_tile, stretch=1)

        self._build_waveform_plot()
        self._build_spectrum_plot()
        self._build_trend_plot()

        lower_plots = QHBoxLayout()
        lower_plots.setSpacing(10)
        lower_plots.addWidget(
            create_chart_card(
                "Espectro",
                "amplitude (mg) por frequência (Hz)",
                self._spectrum_plot,
                {"Referência": INK_MUTED, "Atual": INK_PRIMARY},
            ),
            stretch=1,
        )
        lower_plots.addWidget(
            create_chart_card("Histórico RMS", "mg no último minuto (s)", self._trend_plot),
            stretch=1,
        )

        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)
        layout.addLayout(readings)
        layout.addWidget(
            create_chart_card(
                "Vibração em tempo real",
                "aceleração (mg) no último segundo (s)",
                self._waveform_plot,
                {f"Eixo {axis}": color for axis, color in AXIS_COLORS.items()},
            ),
            stretch=1,
        )
        layout.addLayout(lower_plots, stretch=1)
        return tab

    def _build_waveform_plot(self) -> None:
        self._waveform_plot = create_plot()
        self._waveform_plot.setXRange(-WAVEFORM_SECONDS, 0, padding=0)
        self._waveform_curves = [
            self._waveform_plot.plot(pen=pg.mkPen(color, width=WAVEFORM_LINE_WIDTH))
            for color in AXIS_COLORS.values()
        ]

    def _build_spectrum_plot(self) -> None:
        self._spectrum_plot = create_plot()
        frequencies = self._monitor.frequencies_hz
        self._spectrum_plot.setXRange(frequencies[0], frequencies[-1], padding=0)
        self._reference_curve = self._spectrum_plot.plot(pen=pg.mkPen(INK_MUTED, width=LINE_WIDTH))
        self._spectrum_curve = self._spectrum_plot.plot(pen=pg.mkPen(INK_PRIMARY, width=LINE_WIDTH))

    def _build_trend_plot(self) -> None:
        self._trend_plot = create_plot()
        self._trend_plot.setXRange(-TREND_SECONDS, 0, padding=0)
        # O limite fica sempre acima da referência: com as etiquetas para fora, elas não se tocam.
        self._reference_level = create_labeled_level(
            self._trend_plot, "Referência", INK_MUTED, label_above=False
        )
        self._limit_level = create_labeled_level(
            self._trend_plot, "Limite", STATUS_CRITICAL, label_above=True
        )
        area_color = QColor(INK_PRIMARY)
        area_color.setAlpha(AREA_FILL_ALPHA)
        self._trend_curve = self._trend_plot.plot(
            pen=pg.mkPen(INK_PRIMARY, width=LINE_WIDTH), fillLevel=0, brush=area_color
        )

    def refresh(self) -> None:
        samples = self._source.read()
        if len(samples):
            self._last_sample_at = time.monotonic()
            self._store_waveform(samples)

        latest = None
        for latest in self._monitor.process(samples):
            self._rms_history_mg.append(latest.rms_g * MG_PER_G)
        if latest is not None:
            self._latest_features = latest

        diagnosis = self._monitor.diagnosis
        receiving_data = self._is_receiving_data()
        if receiving_data:
            self._sample_rate.add(len(samples))
        else:
            self._sample_rate.restart()
        self._show_baseline()
        # Com a janela escondida ou em outra aba, a análise continua, mas os gráficos não aparecem.
        if self._waveform_plot.isVisible():
            if len(samples):
                self._update_waveform()
            if latest is not None:
                self._update_spectrum(latest.spectrum_g * MG_PER_G)
                self._update_trend()
                self._update_tiles(latest.rms_g, latest.dominant_hz, diagnosis)
        self._update_banner(diagnosis, receiving_data)
        self._source_chip.setText(self._source.status_label)
        # Sem leituras não há o que aprender, e o clique só faria a calibração começar mais tarde.
        self._calibrate_button.setEnabled(
            receiving_data and diagnosis.state is not MachineState.CALIBRATING
        )
        self._publish_status(MonitorStatus(diagnosis.state, receiving_data))

    def _is_receiving_data(self) -> bool:
        silent_for_s = time.monotonic() - self._last_sample_at
        return not self._source.error and silent_for_s <= NO_DATA_TIMEOUT_S

    def _update_sensor_parameters(self) -> None:
        self._clients_panel.show_sensor_readout(self._build_sensor_readout())

    def _build_sensor_readout(self) -> SensorReadout:
        readout = SensorReadout(
            board=self._check_board(),
            sensor=self._check_sensor(),
            data_rate=self._check_data_rate(),
            reference=self._check_reference(),
        )
        features = self._latest_features
        # Um valor antigo na tela pareceria uma medição atual.
        if features is None or not self._is_receiving_data():
            return readout

        baseline = self._monitor.baseline
        distance = self._monitor.diagnosis.spectral_distance
        return replace(
            readout,
            rms=SensorReading(
                f"{format_number(features.rms_g * MG_PER_G)} mg",
                f"Limite {format_number(baseline.rms_limit_g * MG_PER_G)} mg"
                if baseline
                else NO_REFERENCE_CAPTION,
            ),
            frequency=SensorReading(
                f"{format_number(features.dominant_hz)} Hz",
                f"Referência {format_number(baseline.dominant_hz)} Hz"
                if baseline
                else NO_REFERENCE_CAPTION,
            ),
            spectrum_change=SensorReading(
                "—" if distance is None else f"{format_number(distance * 100, 0)} %",
                f"Limite {format_number(baseline.spectral_distance_limit * 100, 0)} %"
                if baseline
                else NO_REFERENCE_CAPTION,
            ),
            gravity=self._read_gravity(),
        )

    def _read_gravity(self) -> SensorReading:
        # A média do último segundo cancela a vibração e sobra a gravidade: o total fica perto de 1 g.
        axes_g = self._waveform_g.mean(axis=0)
        axes = "  ".join(f"{axis} {format_signed(value)}" for axis, value in zip(AXIS_COLORS, axes_g))
        return SensorReading(f"{format_number(float(np.linalg.norm(axes_g)), 2)} g", axes)

    def _check_board(self) -> SensorCheck:
        if self._is_simulated:
            return SensorCheck(CheckState.WAITING, "Não usado")
        if self._source.connected_port:
            return SensorCheck(CheckState.DONE, f"Conectado · {self._source.connected_port}")
        if self._source.status_label == FLASHING_LABEL:
            return SensorCheck(CheckState.WAITING, "Gravando firmware")
        return SensorCheck(CheckState.PROBLEM, "Não conectado")

    def _check_sensor(self) -> SensorCheck:
        if self._is_simulated:
            return SensorCheck(CheckState.WAITING, "Não usado")
        if self._is_receiving_data():
            return SensorCheck(CheckState.DONE, "Respondendo")
        if self._source.connected_port:
            return SensorCheck(CheckState.PROBLEM, "Sem resposta")
        return SensorCheck(CheckState.WAITING, "Aguardando o ESP32")

    def _check_data_rate(self) -> SensorCheck:
        rate = self._sample_rate.samples_per_s
        if not self._is_receiving_data():
            return SensorCheck(CheckState.WAITING, "Nenhuma")
        if rate is None:
            return SensorCheck(CheckState.WAITING, "Medindo...")
        if rate < MIN_SAMPLE_RATE_RATIO * self._nominal_sample_rate_hz:
            return SensorCheck(CheckState.PROBLEM, f"Só {format_thousands(rate)} por segundo")
        return SensorCheck(CheckState.DONE, f"{format_thousands(rate)} por segundo")

    def _check_reference(self) -> SensorCheck:
        diagnosis = self._monitor.diagnosis
        if diagnosis.state is MachineState.CALIBRATING:
            percent = format_number(diagnosis.calibration_progress * 100, 0)
            return SensorCheck(CheckState.WAITING, f"Calibrando {percent} %")
        if self._monitor.baseline is None:
            return SensorCheck(CheckState.WAITING, "Falta calibrar")

        store = self._fleet.reference_store(self._fleet.linked)
        if store.save_failed:
            return SensorCheck(CheckState.PROBLEM, "Não foi salva")
        if store.reference is None:
            return SensorCheck(CheckState.DONE, "Só nesta sessão")
        return SensorCheck(
            CheckState.DONE, f"Salva em {store.reference.learned_at.astimezone():%d/%m %H:%M}"
        )

    def _publish_status(self, status: MonitorStatus) -> None:
        if status == self._status:
            return
        was_in_fault = self._status is not None and self._status.state is MachineState.BEARING_FAULT
        in_fault = status.state is MachineState.BEARING_FAULT
        self._status = status

        style = STATE_BANNERS[status.state] if status.receiving_data else NO_DATA_STYLE
        self._clients_panel.show_linked_condition(status.title, style.background, style.foreground)
        if in_fault != was_in_fault:
            self._show_alarm(in_fault)
        self.status_changed.emit()

    def _update_globe_condition(self) -> None:
        in_fault = self._status is not None and self._status.state is MachineState.BEARING_FAULT
        simulating = self.simulated_speed == SIMULATED_FAULT_SPEED
        self._globe.set_condition(alert=in_fault, focused=in_fault or simulating)
        self._clients_panel.show_simulation(simulating)

    def _show_alarm(self, active: bool) -> None:
        self._update_globe_condition()
        self._tabs.setTabIcon(
            self._tabs.indexOf(self._clients_panel), self._alarm_icon if active else QIcon()
        )
        self._clients_panel.show_alarm(active)
        self._update_fleet_summary(active)
        # Abre só na entrada do alarme: depois, a pessoa pode voltar aos gráficos sem ser interrompida.
        if active:
            self._tabs.setCurrentWidget(self._clients_panel)
            self._clients_panel.select_customer(self._fleet.linked)

    def _update_fleet_summary(self, in_alert: bool) -> None:
        customers = self._fleet.customers
        countries = len({customer.country for customer in customers})
        alerts = 1 if in_alert else 0
        summary = f"{len(customers)} clientes em {countries} países  ·  {len(customers) - alerts} normais"
        self._fleet_summary.setText(f"{summary}  ·  {alerts} em alerta" if in_alert else summary)

    def _show_linked_customer(self) -> None:
        linked = self._fleet.linked
        self._linked_machine.setText(linked.machine_type)
        self._linked_place.setText(linked.place)
        self._globe.set_linked_customer(linked)
        self._clients_panel.show_linked_customer()
        self._update_clocks()

    def _confirm_link_sensor(self, customer: Customer) -> None:
        if self._monitor.baseline is None or self._ask_to_link_sensor(customer):
            self._link_sensor(customer)

    def _link_sensor(self, customer: Customer) -> None:
        self._fleet.link_sensor(customer)
        self._monitor.reset()
        self._use_saved_reference()
        self._rms_history_mg.clear()
        self._show_linked_customer()
        self.refresh()
        self._update_sensor_parameters()
        self.status_changed.emit()

    def _use_saved_reference(self) -> None:
        reference = self._fleet.reference_store(self._fleet.linked).reference
        if reference is not None:
            self._monitor.restore_baseline(reference.baseline)

    def simulate_fault(self, customer: Customer) -> None:
        """Leva o sensor simulado até o cliente e provoca a falha. O alerta vem da análise normal."""
        self._fleet.link_sensor(customer)
        self._rms_history_mg.clear()
        self._show_linked_customer()
        if self._monitor.baseline is None:
            self._calibrate_simulation_instantly()
        # Se outro cliente estava em alerta, este precisa entrar em falha do zero para ser registrado.
        self._monitor.clear_fault()
        self.select_simulated_speed(SIMULATED_FAULT_SPEED)
        self.refresh()
        self._update_globe_condition()
        self.status_changed.emit()

    def stop_simulation(self) -> None:
        self.select_simulated_speed(SIMULATED_NORMAL_SPEED)

    def _calibrate_simulation_instantly(self) -> None:
        """O simulador gera na hora o sinal que um sensor real levaria cerca de 20 s para medir."""
        self.select_simulated_speed(SIMULATED_NORMAL_SPEED)
        self._monitor.start_calibration()
        self._monitor.process(self._source.generate(self._calibration_sample_count))

    def _ask_to_link_sensor(self, customer: Customer) -> bool:
        return self._ask_to_confirm(
            "Vincular sensor",
            f"Vincular o sensor a {customer.name} ({customer.country})?",
            "O padrão aprendido só vale para a máquina onde foi medido, então cada cliente usa a "
            "própria referência. A do cliente atual continua salva.",
            "Vincular",
        )

    def _confirm_clear_fault_log(self, customer: Customer) -> None:
        if self._ask_to_clear_fault_log(customer):
            self._fleet.fault_log(customer).clear()
            self._clients_panel.refresh_record()

    def _ask_to_clear_fault_log(self, customer: Customer) -> bool:
        return self._ask_to_confirm(
            "Limpar registro",
            f"Apagar a data do primeiro erro e as ocorrências de {customer.name}?",
            "Essa ação não pode ser desfeita.",
            "Apagar",
        )

    def _ask_to_confirm(self, title: str, question: str, detail: str, confirm_label: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(question)
        box.setInformativeText(detail)
        confirm_button = box.addButton(confirm_label, QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() == confirm_button

    def _update_clocks(self) -> None:
        now = datetime.now(timezone.utc)
        site_now = now.astimezone(ZoneInfo(self._fleet.linked.timezone))
        self._site_clock.setText(format_clock(site_now))
        self._site_zone_label.setText(format_zone(site_now))
        self._clients_panel.update_clock(now)

    def _store_waveform(self, samples: np.ndarray) -> None:
        capacity = len(self._waveform_times_s)
        self._waveform_g = np.concatenate((self._waveform_g, samples))[-capacity:]

    def _update_waveform(self) -> None:
        vibration_mg = (self._waveform_g - self._waveform_g.mean(axis=0)) * MG_PER_G

        times = self._waveform_times_s[-len(vibration_mg) :]
        for axis, curve in enumerate(self._waveform_curves):
            curve.setData(times, vibration_mg[:, axis])

        limit = self._waveform_limit.update(float(np.abs(vibration_mg).max()))
        self._waveform_plot.setYRange(-limit, limit, padding=0)

    def _update_spectrum(self, spectrum_mg: np.ndarray) -> None:
        self._spectrum_curve.setData(self._monitor.frequencies_hz, spectrum_mg)
        limit = self._spectrum_limit.update(float(spectrum_mg.max()))
        self._spectrum_plot.setYRange(0, limit, padding=0)

    def _update_trend(self) -> None:
        history = np.array(self._rms_history_mg)
        times = np.arange(-len(history) + 1, 1) * self._seconds_per_analysis
        self._trend_curve.setData(times, history)

        peak = float(history.max())
        baseline = self._monitor.baseline
        if baseline is not None:
            peak = max(peak, baseline.rms_limit_g * MG_PER_G)
        self._trend_plot.setYRange(0, self._trend_limit.update(peak), padding=0)

    def _show_baseline(self) -> None:
        """Atualiza os elementos fixos dos gráficos só quando a referência muda."""
        baseline = self._monitor.baseline
        if baseline is self._shown_baseline:
            return
        self._shown_baseline = baseline

        calibrated = baseline is not None
        self._reference_level.setVisible(calibrated)
        self._limit_level.setVisible(calibrated)
        if calibrated:
            self._reference_curve.setData(
                self._monitor.frequencies_hz, baseline.spectrum_g * MG_PER_G
            )
            self._reference_level.setValue(baseline.rms_g * MG_PER_G)
            self._limit_level.setValue(baseline.rms_limit_g * MG_PER_G)
        else:
            self._reference_curve.setData([], [])

    def _update_tiles(self, rms_g: float, dominant_hz: float, diagnosis: Diagnosis) -> None:
        baseline = self._monitor.baseline
        rms_caption = frequency_caption = change_caption = "Sem referência"
        change_value = "—"
        rms_ratio = change_ratio = None
        if baseline is not None:
            rms_caption = (
                f"Referência {format_number(baseline.rms_g * MG_PER_G)} mg  ·  "
                f"limite {format_number(baseline.rms_limit_g * MG_PER_G)} mg"
            )
            frequency_caption = f"Referência {format_number(baseline.dominant_hz)} Hz"
            change_caption = f"Limite {format_number(baseline.spectral_distance_limit * 100, 0)} %"
            rms_ratio = rms_g / baseline.rms_limit_g
        if diagnosis.spectral_distance is not None:
            change_value = f"{format_number(diagnosis.spectral_distance * 100, 0)} %"
            change_ratio = diagnosis.spectral_distance / baseline.spectral_distance_limit

        self._rms_tile.show_reading(f"{format_number(rms_g * MG_PER_G)} mg", rms_caption, rms_ratio)
        self._frequency_tile.show_reading(f"{format_number(dominant_hz)} Hz", frequency_caption)
        self._change_tile.show_reading(change_value, change_caption, change_ratio)

    def _update_banner(self, diagnosis: Diagnosis, receiving_data: bool) -> None:
        if not receiving_data:
            hint = self._source.error or "Confira o cabo USB e se o firmware foi gravado no ESP32."
            self._banner.show_style(replace(NO_DATA_STYLE, hint=hint))
            return

        style = STATE_BANNERS[diagnosis.state]
        if diagnosis.state is MachineState.CALIBRATING:
            percent = format_number(diagnosis.calibration_progress * 100, 0)
            style = replace(style, title=f"{style.title}  {percent} %")
        elif diagnosis.state is MachineState.BEARING_FAULT:
            linked = self._fleet.linked
            contact = f"Contato: {linked.name}, {linked.phone}."
            style = replace(style, hint=f"{style.hint} {contact}")
        self._banner.show_style(style)

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._clock_timer.stop()
        self._readout_timer.stop()
        super().closeEvent(event)
