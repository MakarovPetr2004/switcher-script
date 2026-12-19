"""Приложение для macOS: части соединяются здесь и работают в одном процессе.

Перехват живёт в своём потоке и только складывает события в очередь; всё остальное — в главном.
"""

import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QLockFile, QObject, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from switcher import APP_NAME, __version__
from switcher.core.engine import Engine
from switcher.core.events import FocusChanged
from switcher.core.guard import log_failure
from switcher.core.rules import AppRules
from switcher.core.store import ExceptionStore, StateStore, _private_dir
from switcher.macos import permissions, tis
from switcher.macos.dictionary import load_dictionaries
from switcher.macos.emitter import MacEmitter
from switcher.macos.focus import FocusWatcher
from switcher.macos.layouts import MacLayouts
from switcher.macos.log import install_hooks
from switcher.macos.log import setup as setup_log
from switcher.macos.paths import paths
from switcher.macos.permissions import Permissions
from switcher.macos.pump import Pump
from switcher.macos.rules import MACOS_RULES
from switcher.macos.selection import AxFocus, MacSelection, Pasteboard
from switcher.macos.tap import EventTap, TapLost
from switcher.ui.icon import render_icon

log = logging.getLogger("switcher")

LOCK_NAME = "mswitcher.lock"
DRAIN_MS = 250  # защищённый ввод событий не присылает: вход в него замечает таймер
WATCH_MS = 3000  # разрешения и перехват, который закончился сам

_START_FAILED = "ошибка запуска, подробности в журнале"

_LAYOUT_NAMES = {"us": "английская (ABC или США)", "ru": "русская"}


class NotReady(Exception):
    """Работать не с чем. reason — наш текст для человека и журнала, без чужих сообщений."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _Wake(QObject):
    """Сигнал из потока перехвата: разобрать очередь в главном потоке."""

    ready = pyqtSignal()

    def __init__(self, drain: Callable[[], None]) -> None:
        super().__init__()
        self._drain = drain
        self.ready.connect(self._on_ready, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot()
    def _on_ready(self) -> None:
        self._drain()


@dataclass(frozen=True)
class Runtime:
    engine: Engine
    pump: Pump
    tap: EventTap
    layouts: MacLayouts
    focus: FocusWatcher


def _later(seconds: float, callback: Callable[[], None]) -> None:
    """Вызвать callback один раз в цикле главного потока."""
    QTimer.singleShot(round(seconds * 1000), callback)


def build_engine(home: Path) -> Runtime:
    """Собрать части, ничего не запуская: ни перехвата, ни подписок, ни запросов разрешений.

    Нет словаря или раскладки — NotReady. Звать из главного потока.
    """
    layouts = MacLayouts(tis)
    missing = layouts.missing()
    if missing:
        names = ", ".join(_LAYOUT_NAMES[code] for code in missing)
        raise NotReady(f"в системе не включена раскладка: {names}")
    try:
        dicts = load_dictionaries()
    except LookupError:
        raise NotReady("в системе нет русского или английского словаря") from None

    apps, exceptions, state = paths(home)
    # движок и очередь нужны друг другу: pump появится раньше первого события
    emitter = MacEmitter(layouts, on_edit=lambda start, end: pump.edited(start, end))
    engine = Engine(
        emitter=emitter,
        layouts=layouts,
        selection=MacSelection(emitter, layouts, AxFocus(), Pasteboard(),
                               secure_input=tis.secure_input, later=_later,
                               activity=lambda: pump.activity()),
        dicts=dicts,
        rules=AppRules.load(apps, MACOS_RULES),
        exceptions=ExceptionStore(exceptions),
        state=StateStore(state),
        table=layouts.table(),
        may_edit=lambda: pump.may_edit(),
        # стёр старый текст и печатает новый: первое слово исправляем, как и остальные
        skip_after_unseen_erase=False,
    )
    pump = Pump(engine, layouts, tis.secure_input)
    wake = _Wake(lambda: pump.drain())

    def on_input(item) -> None:
        """Из потока перехвата."""
        pump.put(item)
        wake.ready.emit()

    def on_focus(event: FocusChanged) -> None:
        pump.focus(event)
        pump.drain()

    return Runtime(engine, pump, EventTap(on_input), layouts, FocusWatcher(on_focus))


class Service(QObject):
    """Работа Runtime: подписки, таймеры, разрешения и перехват. Всё — в главном потоке."""

    changed = pyqtSignal(str, str)  # раскладка и что мешает работать ("" — ничего)

    def __init__(self, runtime: Runtime) -> None:
        super().__init__()
        self._runtime = runtime
        self._table = runtime.layouts.table()
        self._subscription = None
        self._permissions: Permissions | None = None
        self._requested: set[str] = set()
        self._tap_failed = False
        self._state: tuple[str, str] | None = None
        self.drain_timer = QTimer(self)
        self.drain_timer.setInterval(DRAIN_MS)
        self.drain_timer.timeout.connect(runtime.pump.drain)
        self.watch_timer = QTimer(self)
        self.watch_timer.setInterval(WATCH_MS)
        self.watch_timer.timeout.connect(self.watch)

    @property
    def listening(self) -> bool:
        return self._runtime.tap.listening()

    def start(self) -> None:
        self._subscription = tis.observe(self._on_layout)
        self._runtime.focus.start()
        self.drain_timer.start()
        self.watch_timer.start()
        self._on_layout()  # раскладку могли сменить до подписки
        self.watch()

    def stop(self) -> None:
        self.drain_timer.stop()
        self.watch_timer.stop()
        for stop in (self._runtime.tap.stop, self._runtime.focus.stop, self._unsubscribe):
            try:
                stop()
            except Exception as exc:  # остальное остановить всё равно
                log_failure("ошибка остановки", exc)

    def _unsubscribe(self) -> None:
        subscription, self._subscription = self._subscription, None
        if subscription is not None:
            subscription.stop()

    def watch(self) -> None:
        """Привести перехват в соответствие с разрешениями; закончился сам — поднять снова."""
        status = permissions.check()
        if status != self._permissions:
            self._permissions = status
            log.info("разрешения: универсальный доступ %s, мониторинг ввода %s",
                     *("есть" if granted else "нет"
                       for granted in (status.accessibility, status.input_monitoring)))
        if not status.ok:
            # без разрешения перехват не пробуем: сама попытка может показать системное окно
            self._stop_tap()
            self._request_missing(status)
        elif not self.listening:
            self._start_tap()
        self._report()

    def _request_missing(self, status: Permissions) -> None:
        """Каждое окно — один раз за запуск и по очереди, чтобы не легли друг на друга."""
        if not status.accessibility:
            kind, request = "accessibility", permissions.request_accessibility
        else:
            kind, request = "input_monitoring", permissions.request_input_monitoring
        if kind not in self._requested:
            self._requested.add(kind)
            request()

    def _start_tap(self) -> None:
        if not self._runtime.tap.start():
            if not self._tap_failed:
                log.error("перехват не запустился")
            self._tap_failed = True
            return
        self._tap_failed = False
        log.info("перехват запущен")
        # начало слова могло пройти мимо; после разбора очереди, иначе её сброс снимет метку
        self._runtime.pump.drain()
        self._runtime.engine.lose_position()

    def _stop_tap(self) -> None:
        if not self.listening:
            return
        self._runtime.tap.stop()
        log.info("перехват остановлен: нет разрешения")
        self._runtime.pump.put(TapLost())
        self._runtime.pump.drain()

    def _on_layout(self) -> None:
        """Уведомление о смене раскладки. Исключение отсюда ушло бы в Objective-C, а оттуда
        вместе с сообщением — в системный журнал."""
        try:
            event = self._runtime.layouts.on_changed()
            if event is not None:
                self._runtime.pump.put(event)
            # уже набранное разобрать по прежней таблице
            self._runtime.pump.drain()
            self._update_table()
            self._report()
        except Exception as exc:
            log_failure("ошибка смены раскладки", exc)

    def _update_table(self) -> None:
        """ABC -> США: код раскладки тот же, события нет, а символы могли измениться."""
        table = self._runtime.layouts.table()
        if table != self._table:
            self._table = table
            self._runtime.engine.set_table(table)
            self._runtime.engine.lose_position()

    def _report(self) -> None:
        if self.listening:
            problem = ""
        elif self._permissions is not None and self._permissions.ok:
            problem = "не удалось начать слушать клавиатуру"
        else:
            problem = "нужны разрешения «Универсальный доступ» и «Мониторинг ввода»"
        state = (self._runtime.layouts.current(), problem)
        if state != self._state:  # таймер спрашивает постоянно, а значок перерисовывать незачем
            self._state = state
            self.changed.emit(*state)


class StatusIcon(QSystemTrayIcon):
    """Значок в строке меню: раскладка, красная точка при неполадке и «Выйти»."""

    def __init__(self) -> None:
        super().__init__()
        # у QSystemTrayIcon нет родителя-виджета: меню держим ссылкой, иначе его соберёт GC
        self._menu = QMenu()
        self._menu.addAction("Выйти", QApplication.quit)
        self.setContextMenu(self._menu)
        self.show_state("", "запускается")

    def show_state(self, layout: str, problem: str) -> None:
        self.setIcon(render_icon(layout, not problem, not problem))
        self.setToolTip(f"{APP_NAME}: {problem or 'работает'}")


def lock_instance(home: Path) -> QLockFile | None:
    """Блокировка на всю жизнь процесса: два экземпляра исправляли бы слово дважды.
    None — уже запущен другой; не создать файл — OSError."""
    folder = paths(home)[0].parent
    _private_dir(folder)
    lock = QLockFile(str(folder / LOCK_NAME))
    lock.setStaleLockTime(0)  # брошенную блокировку узнаём по мёртвому PID, не по возрасту
    if lock.tryLock(0):
        (folder / LOCK_NAME).chmod(0o600)  # Qt создаёт файл доступным на чтение всем
        return lock
    if lock.error() == QLockFile.LockError.LockFailedError:
        return None
    raise OSError(f"блокировка: {lock.error().name}")


def create_service(home: Path) -> tuple[Service | None, str]:
    """Готовая к запуску служба или None и причина, которую покажет значок."""
    try:
        return Service(build_engine(home)), ""
    except NotReady as exc:
        log.error("не запущено: %s", exc.reason)
        return None, exc.reason
    except Exception as exc:
        log_failure("не запущено", exc)
        return None, _START_FAILED


def start_service(service: Service) -> str:
    """Запустить службу; причина неудачи для значка или ""."""
    try:
        service.start()
    except Exception as exc:
        log_failure("не запущено", exc)
        service.stop()
        return _START_FAILED
    return ""


def _start_log(home: Path) -> None:
    install_hooks()
    try:
        setup_log(home)
    except OSError:
        pass  # без журнала работать можно, а сообщить об этом некуда


def main() -> int:
    """Второй экземпляр выходит с кодом 0, ничего не запросив."""
    home = Path.home()
    try:
        lock = lock_instance(home)
    except OSError as exc:
        _start_log(home)
        log_failure("не удалось создать блокировку", exc)
        return 1
    if lock is None:
        return 0
    _start_log(home)  # после блокировки: журнал пишет один процесс
    log.info("запуск, версия %s", __version__)
    service = None
    try:
        app = QApplication(sys.argv[:1])  # ключи Qt вроде -platformpluginpath не принимаем
        app.setApplicationName(APP_NAME)
        app.setQuitOnLastWindowClosed(False)
        icon = StatusIcon()
        icon.show()
        service, problem = create_service(home)
        if service is not None:
            service.changed.connect(icon.show_state)
            app.aboutToQuit.connect(service.stop)  # и при выходе из системы
            problem = start_service(service)
        if problem:
            icon.show_state("", problem)
        return app.exec()
    finally:
        if service is not None:
            service.stop()
        log.info("остановлен")
        lock.unlock()
