"""Globo em rotação, desenhado com pontos sobre os continentes.

Os países dos clientes aparecem em verde. Sem alerta, o globo gira sem parar. Em um alerta, ele
vira para o cliente que está com o sensor, e só o país dele fica vermelho.
"""

import math
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from .customers import Customer
from .theme import ACCENT, AXIS_LINE, INK_PRIMARY, PAGE, STATUS_CRITICAL, STATUS_GOOD, WHITE

WORLD_DOTS_PATH = Path(__file__).parent / "assets" / "world_dots.npz"
FRAME_INTERVAL_MS = 40  # nesta velocidade de rotação, 25 quadros por segundo já ficam suaves

SPIN_DEG_PER_S = 9.0
IDLE_TILT_DEG = 16.0
INITIAL_LONGITUDE_DEG = -45.0
FOCUS_ZOOM = 1.3
FOCUS_TIME_CONSTANT_S = 0.5

SPHERE_MARGIN_PX = 16
MIN_DOT_SIZE_PX = 1.6
RADIUS_PER_DOT_PX = 105.0

# Pontos mais perto da borda da esfera ficam mais escuros, o que dá a sensação de volume.
LAND_SHADES = ((0.0, "#2f4a6d"), (0.3, "#47709f"), (0.6, "#6c9ad2"))
OCEAN_LIGHT = "#182a40"
OCEAN_DARK = "#0c1520"
LABEL_MIN_DEPTH = 0.3
LABEL_OFFSET_PX = 36.0
SITE_COUNTRY_DOT_SCALE = 1.5

MARKER_RADIUS_PX = 5.0
RING_COUNT = 3
RING_PERIOD_S = 1.8
RING_MAX_RADIUS_PX = 42.0


def wrap_longitude(longitude_deg: float) -> float:
    return (longitude_deg + 180.0) % 360.0 - 180.0


class GlobeCamera:
    """Decide para onde o globo aponta. Não sabe nada de desenho, só de ângulos."""

    def __init__(self, focus_latitude_deg: float, focus_longitude_deg: float) -> None:
        self._focus_latitude_deg = focus_latitude_deg
        self._focus_longitude_deg = focus_longitude_deg
        self.focused = False
        self.longitude_deg = INITIAL_LONGITUDE_DEG
        self.tilt_deg = IDLE_TILT_DEG
        self.zoom = 1.0

    def set_focus(self, latitude_deg: float, longitude_deg: float) -> None:
        self._focus_latitude_deg = latitude_deg
        self._focus_longitude_deg = longitude_deg

    def advance(self, elapsed_s: float) -> None:
        # Aproximação exponencial: rápida no começo e suave na chegada, de qualquer ponto de partida.
        approach = 1.0 - math.exp(-elapsed_s / FOCUS_TIME_CONSTANT_S)
        if self.focused:
            # `wrap_longitude` faz o globo seguir pelo caminho mais curto, mesmo cruzando os 180°.
            turn_deg = wrap_longitude(self._focus_longitude_deg - self.longitude_deg)
            self.longitude_deg = wrap_longitude(self.longitude_deg + turn_deg * approach)
            self.tilt_deg += (self._focus_latitude_deg - self.tilt_deg) * approach
            self.zoom += (FOCUS_ZOOM - self.zoom) * approach
        else:
            # A Terra gira para leste: o centro da tela passa a mostrar longitudes cada vez mais a oeste.
            self.longitude_deg = wrap_longitude(self.longitude_deg - SPIN_DEG_PER_S * elapsed_s)
            self.tilt_deg += (IDLE_TILT_DEG - self.tilt_deg) * approach
            self.zoom += (1.0 - self.zoom) * approach


class SpherePoints:
    """Pontos fixos na superfície da Terra, com os senos e cossenos já calculados."""

    def __init__(self, latitude_deg: np.ndarray, longitude_deg: np.ndarray) -> None:
        latitude = np.radians(latitude_deg)
        self._cos_latitude = np.cos(latitude)
        self._sin_latitude = np.sin(latitude)
        self._longitude = np.radians(longitude_deg)

    def project(
        self, center_longitude_deg: float, tilt_deg: float
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Projeção ortográfica: x e y em raios da esfera; profundidade positiva é a face visível."""
        delta = self._longitude - math.radians(center_longitude_deg)
        tilt = math.radians(tilt_deg)
        x = self._cos_latitude * np.sin(delta)
        z = self._cos_latitude * np.cos(delta)
        y = self._sin_latitude * math.cos(tilt) - z * math.sin(tilt)
        depth = self._sin_latitude * math.sin(tilt) + z * math.cos(tilt)
        return x, y, depth


def load_world_dots(path: Path = WORLD_DOTS_PATH) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Devolve latitude, longitude e o código do país de cada ponto sobre terra firme."""
    with np.load(path, allow_pickle=False) as world:
        return (
            world["latitude_deg"].astype(float),
            world["longitude_deg"].astype(float),
            world["country_codes"][world["country_index"]],
        )


def draw_dots(painter: QPainter, x: np.ndarray, y: np.ndarray, color: QColor, size: float) -> None:
    # O pyqtgraph não cria polígonos vazios, e às vezes nenhum ponto está na face visível:
    # é o caso do país do cliente quando ele passa para o outro lado do globo.
    if len(x) == 0:
        return
    pen = QPen(color, size)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.drawPoints(pg.functions.arrayToQPolygonF(x, y))


class CachedLayer:
    """Guarda uma camada do desenho e só a refaz quando `key` muda."""

    def __init__(self) -> None:
        self._key = None
        self._pixmap = QPixmap()

    def draw(
        self, painter: QPainter, widget: QWidget, key: tuple, render: Callable[[QPainter], None]
    ) -> None:
        if key != self._key:
            self._key = key
            ratio = widget.devicePixelRatioF()
            size = widget.size() * ratio
            if self._pixmap.size() != size or self._pixmap.devicePixelRatio() != ratio:
                self._pixmap = QPixmap(size)
                self._pixmap.setDevicePixelRatio(ratio)
            self._pixmap.fill(Qt.GlobalColor.transparent)
            with QPainter(self._pixmap) as layer_painter:
                layer_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                render(layer_painter)
        painter.drawPixmap(0, 0, self._pixmap)


class GlobeWidget(QWidget):
    def __init__(self, customers: Sequence[Customer], linked: Customer) -> None:
        super().__init__()
        self.setMinimumSize(260, 260)
        self._sphere_layer = CachedLayer()
        self._surface_layer = CachedLayer()
        self._customers = customers
        self._alert = False
        self._camera = GlobeCamera(linked.latitude_deg, linked.longitude_deg)

        self._dot_latitudes, self._dot_longitudes, self._dot_countries = load_world_dots()
        in_customer_country = np.isin(
            self._dot_countries, [customer.country_code for customer in customers]
        )
        self._land = self._select_dots(~in_customer_country)
        self.set_linked_customer(linked)

        self._label_font = QFont()
        self._label_font.setPixelSize(12)
        self._label_font.setWeight(QFont.Weight.DemiBold)

        self._last_tick_s = time.monotonic()
        self._timer = QTimer(self, timeout=self._advance, interval=FRAME_INTERVAL_MS)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)

    @property
    def camera(self) -> GlobeCamera:
        return self._camera

    def set_condition(self, alert: bool, focused: bool) -> None:
        self._alert = alert
        self._camera.focused = focused
        self.update()

    def set_linked_customer(self, linked: Customer) -> None:
        self._linked = linked
        self._camera.set_focus(linked.latitude_deg, linked.longitude_deg)
        self._label = linked.place

        others = [customer for customer in self._customers if customer.id != linked.id]
        self._other_countries = self._select_dots(
            np.isin(self._dot_countries, [customer.country_code for customer in others])
        )
        self._linked_country = self._select_dots(self._dot_countries == linked.country_code)
        self._other_markers = SpherePoints(
            np.array([customer.latitude_deg for customer in others]),
            np.array([customer.longitude_deg for customer in others]),
        )
        self._linked_marker = SpherePoints(
            np.array([linked.latitude_deg]), np.array([linked.longitude_deg])
        )
        self.update()

    def _select_dots(self, mask: np.ndarray) -> SpherePoints:
        return SpherePoints(self._dot_latitudes[mask], self._dot_longitudes[mask])

    def showEvent(self, event) -> None:
        self._last_tick_s = time.monotonic()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _advance(self) -> None:
        now_s = time.monotonic()
        self._camera.advance(now_s - self._last_tick_s)
        self._last_tick_s = now_s
        self.update()

    def paintEvent(self, _event) -> None:
        camera = self._camera
        center = QPointF(self.width() / 2, self.height() / 2)
        radius = camera.zoom * (min(self.width(), self.height()) / 2 - SPHERE_MARGIN_PX)

        # A esfera quase nunca muda. A superfície muda enquanto o globo gira, mas fica parada
        # durante o alerta: nesse período, só os anéis do marcador precisam ser redesenhados.
        size = self.size().toTuple()
        sphere_key = (size, round(radius), self._alert)
        surface_key = (
            size,
            round(camera.longitude_deg, 2),
            round(camera.tilt_deg, 2),
            round(camera.zoom, 3),
            self._alert,
            self._linked.id,
        )
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._sphere_layer.draw(
                painter, self, sphere_key, lambda layer: self._draw_sphere(layer, center, radius)
            )
            self._surface_layer.draw(
                painter, self, surface_key, lambda layer: self._draw_surface(layer, center, radius)
            )
            self._draw_linked_marker(painter, center, radius)

    def _draw_surface(self, painter: QPainter, center: QPointF, radius: float) -> None:
        self._draw_land(painter, center, radius)
        self._draw_country(painter, self._other_countries, QColor(STATUS_GOOD), center, radius)
        self._draw_country(painter, self._linked_country, self._linked_color(), center, radius)
        self._draw_other_markers(painter, center, radius)

    def _linked_color(self) -> QColor:
        return QColor(STATUS_CRITICAL if self._alert else STATUS_GOOD)

    def _project_on_screen(
        self, points: SpherePoints, center: QPointF, radius: float
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        x, y, depth = points.project(self._camera.longitude_deg, self._camera.tilt_deg)
        return center.x() + radius * x, center.y() - radius * y, depth

    def _draw_sphere(self, painter: QPainter, center: QPointF, radius: float) -> None:
        halo_color = QColor(STATUS_CRITICAL if self._alert else ACCENT)
        halo = QRadialGradient(center, radius * 1.1)
        halo.setColorAt(0.85, QColor(halo_color.red(), halo_color.green(), halo_color.blue(), 90))
        halo.setColorAt(1.0, QColor(halo_color.red(), halo_color.green(), halo_color.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(center, radius * 1.1, radius * 1.1)

        # A luz vem do alto e da esquerda, como em uma foto da Terra vista do espaço.
        ocean = QRadialGradient(center - QPointF(radius * 0.35, radius * 0.4), radius * 1.5)
        ocean.setColorAt(0.0, QColor(OCEAN_LIGHT))
        ocean.setColorAt(1.0, QColor(OCEAN_DARK))
        painter.setBrush(ocean)
        painter.drawEllipse(center, radius, radius)

    def _dot_size(self, radius: float) -> float:
        return max(MIN_DOT_SIZE_PX, radius / RADIUS_PER_DOT_PX)

    def _draw_land(self, painter: QPainter, center: QPointF, radius: float) -> None:
        x, y, depth = self._project_on_screen(self._land, center, radius)
        dot_size = self._dot_size(radius)
        upper_limits = [shade[0] for shade in LAND_SHADES[1:]] + [math.inf]
        for (lower_limit, color), upper_limit in zip(LAND_SHADES, upper_limits):
            in_shade = (depth > lower_limit) & (depth <= upper_limit)
            draw_dots(painter, x[in_shade], y[in_shade], QColor(color), dot_size)

    def _draw_country(
        self, painter: QPainter, points: SpherePoints, color: QColor, center: QPointF, radius: float
    ) -> None:
        x, y, depth = self._project_on_screen(points, center, radius)
        visible = depth > 0
        draw_dots(painter, x[visible], y[visible], color, self._dot_size(radius) * SITE_COUNTRY_DOT_SCALE)

    def _draw_other_markers(self, painter: QPainter, center: QPointF, radius: float) -> None:
        x, y, depth = self._project_on_screen(self._other_markers, center, radius)
        visible = depth > 0
        painter.setPen(QPen(QColor(PAGE), 2))
        painter.setBrush(QColor(STATUS_GOOD))
        for marker_x, marker_y in zip(x[visible], y[visible]):
            painter.drawEllipse(QPointF(marker_x, marker_y), MARKER_RADIUS_PX, MARKER_RADIUS_PX)

    def _draw_linked_marker(self, painter: QPainter, center: QPointF, radius: float) -> None:
        x, y, depth = self._project_on_screen(self._linked_marker, center, radius)
        if depth[0] <= 0:
            return
        position = QPointF(x[0], y[0])
        color = self._linked_color()

        if self._alert:
            self._draw_rings(painter, position, color)
        # Sem foco, este cliente fica igual aos outros: o destaque só aparece quando o globo vira para ele.
        focused = self._camera.focused
        painter.setPen(QPen(QColor(WHITE if focused else PAGE), 2))
        painter.setBrush(color)
        painter.drawEllipse(position, MARKER_RADIUS_PX, MARKER_RADIUS_PX)

        if focused and depth[0] > LABEL_MIN_DEPTH:
            self._draw_label(painter, position, self._label)

    def _draw_rings(self, painter: QPainter, position: QPointF, color: QColor) -> None:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for ring in range(RING_COUNT):
            phase = (time.monotonic() / RING_PERIOD_S + ring / RING_COUNT) % 1.0
            ring_color = QColor(color)
            ring_color.setAlphaF(1.0 - phase)
            painter.setPen(QPen(ring_color, 2))
            ring_radius = MARKER_RADIUS_PX + (RING_MAX_RADIUS_PX - MARKER_RADIUS_PX) * phase
            painter.drawEllipse(position, ring_radius, ring_radius)

    def _draw_label(self, painter: QPainter, position: QPointF, text: str) -> None:
        painter.setFont(self._label_font)
        metrics = QFontMetricsF(self._label_font)
        width = metrics.horizontalAdvance(text) + 16
        height = metrics.height() + 6
        # Fica afastada e ligada por uma linha: em cima do marcador, cobriria o próprio país.
        left = min(position.x() + LABEL_OFFSET_PX, self.width() - width - 4.0)
        top = min(position.y() + LABEL_OFFSET_PX, self.height() - height - 4.0)
        area = QRectF(left, top, width, height)

        painter.setPen(QPen(QColor(INK_PRIMARY), 1))
        painter.drawLine(position, area.topLeft())
        painter.setPen(QPen(QColor(AXIS_LINE), 1))
        painter.setBrush(QColor(PAGE))
        painter.drawRoundedRect(area, 5, 5)
        painter.setPen(QColor(INK_PRIMARY))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, text)
