"""Журнал ~/Library/Logs/MSwitcher: запуск, разрешения, тип и стек ошибок.

Сообщений исключений в нём нет: в них могут оказаться слова и клавиши. Поэтому их убирает сам
журнал, даже если их передали обычными средствами logging.
"""

import copy
import logging
import os
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from switcher.core.store import _private_dir

MAX_BYTES = 256 * 1024
FILES = 2  # вместе с текущим

log = logging.getLogger("switcher")


def _without_message(value: object) -> object:
    return type(value).__name__ if isinstance(value, BaseException) else value


class _SafeFormatter(logging.Formatter):
    """Вместо исключения — его тип, вместо отчёта об ошибке — тип и стек."""

    def format(self, record: logging.LogRecord) -> str:
        record = copy.copy(record)  # запись общая с другими обработчиками
        record.exc_text = None  # отчёт мог приготовить другой обработчик
        record.msg = _without_message(record.msg)
        if isinstance(record.args, dict):
            record.args = {key: _without_message(value) for key, value in record.args.items()}
        elif record.args:
            record.args = tuple(_without_message(value) for value in record.args)
        return super().format(record)

    def formatException(self, ei) -> str:
        kind, _, tb = ei
        return f"{kind.__name__}\n{''.join(traceback.format_tb(tb))}" if kind else ""


class _PrivateFileHandler(RotatingFileHandler):
    """Файл 0600 — и новый, и оставшийся с другими правами, и после ротации."""

    def _open(self):
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        os.fchmod(fd, 0o600)
        return open(fd, self.mode, encoding=self.encoding)

    def handleError(self, record: logging.LogRecord) -> None:
        """Записать не удалось. Обычный logging напечатал бы в stderr запись и аргументы."""


def setup(home: Path) -> None:
    """Писать журнал switcher в файл; повторный вызов заменяет прежний файл."""
    folder = home / "Library/Logs/MSwitcher"
    _private_dir(folder)
    handler = _PrivateFileHandler(folder / "mswitcher.log", maxBytes=MAX_BYTES,
                                  backupCount=FILES - 1, encoding="utf-8")
    handler.setFormatter(_SafeFormatter("%(asctime)s %(levelname)s %(message)s"))
    for old in [h for h in log.handlers if isinstance(h, _PrivateFileHandler)]:
        log.removeHandler(old)
        old.close()
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    # чужие библиотеки: без обработчика logging печатает их сообщения в stderr
    logging.getLogger().addHandler(logging.NullHandler())


def _report(what: str, kind: type[BaseException], tb) -> None:
    log.error("%s: %s\n%s", what, kind.__name__, "".join(traceback.format_tb(tb)))


def install_hooks() -> None:
    """Необработанные исключения — в журнал, тип и стек. С хуком по умолчанию PyQt6 к тому же
    роняет приложение при ошибке в слоте."""
    sys.excepthook = lambda kind, exc, tb: _report("необработанная ошибка", kind, tb)
    threading.excepthook = lambda args: _report(
        "необработанная ошибка потока", args.exc_type, args.exc_traceback)
    sys.unraisablehook = lambda args: _report(
        "ошибка при освобождении объекта", args.exc_type, args.exc_traceback)
