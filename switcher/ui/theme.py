"""Тёмная тема MSwitcher: палитра и стили на всё приложение, не зависят от темы системы.

Стиль Fusion + своя QPalette: окна и стандартные диалоги (ввод слова, выбор программы,
сообщения об ошибке) выглядят одинаково на KDE с любой темой и на других системах.
Отдельные элементы окон выбираются по objectName (#header, #link, …).
"""

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication, QStyleFactory

ACCENT = "#7c5cff"       # фиолетовый: шапка, включённые кнопки, активный сегмент
ICON_SECOND = "#2bb39b"  # бирюзовый: вторая половина иконки приложения
BG = "#1e1f22"           # фон окна и списков
SURFACE = "#26282c"      # поверхность: окно «Исключений», диалоги
ROW_ALT = "#2b2e33"      # чередующаяся строка списка
LINE = "#34363b"         # разделитель
TEXT = "#e8e8ea"
MUTED = "#8b8d93"        # приглушённый текст: версия, подписи
OFF = "#55585e"          # кольцо выключенной круглой кнопки
DANGER = "#da4453"       # ошибка, «Служба не работает»

_BUTTON = "#3a3d42"
_PLUS_MINUS = "#4a4d53"

STYLESHEET = f"""
QToolTip {{ color: {TEXT}; background: {SURFACE}; border: 1px solid {LINE}; }}
QLabel#header {{
    background: {ACCENT}; color: #ffffff;
    font-family: 'Noto Sans'; font-weight: 900; font-size: 34pt; letter-spacing: 3px;
}}
QLabel#muted {{ color: {MUTED}; }}
QLabel#danger {{ color: {DANGER}; font-weight: bold; }}
QLabel#title {{ font-size: 13pt; font-weight: bold; }}
QPushButton#link {{
    border: none; background: transparent; color: {TEXT};
    font-weight: bold; font-size: 10pt; padding: 4px 6px;
}}
QPushButton#link:hover {{ color: {ACCENT}; }}
QPushButton#link:focus {{ color: {ACCENT}; text-decoration: underline; }}
QFrame#plusMinus {{ background: {_PLUS_MINUS}; border-radius: 6px; }}
QFrame#plusMinus QPushButton {{
    border: none; background: transparent; color: {TEXT}; font-size: 15pt;
    min-width: 44px; max-width: 44px; min-height: 32px; max-height: 32px;
}}
QFrame#plusMinus QPushButton#plus {{ border-right: 1px solid #5d6067; }}
QFrame#plusMinus QPushButton:hover {{ color: {ACCENT}; }}
QFrame#plusMinus QPushButton:disabled {{ color: {MUTED}; }}
QListWidget {{
    background: {BG}; alternate-background-color: {ROW_ALT}; color: {TEXT};
    border: 1px solid {_BUTTON}; border-radius: 6px; font-size: 11pt; outline: none;
}}
QListWidget::item {{ height: 34px; padding-left: 10px; }}
QListWidget::item:selected {{ background: {ACCENT}; color: #ffffff; }}
"""


def _palette() -> QPalette:
    palette = QPalette()
    role = QPalette.ColorRole
    for name, color in (
        (role.Window, BG), (role.Base, BG), (role.AlternateBase, ROW_ALT),
        (role.WindowText, TEXT), (role.Text, TEXT), (role.ButtonText, TEXT),
        (role.Button, _BUTTON), (role.ToolTipBase, SURFACE), (role.ToolTipText, TEXT),
        (role.PlaceholderText, MUTED), (role.Highlight, ACCENT), (role.HighlightedText, "#ffffff"),
        (role.Link, ACCENT), (role.Light, "#4a4d53"), (role.Midlight, "#3f4247"),
        (role.Mid, LINE), (role.Dark, "#18191b"), (role.Shadow, "#000000"),
        (role.BrightText, "#ffffff"),
    ):
        palette.setColor(name, QColor(color))
    disabled = QPalette.ColorGroup.Disabled
    for name in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(disabled, name, QColor(MUTED))
    return palette


def apply_theme(app: QApplication) -> None:
    """Fusion, тёмная палитра и STYLESHEET — на всё приложение, включая диалоги."""
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setPalette(_palette())
    app.setStyleSheet(STYLESHEET)
