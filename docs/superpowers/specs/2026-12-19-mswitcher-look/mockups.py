"""Макеты MSwitcher в настоящем Qt (offscreen): окна настроек в трёх цветах, исключения, иконки."""
import sys
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen)
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QPushButton,
                             QVBoxLayout, QWidget)

app = QApplication(["mock", "-platform", "offscreen"])
OUT = Path(sys.argv[1])

BG = "#1e1f22"
LINE = "#34363b"
TEXT = "#e8e8ea"
MUTED = "#8b8d93"
GREEN = "#3f9e6b"


class RoundToggle(QWidget):
    """Круглая кнопка-переключатель с рисованным значком и подписью."""

    def __init__(self, kind: str, caption: str, on: bool, accent: str) -> None:
        super().__init__()
        self.kind, self.on, self.accent = kind, on, QColor(accent)
        self.setFixedSize(170, 150)
        self.caption = caption

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, 58)
        r = 50
        ring = self.accent if self.on else QColor("#55585e")
        if self.on:
            fill = QColor(self.accent)
            fill.setAlpha(40)
            p.setBrush(fill)
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring, 3))
        p.drawEllipse(c, r, r)
        glyph = QColor("#ffffff") if self.on else QColor("#6c6f75")
        p.setPen(QPen(glyph, 4, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.kind == "auto":
            f = QFont("Noto Sans", 22, QFont.Weight.Bold)
            p.setFont(f)
            p.drawText(QRectF(c.x() - 40, c.y() - 30, 40, 40), Qt.AlignmentFlag.AlignCenter, "A")
            p.drawText(QRectF(c.x(), c.y() - 10, 40, 40), Qt.AlignmentFlag.AlignCenter, "Я")
            path = QPainterPath(QPointF(c.x() - 18, c.y() + 18))
            path.quadTo(QPointF(c.x() - 18, c.y() + 26), QPointF(c.x() - 4, c.y() + 26))
            p.drawPath(path)
            path = QPainterPath(QPointF(c.x() + 18, c.y() - 18))
            path.quadTo(QPointF(c.x() + 18, c.y() - 26), QPointF(c.x() + 4, c.y() - 26))
            p.drawPath(path)
        elif self.kind == "shift":
            path = QPainterPath(QPointF(c.x(), c.y() - 26))
            for x, y in ((26, 2), (12, 2), (12, 24), (-12, 24), (-12, 2), (-26, 2)):
                path.lineTo(QPointF(c.x() + x, c.y() + y))
            path.closeSubpath()
            p.drawPath(path)
        elif self.kind == "power":
            p.drawArc(QRectF(c.x() - 22, c.y() - 20, 44, 44), 120 * 16, 300 * 16)
            p.drawLine(QPointF(c.x(), c.y() - 26), QPointF(c.x(), c.y() - 2))
        p.setPen(QColor(TEXT))
        p.setFont(QFont("Noto Sans", 12))
        p.drawText(QRectF(0, 116, self.width(), 30), Qt.AlignmentFlag.AlignCenter, self.caption)
        p.end()


def label(html: str, size: int = 12, color: str = TEXT) -> QLabel:
    lab = QLabel(html)
    lab.setStyleSheet(f"color:{color}; font-size:{size}pt; font-family:'Noto Sans';")
    return lab


def settings(header: str, title_color: str, accent: str, name: str) -> QWidget:
    w = QWidget()
    w.setFixedWidth(720)
    w.setStyleSheet(f"background:{BG};")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    head = QLabel("MSWITCHER")
    head.setAlignment(Qt.AlignmentFlag.AlignCenter)
    head.setFixedHeight(130)
    head.setStyleSheet(f"background:{header}; color:{title_color}; font-family:'Noto Sans';"
                       "font-weight:900; font-size:34pt; letter-spacing:3px;")
    lay.addWidget(head)
    row = QHBoxLayout()
    row.setContentsMargins(40, 30, 40, 10)
    row.addStretch()
    for kind, cap, on in (("auto", "Автопереключение", True), ("shift", "Single Shift", True),
                          ("power", "Автозапуск", False)):
        row.addWidget(RoundToggle(kind, cap, on, accent))
        row.addStretch()
    lay.addLayout(row)
    hints = QVBoxLayout()
    hints.setContentsMargins(110, 18, 40, 30)
    hints.setSpacing(14)
    hints.addWidget(label("<b>Double Shift</b> — исправить слово или выделение"))
    hints.addWidget(label("<b>Single Shift</b> — поменять раскладку клавиатуры"))
    lay.addLayout(hints)
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background:{LINE};")
    lay.addWidget(line)
    foot = QHBoxLayout()
    foot.setContentsMargins(28, 16, 28, 18)
    foot.addWidget(label("<b>ВЕРСИЯ 0.1.0</b>", 10, MUTED))
    foot.addStretch()
    foot.addWidget(label("<b>ИСКЛЮЧЕНИЯ</b>", 10, TEXT))
    lay.addLayout(foot)
    w.adjustSize()
    return w


def exceptions(accent: str) -> QWidget:
    w = QWidget()
    w.setFixedSize(480, 520)
    w.setStyleSheet(f"background:#26282c; color:{TEXT}; font-family:'Noto Sans';")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(22, 18, 22, 20)
    lay.setSpacing(14)
    t = label("<b>Правила автопереключения</b>", 13)
    t.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(t)
    seg = QHBoxLayout()
    seg.addStretch()
    box = QFrame()
    box.setStyleSheet("background:#33363b; border-radius:8px;")
    bl = QHBoxLayout(box)
    bl.setContentsMargins(3, 3, 3, 3)
    bl.setSpacing(0)
    for text, active in (("Для слов", True), ("В программах", False)):
        b = QPushButton(text)
        b.setFixedHeight(32)
        b.setStyleSheet(
            f"QPushButton{{border:none; border-radius:6px; padding:0 18px; font-weight:bold;"
            f" font-size:11pt; color:{TEXT}; background:{accent if active else 'transparent'};}}")
        bl.addWidget(b)
    seg.addWidget(box)
    seg.addStretch()
    lay.addLayout(seg)
    lst = QListWidget()
    lst.setAlternatingRowColors(True)
    lst.addItems(["capslock", "grep", "ssh", "kubectl"])
    lst.setStyleSheet(
        "QListWidget{background:#1e1f22; alternate-background-color:#2b2e33; border:1px solid #3a3d42;"
        f" border-radius:6px; font-size:11pt; color:{TEXT};}}"
        "QListWidget::item{height:34px; padding-left:10px;}")
    lay.addWidget(lst, 1)
    bottom = QHBoxLayout()
    pm = QFrame()
    pm.setStyleSheet("background:#4a4d53; border-radius:6px;")
    pl = QHBoxLayout(pm)
    pl.setContentsMargins(0, 0, 0, 0)
    pl.setSpacing(0)
    for i, s in enumerate(("+", "−")):
        b = QPushButton(s)
        b.setFixedSize(44, 32)
        b.setStyleSheet(f"QPushButton{{border:none; color:{TEXT}; font-size:15pt; background:transparent;"
                        + (" border-right:1px solid #5d6067;" if i == 0 else "") + "}")
        pl.addWidget(b)
    bottom.addWidget(pm)
    bottom.addSpacing(16)
    bottom.addWidget(label("MSwitcher не будет исправлять эти слова", 11, MUTED))
    bottom.addStretch()
    lay.addLayout(bottom)
    return w


def icon(kind: str, size: int = 256) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 256
    p.scale(s, s)
    rect = QRectF(16, 16, 224, 224)
    if kind == "split":  # клавиша, разрезанная по диагонали: M латинская и М кириллическая
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#7c5cff"))
        p.drawRoundedRect(rect, 52, 52)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 52, 52)
        tri = QPainterPath(QPointF(240, 16))
        tri.lineTo(QPointF(240, 240))
        tri.lineTo(QPointF(16, 240))
        tri.closeSubpath()
        p.setBrush(QColor("#2bb39b"))
        p.drawPath(clip.intersected(tri))
        p.setPen(QColor("white"))
        p.setFont(QFont("Noto Sans", 96, QFont.Weight.Black))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "M")
    elif kind == "keycap":  # объёмная клавиша с M и стрелками обмена
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#15161a"))
        p.drawRoundedRect(QRectF(16, 28, 224, 212), 44, 44)
        g = QLinearGradient(0, 16, 0, 220)
        g.setColorAt(0, QColor("#3b3e46"))
        g.setColorAt(1, QColor("#2a2c32"))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(16, 16, 224, 204), 44, 44)
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont("Noto Sans", 84, QFont.Weight.Black))
        p.drawText(QRectF(16, 6, 224, 170), Qt.AlignmentFlag.AlignCenter, "M")
        p.setPen(QPen(QColor("#2bb39b"), 12, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(70, 182), QPointF(186, 182))
        p.drawPolyline([QPointF(166, 166), QPointF(186, 182), QPointF(166, 198)])
    elif kind == "bubble":  # облачко с «Aa ⇄ Яя»
        p.setPen(Qt.PenStyle.NoPen)
        g = QLinearGradient(0, 16, 256, 240)
        g.setColorAt(0, QColor("#2bb39b"))
        g.setColorAt(1, QColor("#1f7a8c"))
        p.setBrush(QBrush(g))
        path = QPainterPath()
        path.addRoundedRect(QRectF(16, 24, 224, 170), 48, 48)
        tail = QPainterPath(QPointF(70, 180))
        tail.lineTo(QPointF(56, 236))
        tail.lineTo(QPointF(120, 186))
        tail.closeSubpath()
        p.drawPath(path.united(tail))
        p.setPen(QColor("white"))
        p.setFont(QFont("Noto Sans", 58, QFont.Weight.Black))
        p.drawText(QRectF(16, 24, 224, 170), Qt.AlignmentFlag.AlignCenter, "M⇄M")
    elif kind == "ring":  # круг из двух полудуг-стрелок, внутри M
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#1e1f22"))
        p.drawRoundedRect(rect, 52, 52)
        for start, color in ((30, "#7c5cff"), (210, "#2bb39b")):
            p.setPen(QPen(QColor(color), 16, cap=Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(52, 52, 152, 152), start * 16, 140 * 16)
        p.setPen(QColor("white"))
        p.setFont(QFont("Noto Sans", 64, QFont.Weight.Black))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "M")
    p.end()
    return img


def save(widget: QWidget, name: str) -> None:
    widget.show()
    app.processEvents()
    widget.grab().save(str(OUT / name))


variants = {
    "A": ("#7c5cff", "#ffffff", "#7c5cff"),  # фиолетовый
    "B": ("#2bb39b", "#10231f", "#2bb39b"),  # бирюзовый
    "C": ("#2a2c31", "#2bb39b", "#2bb39b"),  # графит, название цветом
}
for key, (head, title, accent) in variants.items():
    save(settings(head, title, accent, key), f"settings_{key}.png")
save(exceptions(GREEN), "exceptions.png")

sheet = QImage(4 * 300 + 40, 360, QImage.Format.Format_ARGB32)
sheet.fill(QColor("#f2f2f4"))
p = QPainter(sheet)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setFont(QFont("Noto Sans", 16, QFont.Weight.Bold))
for i, (kind, letter) in enumerate((("split", "1"), ("keycap", "2"), ("bubble", "3"), ("ring", "4"))):
    x = 20 + i * 300
    p.drawImage(x + 22, 20, icon(kind))
    small = icon(kind, 48)
    p.drawImage(x + 22, 290, small)
    p.drawImage(x + 82, 298, icon(kind, 32))
    p.drawImage(x + 126, 306, icon(kind, 22))
    p.setPen(QColor("#222"))
    p.drawText(QRectF(x + 170, 290, 100, 48), Qt.AlignmentFlag.AlignVCenter, letter)
p.end()
sheet.save(str(OUT / "icons.png"))
print("ok")
