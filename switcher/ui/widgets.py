"""Рисованные элементы окон: круглая кнопка-переключатель и сегменты вкладок."""

from PyQt6.QtCore import (
    QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal,
)
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QAbstractButton, QButtonGroup, QHBoxLayout, QPushButton, QWidget

from switcher.ui.theme import ACCENT, OFF, TEXT

_SEGMENTS_BG = QColor("#33363b")

TOGGLE_MS = 200  # переход «выкл ↔ вкл» и переезд плашки сегментов
HOVER_MS = 150   # подсветка при наведении

_GLYPH_OFF = QColor("#6c6f75")
_GLYPH_ON = QColor("#ffffff")
_KINDS = ("auto", "shift", "power")
_RADIUS = 50
_FOCUS_GAP = 5  # рамка фокуса — кольцо вокруг круга
_CENTER_Y = 58


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


class RoundToggle(QAbstractButton):
    """Круглая кнопка-переключатель со значком и подписью.

    Сигналы штатные: clicked(bool) — только от человека, toggled(bool) — и от setChecked.
    Видимая кнопка меняет вид за TOGGLE_MS; скрытая — сразу, чтобы окно при первом
    показе не «мигало». Нарисовано всегда то, к чему ведёт isChecked().
    """

    def __init__(self, kind: str, text: str, parent: QWidget | None = None) -> None:
        if kind not in _KINDS:
            raise ValueError(f"неизвестный вид кнопки: {kind!r}")
        super().__init__(parent)
        self._kind = kind
        self._progress = 0.0
        self._hover = 0.0
        self.setText(text)
        self.setCheckable(True)
        # фокус — только с клавиатуры (Tab и первый показ окна), щелчок мышью его не берёт
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._update_cursor()
        font = QFont(self.font())
        font.setPointSize(12)
        self.setFont(font)

        self.animation = QVariantAnimation(self)
        self.animation.setDuration(TOGGLE_MS)
        self.animation.valueChanged.connect(self._set_progress)
        self._hover_animation = QVariantAnimation(self)
        self._hover_animation.setDuration(HOVER_MS)
        self._hover_animation.valueChanged.connect(self._set_hover)
        self.toggled.connect(self._on_toggled)

    def progress(self) -> float:
        """0.0 — выключена, 1.0 — включена; между ними — идёт анимация."""
        return self._progress

    def sizeHint(self) -> QSize:
        caption = self.fontMetrics().horizontalAdvance(self.text()) + 16
        return QSize(max(170, caption), 150)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    # --- состояние ---

    def settle(self) -> None:
        """Сразу нарисовать конечное состояние, без анимации (первый показ окна)."""
        self.animation.stop()
        self._set_progress(1.0 if self.isChecked() else 0.0)

    def _on_toggled(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        self.animation.stop()
        if not self.isVisible():
            self._set_progress(target)
            return
        self.animation.setStartValue(self._progress)
        self.animation.setEndValue(target)
        self.animation.start()

    def _set_progress(self, value) -> None:
        self._progress = float(value)
        self.update()

    def _set_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _animate_hover(self, target: float) -> None:
        self._hover_animation.stop()
        self._hover_animation.setStartValue(self._hover)
        self._hover_animation.setEndValue(target)
        self._hover_animation.start()

    def _update_cursor(self) -> None:
        """Рука — только у кнопки, которую можно нажать."""
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.isEnabled()
                       else Qt.CursorShape.ArrowCursor)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.EnabledChange:
            self._update_cursor()
        super().changeEvent(event)

    def enterEvent(self, event) -> None:
        # наведение отслеживается и у неактивной кнопки: рисуется только у активной
        # (paintEvent), так что вернувшаяся под курсором кнопка подсвечена сразу
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    # --- рисунок ---

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(0.4)
            t = self._progress
            accent = QColor(ACCENT)
            ring = _mix(QColor(OFF), accent, t)
            if self._hover and self.isEnabled():
                ring = ring.lighter(100 + round(25 * self._hover))
            c = QPointF(self.width() / 2, _CENTER_Y)
            if self.hasFocus():
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(accent, 2))
                p.drawEllipse(c, _RADIUS + _FOCUS_GAP, _RADIUS + _FOCUS_GAP)
            fill = QColor(accent)
            fill.setAlpha(round(40 * t))
            p.setBrush(fill)
            p.setPen(QPen(ring, 3))
            p.drawEllipse(c, _RADIUS, _RADIUS)

            glyph = _mix(_GLYPH_OFF, _GLYPH_ON, t)
            p.setPen(QPen(glyph, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            getattr(self, f"_draw_{self._kind}")(p, c)

            p.setPen(QColor(TEXT))
            p.setFont(self.font())
            p.drawText(QRectF(0, 116, self.width(), 30), Qt.AlignmentFlag.AlignCenter,
                       self.text())
        finally:
            p.end()

    @staticmethod
    def _draw_auto(p: QPainter, c: QPointF) -> None:
        """«A» и «Я» по диагонали, между ними две дуги-стрелки."""
        p.setFont(QFont("Noto Sans", 22, QFont.Weight.Bold))
        p.drawText(QRectF(c.x() - 40, c.y() - 30, 40, 40), Qt.AlignmentFlag.AlignCenter, "A")
        p.drawText(QRectF(c.x(), c.y() - 10, 40, 40), Qt.AlignmentFlag.AlignCenter, "Я")
        path = QPainterPath(QPointF(c.x() - 18, c.y() + 18))
        path.quadTo(QPointF(c.x() - 18, c.y() + 26), QPointF(c.x() - 4, c.y() + 26))
        p.drawPath(path)
        path = QPainterPath(QPointF(c.x() + 18, c.y() - 18))
        path.quadTo(QPointF(c.x() + 18, c.y() - 26), QPointF(c.x() + 4, c.y() - 26))
        p.drawPath(path)

    @staticmethod
    def _draw_shift(p: QPainter, c: QPointF) -> None:
        """Контур стрелки клавиши Shift."""
        path = QPainterPath(QPointF(c.x(), c.y() - 26))
        for x, y in ((26, 2), (12, 2), (12, 24), (-12, 24), (-12, 2), (-26, 2)):
            path.lineTo(QPointF(c.x() + x, c.y() + y))
        path.closeSubpath()
        p.drawPath(path)

    @staticmethod
    def _draw_power(p: QPainter, c: QPointF) -> None:
        """Значок питания: дуга 300° и вертикальная черта."""
        p.drawArc(QRectF(c.x() - 22, c.y() - 20, 44, 44), 120 * 16, 300 * 16)
        p.drawLine(QPointF(c.x(), c.y() - 26), QPointF(c.x(), c.y() - 2))


class SegmentedControl(QWidget):
    """Переключатель вкладок: подписи в ряд, под активной — плашка цвета акцента.

    currentChanged(int) — только при смене индекса. Видимая плашка переезжает за
    TOGGLE_MS, скрытая — встаёт на место сразу.
    """

    currentChanged = pyqtSignal(int)

    def __init__(self, labels: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._index = 0
        # создана раньше кнопок — рисуется под ними
        self.highlight = QWidget(self)
        self.highlight.setObjectName("segmentHighlight")
        self.highlight.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.highlight.setStyleSheet(f"#segmentHighlight {{ background: {ACCENT};"
                                     " border-radius: 6px; }")
        self.setStyleSheet(
            "QPushButton { border: none; border-radius: 6px; background: transparent;"
            f" padding: 0 18px; min-height: 32px; font-weight: bold; font-size: 11pt;"
            f" color: {TEXT}; }}"
            "QPushButton:hover, QPushButton:checked { color: #ffffff; }")
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(0)
        for index, label in enumerate(labels):
            button = QPushButton(label, self)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._group.addButton(button, index)
            layout.addWidget(button)
            self.buttons.append(button)
        if self.buttons:
            self.buttons[0].setChecked(True)
        self._group.idClicked.connect(self.setCurrentIndex)

        self.animation = QPropertyAnimation(self.highlight, b"geometry", self)
        self.animation.setDuration(TOGGLE_MS)
        self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic)

    def currentIndex(self) -> int:
        return self._index

    def setCurrentIndex(self, index: int) -> None:
        if not 0 <= index < len(self.buttons):
            return
        self.buttons[index].setChecked(True)
        if index == self._index:
            return
        self._index = index
        self._move_highlight(animated=self.isVisible())
        self.currentChanged.emit(index)

    def _move_highlight(self, animated: bool) -> None:
        if not self.buttons:
            return
        target = self.buttons[self._index].geometry()
        self.animation.stop()
        if animated:
            self.animation.setStartValue(self.highlight.geometry())
            self.animation.setEndValue(target)
            self.animation.start()
        else:
            self.highlight.setGeometry(target)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._move_highlight(animated=False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._move_highlight(animated=False)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_SEGMENTS_BG)
            p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        finally:
            p.end()
