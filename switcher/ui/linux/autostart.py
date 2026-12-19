"""Автозапуск трея: $XDG_CONFIG_HOME/autostart/<id>.desktop есть — включён.

Тот же файл кладёт install/user-setup.sh (install/net.local.switcher-tray.desktop):
каталог и содержимое должны совпадать.
"""

import configparser
import os
import tempfile
from pathlib import Path

AUTOSTART_ID = "net.local.switcher-tray"

_SECTION = "Desktop Entry"


def _path(home: Path) -> Path:
    """Как ${XDG_CONFIG_HOME:-$HOME/.config} в user-setup.sh; относительный путь
    по спецификации XDG недействителен — тогда home/.config."""
    config = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(config) if os.path.isabs(config) else home / ".config"
    return base / "autostart" / f"{AUTOSTART_ID}.desktop"


def is_enabled(home: Path) -> bool:
    """Файл есть и не помечен Hidden=true (так автозапуск выключают по XDG)."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(_path(home).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, configparser.Error):
        return False
    if not parser.has_section(_SECTION):
        return False
    return parser[_SECTION].get("hidden", "").strip().lower() != "true"


def set_enabled(enabled: bool, home: Path, exec_line: str) -> None:
    """Создать или удалить файл автозапуска. Запись атомарная: temp + os.replace."""
    path = _path(home)
    if not enabled:
        path.unlink(missing_ok=True)
        return
    text = (
        f"[{_SECTION}]\n"
        "Type=Application\n"
        "Name=MSwitcher\n"
        "Comment=Автопереключатель раскладки\n"
        f"Exec={exec_line}\n"
        "Icon=mswitcher\n"
        "Terminal=false\n"
        "X-KDE-autostart-after=panel\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{AUTOSTART_ID}-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class DesktopAutostart:
    """Autostart для окон и трея: файл автозапуска в домашнем каталоге home."""

    def __init__(self, home: Path, exec_line: str) -> None:
        self._home = home
        self._exec_line = exec_line

    def is_enabled(self) -> bool:
        return is_enabled(self._home)

    def set_enabled(self, enabled: bool) -> None:
        set_enabled(enabled, self._home, self._exec_line)
