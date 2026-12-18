import logging
import os
from pathlib import Path

from switcher.core.events import Act, Click, Key
from switcher.linux import daemon


class FakeLibc:
    def __init__(self, result=0):
        self.calls = []
        self.result = result

    def prctl(self, *args):
        self.calls.append(args)
        return self.result


def test_disable_core_dumps_calls_prctl():
    libc = FakeLibc()
    daemon.disable_core_dumps(libc)
    assert libc.calls == [(4, 0)]


def test_disable_core_dumps_failure_raises():
    import pytest
    with pytest.raises(OSError):
        daemon.disable_core_dumps(FakeLibc(result=-1))


def test_paths_from_home():
    apps, exceptions, state = daemon.paths(Path("/home/u"))
    assert apps == Path("/home/u/.config/switcher/apps.toml")
    assert exceptions == Path("/home/u/.local/share/switcher/exceptions.txt")
    assert state == Path("/home/u/.local/share/switcher/state.json")


def pump(handle):
    r, w = os.pipe()
    eof = []
    p = daemon.FdPump(r, handle, on_eof=lambda: eof.append(True), clock=lambda: 1.0)
    return p, r, w, eof


def test_pump_decodes_lines_in_order_and_skips_garbage():
    events = []
    p, r, w, eof = pump(events.append)
    os.write(w, b"K 34 1\nbad\nK 34 0\nC\n")
    p.on_readable()
    assert events == [Key("KeyG", Act.DOWN, 1.0), Key("KeyG", Act.UP, 1.0), Click(1.0)]
    assert eof == []
    os.close(w)
    os.close(r)


def test_pump_joins_split_lines():
    events = []
    p, r, w, _ = pump(events.append)
    os.write(w, b"K 3")
    p.on_readable()
    assert events == []
    os.write(w, b"4 1\n")
    p.on_readable()
    assert events == [Key("KeyG", Act.DOWN, 1.0)]
    os.close(w)
    os.close(r)


def test_pump_eof_calls_on_eof():
    p, r, w, eof = pump(lambda ev: None)
    os.close(w)
    p.on_readable()
    assert eof == [True]
    os.close(r)


def test_pump_drops_overlong_line():
    events = []
    p, r, w, _ = pump(events.append)
    os.write(w, b"K" * 10000)
    p.on_readable()
    os.write(w, b"\nK 34 1\n")
    p.on_readable()
    assert events == [Key("KeyG", Act.DOWN, 1.0)]
    os.close(w)
    os.close(r)


def test_guarded_handle_never_raises_and_never_logs_key(caplog):
    def boom(ev):
        raise KeyError(ev.code)

    handle = daemon.guarded(boom)
    with caplog.at_level(logging.DEBUG):
        handle(Key("KeyQ", Act.DOWN, 1.0))
    assert "KeyError" in caplog.text
    assert "KeyQ" not in caplog.text


def test_serve_end_to_end_on_private_bus(bus_address, monkeypatch, tmp_path):
    """Сборка демона целиком: сервис на шине, события из fd, выход по EOF.

    KDE, ydotool и hunspell подменены: живую сессию не трогаем.
    """
    import asyncio

    from dbus_fast.aio import MessageBus

    from switcher.linux import emitter, hunspell, kde, selection

    class FakeLayouts:
        def __init__(self):
            self.layout = "us"

        def current(self):
            return self.layout

        def set(self, code):
            self.layout = code

        def on_layout_changed(self, index):
            return None

        def on_layout_list_changed(self):
            pass

    typed = []

    class FakeEmitter:
        def replace(self, n, strokes, *, before=()):
            typed.append(([s.code for s in before], n, [s.code for s in strokes][-1]))

    class Dict:
        def __init__(self, words):
            self.words = words

        def check(self, word):
            return word.lower() in self.words

    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", bus_address)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(kde, "KdeLayouts", FakeLayouts)
    reloads = []
    monkeypatch.setattr(kde, "reload_kwin_script", lambda: reloads.append(1))
    monkeypatch.setattr(emitter, "YdotooldEmitter", FakeEmitter)
    monkeypatch.setattr(selection, "ClipboardSelection", lambda emitter: None)
    monkeypatch.setattr(hunspell, "load_dictionaries",
                        lambda: {"us": Dict({"hello"}), "ru": Dict({"привет"})})

    r, w = os.pipe()

    async def scenario():
        server = asyncio.create_task(daemon.serve(r))
        client = await MessageBus(bus_address=bus_address).connect()
        for _ in range(100):
            try:
                intro = await client.introspect(kde.SERVICE_NAME, kde.SERVICE_PATH)
                break
            except Exception:
                await asyncio.sleep(0.02)
        iface = client.get_proxy_object(kde.SERVICE_NAME, kde.SERVICE_PATH, intro) \
            .get_interface(kde.SERVICE_NAME)
        await iface.call_active_window("org.telegram.desktop", False)  # режим auto
        # ghbdtn + пробел в us -> исправление в «привет»
        for code in (34, 35, 48, 32, 20, 49, 57):
            os.write(w, b"K %d 1\nK %d 0\n" % (code, code))
        for _ in range(100):
            if typed:
                break
            await asyncio.sleep(0.02)
        toggled = await iface.call_toggle_auto()
        os.close(w)
        await asyncio.wait_for(server, 5)
        client.disconnect()
        return toggled

    toggled = asyncio.run(scenario())
    os.close(r)
    assert typed == [(["ArrowLeft"], 6, "ArrowRight")]  # пробел не стирается
    assert toggled is False
    assert reloads == [1]  # скрипт перезагружен после экспорта сервиса
    assert (tmp_path / ".local/share/switcher/state.json").exists()


def test_serve_survives_kwin_reload_failure(bus_address, monkeypatch, tmp_path, caplog):
    import asyncio

    from switcher.linux import emitter, hunspell, kde, selection

    class FakeLayouts:
        def current(self):
            return "us"

        def set(self, code):
            pass

        def on_layout_changed(self, index):
            return None

        def on_layout_list_changed(self):
            pass

    def boom():
        raise OSError("нет KWin")

    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", bus_address)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(kde, "KdeLayouts", FakeLayouts)
    monkeypatch.setattr(kde, "reload_kwin_script", boom)
    monkeypatch.setattr(emitter, "YdotooldEmitter", lambda: None)
    monkeypatch.setattr(selection, "ClipboardSelection", lambda emitter: None)
    monkeypatch.setattr(hunspell, "load_dictionaries", lambda: {})
    r, w = os.pipe()
    os.close(w)  # EOF сразу: демон стартует и выходит
    with caplog.at_level(logging.WARNING, logger="switcher"):
        asyncio.run(asyncio.wait_for(daemon.serve(r), 5))
    os.close(r)
    assert "OSError" in caplog.text


def test_reload_kwin_script_unloads_then_starts():
    from switcher.linux import kde

    calls = []
    kde.reload_kwin_script(run=lambda cmd, **kw: calls.append((cmd, kw)))
    assert calls[0][0][-3] == "unloadScript"
    assert calls[0][0][-1] == "switcher-activewindow"
    assert calls[1][0][-1] == "start"
    assert all(kw["timeout"] == 2 for _, kw in calls)


def test_parse_args_fd():
    assert daemon.parse_args(["--fd", "7"]).fd == 7


def test_parse_args_requires_fd():
    import pytest
    with pytest.raises(SystemExit):
        daemon.parse_args([])


def test_main_makes_fd_non_inheritable(monkeypatch):
    r, w = os.pipe()
    os.set_inheritable(r, True)
    seen = []
    monkeypatch.setattr(daemon, "disable_core_dumps", lambda: None)

    def fake_run(coro):
        seen.append(os.get_inheritable(r))
        coro.close()

    monkeypatch.setattr(daemon.asyncio, "run", fake_run)
    try:
        daemon.main(r)
    finally:
        os.close(r)
        os.close(w)
    assert seen == [False]  # дочерние процессы (busctl, wl-copy) конец сокета не получат


def test_serve_tray_methods_on_private_bus(bus_address, monkeypatch, tmp_path):
    """Методы для трея на собранном демоне: состояние в state.json, сигнал, перечитывание
    apps.toml, недавние окна. KDE, ydotool и hunspell подменены."""
    import asyncio
    import json

    from dbus_fast.aio import MessageBus

    from switcher.linux import emitter, hunspell, kde, selection

    class FakeLayouts:
        def current(self):
            return "us"

        def set(self, code):
            pass

        def on_layout_changed(self, index):
            return None

        def on_layout_list_changed(self):
            pass

    typed = []

    class FakeEmitter:
        def replace(self, n, strokes, *, before=()):
            typed.append(n)

    class Dict:
        def __init__(self, words):
            self.words = words

        def check(self, word):
            return word.lower() in self.words

    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", bus_address)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(kde, "KdeLayouts", FakeLayouts)
    monkeypatch.setattr(kde, "reload_kwin_script", lambda: None)
    monkeypatch.setattr(emitter, "YdotooldEmitter", FakeEmitter)
    monkeypatch.setattr(selection, "ClipboardSelection", lambda emitter: None)
    monkeypatch.setattr(hunspell, "load_dictionaries",
                        lambda: {"us": Dict({"hello"}), "ru": Dict({"привет"})})
    apps, _, state = daemon.paths(tmp_path)
    apps.parent.mkdir(parents=True)
    apps.write_text('[apps]\n"org.telegram.desktop" = "off"\n', encoding="utf-8")

    def stored():
        data = json.loads(state.read_text(encoding="utf-8"))
        return data["auto"], data["single_shift"]

    r, w = os.pipe()

    async def scenario():
        server = asyncio.create_task(daemon.serve(r))
        client = await MessageBus(bus_address=bus_address).connect()
        for _ in range(100):
            try:
                intro = await client.introspect(kde.SERVICE_NAME, kde.SERVICE_PATH)
                break
            except Exception:
                await asyncio.sleep(0.02)
        iface = client.get_proxy_object(kde.SERVICE_NAME, kde.SERVICE_PATH, intro) \
            .get_interface(kde.SERVICE_NAME)
        signals = []
        iface.on_state_changed(lambda auto, single: signals.append((auto, single)))
        steps = [tuple(await iface.call_get_state())]
        await iface.call_set_auto(False)
        steps.append(stored())
        await iface.call_set_single_shift(False)
        steps.append(stored())
        await iface.call_set_auto(True)
        steps.append(tuple(await iface.call_get_state()))
        for _ in range(100):
            if len(signals) == 3:
                break
            await asyncio.sleep(0.02)

        await iface.call_active_window("org.telegram.desktop", False)  # по apps.toml — off
        apps.write_text("", encoding="utf-8")  # правило убрано: telegram снова auto
        await iface.call_reload_rules()
        # ghbdtn + пробел в us -> исправление, только если правила перечитаны
        for code in (34, 35, 48, 32, 20, 49, 57):
            os.write(w, b"K %d 1\nK %d 0\n" % (code, code))
        for _ in range(100):
            if typed:
                break
            await asyncio.sleep(0.02)
        recent = await iface.call_get_recent_windows()
        os.close(w)
        await asyncio.wait_for(server, 5)
        client.disconnect()
        return steps, signals, recent

    steps, signals, recent = asyncio.run(scenario())
    os.close(r)
    assert steps == [(True, True), (False, True), (False, False), (True, False)]
    assert signals == [(False, True), (False, False), (True, False)]
    assert typed == [6]
    assert recent == ["org.telegram.desktop"]
