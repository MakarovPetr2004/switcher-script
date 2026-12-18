"""Физическая раскладка: код клавиши (W3C KeyboardEvent.code) -> символ в us/ru."""

from collections.abc import Mapping, Sequence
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


@dataclass(frozen=True)
class KeyTable:
    """Символы клавиш в обеих раскладках: код -> (без Shift, с Shift)."""

    us: Mapping[str, tuple[str, str]]
    ru: Mapping[str, tuple[str, str]]

    def en_to_ru(self) -> dict[str, str]:
        """Соответствие us-символ -> ru-символ; только отличающиеся символы."""
        result: dict[str, str] = {}
        for code, us_pair in self.us.items():
            for us_char, ru_char in zip(us_pair, self.ru[code]):
                if us_char != ru_char:
                    result[us_char] = ru_char
        return result


# Таблица ПК (нынешнее поведение): ru выводится из конвертера.
PC_TABLE = KeyTable(
    us=_US,
    ru={code: (EN_TO_RU.get(a, a), EN_TO_RU.get(b, b)) for code, (a, b) in _US.items()},
)


def char(stroke: Stroke, layout: str, table: KeyTable = PC_TABLE) -> str | None:
    """Символ клавиши в раскладке "us" или "ru"; None для не-символьных клавиш."""
    if layout not in ("us", "ru"):
        raise ValueError(f"неизвестная раскладка: {layout!r}")
    pair = (table.us if layout == "us" else table.ru).get(stroke.code)
    if pair is None:
        return None
    return pair[1] if stroke.shift else pair[0]


def render(strokes: Sequence[Stroke], layout: str, table: KeyTable = PC_TABLE) -> str:
    """Текст, который дали бы нажатия в раскладке; не-символьные клавиши пропускаются."""
    return "".join(c for s in strokes if (c := char(s, layout, table)) is not None)
