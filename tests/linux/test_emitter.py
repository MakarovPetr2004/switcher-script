import socket
import struct

import pytest

from switcher.core.keymap import Stroke
from switcher.linux.emitter import EmitterError, YdotooldEmitter, socket_path

EV_SYN, EV_KEY = 0, 1


def event(type_, code, value):
    """struct input_event (x86_64): timeval из двух long, u16 type, u16 code, s32 value."""
    return struct.pack("@llHHi", 0, 0, type_, code, value)


SYN = event(EV_SYN, 0, 0)


def key(code, value):
    # ydotool 1.0.4: после каждого EV_KEY отдельной датаграммой идёт SYN_REPORT
    return [event(EV_KEY, code, value), SYN]


def tap(code):
    return key(code, 1) + key(code, 0)


class Fake:
    """Сокет ydotoold, который тест поднимает сам: живой сокет не трогаем."""

    def __init__(self, tmp_path):
        self.path = str(tmp_path / "y.sock")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(self.path)
        self.sock.setblocking(False)
        self.sleeps = []

    def emitter(self, **kwargs):
        return YdotooldEmitter(path=self.path, sleep=self.sleeps.append, **kwargs)

    def received(self):
        out = []
        while True:
            try:
                out.append(self.sock.recv(64))
            except BlockingIOError:
                return out


@pytest.fixture
def fake(tmp_path):
    f = Fake(tmp_path)
    yield f
    f.sock.close()


def test_event_is_24_bytes():
    assert len(SYN) == 24


def test_replace_backspaces_then_strokes_in_one_batch(fake):
    fake.emitter().replace(2, [Stroke("KeyG", True), Stroke("Space", False)])
    assert fake.received() == (
        tap(14) + tap(14)
        + key(42, 1) + tap(34) + key(42, 0)
        + tap(57)
    )


def test_replace_before_goes_ahead_of_backspaces(fake):
    """Слово после пробела: стрелка влево до стирания, вправо — в конце, той же пачкой."""
    fake.emitter().replace(1, [Stroke("KeyG", False), Stroke("ArrowRight", False)],
                           before=[Stroke("ArrowLeft", False)])
    assert fake.received() == tap(105) + tap(14) + tap(34) + tap(106)


def test_delay_after_every_key_event(fake):
    fake.emitter(key_delay=0.001).replace(1, [Stroke("KeyG", False)])
    assert fake.sleeps == [0.001] * 4


def test_nothing_to_do_sends_nothing(fake):
    fake.emitter().replace(0, [])
    assert fake.received() == []


def test_combo_presses_in_order_releases_in_reverse(fake):
    fake.emitter().combo("ControlLeft", "KeyC")
    assert fake.received() == key(29, 1) + key(46, 1) + key(46, 0) + key(29, 0)


def test_missing_socket_raises_without_keys(tmp_path):
    emitter = YdotooldEmitter(path=str(tmp_path / "none.sock"), sleep=lambda s: None)
    with pytest.raises(EmitterError) as info:
        emitter.replace(1, [Stroke("KeyG", False)])
    assert "34" not in str(info.value) and "KeyG" not in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_no_subprocess_no_argv(fake, monkeypatch):
    import subprocess

    def boom(*a, **k):
        raise AssertionError("процесс запускать нельзя: argv виден всем")

    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    fake.emitter().replace(1, [Stroke("KeyG", False)])
    assert fake.received()


def test_socket_path_env_wins():
    env = {"YDOTOOL_SOCKET": "/x/s", "XDG_RUNTIME_DIR": "/run/user/1000"}
    assert socket_path(env) == "/x/s"


def test_socket_path_from_runtime_dir():
    assert socket_path({"XDG_RUNTIME_DIR": "/run/user/1000"}) == "/run/user/1000/.ydotool_socket"


def test_default_path_read_at_call_time(fake, monkeypatch):
    monkeypatch.setenv("YDOTOOL_SOCKET", fake.path)
    YdotooldEmitter(sleep=lambda s: None).replace(1, [])
    assert fake.received() == tap(14)
