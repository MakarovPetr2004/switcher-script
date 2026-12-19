"""Режимы работы по программам: точные классы окон и префиксы, дополняемые из apps.toml."""

import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class Mode(Enum):
    AUTO = "auto"
    MANUAL = "manual"
    TERMINAL = "terminal"
    OFF = "off"


# Встроенные исключения (чёрный список): всё, чего здесь нет, работает в режиме auto.
# Ключи в нижнем регистре: сравнение идёт без учёта регистра.
DEFAULT_APPS: dict[str, Mode] = {
    "org.kde.konsole": Mode.TERMINAL,
    "alacritty": Mode.TERMINAL,
    "kitty": Mode.TERMINAL,
    "org.wezfurlong.wezterm": Mode.TERMINAL,
    "com.mitchellh.ghostty": Mode.TERMINAL,
    "org.kde.yakuake": Mode.TERMINAL,
    "jetbrains-pycharm": Mode.MANUAL,
    "jetbrains-datagrip": Mode.MANUAL,
    "code": Mode.MANUAL,
    "steam": Mode.OFF,
    # окна ввода паролей
    "org.kde.polkit-kde-authentication-agent-1": Mode.OFF,
    "org.kde.kwalletd6": Mode.OFF,
    "kwalletmanager5": Mode.OFF,
    "kwalletmanager6": Mode.OFF,
    "org.keepassxc.keepassxc": Mode.OFF,
}
DEFAULT_PREFIXES: dict[str, Mode] = {"steam_app_": Mode.OFF, "pinentry": Mode.OFF}
UNKNOWN_MODE = Mode.AUTO


@dataclass(frozen=True)
class BuiltinRules:
    """Встроенные правила платформы: точные классы окон и префиксы (ключи в нижнем регистре).

    no_selection — программы, где выделенный текст не трогаем при любом режиме, в том числе
    выбранном человеком: в терминале перевод вставился бы в командную строку.
    """

    apps: Mapping[str, Mode]
    prefixes: Mapping[str, Mode]
    no_selection: frozenset[str] = frozenset()


LINUX_RULES = BuiltinRules(DEFAULT_APPS, DEFAULT_PREFIXES)


def _warn(message: str) -> None:
    print(f"switcher: apps.toml: {message}", file=sys.stderr)


def _parse_section(section: object, name: str, target: dict[str, Mode]) -> None:
    """Дополнить target записями секции; плохие записи пропускаем с сообщением в stderr."""
    if not isinstance(section, dict):
        _warn(f"секция [{name}] должна быть таблицей, пропущена")
        return
    for key, value in section.items():
        try:
            target[key.lower()] = Mode(value)
        except ValueError:
            _warn(f"неизвестный режим {value!r} для {key!r}, оставлено умолчание")


class AppRules:
    def __init__(self, apps: dict[str, Mode], prefixes: dict[str, Mode],
                 no_selection: frozenset[str] = frozenset()) -> None:
        self._apps = apps
        self._prefixes = prefixes
        self._no_selection = no_selection

    @classmethod
    def load(cls, path: Path, builtin: BuiltinRules = LINUX_RULES) -> "AppRules":
        apps = dict(builtin.apps)
        prefixes = dict(builtin.prefixes)
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls(apps, prefixes, builtin.no_selection)
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            _warn(f"не удалось прочитать {path}: {exc}; используются умолчания")
            return cls(apps, prefixes, builtin.no_selection)
        _parse_section(data.get("apps", {}), "apps", apps)
        _parse_section(data.get("prefixes", {}), "prefixes", prefixes)
        return cls(apps, prefixes, builtin.no_selection)

    def selection_allowed(self, app_class: str) -> bool:
        """Можно ли в программе переводить выделенное; режим проверяется отдельно."""
        return app_class.lower() not in self._no_selection

    def mode_for(self, app_class: str, fullscreen: bool = False) -> Mode:
        """Пустой класс (экран блокировки, нет окна) — OFF. Явные правила важнее всего;
        неизвестная программа на весь экран — игра: OFF."""
        name = app_class.lower()
        if not name:
            return Mode.OFF
        if name in self._apps:
            return self._apps[name]
        for prefix, mode in self._prefixes.items():
            if name.startswith(prefix):
                return mode
        return Mode.OFF if fullscreen else UNKNOWN_MODE
