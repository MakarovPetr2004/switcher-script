import logging
import os
import sys
import threading

import pytest

# вне macOS эти тесты не собираются
collect_ignore_glob = [] if sys.platform == "darwin" else ["test_*.py"]

if sys.platform == "darwin":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"  # ни окон, ни значка в живой строке меню


@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def restore_logging():
    """setup и install_hooks меняют весь процесс: вернуть как было."""
    loggers = (logging.getLogger(), logging.getLogger("switcher"))
    before = [(logger, list(logger.handlers), logger.level, logger.propagate)
              for logger in loggers]
    hooks = sys.excepthook, threading.excepthook, sys.unraisablehook
    yield
    for logger, handlers, level, propagate in before:
        for handler in set(logger.handlers) - set(handlers):
            logger.removeHandler(handler)
            handler.close()
        logger.setLevel(level)
        logger.propagate = propagate
    sys.excepthook, threading.excepthook, sys.unraisablehook = hooks
