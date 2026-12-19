"""Детектор тапов Shift. Время берётся только из событий."""

from typing import Literal

from switcher.core.events import Act, Click, Key

_SHIFTS = frozenset({"ShiftLeft", "ShiftRight"})


class TapDetector:
    def __init__(self, threshold: float = 0.3) -> None:
        self.threshold = threshold
        self._held: set[str] = set()  # зажатые не-Shift клавиши
        self._shift_down = False
        self._candidate = False
        self._down_t = 0.0
        self._follows_tap = False  # текущее нажатие началось вскоре после тапа
        self._last_tap_up: float | None = None

    def reset(self) -> None:
        """Забыть незавершённый тап, ожидание второго тапа и зажатые клавиши (смена окна).

        Shift тоже: его отпускание могло потеряться, а если он ещё зажат, отпускание без
        нажатия тапом не считается.
        """
        self._held.clear()
        self._shift_down = False
        self._candidate = False
        self._follows_tap = False
        self._last_tap_up = None

    def feed(self, ev: Key | Click) -> Literal["single", "double"] | None:
        if isinstance(ev, Click):
            self._candidate = False
            self._last_tap_up = None
            return None
        if ev.code in _SHIFTS:
            return self._feed_shift(ev)
        if ev.act is Act.DOWN:
            self._held.add(ev.code)
            self._candidate = False
            self._last_tap_up = None
        elif ev.act is Act.UP:
            self._held.discard(ev.code)
        return None

    def _feed_shift(self, ev: Key) -> Literal["single", "double"] | None:
        if ev.act is Act.DOWN and not self._shift_down:
            self._shift_down = True
            self._candidate = not self._held
            self._down_t = ev.t
            self._follows_tap = (
                self._last_tap_up is not None and ev.t - self._last_tap_up <= self.threshold
            )
        elif ev.act is Act.UP and self._shift_down:
            self._shift_down = False
            if self._candidate and ev.t - self._down_t < self.threshold:
                if self._follows_tap:
                    self._last_tap_up = None
                    return "double"
                self._last_tap_up = ev.t
                return "single"
            self._last_tap_up = None
        return None
