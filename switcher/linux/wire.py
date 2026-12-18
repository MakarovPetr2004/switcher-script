"""Протокол inputd -> демон: строки ASCII `K <evdev_code> <value>\\n` и `C\\n` (клик мыши).

Время события ставит демон при чтении (`time.monotonic()`), inputd его не передаёт.
"""

import time
from collections.abc import Callable

from switcher.core.events import Act, Click, Key
from switcher.linux.codes import code_for

_ACTS = {0: Act.UP, 1: Act.DOWN, 2: Act.REPEAT}


def encode_key(code: int, value: int) -> bytes:
    return b"K %d %d\n" % (code, value)


def encode_click() -> bytes:
    return b"C\n"


def _number(field: bytes) -> int | None:
    # isdigit у bytes — только ASCII 0-9: ни знака, ни пробелов, ни юникодных цифр
    return int(field) if field.isdigit() else None


def decode(line: bytes, clock: Callable[[], float] = time.monotonic) -> Key | Click | None:
    """Событие из строки протокола; None для всего, что не по протоколу."""
    fields = line.rstrip(b"\n").split(b" ")
    if fields == [b"C"]:
        return Click(clock())
    if len(fields) != 3 or fields[0] != b"K":
        return None
    code, value = _number(fields[1]), _number(fields[2])
    if code is None or value not in _ACTS:
        return None
    return Key(code_for(code), _ACTS[value], clock())
