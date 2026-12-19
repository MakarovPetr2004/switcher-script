"""Каталог установленных программ macOS: имена и bundle ID из файлов .app, без их запуска."""

from collections.abc import Iterator, Sequence
from pathlib import Path

from Foundation import NSDictionary
from PyQt6.QtCore import QFileInfo
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QFileIconProvider

from switcher.core.rules import Mode
from switcher.macos.rules import MACOS_RULES
from switcher.ui.catalog import AppEntry

_NAME_KEYS = ("CFBundleDisplayName", "CFBundleName")


def _default_dirs() -> list[Path]:
    return [Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"]


def _read_plist(path: Path) -> NSDictionary:
    """Словарь из plist или .strings любого формата; нет файла или он битый — пустой."""
    return NSDictionary.dictionaryWithContentsOfFile_(str(path)) or NSDictionary.dictionary()


def _text(info: NSDictionary, *keys: str) -> str:
    """Первая непустая строка среди ключей: в чужом файле может лежать что угодно.
    Неразрывные пробелы заменяем обычными, иначе имя не находит поиск."""
    for key in keys:
        value = info.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
    return ""


def _russian_name(resources: Path) -> str:
    """Имя на языке окон. Системные программы хранят переводы в .loctable, остальные — в .lproj."""
    table = _read_plist(resources / "InfoPlist.loctable").get("ru")
    if isinstance(table, NSDictionary):
        name = _text(table, *_NAME_KEYS)
        if name:
            return name
    return _text(_read_plist(resources / "ru.lproj/InfoPlist.strings"), *_NAME_KEYS)


def _read_entry(path: Path) -> AppEntry | None:
    """Запись для .app или None: битый Info.plist или нет bundle ID."""
    info = _read_plist(path / "Contents/Info.plist")
    app_class = _text(info, "CFBundleIdentifier")
    if not app_class:
        return None
    return AppEntry(
        name=_russian_name(path / "Contents/Resources") or _text(info, *_NAME_KEYS) or path.stem,
        icon=str(path),
        app_class=app_class,
        terminal=MACOS_RULES.apps.get(app_class.lower()) is Mode.TERMINAL,
    )


def _children(directory: Path) -> list[Path]:
    """Содержимое каталога; нет доступа или это не каталог — пусто."""
    try:
        return sorted(directory.iterdir())
    except OSError:
        return []


def _bundles(directory: Path) -> Iterator[Path]:
    """Программы каталога и одного уровня подпапок; внутрь самих .app не заходим."""
    for path in _children(directory):
        if path.suffix == ".app":
            yield path
        else:
            yield from (child for child in _children(path) if child.suffix == ".app")


def installed_apps(dirs: Sequence[Path] | None = None) -> list[AppEntry]:
    """Программы без дублей по bundle ID (без учёта регистра), по имени.

    При дубле остаётся запись из более раннего каталога.
    """
    seen: dict[str, AppEntry] = {}
    for directory in _default_dirs() if dirs is None else dirs:
        for app in filter(None, map(_read_entry, _bundles(Path(directory)))):
            seen.setdefault(app.app_class.casefold(), app)
    return sorted(seen.values(), key=lambda a: (a.name.casefold(), a.app_class))


def bundle_icon(path: str) -> QIcon:
    """Иконка программы по пути к .app — та же, что в Finder."""
    return QFileIconProvider().icon(QFileInfo(path)) if path else QIcon()
