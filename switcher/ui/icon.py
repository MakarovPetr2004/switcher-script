"""Иконка трея: код раскладки на плашке, рисуется в памяти — без файлов."""

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

from switcher.ui.theme import ACCENT

SIZES = (22, 44)

_ACTIVE = QColor(ACCENT)  # автопереключение включено
_INACTIVE = QColor("#7f8c8d")  # выключено — серая
_TEXT = QColor("#ffffff")
_MARK = QColor("#da4453")  # служба не работает

_NAMES = {"us": "EN", "ru": "RU"}


def _label(layout: str) -> str:
    if not layout:
        return "?"
    return _NAMES.get(layout, layout[:2].upper())


def _pixmap(size: int, text: str, active: bool, available: bool) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_ACTIVE if active else _INACTIVE)
        painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.2, size * 0.2)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(round(size * 0.5))
        painter.setFont(font)
        painter.setPen(_TEXT)
        painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, text)
        if not available:
            # красная точка в правом нижнем углу, с белой обводкой
            radius = size * 0.22
            painter.setPen(_TEXT)
            painter.setBrush(_MARK)
            painter.drawEllipse(QRectF(size - 2 * radius - 0.5, size - 2 * radius - 0.5,
                                       2 * radius, 2 * radius))
    finally:
        painter.end()
    return pixmap


def render_icon(layout: str, active: bool, available: bool) -> QIcon:
    """RU/EN (или ? при неизвестной раскладке); серая при active=False;
    с красной точкой при available=False."""
    text = _label(layout)
    icon = QIcon()
    for size in SIZES:
        icon.addPixmap(_pixmap(size, text, active, available))
    return icon
