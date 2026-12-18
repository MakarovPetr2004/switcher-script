import asyncio
import os
import pwd
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from switcher.linux import inputd
from switcher.linux.wire import encode_click, encode_key

EV_SYN, EV_KEY, EV_REL = 0, 1, 2
LETTERS = [16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 30, 31, 32, 33, 34, 35, 36, 37, 38,
           44, 45, 46, 47, 48, 49, 50]
KEYBOARD_CAPS = {EV_SYN: [0], EV_KEY: [1, *LETTERS, 42, 57]}
MOUSE_CAPS = {EV_SYN: [0], EV_KEY: [0x110, 0x111, 0x112], EV_REL: [0, 1, 8]}


# --- ptrace_scope ---

def test_ptrace_zero_refuses(tmp_path):
    (tmp_path / "p").write_text("0\n")
    with pytest.raises(SystemExit):
        inputd.check_ptrace_scope(tmp_path / "p")


def test_ptrace_missing_refuses(tmp_path):
    with pytest.raises(SystemExit):
        inputd.check_ptrace_scope(tmp_path / "nope")


def test_ptrace_garbage_refuses(tmp_path):
    (tmp_path / "p").write_text("x\n")
    with pytest.raises(SystemExit):
        inputd.check_ptrace_scope(tmp_path / "p")


@pytest.mark.parametrize("value", ["1\n", "2\n", "3"])
def test_ptrace_nonzero_ok(tmp_path, value):
    (tmp_path / "p").write_text(value)
    inputd.check_ptrace_scope(tmp_path / "p")


# --- is_wanted ---

def test_constants_match_evdev():
    ecodes = pytest.importorskip("evdev.ecodes")
    letters = {getattr(ecodes, f"KEY_{c}") for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
    assert inputd.LETTER_KEYS == letters
    assert inputd.KEY_SPACE == ecodes.KEY_SPACE
    assert inputd.EV_KEY == ecodes.EV_KEY
    assert inputd.BTN_LEFT == ecodes.BTN_LEFT
    assert inputd.BTN_GAMEPAD == ecodes.BTN_GAMEPAD == ecodes.BTN_SOUTH
    assert inputd.BTN_FIRST == ecodes.BTN_MISC
    assert inputd.BTN_END == ecodes.KEY_OK


def test_keyboard_detected():
    assert inputd.is_wanted("AT Translated Set 2 keyboard", KEYBOARD_CAPS) == "keyboard"


def test_keyboard_without_space_is_not_keyboard():
    caps = {EV_KEY: [*LETTERS]}
    assert inputd.is_wanted("macro pad", caps) is None


def test_mouse_detected():
    assert inputd.is_wanted("Logitech mouse", MOUSE_CAPS) == "mouse"


def test_ydotool_device_ignored():
    assert inputd.is_wanted("ydotoold virtual device", KEYBOARD_CAPS) is None


def test_gamepad_ignored():
    # донгл геймпада: BTN_SOUTH (= BTN_GAMEPAD), бывает и с «клавиатурными» кодами
    caps = {EV_KEY: [*LETTERS, 57, 0x110, 0x130, 0x131]}
    assert inputd.is_wanted("Flydigi Vader 4 Pro", caps) is None


def test_device_without_keys_ignored():
    assert inputd.is_wanted("Power Button", {EV_SYN: [0]}) is None


# --- translate: что пересылается ---

@pytest.mark.parametrize("value", [0, 1, 2])
def test_keyboard_key_forwarded(value):
    assert inputd.translate("keyboard", EV_KEY, 30, value) == encode_key(30, value)


def test_keyboard_non_key_events_dropped():
    assert inputd.translate("keyboard", EV_SYN, 0, 0) is None
    assert inputd.translate("keyboard", 4, 4, 458792) is None  # EV_MSC scan code


def test_mouse_button_press_is_click():
    assert inputd.translate("mouse", EV_KEY, 0x110, 1) == encode_click()
    assert inputd.translate("mouse", EV_KEY, 0x111, 1) == encode_click()


def test_mouse_button_release_and_motion_dropped():
    assert inputd.translate("mouse", EV_KEY, 0x110, 0) is None
    assert inputd.translate("mouse", EV_REL, 0, 5) is None


def test_mouse_keys_not_forwarded_as_keys():
    # «клавиши» на мыши (макро-кнопки) — не клавиатура
    assert inputd.translate("mouse", EV_KEY, 30, 1) is None


def test_button_on_keyboard_device_is_click():
    # комбинированный приёмник клавиатура+мышь
    assert inputd.translate("keyboard", EV_KEY, 0x110, 1) == encode_click()
    assert inputd.translate("keyboard", EV_KEY, 0x110, 0) is None


# --- find_session ---

def make_runtime(tmp_path, uid, *names):
    run = tmp_path / str(uid)
    run.mkdir()
    for name in names:
        (run / name).touch()
    return run


def test_find_session_none_without_bus(tmp_path):
    uid = os.getuid()
    make_runtime(tmp_path, uid, "wayland-0")
    assert inputd.find_session(uid, runtime_root=tmp_path) is None


def test_find_session_none_without_wayland(tmp_path):
    uid = os.getuid()
    make_runtime(tmp_path, uid, "bus", "wayland-0.lock")
    assert inputd.find_session(uid, runtime_root=tmp_path) is None


def test_find_session_none_without_runtime_dir(tmp_path):
    assert inputd.find_session(os.getuid(), runtime_root=tmp_path) is None


def test_find_session_env(tmp_path):
    uid = os.getuid()
    run = make_runtime(tmp_path, uid, "bus", "wayland-1", "wayland-1.lock")
    pw = pwd.getpwuid(uid)
    env = inputd.find_session(uid, runtime_root=tmp_path)
    assert env == {
        "HOME": pw.pw_dir,
        "USER": pw.pw_name,
        "LOGNAME": pw.pw_name,
        "PATH": "/usr/bin",
        "XDG_RUNTIME_DIR": str(run),
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus",
        "WAYLAND_DISPLAY": "wayland-1",
        "YDOTOOL_SOCKET": f"{run}/.ydotool_socket",
    }


def test_find_session_lowest_wayland(tmp_path):
    uid = os.getuid()
    make_runtime(tmp_path, uid, "bus", "wayland-10", "wayland-2", "wayland-2.lock",
                 "wayland-0.lock", "wayland-x")
    assert inputd.find_session(uid, runtime_root=tmp_path)["WAYLAND_DISPLAY"] == "wayland-2"


# --- config ---

def test_parse_config():
    text = "# комментарий\n\nuser = n1\nunknown=1\nbroken line\n"
    assert inputd.parse_config(text) == {"user": "n1", "unknown": "1"}


def test_load_user(tmp_path):
    (tmp_path / "c").write_text("user=n1\n")
    assert inputd.load_user(tmp_path / "c") == "n1"


def test_load_user_missing_key_exits(tmp_path):
    (tmp_path / "c").write_text("other=1\nuser=\n")
    with pytest.raises(SystemExit):
        inputd.load_user(tmp_path / "c")


def test_load_user_missing_file_exits(tmp_path):
    with pytest.raises(SystemExit):
        inputd.load_user(tmp_path / "nope")


# --- main: отказ без root ---

def test_main_refuses_without_root(monkeypatch):
    monkeypatch.setattr(inputd.os, "geteuid", lambda: 1000)
    called = []
    monkeypatch.setattr(inputd, "check_ptrace_scope", lambda *a: called.append(a))
    with pytest.raises(SystemExit):
        inputd.main()
    assert called == []


# --- spawn_daemon ---

def test_daemon_argv():
    assert inputd.daemon_argv(Path("/usr/local/lib/switcher"), 7) == [
        "/usr/bin/python3", "-I", "/usr/local/lib/switcher/switcher_daemon.py", "--fd", "7"]


class FakePopen:
    def __init__(self, argv, **kwargs):
        self.argv = argv
        self.kwargs = kwargs
        # в момент запуска fd ребёнка открыт и связан с сокетом родителя
        os.write(kwargs["pass_fds"][0], b"hello")


def test_spawn_args(monkeypatch):
    monkeypatch.setattr(inputd.pwd, "getpwnam",
                        lambda name: SimpleNamespace(pw_uid=1000, pw_gid=1001, pw_dir="/home/n1"))
    env = {"HOME": "/home/n1", "PATH": "/usr/bin"}
    proc, sock = inputd.spawn_daemon("n1", env, lib=Path("/lib/sw"), popen=FakePopen)
    try:
        fd = proc.kwargs["pass_fds"][0]
        assert proc.argv == ["/usr/bin/python3", "-I", "/lib/sw/switcher_daemon.py",
                             "--fd", str(fd)]
        assert proc.kwargs["user"] == "n1"
        assert proc.kwargs["group"] == 1001
        assert proc.kwargs["extra_groups"] == []
        assert proc.kwargs["pass_fds"] == [fd]
        assert proc.kwargs["env"] == env
        assert not any(k.startswith("PYTHON") for k in proc.kwargs["env"])
        assert proc.kwargs["cwd"] == "/home/n1"
        assert proc.kwargs["close_fds"] is True
        assert "shell" not in proc.kwargs
        # родитель закрыл свою копию fd ребёнка
        with pytest.raises(OSError):
            os.fstat(fd)
        assert sock.getblocking() is False
        assert sock.recv(16) == b"hello"
    finally:
        sock.close()


def test_spawn_failure_closes_sockets(monkeypatch):
    monkeypatch.setattr(inputd.pwd, "getpwnam",
                        lambda name: SimpleNamespace(pw_uid=1000, pw_gid=1000, pw_dir="/h"))
    before = set(os.listdir("/proc/self/fd"))

    def boom(argv, **kwargs):
        raise FileNotFoundError("нет python")

    with pytest.raises(FileNotFoundError):
        inputd.spawn_daemon("n1", {"HOME": "/h"}, popen=boom)
    assert set(os.listdir("/proc/self/fd")) == before


# --- Forwarder: без демона ничего не копится ---

def test_events_dropped_without_daemon():
    fwd = inputd.Forwarder()
    for _ in range(100):
        fwd.send(encode_key(30, 1))
    a, b = socket.socketpair()
    try:
        fwd.attach(a)
        fwd.send(encode_click())
        b.setblocking(False)
        # пришёл только клик, отправленный после подключения: очереди нет
        assert b.recv(4096) == encode_click()
    finally:
        a.close()
        b.close()


def test_events_dropped_after_detach():
    a, b = socket.socketpair()
    try:
        fwd = inputd.Forwarder()
        fwd.attach(a)
        fwd.detach()
        fwd.send(encode_click())
        b.setblocking(False)
        with pytest.raises(BlockingIOError):
            b.recv(4096)
    finally:
        a.close()
        b.close()


def test_full_buffer_drops_and_counts(caplog):
    a, b = socket.socketpair()
    try:
        a.setblocking(False)
        a.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024)
        now = [0.0]
        fwd = inputd.Forwarder(clock=lambda: now[0], log_interval=10.0)
        fwd.attach(a)
        with caplog.at_level("WARNING", logger="switcher-inputd"):
            for _ in range(100000):
                fwd.send(encode_key(30, 1))
                if fwd.dropped:
                    break
            assert fwd.dropped == 1
            for _ in range(50):
                fwd.send(encode_key(30, 1))
            now[0] = 11.0
            fwd.send(encode_key(30, 1))
        warnings = [r.getMessage() for r in caplog.records]
        assert len(warnings) == 2  # первый сброс и через интервал, не на каждый
        assert all("30" not in w for w in warnings)  # ни кодов, ни значений
        # демон вычитал — пересылка продолжается
        b.setblocking(False)
        while True:
            try:
                b.recv(65536)
            except BlockingIOError:
                break
        before = fwd.dropped
        fwd.send(encode_click())
        assert fwd.dropped == before
    finally:
        a.close()
        b.close()


def test_send_to_dead_daemon_does_not_raise():
    a, b = socket.socketpair()
    a.setblocking(False)
    b.close()
    fwd = inputd.Forwarder()
    fwd.attach(a)
    fwd.send(encode_click())
    a.close()


# --- устройства ---

Event = SimpleNamespace


class FakeDevice:
    def __init__(self, name, events, error=None):
        self.name = name
        self.path = f"/dev/input/{name}"
        self._events = events
        self._error = error
        self.closed = False

    async def async_read_loop(self):
        for event in self._events:
            await asyncio.sleep(0)
            yield event
        if self._error is not None:
            raise self._error
        await asyncio.Event().wait()  # дальше событий нет, устройство на месте

    def close(self):
        self.closed = True


class RecordingForwarder:
    def __init__(self):
        self.sent = []

    def send(self, data):
        self.sent.append(data)


def test_device_disappears():
    async def scenario():
        fwd = RecordingForwarder()
        devices = inputd.Devices(fwd)
        gone = FakeDevice("kbd1", [Event(type=EV_KEY, code=30, value=1)], error=OSError(19, "x"))
        alive = FakeDevice("kbd2", [])
        devices.add("/dev/input/event1", gone, "keyboard")
        devices.add("/dev/input/event2", alive, "keyboard")
        for _ in range(10):
            await asyncio.sleep(0)
        assert gone.closed
        assert "/dev/input/event1" not in devices.paths()
        assert devices.paths() == {"/dev/input/event2"}
        assert not alive.closed
        assert fwd.sent == [encode_key(30, 1)]
        devices.close_all()
        await asyncio.sleep(0)
        assert alive.closed

    asyncio.run(scenario())


def test_device_events_translated():
    async def scenario():
        fwd = RecordingForwarder()
        devices = inputd.Devices(fwd)
        mouse = FakeDevice("mouse", [Event(type=EV_REL, code=0, value=3),
                                     Event(type=EV_KEY, code=0x110, value=1),
                                     Event(type=EV_KEY, code=0x110, value=0)])
        devices.add("/dev/input/event3", mouse, "mouse")
        for _ in range(10):
            await asyncio.sleep(0)
        assert fwd.sent == [encode_click()]
        devices.close_all()

    asyncio.run(scenario())


def test_scan_opens_wanted_and_skips_others():
    async def scenario():
        opened = {
            "/dev/input/event1": (FakeDevice("kbd", []), KEYBOARD_CAPS),
            "/dev/input/event2": (FakeDevice("ydotoold virtual device", []), KEYBOARD_CAPS),
        }
        calls = []

        def opener(path):
            calls.append(path)
            if path == "/dev/input/event9":
                raise PermissionError(13, "x")
            return opened[path]

        devices = inputd.Devices(RecordingForwarder(), opener=opener)
        paths = ["/dev/input/event1", "/dev/input/event2", "/dev/input/event9"]
        devices.scan(paths)
        assert devices.paths() == {"/dev/input/event1"}
        assert opened["/dev/input/event2"][0].closed
        devices.scan(paths)  # уже открытые и отвергнутые не открываются заново
        assert calls == paths + ["/dev/input/event9"]
        devices.scan(["/dev/input/event1"])
        devices.scan(paths)  # отвергнутое устройство пропало и вернулось — проверить снова
        assert calls.count("/dev/input/event2") == 2
        devices.close_all()

    asyncio.run(scenario())


# --- супервизор ---

async def idle(*args, **kwargs):
    """Наблюдатель сессии, который ничего не делает: тест про перезапуски, не про сессию."""


class FakeProc:
    def __init__(self, obey_term=True):
        self.pid = 42
        self.returncode = None
        self.obey_term = obey_term
        self.signals = []
        self.exited = asyncio.get_running_loop().create_future()

    def _exit(self, code):
        self.returncode = code
        if not self.exited.done():
            self.exited.set_result(None)

    def terminate(self):
        self.signals.append("term")
        if self.obey_term:
            self._exit(-15)

    def kill(self):
        self.signals.append("kill")
        self._exit(-9)


async def fast_sleep(seconds):
    await asyncio.sleep(0)


def test_watch_session_terminates_daemon_when_session_gone():
    async def scenario():
        proc = FakeProc()
        sessions = iter([{"HOME": "/h"}, None])
        await asyncio.wait_for(inputd.watch_session(
            1000, proc, proc.exited, find=lambda uid: next(sessions), sleep=fast_sleep,
            term_timeout=1.0), 5)
        assert proc.signals == ["term"]

    asyncio.run(scenario())


def test_watch_session_kills_daemon_ignoring_term():
    async def scenario():
        proc = FakeProc(obey_term=False)
        await asyncio.wait_for(inputd.watch_session(
            1000, proc, proc.exited, find=lambda uid: None, sleep=fast_sleep,
            term_timeout=0.01), 5)
        assert proc.signals == ["term", "kill"]

    asyncio.run(scenario())


def test_watch_session_stops_when_daemon_exits_by_itself():
    async def scenario():
        proc = FakeProc()
        finds = []

        async def sleep(seconds):
            proc._exit(0)  # демон умер сам, пока наблюдатель ждал

        await asyncio.wait_for(inputd.watch_session(
            1000, proc, proc.exited, find=finds.append, sleep=sleep), 5)
        assert finds == [] and proc.signals == []

    asyncio.run(scenario())


def test_supervisor_stops_daemon_on_logout_then_waits_for_session():
    async def scenario():
        sessions = iter([{"HOME": "/h"}, {"HOME": "/h"}, None, None])
        procs, sleeps = [], []
        fwd = inputd.Forwarder()

        def find(uid):
            try:
                return next(sessions)
            except StopIteration:
                raise asyncio.CancelledError from None

        def spawn(user, env):
            a, b = socket.socketpair()
            b.close()
            procs.append(FakeProc())
            return procs[-1], a

        async def wait(proc):
            await proc.exited

        async def sleep(seconds):
            sleeps.append(seconds)
            await asyncio.sleep(0)

        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(inputd.supervise(
                1000, "n1", fwd, find=find, spawn=spawn, wait=wait, sleep=sleep), 5)
        assert len(procs) == 1 and procs[0].signals == ["term"]
        assert fwd._sock is None

    asyncio.run(scenario())

def test_supervisor_waits_for_session_then_restarts_daemon():
    async def scenario():
        sessions = iter([None, None, {"HOME": "/h"}, {"HOME": "/h"}])
        sleeps, spawned, attached = [], [], []
        fwd = inputd.Forwarder()

        def find(uid):
            return next(sessions)

        def spawn(user, env):
            a, b = socket.socketpair()
            b.close()
            spawned.append((user, env))
            return SimpleNamespace(pid=len(spawned), returncode=0), a

        async def wait(proc):
            attached.append(fwd._sock is not None)
            if len(spawned) == 2:
                raise asyncio.CancelledError

        async def sleep(seconds):
            sleeps.append(seconds)

        with pytest.raises(asyncio.CancelledError):
            await inputd.supervise(1000, "n1", fwd, find=find, spawn=spawn, wait=wait,
                                   sleep=sleep, watch=idle)
        assert spawned == [("n1", {"HOME": "/h"})] * 2
        assert attached == [True, True]
        assert sleeps == [2.0, 2.0, 2.0]  # два раза нет сессии, один перезапуск
        assert fwd._sock is None  # демон умер — события снова выбрасываются

    asyncio.run(scenario())


def test_supervisor_survives_spawn_error():
    async def scenario():
        sleeps, calls = [], []

        def spawn(user, env):
            calls.append(1)
            if len(calls) == 1:
                raise FileNotFoundError("нет")
            raise asyncio.CancelledError

        async def sleep(seconds):
            sleeps.append(seconds)

        with pytest.raises(asyncio.CancelledError):
            await inputd.supervise(1000, "n1", inputd.Forwarder(), find=lambda uid: {},
                                   spawn=spawn, wait=None, sleep=sleep, watch=idle)
        assert sleeps == [2.0]

    asyncio.run(scenario())


def test_wait_exit_real_process():
    async def scenario():
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        await asyncio.wait_for(inputd.wait_exit(proc), 5)
        assert proc.returncode == 0

    asyncio.run(scenario())


def test_main_disables_core_dumps_first(monkeypatch, tmp_path):
    order = []
    monkeypatch.setattr(inputd.os, "geteuid", lambda: 0)
    monkeypatch.setattr(inputd, "disable_core_dumps", lambda: order.append("dumps"))

    def ptrace(*args):
        order.append("ptrace")
        raise SystemExit(1)

    monkeypatch.setattr(inputd, "check_ptrace_scope", ptrace)
    with pytest.raises(SystemExit):
        inputd.main()
    assert order == ["dumps", "ptrace"]


def test_main_without_root_does_not_touch_prctl(monkeypatch):
    monkeypatch.setattr(inputd.os, "geteuid", lambda: 1000)
    called = []
    monkeypatch.setattr(inputd, "disable_core_dumps", lambda: called.append(1))
    with pytest.raises(SystemExit):
        inputd.main()
    assert called == []


def test_disable_core_dumps_shared_with_daemon():
    from switcher.linux import daemon, hardening
    assert inputd.disable_core_dumps is hardening.disable_core_dumps
    assert daemon.disable_core_dumps is hardening.disable_core_dumps


def test_supervisor_refuses_root_user_without_restart_spam(caplog):
    async def scenario():
        sleeps, spawned = [], []

        def spawn(user, env):
            spawned.append(user)
            raise AssertionError("демон от root запускать нельзя")

        async def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 3:
                raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await inputd.supervise(0, "root", inputd.Forwarder(), find=lambda uid: {},
                                   spawn=spawn, wait=None, sleep=sleep, watch=idle)
        assert spawned == [] and sleeps == [2.0] * 3

    with caplog.at_level("ERROR", logger="switcher-inputd"):
        asyncio.run(scenario())
    assert len([r for r in caplog.records if r.levelname == "ERROR"]) == 1
