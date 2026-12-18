"""Точка входа трея: один экземпляр на сессию, связь с демоном только через Control.

Трей не трогает клавиатуру: ни evdev, ни /dev/input — только DBus и файлы правил.
"""

import os
import sys
import tempfile
import traceback
from pathlib import Path

from PyQt6.QtCore import QLockFile
from PyQt6.QtWidgets import QApplication

from switcher import APP_NAME
from switcher.core.paths import paths
from switcher.core.program_exceptions import ProgramExceptions
from switcher.core.store import ExceptionStore
from switcher.ui.app_icon import app_icon
from switcher.ui.autostart import AUTOSTART_ID
from switcher.ui.exceptions_window import ExceptionsWindow
from switcher.ui.linux.dbus_control import DbusControl
from switcher.ui.settings_window import SettingsWindow
from switcher.ui.theme import apply_theme
from switcher.ui.tray import Tray, present

EXEC_LINE = "/usr/bin/python3 -I /usr/local/lib/switcher/switcher_tray.py"
LOCK_NAME = "switcher-tray.lock"


def _lock_path() -> Path:
    """XDG_RUNTIME_DIR — свой у пользователя; общий /tmp — имя с uid, чтобы lock
    другого пользователя не мешал запуску."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime) / LOCK_NAME
    return Path(tempfile.gettempdir()) / f"switcher-tray-{os.getuid()}.lock"


def _log_exception(exc_type, exc, tb) -> None:
    """sys.excepthook: необработанное исключение в слоте — в stderr. С хуком по умолчанию
    PyQt6 вызывает qFatal и роняет трей. Как guarded() демона — только тип и стек:
    сообщение исключения может содержать нажатую клавишу."""
    print(f"необработанная ошибка: {exc_type.__name__}\n{''.join(traceback.format_tb(tb))}",
          file=sys.stderr, end="")


def setup_app(app: QApplication) -> None:
    """Имя, id .desktop, жизнь без окон, тёмная тема и иконка — до создания окон."""
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(AUTOSTART_ID)
    app.setQuitOnLastWindowClosed(False)
    apply_theme(app)
    app.setWindowIcon(app_icon())


def main() -> int:
    """Второй экземпляр выходит с кодом 0, ничего не создав; lock не создать — код 1."""
    path = _lock_path()
    lock = QLockFile(str(path))
    lock.setStaleLockTime(0)  # lock держится всю жизнь трея; брошенный — по мёртвому PID
    if not lock.tryLock(0):
        if lock.error() == QLockFile.LockError.LockFailedError:
            return 0  # уже запущен
        print(f"switcher-tray: не удалось создать {path}: {lock.error().name}", file=sys.stderr)
        return 1
    sys.excepthook = _log_exception
    try:
        app = QApplication.instance() or QApplication(sys.argv)
        setup_app(app)

        home = Path.home()
        apps_path, words_path, _ = paths(home)
        control = DbusControl()
        exceptions = ExceptionsWindow(control, ProgramExceptions(apps_path),
                                      ExceptionStore(words_path))
        settings = SettingsWindow(control, home, EXEC_LINE,
                                  open_exceptions=lambda: present(exceptions))
        tray = Tray(control, settings, exceptions, home, EXEC_LINE)
        tray.show()
        return app.exec()
    finally:
        lock.unlock()
