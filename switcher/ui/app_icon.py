"""Иконка приложения MSwitcher: один SVG-файл в пакете.

Тот же файл user-setup.sh кладёт в тему иконок пользователя как `mswitcher`
(для Icon= в .desktop), Makefile — в /usr/local/lib/switcher вместе с кодом.
"""

from pathlib import Path

from PyQt6.QtGui import QIcon

ICON_PATH = Path(__file__).resolve().parent / "assets" / "mswitcher.svg"


def app_icon() -> QIcon:
    """Иконка окон; файла нет — пустая QIcon, трей всё равно стартует."""
    if not ICON_PATH.is_file():
        return QIcon()
    return QIcon(str(ICON_PATH))
