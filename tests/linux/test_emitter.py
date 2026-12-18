import subprocess

from switcher.core.keymap import Stroke
from switcher.linux.emitter import YdotoolEmitter, ydotool_env


def fake_run():
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    run.calls = calls
    return run


def test_shifted_stroke_wrapped_in_shift():
    run = fake_run()
    YdotoolEmitter(run=run).type_strokes([Stroke("KeyG", True)])
    assert run.calls[0][0] == ["ydotool", "key", "42:1", "34:1", "34:0", "42:0"]


def test_plain_strokes_one_call():
    run = fake_run()
    YdotoolEmitter(run=run).type_strokes([Stroke("KeyG", False), Stroke("Space", False)])
    assert [argv for argv, _ in run.calls] == [["ydotool", "key", "34:1", "34:0", "57:1", "57:0"]]


def test_backspace_n():
    run = fake_run()
    YdotoolEmitter(run=run).backspace(3)
    assert run.calls[0][0] == ["ydotool", "key"] + ["14:1", "14:0"] * 3


def test_nothing_to_do_runs_nothing():
    run = fake_run()
    emitter = YdotoolEmitter(run=run)
    emitter.backspace(0)
    emitter.type_strokes([])
    assert run.calls == []


def test_socket_from_xdg_runtime_dir():
    env = ydotool_env({"XDG_RUNTIME_DIR": "/run/user/1000", "PATH": "/usr/bin"})
    assert env["YDOTOOL_SOCKET"] == "/run/user/1000/.ydotool_socket"
    assert env["PATH"] == "/usr/bin"


def test_emitter_passes_socket_env(monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    run = fake_run()
    YdotoolEmitter(run=run).backspace(1)
    kwargs = run.calls[0][1]
    assert kwargs["env"]["YDOTOOL_SOCKET"] == "/run/user/1000/.ydotool_socket"
    assert kwargs["check"] is True
