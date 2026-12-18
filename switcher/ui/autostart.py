"""Автозапуск трея: ~/.config/autostart/<id>.desktop есть — включён."""

import configparser
import os
import tempfile
from pathlib import Path

AUTOSTART_ID = "net.local.switcher-tray"

_SECTION = "Desktop Entry"


def _path(home: Path) -> Path:
    return home / ".config/autostart" / f"{AUTOSTART_ID}.desktop"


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
        "Name=Switcher\n"
        "Comment=Автопереключатель раскладки\n"
        f"Exec={exec_line}\n"
        "Icon=input-keyboard\n"
        "Terminal=false\n"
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
