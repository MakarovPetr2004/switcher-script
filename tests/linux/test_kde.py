import asyncio
import json
import subprocess

import pytest

from switcher.core.events import LayoutChanged
from switcher.linux.kde import (
    KdeLayouts, SERVICE_NAME, SERVICE_PATH, SwitcherService, export_service, watch_layouts,
)


class FakeBusctl:
    """busctl --user call org.kde.keyboard ...: список раскладок, текущая, setLayout."""

    def __init__(self, codes=("us", "ru"), current=0):
        self.codes = list(codes)
        self.current = current
        self.calls = []

    def run(self, argv, **kwargs):
        self.calls.append(argv)
        method = argv[argv.index("org.kde.KeyboardLayouts") + 1]
        if method == "getLayoutsList":
            out = {"type": "a(sss)", "data": [[[c, "", c.upper()] for c in self.codes]]}
        elif method == "getLayout":
            out = {"type": "u", "data": [self.current]}
        elif method == "setLayout":
            self.current = int(argv[-1])
            out = {"type": "b", "data": [True]}
        else:
            raise AssertionError(method)
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out), stderr="")

    def set_calls(self):
        return [a for a in self.calls if "setLayout" in a]


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def layouts(busctl=None, clock=None):
    busctl = busctl or FakeBusctl()
    return KdeLayouts(run=busctl.run, clock=clock or Clock()), busctl


def test_current_by_code_from_index():
    kde, _ = layouts(FakeBusctl(current=1))
    assert kde.current() == "ru"


def test_set_uses_index_from_list_not_hardcoded():
    kde, busctl = layouts(FakeBusctl(codes=("ru", "us"), current=0))
    kde.set("us")
    assert busctl.set_calls()[-1][-3:] == ["setLayout", "u", "1"]


def test_set_unknown_code_raises():
    kde, _ = layouts()
    with pytest.raises(LookupError):
        kde.set("de")


def test_echo_of_own_set_is_swallowed():
    kde, _ = layouts()
    kde.set("ru")
    assert kde.on_layout_changed(1) is None


def test_foreign_change_reaches_engine():
    kde, _ = layouts()
    assert kde.on_layout_changed(1) == LayoutChanged("ru")


def test_each_set_expects_exactly_one_echo():
    kde, _ = layouts()
    kde.set("ru")
    assert kde.on_layout_changed(1) is None
    # второе такое же событие — уже Caps Lock человека, а не эхо
    kde.on_layout_changed(0)
    assert kde.on_layout_changed(1) == LayoutChanged("ru")


def test_two_sets_two_echoes():
    kde, _ = layouts()
    kde.set("ru")
    kde.set("us")
    assert kde.on_layout_changed(1) is None
    assert kde.on_layout_changed(0) is None
    assert kde.on_layout_changed(1) == LayoutChanged("ru")


def test_set_to_current_layout_calls_nothing_and_expects_no_echo():
    kde, busctl = layouts(FakeBusctl(current=0))
    kde.current()
    kde.set("us")
    assert busctl.set_calls() == []
    kde.on_layout_changed(1)  # чужое
    assert kde.on_layout_changed(0) == LayoutChanged("us")


def test_foreign_change_between_set_and_echo_is_not_lost():
    kde, _ = layouts()
    kde.set("ru")
    assert kde.on_layout_changed(1) is None   # эхо
    assert kde.on_layout_changed(0) == LayoutChanged("us")  # Caps Lock


def test_lost_echo_expires():
    clock = Clock()
    kde, _ = layouts(clock=clock)
    kde.set("ru")
    clock.t += 5
    assert kde.on_layout_changed(1) == LayoutChanged("ru")


def test_echo_wait_is_short():
    # опоздавшее эхо дольше 0,3 с не ждём: иначе съели бы смену раскладки человеком
    clock = Clock()
    kde, _ = layouts(clock=clock)
    kde.set("ru")
    clock.t += 0.31
    assert kde.on_layout_changed(1) == LayoutChanged("ru")


def test_layout_list_changed_refreshes_mapping():
    busctl = FakeBusctl(codes=("us", "ru"))
    kde, _ = layouts(busctl)
    busctl.codes = ["ru", "us"]
    kde.on_layout_list_changed()
    assert kde.on_layout_changed(0) == LayoutChanged("ru")
    kde.set("us")
    assert busctl.set_calls()[-1][-1] == "1"


def test_unknown_index_ignored():
    kde, _ = layouts()
    assert kde.on_layout_changed(7) is None


# --- настоящая шина: приватный dbus-daemon, живую сессию не трогаем ---


class FakeControl:
    """Состояние движка для сервиса: (auto, single_shift)."""

    def __init__(self, auto=True, single_shift=True):
        self.auto = auto
        self.single_shift = single_shift

    def state(self):
        return self.auto, self.single_shift

    def set_auto(self, enabled):
        self.auto = enabled

    def set_single_shift(self, enabled):
        self.single_shift = enabled

    def toggle_auto(self):
        self.auto = not self.auto
        return self.auto


def make_service(focus=None, control=None, reloads=None):
    focus = [] if focus is None else focus
    reloads = [] if reloads is None else reloads
    return SwitcherService(
        on_focus=lambda cls, fs: focus.append((cls, fs)),
        control=control or FakeControl(),
        on_reload=lambda: reloads.append(1),
    )


async def connect_client(bus_address):
    from dbus_fast.aio import MessageBus

    client = await MessageBus(bus_address=bus_address).connect()
    intro = await client.introspect(SERVICE_NAME, SERVICE_PATH)
    iface = client.get_proxy_object(SERVICE_NAME, SERVICE_PATH, intro).get_interface(
        SERVICE_NAME)
    return client, iface


def test_service_on_bus(bus_address):
    from dbus_fast.aio import MessageBus

    async def scenario():
        focus = []
        server = await MessageBus(bus_address=bus_address).connect()
        await export_service(server, make_service(focus=focus))
        client, iface = await connect_client(bus_address)
        await iface.call_active_window("org.kde.konsole", False)
        await iface.call_active_window("some.game", True)
        result = await iface.call_toggle_auto()
        # второй экземпляр демона не должен стартовать
        other = await MessageBus(bus_address=bus_address).connect()
        with pytest.raises(RuntimeError):
            await export_service(other, make_service())
        for b in (server, client, other):
            b.disconnect()
        return focus, result

    focus, result = asyncio.run(scenario())
    assert focus == [("org.kde.konsole", False), ("some.game", True)]
    assert result is False


def test_service_state_methods_and_signal(bus_address):
    from dbus_fast.aio import MessageBus

    async def scenario():
        control = FakeControl(auto=True, single_shift=True)
        server = await MessageBus(bus_address=bus_address).connect()
        await export_service(server, make_service(control=control))
        client, iface = await connect_client(bus_address)
        signals = []
        iface.on_state_changed(lambda auto, single: signals.append((auto, single)))
        seen = [tuple(await iface.call_get_state())]
        await iface.call_set_auto(False)
        seen.append(control.state())
        await iface.call_set_single_shift(False)
        seen.append(control.state())
        toggled = await iface.call_toggle_auto()
        seen.append(tuple(await iface.call_get_state()))
        for _ in range(100):
            if len(signals) == 3:
                break
            await asyncio.sleep(0.02)
        for b in (server, client):
            b.disconnect()
        return seen, toggled, signals

    seen, toggled, signals = asyncio.run(scenario())
    assert seen == [(True, True), (False, True), (False, False), (True, False)]
    assert toggled is True
    assert signals == [(False, True), (False, False), (True, False)]


def test_service_reload_rules_calls_back(bus_address):
    from dbus_fast.aio import MessageBus

    async def scenario():
        reloads = []
        server = await MessageBus(bus_address=bus_address).connect()
        await export_service(server, make_service(reloads=reloads))
        client, iface = await connect_client(bus_address)
        await iface.call_reload_rules()
        for b in (server, client):
            b.disconnect()
        return reloads

    assert asyncio.run(scenario()) == [1]


def test_service_recent_windows(bus_address):
    from dbus_fast.aio import MessageBus

    async def scenario():
        server = await MessageBus(bus_address=bus_address).connect()
        await export_service(server, make_service())
        client, iface = await connect_client(bus_address)
        empty = await iface.call_get_recent_windows()
        for cls in ("a", "b", "a", ""):
            await iface.call_active_window(cls, False)
        recent = await iface.call_get_recent_windows()
        for b in (server, client):
            b.disconnect()
        return empty, recent

    empty, recent = asyncio.run(scenario())
    assert empty == []
    assert recent == ["a", "b"]


def test_recent_windows_capped_at_50_newest_first(bus_address):
    from dbus_fast.aio import MessageBus

    async def scenario():
        server = await MessageBus(bus_address=bus_address).connect()
        await export_service(server, make_service())
        client, iface = await connect_client(bus_address)
        for i in range(60):
            await iface.call_active_window(f"app{i}", False)
        recent = await iface.call_get_recent_windows()
        for b in (server, client):
            b.disconnect()
        return recent

    recent = asyncio.run(scenario())
    assert len(recent) == 50
    assert recent[0] == "app59"
    assert recent[-1] == "app10"


def test_watch_layouts_on_bus(bus_address):
    from dbus_fast.aio import MessageBus
    from dbus_fast.annotations import DBusUInt32
    from dbus_fast.service import ServiceInterface, dbus_signal

    class FakeKeyboard(ServiceInterface):
        def __init__(self):
            super().__init__("org.kde.KeyboardLayouts")

        @dbus_signal()
        def layoutChanged(self, index) -> DBusUInt32:
            return index

        @dbus_signal()
        def layoutListChanged(self) -> None:
            return None

    busctl = FakeBusctl()
    kde = KdeLayouts(run=busctl.run, clock=Clock())

    async def scenario():
        kwin = await MessageBus(bus_address=bus_address).connect()
        keyboard = FakeKeyboard()
        kwin.export("/Layouts", keyboard)
        await kwin.request_name("org.kde.keyboard")
        daemon = await MessageBus(bus_address=bus_address).connect()
        events = []
        await watch_layouts(daemon, kde, events.append)
        kde.set("ru")
        keyboard.layoutChanged(1)  # эхо своего set
        keyboard.layoutChanged(0)  # Caps Lock человека
        busctl.codes = ["ru", "us"]
        keyboard.layoutListChanged()
        keyboard.layoutChanged(0)  # теперь индекс 0 — ru
        for _ in range(50):
            if len(events) >= 2:
                break
            await asyncio.sleep(0.02)
        kwin.disconnect()
        daemon.disconnect()
        return events

    assert asyncio.run(scenario()) == [LayoutChanged("us"), LayoutChanged("ru")]


def test_reordered_list_refreshes_current_index():
    # us текущая (индекс 0); список меняет порядок — us теперь индекс 1
    busctl = FakeBusctl(codes=("us", "ru"), current=0)
    kde, _ = layouts(busctl)
    busctl.codes = ["ru", "us"]
    busctl.current = 1
    kde.on_layout_list_changed()
    kde.set("ru")
    assert busctl.set_calls()[-1][-3:] == ["setLayout", "u", "0"]
