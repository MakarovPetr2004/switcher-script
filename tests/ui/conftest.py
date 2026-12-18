"""Изоляция тестов трея от живой сессии (решение R5).

При импорте, до любого импорта Qt, поднимается приватная dbus-daemon на всю сессию pytest,
и DBUS_SESSION_BUS_ADDRESS указывает на неё: ни QSystemTrayIcon, ни DbusControl не дойдут
до живой Plasma. Нет dbus-daemon — адрес указывает в никуда, тесты шины пропускаются.
"""

import atexit
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

_daemon: subprocess.Popen | None = None
if shutil.which("dbus-daemon") is not None:
    _daemon = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--print-address=1"],
        stdout=subprocess.PIPE, text=True,
    )
    BUS_ADDRESS = _daemon.stdout.readline().strip()
else:
    BUS_ADDRESS = ""
os.environ["DBUS_SESSION_BUS_ADDRESS"] = BUS_ADDRESS or "unix:path=/nonexistent/switcher-tests"


def _stop_daemon() -> None:
    if _daemon is not None and _daemon.poll() is None:
        _daemon.terminate()
        _daemon.wait()
        _daemon.stdout.close()


atexit.register(_stop_daemon)


def pytest_sessionfinish(session, exitstatus):
    _stop_daemon()


FAKES = Path(__file__).with_name("fake_bus_services.py")


class FakeService:
    """Фейковый сервис в отдельном процессе: можно остановить и поднять заново."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, str(FAKES), self.kind, BUS_ADDRESS],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )
        assert self.proc.stdout.readline().strip() == "ready"

    def send(self, command: str) -> None:
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()
        assert self.proc.stdout.readline().strip() == "ok"

    def stop(self) -> None:
        if self.proc is None:
            return
        self.proc.stdin.close()
        self.proc.wait(timeout=5)
        self.proc.stdout.close()
        self.proc = None


@pytest.fixture
def bus_address():
    if not BUS_ADDRESS:
        pytest.skip("нет dbus-daemon")
    return BUS_ADDRESS


@pytest.fixture(scope="session")
def qapp():
    QtCore = pytest.importorskip("PyQt6.QtCore")
    app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    return app


def _fake(kind, bus_address):
    service = FakeService(kind)
    service.start()
    try:
        yield service
    finally:
        service.stop()


@pytest.fixture
def fake_switcher(bus_address):
    yield from _fake("switcher", bus_address)


@pytest.fixture
def fake_keyboard(bus_address):
    yield from _fake("keyboard", bus_address)
