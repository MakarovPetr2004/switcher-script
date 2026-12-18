"""Физическая раскладка: код клавиши (W3C KeyboardEvent.code) -> символ в us/ru."""

from collections.abc import Sequence
from dataclasses import dataclass

from convert_layout import EN_TO_RU


@dataclass(frozen=True)
class Stroke:
    """Нажатие физической клавиши и состояние Shift в этот момент."""

    code: str
    shift: bool


# code -> (символ us без Shift, символ us с Shift)
_US: dict[str, tuple[str, str]] = {
    "Backquote": ("`", "~"),
    "Digit1": ("1", "!"),
    "Digit2": ("2", "@"),
    "Digit3": ("3", "#"),
    "Digit4": ("4", "$"),
    "Digit5": ("5", "%"),
    "Digit6": ("6", "^"),
    "Digit7": ("7", "&"),
    "Digit8": ("8", "*"),
    "Digit9": ("9", "("),
    "Digit0": ("0", ")"),
    "Minus": ("-", "_"),
    "Equal": ("=", "+"),
    "BracketLeft": ("[", "{"),
    "BracketRight": ("]", "}"),
    "Semicolon": (";", ":"),
    "Quote": ("'", '"'),
    "Backslash": ("\\", "|"),
    "Comma": (",", "<"),
    "Period": (".", ">"),
    "Slash": ("/", "?"),
    "Space": (" ", " "),
}
for _c in "abcdefghijklmnopqrstuvwxyz":
    _US[f"Key{_c.upper()}"] = (_c, _c.upper())

PRINTABLE_CODES: frozenset[str] = frozenset(_US)


def char(stroke: Stroke, layout: str) -> str | None:
    """Символ клавиши в раскладке "us" или "ru"; None для не-символьных клавиш."""
    pair = _US.get(stroke.code)
    if pair is None:
        return None
    us = pair[1] if stroke.shift else pair[0]
    if layout == "us":
        return us
    if layout == "ru":
        return EN_TO_RU.get(us, us)
    raise ValueError(f"неизвестная раскладка: {layout!r}")


def render(strokes: Sequence[Stroke], layout: str) -> str:
    """Текст, который дали бы нажатия в раскладке; не-символьные клавиши пропускаются."""
    return "".join(c for s in strokes if (c := char(s, layout)) is not None)
