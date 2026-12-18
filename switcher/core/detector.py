"""Детектор набора в неверной раскладке. Чистая логика: без словарей и ввода-вывода."""

from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass

from switcher.core.dictionary import Dictionary
from switcher.core.keymap import PC_TABLE, KeyTable, Stroke, render

MIN_LETTERS = 3
MAX_LAYOUT_CHANGES = 2


@dataclass(frozen=True)
class TypedKey:
    """Нажатая клавиша и раскладка, активная в этот момент."""

    stroke: Stroke
    layout: str


@dataclass(frozen=True)
class Fix:
    """Переписать ключи word[start:] в раскладке target_layout (start=0 — всё слово)."""

    start: int
    target_layout: str


def other(layout: str) -> str:
    return "ru" if layout == "us" else "us"


def _core(text: str) -> str:
    """Текст без ведущих и хвостовых не-букв (в ru `,` `.` `;` `'` `[` `]` — буквы)."""
    start, end = 0, len(text)
    while start < end and not text[start].isalpha():
        start += 1
    while end > start and not text[end - 1].isalpha():
        end -= 1
    return text[start:end]


def _letters(text: str) -> int:
    return sum(c.isalpha() for c in text)


def _as_typed(word: Sequence[TypedKey], table: KeyTable = PC_TABLE) -> str:
    return "".join(render([k.stroke], k.layout, table) for k in word)


def as_typed_core(word: Sequence[TypedKey], table: KeyTable = PC_TABLE) -> str:
    """Слово, как оно набрано, без краевой пунктуации и в нижнем регистре — ключ исключений."""
    return _core(_as_typed(word, table)).lower()


def _skip_as_typed(text: str) -> bool:
    """Слова, которые не исправляем, судя по тому, как они набраны."""
    if any(c.isdigit() for c in text):
        return True
    if "@" in text or "://" in text or "www." in text:
        return True
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= 2 and all(c.isupper() for c in letters):
        return True
    return False


def decide(
    word: Sequence[TypedKey],
    dicts: Mapping[str, Dictionary],
    exceptions: Container[str],
    table: KeyTable = PC_TABLE,
) -> Fix | None:
    """Что исправить в слове; None — оставить как есть.

    exceptions — контейнер слов в нижнем регистре (вызывающий хранит их так).
    """
    if not word:
        return None
    as_typed = _as_typed(word, table)
    # exceptions хранит слова в нижнем регистре; сопоставление без учёта регистра
    if _skip_as_typed(as_typed) or as_typed_core(word, table) in exceptions:
        return None

    first = word[0].layout
    changes = sum(a.layout != b.layout for a, b in zip(word, word[1:]))
    if changes > MAX_LAYOUT_CHANGES:
        return None

    strokes = [k.stroke for k in word]
    if changes == 0:
        # однородное слово: проверяем «как набрано» против «как было бы в другой раскладке»
        target = other(first)
        typed_core = _core(as_typed)
        candidate = _core(render(strokes, target, table))
        if _letters(candidate) < MIN_LETTERS or not typed_core:
            return None
        if dicts[first].check(typed_core) or not dicts[target].check(candidate):
            return None
        return Fix(0, target)

    # смешанное слово: приводим всё к раскладке первой клавиши
    start = next(i for i, k in enumerate(word) if k.layout != first)
    candidate = _core(render(strokes, first, table))
    if _letters(candidate) < MIN_LETTERS:
        return None
    if dicts[first].check(_core(as_typed)):
        return None
    if dicts[first].check(candidate):
        return Fix(start, first)
    # словарь не знает составных слов (авто-, микро-, кибер-): годится и само слово-хвост
    tail = word[start:]
    tail_layout = tail[0].layout
    tail_strokes = [k.stroke for k in tail]
    tail_typed = _core(_as_typed(tail, table))
    tail_fixed = _core(render(tail_strokes, first, table))
    if _letters(tail_fixed) < MIN_LETTERS:
        return None  # «Привет» + «nj»: двухбуквенный хвост («то») — не повод склеивать
    if tail_typed and not dicts[tail_layout].check(tail_typed) and dicts[first].check(tail_fixed):
        return Fix(start, first)
    return None
