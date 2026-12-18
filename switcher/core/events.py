"""События ввода и окружения. Коды клавиш — W3C ("KeyA", "ShiftLeft", "Backspace")."""

from dataclasses import dataclass
from enum import Enum


class Act(Enum):
    DOWN = "down"
    UP = "up"
    REPEAT = "repeat"


@dataclass(frozen=True)
class Key:
    code: str
    act: Act
    t: float  # секунды, монотонные часы источника


@dataclass(frozen=True)
class Click:
    t: float


@dataclass(frozen=True)
class LayoutChanged:
    layout: str


@dataclass(frozen=True)
class FocusChanged:
    """Активное окно сменилось. Пустой класс — окна нет (экран блокировки, рабочий стол)."""

    app_class: str
    fullscreen: bool = False
