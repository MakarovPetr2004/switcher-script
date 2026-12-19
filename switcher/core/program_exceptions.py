"""Редактор чёрного списка программ: встроенные исключения плюс записи apps.toml."""

import os
import tempfile
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from switcher.core.rules import LINUX_RULES, AppRules, BuiltinRules, Mode
from switcher.core.store import _private_dir

_SECTIONS = ("apps", "prefixes")

# Записи файла как есть: секция → {ключ в нижнем регистре: строковое значение}.
_Entries = dict[str, dict[str, str]]


@dataclass(frozen=True)
class ExcludedProgram:
    app_class: str  # префикс показывается как "<префикс>*"
    mode: Mode
    builtin: bool


def _read(path: Path) -> _Entries:
    """Строгое чтение для правки: всё, что сериализатор не запишет без потерь, — ValueError."""
    entries: _Entries = {name: {} for name in _SECTIONS}
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return entries
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path}: не TOML: {exc}") from exc
    extra = set(data) - set(_SECTIONS)
    if extra:
        raise ValueError(f"{path}: неизвестные ключи верхнего уровня: {sorted(extra)}")
    for name in _SECTIONS:
        section = data.get(name, {})
        if not isinstance(section, dict):
            raise ValueError(f"{path}: [{name}] должна быть таблицей")
        for key, value in section.items():
            if not isinstance(value, str):
                raise ValueError(f"{path}: [{name}] {key!r}: значение должно быть строкой")
            entries[name][key.lower()] = value
    return entries


def _quote(text: str) -> str:
    """Базовая строка TOML: экранируем \\, " и управляющие символы."""
    out = []
    for ch in text:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _write(path: Path, entries: _Entries) -> None:
    """Атомарная запись (mkstemp — 0600, каталог 0700) минимальным сериализатором."""
    blocks = []
    for name in _SECTIONS:
        if entries[name]:
            lines = [f"[{name}]"] + [f"{_quote(k)} = {_quote(v)}" for k, v in entries[name].items()]
            blocks.append("\n".join(lines) + "\n")
    _private_dir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".apps-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write("\n".join(blocks))
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _effective(entries: _Entries, name: str, defaults: Mapping[str, Mode]) -> dict[str, Mode]:
    """Итог секции так, как его видит демон: неизвестный режим — остаётся умолчание."""
    result = dict(defaults)
    for key, value in entries[name].items():
        try:
            result[key] = Mode(value)
        except ValueError:
            pass
    return result


def _rules(entries: _Entries, builtin: BuiltinRules) -> AppRules:
    return AppRules(
        _effective(entries, "apps", builtin.apps),
        _effective(entries, "prefixes", builtin.prefixes),
    )


class ProgramExceptions:
    """Список программ-исключений для окна. Ручные записи apps.toml не теряются."""

    def __init__(self, path: Path, builtin: BuiltinRules = LINUX_RULES) -> None:
        self._path = path
        self._builtin = builtin

    def list(self) -> list[ExcludedProgram]:
        """Итог: встроенные + пользовательские, кроме режима auto; по классу.
        Файл, который не прочитать строго, — ValueError/OSError: демон мог прочитать его
        иначе, и тихая подмена встроенными показала бы не тот список, что он применяет."""
        entries = _read(self._path)
        result = []
        for name, defaults, suffix in (
            ("apps", self._builtin.apps, ""),
            ("prefixes", self._builtin.prefixes, "*"),
        ):
            for key, mode in _effective(entries, name, defaults).items():
                if mode is not Mode.AUTO:
                    result.append(ExcludedProgram(key + suffix, mode, key in defaults))
        return sorted(result, key=lambda item: item.app_class)

    def add(self, app_class: str, terminal: bool) -> None:
        """Исключить программу: terminal/manual. Уже исключённая — без изменений;
        встроенная, перекрытая записью auto, — запись удаляется (флаг terminal не важен)."""
        name = app_class.strip().lower()
        if not name:
            raise ValueError("пустой класс окна")
        entries = _read(self._path)
        apps = entries["apps"]
        if apps.get(name) == "auto":
            without = {**entries, "apps": {k: v for k, v in apps.items() if k != name}}
            if _rules(without, self._builtin).mode_for(name) is not Mode.AUTO:
                _write(self._path, without)
                return
        if _rules(entries, self._builtin).mode_for(name) is not Mode.AUTO:
            return
        apps[name] = (Mode.TERMINAL if terminal else Mode.MANUAL).value
        _write(self._path, entries)

    def remove(self, *app_classes: str) -> None:
        """Встроенное исключение перекрываем записью auto, пользовательское удаляем.
        "<префикс>*" правит секцию [prefixes]. Все — одной записью файла."""
        entries = _read(self._path)
        changed = False
        for app_class in app_classes:
            name = app_class.strip().lower()
            section, defaults = "apps", self._builtin.apps
            if name.endswith("*"):
                name, section, defaults = name[:-1], "prefixes", self._builtin.prefixes
            target = entries[section]
            if name in defaults:
                changed |= target.get(name) != Mode.AUTO.value
                target[name] = Mode.AUTO.value
            elif name in target:
                del target[name]
                changed = True
        if changed:
            _write(self._path, entries)
