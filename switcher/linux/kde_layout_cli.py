"""Управление раскладкой KDE через busctl (сессионная шина, org.kde.keyboard)."""

import json
import subprocess

_BUSCTL = ["busctl", "--user"]
_ARGS = ["org.kde.keyboard", "/Layouts", "org.kde.KeyboardLayouts"]
TIMEOUT = 2  # зависшая шина не должна держать демон: TimeoutExpired — обычная ошибка


def _call(method: str, *args: str, run=subprocess.run) -> list:
    result = run(
        [*_BUSCTL, "--json=short", "call", *_ARGS, method, *args],
        capture_output=True, text=True, check=True, timeout=TIMEOUT,
    )
    return json.loads(result.stdout)["data"]


def layout_codes(run=subprocess.run) -> list[str]:
    """Коды раскладок (`us`, `ru`) в порядке индексов KDE, из getLayoutsList."""
    return [layout[0] for layout in _call("getLayoutsList", run=run)[0]]


def current_index(run=subprocess.run) -> int:
    """Индекс текущей раскладки (getLayout)."""
    return int(_call("getLayout", run=run)[0])


def set_layout_index(index: int, run=subprocess.run) -> None:
    _call("setLayout", "u", str(index), run=run)


def layout_index(code: str, run=subprocess.run) -> int:
    """Индекс раскладки по коду (`us`, `ru`) из getLayoutsList.

    Индексы не хардкодим: порядок раскладок задаёт пользователь в настройках KDE.
    """
    codes = layout_codes(run=run)
    try:
        return codes.index(code)
    except ValueError:
        raise LookupError(f"раскладка {code!r} не найдена среди {codes}") from None


def set_layout(code: str, run=subprocess.run) -> None:
    """Переключает раскладку на указанную по коду."""
    set_layout_index(layout_index(code, run=run), run=run)
