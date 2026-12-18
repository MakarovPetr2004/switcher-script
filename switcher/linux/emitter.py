"""Виртуальная клавиатура через ydotool: физические клавиши, раскладку выбирает KDE."""

import os
import subprocess
from collections.abc import Mapping, Sequence

from switcher.core.keymap import Stroke
from switcher.linux.codes import CODE_TO_EVDEV

_SHIFT = CODE_TO_EVDEV["ShiftLeft"]
_BACKSPACE = CODE_TO_EVDEV["Backspace"]


def ydotool_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Окружение с сокетом ydotoold пользователя: $XDG_RUNTIME_DIR/.ydotool_socket."""
    env = dict(os.environ if environ is None else environ)
    env["YDOTOOL_SOCKET"] = os.path.join(env.get("XDG_RUNTIME_DIR", ""), ".ydotool_socket")
    return env


def _tap(code: int) -> list[str]:
    return [f"{code}:1", f"{code}:0"]


class YdotoolEmitter:
    def __init__(self, run=subprocess.run) -> None:
        self._run = run

    def _key(self, args: list[str]) -> None:
        if args:
            self._run(["ydotool", "key", *args], env=ydotool_env(), check=True,
                      capture_output=True)

    def backspace(self, n: int) -> None:
        self._key(_tap(_BACKSPACE) * max(n, 0))

    def type_strokes(self, strokes: Sequence[Stroke]) -> None:
        args: list[str] = []
        for stroke in strokes:
            tap = _tap(CODE_TO_EVDEV[stroke.code])
            args += [f"{_SHIFT}:1", *tap, f"{_SHIFT}:0"] if stroke.shift else tap
        self._key(args)
