import logging
import stat
import sys
import threading

import pytest

from switcher.core.guard import log_failure
from switcher.macos import log as mac_log

SECRET = "секрет"


@pytest.fixture(autouse=True)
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


@pytest.fixture
def log_file(tmp_path):
    mac_log.setup(tmp_path)
    return tmp_path / "Library/Logs/MSwitcher/mswitcher.log"


def fail():
    raise KeyError(SECRET)


def caught() -> KeyError:
    try:
        fail()
    except KeyError as exc:
        return exc


def assert_safe(text):
    assert "KeyError" in text
    assert "in fail" in text  # стек есть
    assert SECRET not in text


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_private_modes(log_file):
    logging.getLogger("switcher").info("запущен")
    assert mode(log_file) == 0o600
    assert mode(log_file.parent) == 0o700
    assert "запущен" in log_file.read_text()


def test_old_file_becomes_private(tmp_path):
    path = tmp_path / "Library/Logs/MSwitcher/mswitcher.log"
    path.parent.mkdir(parents=True)
    path.touch(mode=0o644)
    mac_log.setup(tmp_path)
    assert (mode(path), mode(path.parent)) == (0o600, 0o700)


def test_two_files_of_256_kb(log_file):
    logger = logging.getLogger("switcher")
    for _ in range(700):
        logger.info("x" * 1000)
    files = sorted(log_file.parent.iterdir())
    assert len(files) == 2
    assert all(path.stat().st_size <= 256 * 1024 for path in files)
    assert all(mode(path) == 0o600 for path in files)


def test_second_setup_does_not_repeat_lines(tmp_path, log_file):
    mac_log.setup(tmp_path)
    logging.getLogger("switcher").info("один раз")
    assert log_file.read_text().count("один раз") == 1


def test_log_failure(log_file):
    log_failure("ошибка", caught())
    assert_safe(log_file.read_text())


def test_standard_exception_logging_has_no_message(log_file):
    try:
        fail()
    except KeyError:
        logging.getLogger("switcher").exception("ошибка")
    assert_safe(log_file.read_text())


def test_chained_exception_has_no_message(log_file):
    try:
        try:
            fail()
        except KeyError as exc:
            raise ValueError(SECRET) from exc
    except ValueError:
        logging.getLogger("switcher").exception("ошибка")
    text = log_file.read_text()
    assert "ValueError" in text and SECRET not in text


@pytest.mark.parametrize("wrap", [lambda exc: exc, lambda exc: {"e": exc}], ids=["tuple", "dict"])
def test_exception_as_argument_has_no_message(log_file, wrap):
    message = "сбой: %(e)s" if isinstance(wrap(None), dict) else "сбой: %s"
    logging.getLogger("switcher").error(message, wrap(caught()))
    text = log_file.read_text()
    assert "сбой: KeyError" in text and SECRET not in text


def test_broken_record_is_not_printed(log_file, capsys):
    """Обычный logging напечатал бы аргументы сломанной записи в stderr."""
    logging.getLogger("switcher").error("%d", SECRET)
    assert SECRET not in capsys.readouterr().err + log_file.read_text()


def test_foreign_loggers_stay_silent(log_file, capsys):
    logging.getLogger("foreign").error(SECRET)
    assert SECRET not in capsys.readouterr().err + log_file.read_text()


def test_main_thread_hook(log_file, capsys):
    mac_log.install_hooks()
    exc = caught()
    sys.excepthook(type(exc), exc, exc.__traceback__)
    assert_safe(log_file.read_text())
    assert capsys.readouterr().err == ""


def test_thread_hook(log_file, capsys):
    mac_log.install_hooks()
    thread = threading.Thread(target=fail)
    thread.start()
    thread.join()
    assert_safe(log_file.read_text())
    assert capsys.readouterr().err == ""


def test_unraisable_hook(log_file, capsys):
    """Ошибка в __del__ и finalize: по умолчанию Python печатает её вместе с сообщением."""
    mac_log.install_hooks()

    class Broken:
        def __del__(self):
            fail()

    Broken()
    assert_safe(log_file.read_text())
    assert capsys.readouterr().err == ""
