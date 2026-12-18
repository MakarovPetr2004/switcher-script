import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="установка и D-Bus есть только на Linux")

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QCoreApplication  # noqa: E402
from PyQt6.QtDBus import QDBusConnection  # noqa: E402

from switcher.ui.control import State  # noqa: E402
from switcher.ui.linux.dbus_control import DbusControl  # noqa: E402

_count = 0


def wait_until(condition, timeout=3.0):
    """Крутит цикл событий Qt, пока условие не станет истинным."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def control(qapp, bus_address):
    global _count
    _count += 1
    name = f"test-{_count}"
    bus = QDBusConnection.connectToBus(bus_address, name)
    assert bus.isConnected()
    ctl = DbusControl(bus)
    yield ctl
    ctl.deleteLater()
    QCoreApplication.processEvents()
    QDBusConnection.disconnectFromBus(name)


def test_state_from_daemon_and_keyboard(fake_switcher, fake_keyboard, control):
    assert control.state() == State(available=True, auto=True, single_shift=False, layout="us")


def test_daemon_absent_is_unavailable_without_exception(fake_keyboard, control):
    assert control.state() == State(available=False, auto=False, single_shift=False, layout="us")
    control.set_auto(False)
    control.set_single_shift(True)
    control.reload_rules()
    assert control.recent_windows() == []


def test_set_auto_reaches_daemon_and_state_changed_calls_back(fake_switcher, fake_keyboard, control):
    seen = []
    control.subscribe(seen.append)
    control.set_auto(False)
    assert wait_until(lambda: seen)
    assert seen[-1] == State(available=True, auto=False, single_shift=False, layout="us")
    control.set_single_shift(True)
    assert control.state() == State(available=True, auto=False, single_shift=True, layout="us")


def test_foreign_state_changed_calls_back(fake_switcher, fake_keyboard, control):
    seen = []
    control.subscribe(seen.append)
    fake_switcher.send("state 0 1")
    assert wait_until(lambda: seen)
    assert seen[-1] == State(available=True, auto=False, single_shift=True, layout="us")


def test_daemon_error_reply_keeps_availability(fake_switcher, fake_keyboard, control):
    """Живой демон ответил ошибкой — это не «служба не работает» (M6)."""
    assert control.state().available
    seen = []
    control.subscribe(seen.append)
    fake_switcher.send("fail 1")
    control.set_auto(False)
    QCoreApplication.processEvents()
    assert all(state.available for state in seen)
    assert control._current().available


def test_recent_windows_and_reload(fake_switcher, control):
    assert control.recent_windows() == ["org.kde.dolphin"]
    control.reload_rules()  # не бросает


def test_layout_changed_maps_index_to_code(fake_switcher, fake_keyboard, control):
    seen = []
    control.subscribe(seen.append)
    fake_keyboard.send("layout 1")
    assert wait_until(lambda: seen and seen[-1].layout == "ru")
    assert seen[-1].available
    fake_keyboard.send("list ru us")
    fake_keyboard.send("layout 1")
    assert wait_until(lambda: seen[-1].layout == "us")


def test_daemon_stop_and_restart_switch_availability(fake_switcher, fake_keyboard, control):
    seen = []
    control.subscribe(seen.append)
    assert control.state().available
    fake_switcher.stop()
    assert wait_until(lambda: seen and not seen[-1].available)
    assert seen[-1] == State(available=False, auto=False, single_shift=False, layout="us")
    fake_switcher.start()
    assert wait_until(lambda: seen[-1].available)
    assert seen[-1] == State(available=True, auto=True, single_shift=False, layout="us")
    # подписка на StateChanged переживает перезапуск демона
    fake_switcher.send("state 0 0")
    assert wait_until(lambda: not seen[-1].auto)


def test_keyboard_absent_gives_empty_layout(fake_switcher, control):
    assert control.state() == State(available=True, auto=True, single_shift=False, layout="")


def test_control_created_before_daemon_sees_it_start(late_switcher, fake_keyboard, control):
    seen = []
    control.subscribe(seen.append)
    assert not control.state().available
    late_switcher.start()
    assert wait_until(lambda: seen and seen[-1].available)
    assert seen[-1] == State(available=True, auto=True, single_shift=False, layout="us")
