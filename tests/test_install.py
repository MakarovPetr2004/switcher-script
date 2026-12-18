"""Файлы установки: точки входа, unit, dry-run Makefile."""

import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

INSTALL = Path(__file__).resolve().parent.parent / "install"
LIB = "/usr/local/lib/switcher"


# --- точки входа ---

def test_inputd_entry_calls_main(monkeypatch):
    from switcher.linux import inputd
    calls = []
    monkeypatch.setattr(inputd, "main", lambda: calls.append(True))
    runpy.run_path(str(INSTALL / "switcher_inputd.py"), run_name="__main__")
    assert calls == [True]


def test_daemon_entry_passes_fd(monkeypatch):
    from switcher.linux import daemon
    calls = []
    monkeypatch.setattr(daemon, "main", lambda fd: calls.append(fd))
    monkeypatch.setattr(sys, "argv", ["switcher_daemon.py", "--fd", "7"])
    runpy.run_path(str(INSTALL / "switcher_daemon.py"), run_name="__main__")
    assert calls == [7]


@pytest.mark.parametrize("name", ["switcher_inputd.py", "switcher_daemon.py"])
def test_entry_adds_own_dir_to_path(name):
    """`python3 -I` не добавляет каталог скрипта в sys.path — точка входа делает это сама."""
    text = (INSTALL / name).read_text()
    assert "sys.path.insert(0" in text


# --- unit ---

def test_unit_file():
    text = (INSTALL / "switcher-inputd.service").read_text()
    assert f"ExecStart=/usr/bin/python3 -I {LIB}/switcher_inputd.py\n" in text
    assert "LimitCORE=0" in text
    assert "Restart=on-failure" in text
    assert "WantedBy=multi-user.target" in text
    assert not re.search(r"^\s*User=", text, re.M)
    assert "ProtectHome" not in text and "PrivateTmp" not in text


def test_toggle_desktop():
    text = (INSTALL / "net.local.switcher-toggle.desktop").read_text()
    assert ("Exec=busctl --user call net.local.Switcher /net/local/Switcher "
            "net.local.Switcher ToggleAuto\n") in text
    assert "X-KDE-GlobalAccel-CommandShortcut=true" in text
    assert "NoDisplay=true" in text


# --- Makefile (только dry run) ---

needs_make = pytest.mark.skipif(shutil.which("make") is None, reason="нет make")


def dry_run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["make", "-n", "-C", str(INSTALL), *args],
                          capture_output=True, text=True)


@needs_make
def test_make_install_dry_run():
    out = dry_run("install", "USER_NAME=someone")
    assert out.returncode == 0, out.stderr
    lines = out.stdout.splitlines()
    copies = [l for l in lines if l.startswith("install ") and f" {LIB}" in l]
    assert copies
    for line in copies:
        assert "-o root -g root" in line
        assert ("-d" in line.split() and "-m 755" in line) or "-m 644" in line
    joined = "\n".join(copies)
    assert "__pycache__" not in joined and ".pyc" not in joined
    assert "tests" not in joined
    for target in ("switcher/core/engine.py", "convert_layout.py",
                   "switcher_inputd.py", "switcher_daemon.py"):
        assert f"{LIB}/{target}" in joined
    conf = [l for l in lines if l.endswith("/etc/switcher/inputd.conf")]
    assert len(conf) == 1 and "/someone/" in conf[0] and "-m 644" in conf[0]
    assert "systemctl enable --now switcher-inputd" in out.stdout


@needs_make
@pytest.mark.parametrize("user", ["root", ""])
def test_make_install_refuses_root_or_empty(user):
    out = subprocess.run(["make", "-n", "-C", str(INSTALL), "install", f"USER_NAME={user}"],
                         capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
    assert out.returncode != 0
    assert "systemctl" not in out.stdout
