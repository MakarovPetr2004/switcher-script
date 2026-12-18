"""Интерфейс словаря: ядро зависит только от него, не от конкретной реализации."""
from typing import Protocol


class Dictionary(Protocol):
    def check(self, word: str) -> bool:
        """True, если слово есть в словаре (с учётом словоформ и регистра)."""
        ...
