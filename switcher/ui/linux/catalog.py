"""Каталог установленных программ из .desktop-файлов: для выбора программы в окне исключений."""

import configparser
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

_SECTION = "Desktop Entry"


@dataclass(frozen=True)
class AppEntry:
    name: str
    icon: str
    app_class: str  # StartupWMClass, иначе имя файла без .desktop
    terminal: bool  # Categories содержит TerminalEmulator
    # имя файла без .desktop: entry_for_class ищет и по нему; в сравнении не участвует
    desktop_id: str = field(default="", compare=False, repr=False)


def _default_dirs() -> list[Path]:
    """Пользовательские каталоги раньше системных: их записи перекрывают системные (XDG)."""
    home = Path.home()
    return [
        home / ".local/share/applications",
        home / ".local/share/flatpak/exports/share/applications",
        Path("/var/lib/flatpak/exports/share/applications"),
        Path("/usr/share/applications"),
    ]


def _read_entry(path: Path) -> AppEntry | None:
    """Запись для .desktop или None: битый файл, не программа, скрытая."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, configparser.Error):
        return None
    if not parser.has_section(_SECTION):
        return None
    entry = parser[_SECTION]  # ключи configparser приводит к нижнему регистру
    if entry.get("type", "").strip() != "Application":
        return None
    if any(entry.get(key, "").strip().lower() == "true" for key in ("nodisplay", "hidden")):
        return None
    desktop_id = path.name.removesuffix(".desktop")
    categories = entry.get("categories", "").split(";")
    return AppEntry(
        name=(entry.get("name[ru]") or entry.get("name") or desktop_id).strip(),
        icon=entry.get("icon", "").strip(),
        app_class=entry.get("startupwmclass", "").strip() or desktop_id,
        terminal="TerminalEmulator" in (c.strip() for c in categories),
        desktop_id=desktop_id,
    )


def _read_dir(directory: Path) -> list[AppEntry]:
    try:
        paths = sorted(directory.glob("*.desktop"))
    except OSError:
        return []
    return [e for e in map(_read_entry, paths) if e is not None]


def installed_apps(dirs: Sequence[Path] | None = None) -> list[AppEntry]:
    """Программы из .desktop-каталогов, без дублей по классу (без учёта регистра), по имени.

    При дубле остаётся запись из более раннего каталога.
    """
    seen: dict[str, AppEntry] = {}
    for directory in _default_dirs() if dirs is None else dirs:
        for app in _read_dir(Path(directory)):
            seen.setdefault(app.app_class.casefold(), app)
    return sorted(seen.values(), key=lambda a: (a.name.casefold(), a.app_class))


def entry_for_class(app_class: str, apps: list[AppEntry]) -> AppEntry | None:
    """Запись по классу окна, без учёта регистра; не нашлось — по имени .desktop-файла."""
    key = app_class.casefold()
    if not key:
        return None
    for attr in ("app_class", "desktop_id"):
        for app in apps:
            if getattr(app, attr).casefold() == key:
                return app
    return None
