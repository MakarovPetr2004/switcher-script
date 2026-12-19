"""Программа из каталога установленных: общий вид для окон, сам каталог собирает платформа."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AppEntry:
    name: str
    icon: str  # что это за строка, знает функция иконок платформы
    app_class: str  # Linux: StartupWMClass, иначе имя файла без .desktop
    terminal: bool  # Linux: Categories содержит TerminalEmulator
    # Linux: имя файла без .desktop; entry_for_class ищет и по нему; в сравнении не участвует
    desktop_id: str = field(default="", compare=False, repr=False)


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
