"""Ícones desenhados pelo próprio programa, que assim não depende de arquivos de imagem."""

from enum import Enum, auto

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

from .theme import ACCENT_STRONG, INK_ON_WARNING, WHITE

ICON_SIZES = (16, 20, 24, 32, 48)
PULSE_TRACE = ((0.16, 0.52), (0.34, 0.52), (0.44, 0.26), (0.58, 0.76), (0.68, 0.52), (0.84, 0.52))


class IconShape(Enum):
    CIRCLE = auto()
    TRIANGLE = auto()
    SQUARE = auto()


def create_transparent_pixmap(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    return pixmap


def draw_status_shape(shape: IconShape, color: str, size: int) -> QPixmap:
    pixmap = create_transparent_pixmap(size)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    area = QRectF(0, 0, size, size)
    center_x = area.center().x()
    if shape is IconShape.CIRCLE:
        painter.drawEllipse(area)
    elif shape is IconShape.SQUARE:
        painter.drawRect(area.adjusted(size / 16, size / 16, -size / 16, -size / 16))
    else:
        painter.drawPolygon(
            QPolygonF([QPointF(center_x, 0), area.bottomRight(), area.bottomLeft()])
        )
        painter.setPen(QPen(QColor(INK_ON_WARNING), size / 8))
        painter.drawLine(QPointF(center_x, size * 0.42), QPointF(center_x, size * 0.68))
        painter.drawPoint(QPointF(center_x, size * 0.86))
    painter.end()
    return pixmap


def create_status_icon(shape: IconShape, color: str) -> QIcon:
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(draw_status_shape(shape, color, size))
    return icon


def draw_brand_mark(size: int) -> QPixmap:
    """Um quadrado arredondado com o traçado de um pulso de vibração."""
    pixmap = create_transparent_pixmap(size)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(ACCENT_STRONG))
    painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)

    pen = QPen(QColor(WHITE), size * 0.09)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline(QPolygonF([QPointF(x * size, y * size) for x, y in PULSE_TRACE]))
    painter.end()
    return pixmap


def create_brand_icon() -> QIcon:
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(draw_brand_mark(size))
    return icon
