"""Точка входа MSwitcher.app: её собирает PyInstaller (MSwitcher.spec).

Исключение отсюда выйти не должно: загрузчик PyInstaller записал бы его в системный журнал
вместе с сообщением.
"""

import logging
import os
import sys
import traceback
from pathlib import Path

# QT_PLUGIN_PATH и QML2_IMPORT_PATH PyInstaller уже направил внутрь приложения,
# QT_QPA_PLATFORM только выбирает плагин по имени.
_SAFE_QT_VARIABLES = {"QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM"}


def _drop_qt_variables() -> None:
    """Проверка подписи библиотек отключена (entitlements.plist): через переменные вроде
    QT_QPA_PLATFORM_PLUGIN_PATH чужой код загрузился бы под разрешениями MSwitcher."""
    for name in list(os.environ):
        if name.startswith(("QT_", "QML")) and name not in _SAFE_QT_VARIABLES:
            del os.environ[name]


def _report(exc: Exception) -> None:
    """Тип и стек без сообщения. Журнал мог ещё не открыться: сбой бывает и при импорте."""
    log = logging.getLogger("switcher")
    if not log.handlers:
        try:
            from switcher.macos.log import setup

            setup(Path.home())
        except Exception:
            pass  # останется stderr
    log.error("приложение завершилось: %s\n%s", type(exc).__name__,
              "".join(traceback.format_tb(exc.__traceback__)))


def run() -> int:
    _drop_qt_variables()  # до импорта PyQt6
    try:
        from switcher.macos.app import main

        return main()
    except Exception as exc:
        _report(exc)
        return 1


if __name__ == "__main__":
    sys.exit(run())
