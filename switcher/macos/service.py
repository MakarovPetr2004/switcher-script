"""Работа приложения: подписки, таймеры и перехват, который идёт, только когда всё на месте."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from switcher.core.engine import Engine
from switcher.core.guard import log_failure
from switcher.macos import permissions, tis, wake
from switcher.macos.control import EngineControl
from switcher.macos.focus import FocusWatcher
from switcher.macos.layouts import LAYOUT_NAMES, MacLayouts
from switcher.macos.permissions import Permissions
from switcher.macos.pump import Pump
from switcher.macos.tap import EventTap, TapLost

log = logging.getLogger("switcher")

DRAIN_MS = 250  # защищённый ввод событий не присылает: вход в него замечает таймер
WATCH_MS = 2000  # разрешения, набор раскладок и перехват, который закончился сам
# Секунды между неудачными запусками перехвата. Первый повтор — сразу, при ближайшей проверке;
# дальше пауза удваивается: зависший запуск держит главный поток, и меню не успевало бы отвечать.
RETRY_FIRST = 4.0
RETRY_LIMIT = 30.0


class Delayed:
    """Отложенные вызовы в главном потоке; после cancel() не срабатывают и уже заказанные."""

    def __init__(self, later: Callable[[float, Callable[[], None]], None]) -> None:
        self._later = later
        self._cancelled = False

    def __call__(self, seconds: float, callback: Callable[[], None]) -> None:
        def run() -> None:
            if not self._cancelled:
                callback()

        self._later(seconds, run)

    def cancel(self) -> None:
        self._cancelled = True


@dataclass(frozen=True)
class Runtime:
    engine: Engine
    pump: Pump
    tap: EventTap
    layouts: MacLayouts
    focus: FocusWatcher
    control: EngineControl
    delayed: Delayed


def _permissions_problem(status: Permissions) -> str:
    if status.ok:
        return ""
    if not status.accessibility and not status.input_monitoring:
        return "Нужны разрешения «Универсальный доступ» и «Мониторинг ввода»"
    missing = "Мониторинг ввода" if status.accessibility else "Универсальный доступ"
    return f"Нужно разрешение «{missing}»"


def _layouts_problem(missing: list[str]) -> str:
    names = " и ".join(f"«{LAYOUT_NAMES[code]}»" for code in missing)
    if not names:
        return ""
    return f"{'Нет раскладки' if len(missing) == 1 else 'Нет раскладок'} {names}"


class Service(QObject):
    """Работа Runtime. Всё — в главном потоке.

    located — приложение лежит в «Программах»; пока оно работает, это не меняется.
    """

    changed = pyqtSignal(str, str)  # раскладка и что мешает работать ("" — ничего)
    tap_failed = pyqtSignal()  # всё на месте, а перехват не запускается; на каждую проверку

    def __init__(self, runtime: Runtime, located: bool = True) -> None:
        super().__init__()
        self._runtime = runtime
        self.located = located
        self._table = runtime.layouts.table()
        self._subscriptions: list = []
        self._permissions: Permissions | None = None
        self._obstacle = ""  # чего не хватает от человека
        self._tap_failed = False
        self._retry_at = float("-inf")  # раньше перехват снова не пробовать
        self._retry_pause = 0.0
        self._woke = False  # Mac проснулся, а перехват после этого ещё не запущен
        self._checking = False  # перехват ещё не ответил, прошло ли во сне нажатие мимо
        self._state: tuple[str, str] | None = None
        self.drain_timer = QTimer(self)
        self.drain_timer.setInterval(DRAIN_MS)
        self.drain_timer.timeout.connect(self._on_drain_timer)
        self.watch_timer = QTimer(self)
        self.watch_timer.setInterval(WATCH_MS)
        self.watch_timer.timeout.connect(self.watch)

    @property
    def control(self) -> EngineControl:
        return self._runtime.control

    @property
    def listening(self) -> bool:
        return self._runtime.tap.listening()

    @property
    def needs_restart(self) -> bool:
        """Всё на месте, а перехват не запустился: поможет только новый процесс."""
        return self._tap_failed

    @property
    def needs_setup(self) -> bool:
        """Работа стоит, и исправить это может человек в окне разрешений."""
        return bool(self._obstacle) or self._tap_failed

    def missing_layouts(self) -> list[str]:
        return self._runtime.layouts.missing()

    def start(self) -> None:
        self._subscriptions.append(tis.observe(self._on_layout))
        self._subscriptions.append(wake.observe(self._on_wake))
        self._runtime.focus.start()
        self.drain_timer.start()
        self.watch_timer.start()
        self._on_layout()  # раскладку могли сменить до подписки
        self.watch()

    def stop(self) -> None:
        self.drain_timer.stop()
        self.watch_timer.stop()
        self._runtime.delayed.cancel()
        for stop in (self._runtime.tap.stop, self._runtime.focus.stop, self._unsubscribe):
            try:
                stop()
            except Exception as exc:  # остальное остановить всё равно
                log_failure("ошибка остановки", exc)

    def _unsubscribe(self) -> None:
        while self._subscriptions:
            self._subscriptions.pop().stop()

    def watch(self) -> None:
        """Привести перехват в соответствие с разрешениями и раскладками; закончился сам —
        поднять снова. Системных окон с просьбами отсюда не бывает."""
        status = permissions.check()
        if status != self._permissions:
            self._permissions = status
            log.info("разрешения: универсальный доступ %s, мониторинг ввода %s",
                     *("есть" if granted else "нет"
                       for granted in (status.accessibility, status.input_monitoring)))
        self._update_table()  # о включённой, но не выбранной раскладке система не сообщает
        self._obstacle = self._find_obstacle(status)
        if self._obstacle:
            # без разрешения перехват не пробуем: сама попытка может показать системное окно
            self._tap_failed = self._woke = False
            self._reset_retry()
            self._stop_tap()
        elif not self.listening:
            self._start_tap()
        self._report()
        if self._tap_failed:
            self.tap_failed.emit()

    def _find_obstacle(self, status: Permissions) -> str:
        if not self.located:
            return "Перенесите MSwitcher в «Программы» и откройте оттуда"
        return _permissions_problem(status) or _layouts_problem(self.missing_layouts())

    def _reset_retry(self) -> None:
        self._retry_at = float("-inf")
        self._retry_pause = 0.0

    def _start_tap(self) -> None:
        if time.monotonic() < self._retry_at:
            return
        self._check_missed()  # новый запуск забудет, что после прошлого уже нажимали
        if not self._runtime.tap.start():
            if not self._tap_failed:
                log.error("перехват не запустился")
            self._tap_failed = True
            self._retry_at = time.monotonic() + self._retry_pause  # от конца попытки
            self._retry_pause = min(self._retry_pause * 2 or RETRY_FIRST, RETRY_LIMIT)
            return
        self._tap_failed = False
        self._reset_retry()
        log.info("перехват запущен")
        woke, self._woke = self._woke, False
        if woke:
            # обычно во сне никто ничего не нажимал, но узнать это можно не сразу
            self._checking = True
            self._runtime.pump.doubt_first_word()
        self._runtime.pump.drain()
        if not woke:
            # начало слова могло пройти мимо; после разбора очереди, иначе её сброс снимет метку
            self._runtime.engine.lose_position()

    def _check_missed(self) -> None:
        """Узнать, не прошло ли нажатие мимо, пока Mac спал; ответ бывает не сразу."""
        if self._checking:
            missed = self._runtime.tap.missed_press()
            if missed is not None:
                self._checking = False
                self._runtime.pump.resolve_doubt(missed)

    def _on_drain_timer(self) -> None:
        self._runtime.pump.drain()
        self._runtime.tap.remember_count()
        self._check_missed()

    def _stop_tap(self) -> None:
        if not self.listening:
            return
        self._runtime.tap.stop()
        log.info("перехват остановлен")
        self._runtime.pump.put(TapLost(stopped=True))
        self._runtime.pump.drain()

    # Исключение из обработчиков ниже ушло бы в Objective-C, а оттуда вместе с сообщением —
    # в системный журнал.

    def _on_layout(self) -> None:
        """Уведомление о смене раскладки."""
        try:
            event = self._runtime.layouts.on_changed()
            if event is not None:
                self._runtime.pump.put(event)
            self._update_table()
            self._report()
        except Exception as exc:
            log_failure("ошибка смены раскладки", exc)

    def _on_wake(self) -> None:
        """Mac проснулся: перехват после сна мог перестать получать события."""
        try:
            self._reset_retry()
            self._stop_tap()
            self._runtime.pump.wake_up()
            self._woke = True
            self.watch()
        except Exception as exc:
            log_failure("ошибка после пробуждения", exc)

    def _update_table(self) -> None:
        """ABC -> США: код раскладки тот же, события нет, а символы могли измениться."""
        self._runtime.pump.drain()  # уже набранное разобрать по прежней таблице
        table = self._runtime.layouts.table()
        if table != self._table:
            self._table = table
            self._runtime.engine.set_table(table)
            self._runtime.engine.lose_position()

    def _problem(self) -> str:
        if self._obstacle or self.listening:
            return self._obstacle
        return "Не удалось начать слушать клавиатуру, перезапустите MSwitcher"

    def _report(self) -> None:
        state = (self._runtime.layouts.current(), self._problem())
        if state != self._state:  # таймер спрашивает постоянно, а значок перерисовывать незачем
            self._state = state
            self._runtime.control.set_problem(state[1])
            self._runtime.control.notify()
            self.changed.emit(*state)
