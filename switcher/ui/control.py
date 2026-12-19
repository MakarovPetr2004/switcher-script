"""Интерфейс управления демоном для трея и окон: чистый Python, без Qt и dbus."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


SERVICE_DOWN = "Служба не работает"  # надпись при available=False, если причина не названа


@dataclass(frozen=True)
class State:
    """Что показывает трей. available=False — демон недоступен, auto/single_shift не значимы."""

    available: bool
    auto: bool
    single_shift: bool
    layout: str  # "us", "ru" или "" — раскладка неизвестна
    reason: str = ""  # почему available=False; показывается вместо SERVICE_DOWN


class Control(Protocol):
    """Управление демоном. Ошибки связи не бросаются наружу: они видны как available=False."""

    def state(self) -> State: ...

    def set_auto(self, enabled: bool) -> None: ...

    def set_single_shift(self, enabled: bool) -> None: ...

    def reload_rules(self) -> None: ...

    def recent_windows(self) -> list[str]: ...

    def subscribe(self, callback: Callable[[State], None]) -> None: ...
