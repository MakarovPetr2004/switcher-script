"""Виртуальная клавиатура: события пишутся прямо в сокет ydotoold, без запуска процесса.

Протокол ydotool 1.0.4 (Client/ydotool.c, uinput_emit): unix-сокет SOCK_DGRAM, каждая
датаграмма — один `struct input_event` с нулевым временем; после каждого EV_KEY клиент
отдельной датаграммой шлёт EV_SYN/SYN_REPORT. ydotoold пишет датаграммы в uinput как есть.

Процесс не запускаем: argv ydotool виден всем процессам через /proc/<pid>/cmdline, а в нём
были бы исправляемые слова. Раскладку символов выбирает KDE: шлём физические клавиши.
"""

import os
import socket
import struct
import time
from collections.abc import Callable, Mapping, Sequence

from switcher.core.keymap import Stroke
from switcher.linux.codes import CODE_TO_EVDEV

_EVENT = struct.Struct("@llHHi")  # struct input_event: timeval (2×long), type, code, value
_EV_SYN, _EV_KEY, _SYN_REPORT = 0, 1, 0
_SYN = _EVENT.pack(0, 0, _EV_SYN, _SYN_REPORT, 0)
_SHIFT = CODE_TO_EVDEV["ShiftLeft"]
_BACKSPACE = CODE_TO_EVDEV["Backspace"]

KEY_DELAY = 0.001  # пауза после каждого события клавиши: программа успевает их разобрать
TIMEOUT = 2.0


class EmitterError(RuntimeError):
    """ydotoold недоступен. В сообщении только тип ошибки — никаких клавиш."""


def socket_path(environ: Mapping[str, str] | None = None) -> str:
    """$YDOTOOL_SOCKET, иначе $XDG_RUNTIME_DIR/.ydotool_socket — как у клиента ydotool."""
    env = os.environ if environ is None else environ
    if env.get("YDOTOOL_SOCKET"):
        return env["YDOTOOL_SOCKET"]
    return os.path.join(env.get("XDG_RUNTIME_DIR", ""), ".ydotool_socket")


def _tap(code: int) -> list[tuple[int, int]]:
    return [(code, 1), (code, 0)]


def _taps(strokes: Sequence[Stroke]) -> list[tuple[int, int]]:
    events: list[tuple[int, int]] = []
    for stroke in strokes:
        tap = _tap(CODE_TO_EVDEV[stroke.code])
        events += [(_SHIFT, 1), *tap, (_SHIFT, 0)] if stroke.shift else tap
    return events


class YdotooldEmitter:
    def __init__(self, path: str | None = None, key_delay: float = KEY_DELAY,
                 timeout: float = TIMEOUT, sleep: Callable[[float], None] = time.sleep) -> None:
        self._path = path
        self._key_delay = key_delay
        self._timeout = timeout
        self._sleep = sleep

    def replace(self, n_backspace: int, strokes: Sequence[Stroke], *,
                before: Sequence[Stroke] = ()) -> None:
        """before, Backspace×n и затем клавиши — одной пачкой, без процессов между ними."""
        events = _taps(before) + _tap(_BACKSPACE) * max(n_backspace, 0) + _taps(strokes)
        self._send(events)

    def combo(self, *codes: str) -> None:
        """Сочетание (Ctrl+C): нажать по порядку, отпустить в обратном."""
        numbers = [CODE_TO_EVDEV[c] for c in codes]
        self._send([(n, 1) for n in numbers] + [(n, 0) for n in reversed(numbers)])

    def _send(self, events: list[tuple[int, int]]) -> None:
        if not events:
            return
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
                sock.settimeout(self._timeout)
                sock.connect(self._path or socket_path())
                for code, value in events:
                    sock.send(_EVENT.pack(0, 0, _EV_KEY, code, value))
                    sock.send(_SYN)
                    self._sleep(self._key_delay)
        except OSError as exc:
            raise EmitterError(f"ydotoold: {type(exc).__name__}") from None
