"""Что окнам и трею нужно от платформы, кроме Control: чистый Python, без Qt."""

from typing import Protocol


class Autostart(Protocol):
    """Автозапуск приложения. Не удалось изменить — set_enabled бросает OSError."""

    def is_enabled(self) -> bool: ...

    def set_enabled(self, enabled: bool) -> None: ...
