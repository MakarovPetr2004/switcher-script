"""Изоляция тестов трея от живой сессии (решения R5, R12).

При импорте, до любого импорта Qt, поднимается приватная dbus-daemon на всю сессию pytest,
и DBUS_SESSION_BUS_ADDRESS указывает на неё: ни QSystemTrayIcon, ни DbusControl не дойдут
до живой Plasma. Конфиг шины минимальный, без каталогов сервисов: никакой D-Bus-активации
настоящих сервисов KDE. Нет dbus-daemon — адрес указывает в никуда, тесты шины пропускаются.
"""

import atexit
import os
import select
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

READ_TIMEOUT = 5.0

_BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:dir={dir}</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


def readline(stream, timeout: float = READ_TIMEOUT) -> str:
    """Строка из pipe процесса; не пришла за timeout — ошибка, а не зависший pytest.
    Протокол построчный «запрос — ответ», поэтому в буфере потока лишних строк не бывает."""
    ready, _, _ = select.select([stream], [], [], timeout)
    if not ready:
        raise TimeoutError(f"нет ответа за {timeout} с")
    return stream.readline()


_daemon: subprocess.Popen | None = None
_bus_dir = tempfile.mkdtemp(prefix="switcher-test-bus-")
if shutil.which("dbus-daemon") is not None:
    _config = Path(_bus_dir) / "bus.conf"
    _config.write_text(_BUS_CONFIG.format(dir=_bus_dir), encoding="utf-8")
    _daemon = subprocess.Popen(
        ["dbus-daemon", f"--config-file={_config}", "--nofork", "--print-address=1"],
        stdout=subprocess.PIPE, text=True,
    )
    BUS_ADDRESS = readline(_daemon.stdout).strip()
else:
    BUS_ADDRESS = ""
os.environ["DBUS_SESSION_BUS_ADDRESS"] = BUS_ADDRESS or "unix:path=/nonexistent/switcher-tests"


def _stop_daemon() -> None:
    if _daemon is not None and _daemon.poll() is None:
        _daemon.terminate()
        _daemon.wait()
        _daemon.stdout.close()
    shutil.rmtree(_bus_dir, ignore_errors=True)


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
        assert readline(self.proc.stdout).strip() == "ready"

    def send(self, command: str) -> None:
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()
        assert readline(self.proc.stdout).strip() == "ok"

    def stop(self) -> None:
        if self.proc is None:
            return
        self.proc.stdin.close()
        self.proc.wait(timeout=5)
        self.proc.stdout.close()
        self.proc = None


@pytest.fixture(autouse=True)
def _no_xdg_config_home(monkeypatch):
    """Файл автозапуска учитывает XDG_CONFIG_HOME: без этого тест с home=tmp_path
    записал бы в настоящий каталог автозапуска пользователя."""
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)


@pytest.fixture
def bus_address():
    if not BUS_ADDRESS:
        pytest.skip("нет dbus-daemon")
    return BUS_ADDRESS


@pytest.fixture(scope="session")
def qapp():
    QtWidgets = pytest.importorskip("PyQt6.QtWidgets")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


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


@pytest.fixture
def late_switcher(bus_address):
    """Фейковый демон, который тест запускает сам — когда нужно."""
    service = FakeService("switcher")
    try:
        yield service
    finally:
        service.stop()
