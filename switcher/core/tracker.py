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
    """Слово завершено пробелом. skip — не автоисправлять: человек сам перевёл его
    двойным тапом или трекер не знает, что слева от него (см. WordTracker)."""

    word: list[TypedKey]
    skip: bool = False


class WordTracker:
    """skip_after_unseen_erase — не автоисправлять слово, перед которым Backspace'ом стёрли
    текст, которого трекер не видел. Слово после mark_unknown пропускается при любом значении."""

    def __init__(self, skip_after_unseen_erase: bool = True) -> None:
        self._skip_after_unseen_erase = skip_after_unseen_erase
        self.reset()

    def reset(self) -> None:
        self.current: list[TypedKey] = []
        self.last_word: list[TypedKey] = []
        self.erased_since_end = 0
        # флаги слов: сконвертировано вручную; слева неизвестный текст (потерянное место
        # курсора, а при skip_after_unseen_erase — и Backspace за край)
        self._manual = self._last_manual = False
        self._unknown = self._last_unknown = False

    def mark_unknown(self) -> None:
        """Место курсора неизвестно: слово забыть, следующее до пробела не автоисправлять."""
        self.reset()
        self._unknown = True

    def mid_word(self) -> bool:
        """Слева от курсора — начало слова, в том числе такое, которого трекер не знает."""
        return bool(self.current) or self._unknown

    def mark_manual(self) -> None:
        """Слово под курсором человек перевёл сам: обратно его не автоисправлять."""
        if self.current:
            self._manual = True
        else:
            self._last_manual = True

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
                self._unknown = self._last_manual = self._last_unknown = False
                return None
            end = WordEnd(word=list(self.current), skip=self._manual or self._unknown)
            self.last_word = self.current
            self._last_manual, self._last_unknown = self._manual, self._unknown
            self.current = []
            self._manual = self._unknown = False
            self.erased_since_end = 0
            return end
        if code == "Backspace":
            self.erased_since_end += 1
            if self.current:
                self.current.pop()
                if not self.current:
                    self._manual = False  # сконвертированное слово стёрто целиком
            elif self.last_word:  # стёрли пробел — прошлое слово снова текущее
                self.current = self.last_word
                self._manual, self._unknown = self._last_manual, self._last_unknown
                self.last_word = []
                self._last_manual = self._last_unknown = False
            elif self._skip_after_unseen_erase:
                # стёрт текст, которого трекер не видел: начало слова неизвестно
                self._unknown = True
            return None
        if code in PRINTABLE_CODES:
            self.current.append(TypedKey(Stroke(code, shift), layout))
            return None
        self.reset()
        return None
