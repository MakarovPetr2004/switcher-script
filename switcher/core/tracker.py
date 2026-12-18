"""Трекер текущего слова: копит нажатия до пробела."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from switcher.core.detector import TypedKey
from switcher.core.keymap import PRINTABLE_CODES, Stroke

# Модификаторы не меняют слово; комбинации с ними сбрасывает движок.
_MODIFIERS = frozenset({
    "ShiftLeft", "ShiftRight", "ControlLeft", "ControlRight",
    "AltLeft", "AltRight", "MetaLeft", "MetaRight", "CapsLock",
})


@dataclass(frozen=True)
class WordEnd:
    """Слово завершено пробелом."""

    word: list[TypedKey]


class WordTracker:
    def __init__(self) -> None:
        self.current: list[TypedKey] = []
        self.last_word: list[TypedKey] = []
        self.erased_since_end = 0

    def reset(self) -> None:
        self.current = []
        self.last_word = []
        self.erased_since_end = 0

    def word(self) -> list[TypedKey]:
        """Слово под курсором: текущее, а если его нет — последнее завершённое."""
        return self.current or self.last_word

    def relayout(self, layouts: Sequence[str]) -> None:
        """Слово под курсором переписано на экране: обновить раскладки его клавиш."""
        word = self.word()
        if len(layouts) != len(word):
            raise ValueError("число раскладок не совпадает с длиной слова")
        word[:] = [replace(k, layout=lay) for k, lay in zip(word, layouts)]

    def feed_key(self, code: str, shift: bool, layout: str) -> WordEnd | None:
        """Обрабатывает DOWN или REPEAT клавиши; на пробел возвращает WordEnd."""
        if code in _MODIFIERS:
            return None
        if code == "Space":
            if not self.current:
                self.last_word = []
                return None
            end = WordEnd(word=list(self.current))
            self.last_word = self.current
            self.current = []
            self.erased_since_end = 0
            return end
        if code == "Backspace":
            self.erased_since_end += 1
            if self.current:
                self.current.pop()
            elif self.last_word:  # стёрли пробел — прошлое слово снова текущее
                self.current = self.last_word
                self.last_word = []
            return None
        if code in PRINTABLE_CODES:
            self.current.append(TypedKey(Stroke(code, shift), layout))
            return None
        self.reset()
        return None
