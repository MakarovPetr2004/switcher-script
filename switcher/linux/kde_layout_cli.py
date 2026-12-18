"""Управление раскладкой KDE через busctl (сессионная шина, org.kde.keyboard)."""

import json
import subprocess

_BUSCTL = ["busctl", "--user"]
_ARGS = ["org.kde.keyboard", "/Layouts", "org.kde.KeyboardLayouts"]


def layout_index(code: str, run=subprocess.run) -> int:
    """Индекс раскладки по коду (`us`, `ru`) из getLayoutsList.

    Индексы не хардкодим: порядок раскладок задаёт пользователь в настройках KDE.
    """
    result = run(
        [*_BUSCTL, "--json=short", "call", *_ARGS, "getLayoutsList"],
        capture_output=True, text=True, check=True,
    )
    layouts = json.loads(result.stdout)["data"][0]
    for index, layout in enumerate(layouts):
        if layout[0] == code:
            return index
    raise LookupError(f"раскладка {code!r} не найдена среди {[l[0] for l in layouts]}")


def set_layout(code: str, run=subprocess.run) -> None:
    """Переключает раскладку на указанную по коду."""
    index = layout_index(code, run=run)
    run(
        [*_BUSCTL, "call", *_ARGS, "setLayout", "u", str(index)],
        capture_output=True, text=True, check=True,
    )
