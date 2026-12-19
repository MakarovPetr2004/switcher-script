"""Control для macOS: окна и движок в одном процессе, поэтому это прямые вызовы."""

from collections.abc import Callable

from switcher.core.engine import Engine
from switcher.core.guard import log_failure
from switcher.core.ports import Layouts
from switcher.macos.focus import FocusWatcher
from switcher.ui.control import State


class EngineControl:
    """Управление движком. Звать из главного потока; ошибки — в журнал, не наружу."""

    def __init__(self, engine: Engine, layouts: Layouts, focus: FocusWatcher,
                 reload: Callable[[], None]) -> None:
        self._engine = engine
        self._layouts = layouts
        self._focus = focus
        self._reload = reload
        self._problem = ""
        self._callbacks: list[Callable[[State], None]] = []

    def state(self) -> State:
        auto, single_shift = self._engine.state()
        return State(available=not self._problem, auto=auto, single_shift=single_shift,
                     layout=self._layouts.current(), reason=self._problem)

    def set_auto(self, enabled: bool) -> None:
        self._change(lambda: self._engine.set_auto(enabled))

    def set_single_shift(self, enabled: bool) -> None:
        self._change(lambda: self._engine.set_single_shift(enabled))

    def reload_rules(self) -> None:
        self._attempt(self._reload)

    def recent_windows(self) -> list[str]:
        return self._focus.recent()

    def subscribe(self, callback: Callable[[State], None]) -> None:
        self._callbacks.append(callback)

    def set_problem(self, reason: str) -> None:
        """Что мешает работать, "" — ничего. Подписчикам об этом скажет notify()."""
        self._problem = reason

    def notify(self) -> None:
        state = self.state()
        for callback in self._callbacks:
            callback(state)

    def _change(self, action: Callable[[], None]) -> None:
        self._attempt(action)
        self.notify()  # и после неудачи: отметка в окне вернётся на место

    @staticmethod
    def _attempt(action: Callable[[], None]) -> None:
        try:
            action()
        except Exception as exc:
            log_failure("команда не выполнена", exc)


class BrokenControl:
    """Control, когда движка нет: окна показывают причину, команды ничего не делают."""

    def __init__(self, reason: str) -> None:
        self._state = State(available=False, auto=False, single_shift=False, layout="",
                            reason=reason)

    def state(self) -> State:
        return self._state

    def set_auto(self, enabled: bool) -> None:
        pass

    def set_single_shift(self, enabled: bool) -> None:
        pass

    def reload_rules(self) -> None:
        pass

    def recent_windows(self) -> list[str]:
        return []

    def subscribe(self, callback: Callable[[State], None]) -> None:
        pass  # состояние не изменится
