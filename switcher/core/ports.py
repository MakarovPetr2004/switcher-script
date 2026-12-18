"""Порты движка: что ядро требует от окружения. Реализации — в switcher/linux."""

from collections.abc import Sequence
from typing import Protocol

from switcher.core.keymap import Stroke


class Emitter(Protocol):
    """Виртуальная клавиатура. Её нажатия движок обратно не получает."""

    def replace(self, n_backspace: int, strokes: Sequence[Stroke]) -> None:
        """Стереть n символов и напечатать клавиши — одной пачкой, без зазора между ними."""
        ...


class Layouts(Protocol):
    """Раскладки по коду ("us", "ru")."""

    def current(self) -> str: ...

    def set(self, code: str) -> None: ...


class Selection(Protocol):
    def convert_if_selected(self) -> str | None:
        """Конвертировать выделенный текст; язык результата или None, если выделения нет."""
        ...
