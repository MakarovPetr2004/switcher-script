"""Приложение для macOS: части соединяются здесь и работают в одном процессе.

Перехват живёт в своём потоке и только складывает события в очередь; всё остальное — в главном.
"""

import logging
import sys
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QLockFile, QObject, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QApplication

from switcher import __version__
from switcher.core.engine import Engine
from switcher.core.events import FocusChanged
from switcher.core.guard import log_failure
from switcher.core.rules import AppRules
from switcher.core.store import ExceptionStore, StateStore, _private_dir
from switcher.macos import bundle, tis
from switcher.macos.control import BrokenControl, EngineControl
from switcher.macos.dictionary import load_dictionaries
from switcher.macos.emitter import MacEmitter
from switcher.macos.focus import FocusWatcher
from switcher.macos.interface import Interface
from switcher.macos.layouts import MacLayouts
from switcher.macos.log import install_hooks
from switcher.macos.log import setup as setup_log
from switcher.macos.paths import paths
from switcher.macos.pump import Pump
from switcher.macos.rules import MACOS_RULES, copy_takes_line
from switcher.macos.selection import AxFocus, MacSelection, Pasteboard
from switcher.macos.service import Delayed, Runtime, Service
from switcher.macos.tap import EventTap
from switcher.ui.app import setup_app

log = logging.getLogger("switcher")

LOCK_NAME = "mswitcher.lock"
GIVE_WAY_MS = 2000

_START_FAILED = "Ошибка запуска, подробности в журнале"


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


def _later(seconds: float, callback: Callable[[], None]) -> None:
    """Вызвать callback один раз в цикле главного потока."""
    QTimer.singleShot(round(seconds * 1000), callback)


def build_engine(home: Path) -> Runtime:
    """Собрать части, ничего не запуская: ни перехвата, ни подписок, ни запросов разрешений.

    Нет словаря — NotReady. Раскладки может не быть: когда её добавят, служба это заметит.
    Звать из главного потока.
    """
    layouts = MacLayouts(tis)
    try:
        dicts = load_dictionaries()
    except LookupError:
        raise NotReady("В системе нет русского или английского словаря") from None

    apps, exceptions, state = paths(home)
    delayed = Delayed(_later)
    # движок и очередь нужны друг другу: pump появится раньше первого события
    emitter = MacEmitter(layouts, on_edit=lambda start, end: pump.edited(start, end))
    engine = Engine(
        emitter=emitter,
        layouts=layouts,
        selection=MacSelection(emitter, layouts, AxFocus(), Pasteboard(),
                               secure_input=tis.secure_input, later=delayed,
                               may_copy=lambda: not copy_takes_line(pump.app_class()),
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

    def reload() -> None:
        engine.reload_rules(AppRules.load(apps, MACOS_RULES))
        log.info("правила программ перечитаны")

    focus = FocusWatcher(on_focus)
    control = EngineControl(engine, layouts, focus, reload)
    return Runtime(engine, pump, EventTap(on_input), layouts, focus, control, delayed)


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


def give_way(home: Path, lock: QLockFile, leave: Callable[[], None]) -> QTimer:
    """Запуск не из «Программ»: отпустить блокировку и уйти, как только её займёт экземпляр,
    который человек откроет оттуда. Иначе тот молча вышел бы. Таймер хранить."""
    path = paths(home)[0].parent / LOCK_NAME
    lock.unlock()
    timer = QTimer()
    timer.setInterval(GIVE_WAY_MS)
    timer.timeout.connect(lambda: leave() if path.exists() else None)
    timer.start()
    return timer


def restart() -> bool:
    """«Перезапустить»: выйти, а новый экземпляр откроется, когда блокировка освободится.
    False — открыть его некому, поэтому и не выходим."""
    if not bundle.reopen_after_exit():
        return False
    QApplication.quit()
    return True


def create_service(home: Path, located: bool = True) -> tuple[Service | None, str]:
    """Готовая к запуску служба или None и причина, которую покажут значок и окно."""
    try:
        return Service(build_engine(home), located), ""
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
        setup_app(app)
        located = bundle.location_ok()
        if not located:
            timer = give_way(home, lock, QApplication.quit)  # noqa: F841 — держим ссылкой
        service, problem = create_service(home, located)
        control = BrokenControl(problem) if service is None else service.control
        interface = Interface(home, control, service, restart)
        if service is not None:
            app.aboutToQuit.connect(service.stop)  # и при выходе из системы
            problem = start_service(service)
            if problem:
                control.set_problem(problem)
                control.notify()
        interface.show()
        return app.exec()
    finally:
        if service is not None:
            service.stop()
        log.info("остановлен")
        lock.unlock()
