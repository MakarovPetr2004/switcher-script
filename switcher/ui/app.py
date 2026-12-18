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

from switcher.core.paths import paths
from switcher.core.program_exceptions import ProgramExceptions
from switcher.core.store import ExceptionStore
from switcher.ui.autostart import AUTOSTART_ID
from switcher.ui.exceptions_window import ExceptionsWindow
from switcher.ui.linux.dbus_control import DbusControl
from switcher.ui.settings_window import SettingsWindow
from switcher.ui.tray import Tray, present

EXEC_LINE = "/usr/bin/python3 -I /usr/local/lib/switcher/switcher_tray.py"
LOCK_NAME = "switcher-tray.lock"


def _lock_path() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / LOCK_NAME


def _log_exception(exc_type, exc, tb) -> None:
    """sys.excepthook: необработанное исключение в слоте — в stderr. С хуком по умолчанию
    PyQt6 вызывает qFatal и роняет трей."""
    traceback.print_exception(exc_type, exc, tb, file=sys.stderr)


def main() -> int:
    """Второй экземпляр выходит с кодом 0, ничего не создав."""
    lock = QLockFile(str(_lock_path()))
    lock.setStaleLockTime(0)  # lock держится всю жизнь трея; брошенный — по мёртвому PID
    if not lock.tryLock(0):
        return 0
    sys.excepthook = _log_exception
    try:
        app = QApplication.instance() or QApplication(sys.argv)
        app.setApplicationName("Switcher")
        app.setDesktopFileName(AUTOSTART_ID)
        app.setQuitOnLastWindowClosed(False)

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
