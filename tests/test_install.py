"""Файлы установки: точки входа, unit, dry-run Makefile."""

import json
import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

INSTALL = Path(__file__).resolve().parent.parent / "install"
LIB = "/usr/local/lib/switcher"

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="установка и D-Bus есть только на Linux")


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


def test_tray_entry_calls_ui_main(monkeypatch):
    pytest.importorskip("PyQt6")
    from switcher.ui import app
    monkeypatch.setattr(app, "main", lambda: 0)
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(INSTALL / "switcher_tray.py"), run_name="__main__")
    assert exit_info.value.code == 0


@pytest.mark.parametrize("name", ["switcher_inputd.py", "switcher_daemon.py",
                                  "switcher_tray.py"])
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


def test_toggle_desktop_removed():
    """Ctrl+Pause больше нет: вкл/выкл — из трея."""
    assert not (INSTALL / "net.local.switcher-toggle.desktop").exists()


def test_tray_desktop_matches_app():
    pytest.importorskip("PyQt6")
    from switcher.ui.linux.autostart import AUTOSTART_ID
    from switcher.ui.app import EXEC_LINE
    path = INSTALL / f"{AUTOSTART_ID}.desktop"
    lines = path.read_text().splitlines()
    assert lines[0] == "[Desktop Entry]"
    assert f"Exec={EXEC_LINE}" in lines
    assert "Exec=/usr/bin/python3 -I /usr/local/lib/switcher/switcher_tray.py" in lines
    assert "Icon=mswitcher" in lines
    assert "Name=MSwitcher" in lines
    assert "Type=Application" in lines
    assert "X-KDE-autostart-after=panel" in lines


def test_visible_names():
    assert "Description=MSwitcher:" in (INSTALL / "switcher-inputd.service").read_text()
    meta = json.loads((INSTALL.parent / "kwin/switcher-activewindow/metadata.json").read_text())
    assert meta["KPlugin"]["Name"] == "MSwitcher: active window"
    assert meta["KPlugin"]["Id"] == "switcher-activewindow"
    assert meta["KPlugin"]["Version"] == "0.4"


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
                   "switcher_inputd.py", "switcher_daemon.py", "switcher_tray.py"):
        assert f"{LIB}/{target}" in joined
    # Каждый модуль пакета, включая switcher/ui и switcher/ui/linux, — в установке.
    pkg = INSTALL.parent / "switcher"
    modules = sorted(p.relative_to(INSTALL.parent).as_posix() for p in pkg.rglob("*.py")
                     if "__pycache__" not in p.parts)
    assert "switcher/ui/app.py" in modules and "switcher/ui/linux/dbus_control.py" in modules
    for module in modules:
        assert f"{LIB}/{module}" in joined, module
    assert f"{LIB}/switcher/ui/assets/mswitcher.svg" in joined
    pacman = [l for l in lines if l.startswith("pacman -S")]
    assert len(pacman) == 1 and "python-pyqt6" in pacman[0].split()
    # иконка окна — SVG: без модуля qt6-svg вне Plasma она пустая
    assert "qt6-svg" in pacman[0].split()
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


# --- user-setup.sh и правка опций kxkbrc ---

def test_user_setup_syntax():
    out = subprocess.run(["bash", "-n", str(INSTALL / "user-setup.sh")],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_user_setup_calls_kxkb_options_and_reload():
    text = (INSTALL / "user-setup.sh").read_text()
    assert "kxkb_options.py" in text
    assert "grp:caps_toggle" in text
    assert "org.kde.keyboard.reloadConfig" in text
    assert "перезайдите в сессию" in text
    assert 'TRAY_ID="net.local.switcher-tray"' in text


def _run_edit_caps_option(tmp_path: Path, action: str, options: str) -> list[str]:
    """edit_caps_option из user-setup.sh с заглушками kreadconfig6/kwriteconfig6/dbus-send;
    возвращает строки аргументов kwriteconfig6. Сам скрипт целиком не запускается."""
    text = (INSTALL / "user-setup.sh").read_text()
    body = re.search(r"^edit_caps_option\(\) \{\n.*?^\}\n", text, re.S | re.M).group(0)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "kwrite.log"
    stubs = {
        "kreadconfig6": f'printf %s "{options}"',
        "kwriteconfig6": f'printf "%s\\n" "$*" >> "{log}"',
        "dbus-send": "true",
    }
    for name, code in stubs.items():
        stub = bin_dir / name
        stub.write_text(f"#!/bin/bash\n{code}\n")
        stub.chmod(0o755)
    script = (f'set -euo pipefail\nHERE="{INSTALL}"\nCAPS_OPTION="grp:caps_toggle"\n'
              f"{body}edit_caps_option {action}\n")
    subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=5,
                   check=True, env={"PATH": f"{bin_dir}:/usr/bin:/bin"})
    return log.read_text().splitlines() if log.exists() else []


@pytest.mark.parametrize("action, options, expected", [
    ("remove", "grp:caps_toggle,compose:ralt", "compose:ralt"),
    ("add", "compose:ralt", "compose:ralt,grp:caps_toggle"),
])
def test_edit_caps_option_notifies_kwin(tmp_path, action, options, expected):
    """KWin 6.8 перечитывает kxkbrc по уведомлению KConfig (--notify), сигнал
    org.kde.keyboard.reloadConfig он игнорирует: без --notify Caps Lock до перезахода
    продолжал менять раскладку."""
    writes = _run_edit_caps_option(tmp_path, action, options)
    assert len(writes) == 1
    assert "--notify" in writes[0].split()
    assert writes[0].split()[-1] == expected


def test_edit_caps_option_skips_unchanged(tmp_path):
    assert _run_edit_caps_option(tmp_path, "remove", "compose:ralt") == []


def _tray_pattern() -> str:
    """TRAY_PATTERN из user-setup.sh: только строки присваивания, сам скрипт не запускается."""
    lines = [line for line in (INSTALL / "user-setup.sh").read_text().splitlines()
             if re.match(r"(TRAY_SCRIPT|TRAY_PYTHON|TRAY_PATTERN)=", line)]
    out = subprocess.run(["bash", "-c", "\n".join(lines) + '\nprintf %s "$TRAY_PATTERN"'],
                         capture_output=True, text=True, timeout=2, check=True)
    return out.stdout


def test_tray_pattern_is_anchored():
    """pgrep/pkill -f не задевают less/редактор с тем же путём (M3)."""
    pattern = re.compile(_tray_pattern())  # для этого шаблона ERE pgrep и re совпадают
    tray = "/usr/bin/python3 -I /usr/local/lib/switcher/switcher_tray.py"
    assert pattern.search(tray)
    for other in (f"less {tray.split()[-1]}", f"vim {tray.split()[-1]}", f"{tray}.bak",
                  "/usr/bin/python3 -I /usr/local/lib/switcher/switcher_trayXpy",
                  f"sh -c {tray}"):
        assert not pattern.search(other), other


def test_tray_processes_found_only_by_pattern():
    text = (INSTALL / "user-setup.sh").read_text()
    calls = [line for line in text.splitlines()
             if re.search(r"\bp(grep|kill)\b", line) and not line.lstrip().startswith("#")]
    assert calls
    for line in calls:
        assert '-f "$TRAY_PATTERN"' in line, line


def _function(text: str, name: str) -> str:
    match = re.search(rf"^{name}\(\) {{\n(.*?)^}}", text, re.S | re.M)
    assert match, name
    return match.group(1)


def test_install_restarts_running_tray():
    """После make install трей перезапускается на новом коде (M4)."""
    text = (INSTALL / "user-setup.sh").read_text()
    kill = _function(text, "kill_tray")
    assert "pkill" in kill and "sleep" in kill  # ждёт выхода, с ограничением
    start = _function(text, "start_tray")
    assert "kill_tray" in start
    assert start.index("kill_tray") < start.index("setsid")


def _run_icon_function(tmp_path: Path, *calls: str) -> list[int]:
    """install_icon/remove_icon из user-setup.sh с DATA_HOME во временном каталоге."""
    text = (INSTALL / "user-setup.sh").read_text()
    bodies = "".join(re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.S | re.M).group(0)
                     for name in ("install_icon", "remove_icon"))
    codes = []
    for call in calls:
        script = (f'set -euo pipefail\nREPO="{INSTALL.parent}"\nDATA_HOME="{tmp_path}"\n'
                  + re.search(r"^ICON_SRC=.*\n", text, re.M).group(0)
                  + re.search(r"^ICON_DST=.*\n", text, re.M).group(0)
                  + f"{bodies}{call}\n")
        codes.append(subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                    timeout=5, env={"PATH": "/usr/bin:/bin"}).returncode)
    return codes


def test_user_setup_installs_and_removes_icon(tmp_path):
    source = INSTALL.parent / "switcher/ui/assets/mswitcher.svg"
    target = tmp_path / "icons/hicolor/scalable/apps/mswitcher.svg"
    assert _run_icon_function(tmp_path, "install_icon") == [0]
    assert target.read_bytes() == source.read_bytes()
    assert _run_icon_function(tmp_path, "remove_icon", "remove_icon") == [0, 0]
    assert not target.exists()


def test_user_setup_icon_order():
    text = (INSTALL / "user-setup.sh").read_text()
    install = _function(text, "install_all")
    assert install.index("install_icon") < install.index("start_tray")
    uninstall = _function(text, "uninstall_all")
    assert uninstall.index("stop_tray") < uninstall.index("remove_icon")


def _kxkb():
    sys.path.insert(0, str(INSTALL))
    try:
        import kxkb_options
    finally:
        sys.path.remove(str(INSTALL))
    return kxkb_options


@pytest.mark.parametrize("options, expected", [
    ("grp:caps_toggle", ""),
    ("grp:caps_toggle,compose:ralt", "compose:ralt"),
    ("terminate:ctrl_alt_bksp,grp:caps_toggle,compose:ralt",
     "terminate:ctrl_alt_bksp,compose:ralt"),
    ("compose:ralt,grp_led:caps", "compose:ralt,grp_led:caps"),
    ("", ""),
    (" grp:caps_toggle , compose:ralt ", "compose:ralt"),
    ("grp:caps_toggle,grp:caps_toggle,ctrl:nocaps", "ctrl:nocaps"),
])
def test_remove_option(options, expected):
    kxkb = _kxkb()
    assert kxkb.remove_option(options, "grp:caps_toggle") == expected
    assert kxkb.remove_option(expected, "grp:caps_toggle") == expected  # идемпотентно


@pytest.mark.parametrize("options, expected", [
    ("", "grp:caps_toggle"),
    ("compose:ralt", "compose:ralt,grp:caps_toggle"),
    ("compose:ralt,grp:caps_toggle,ctrl:x", "compose:ralt,grp:caps_toggle,ctrl:x"),
])
def test_add_option(options, expected):
    kxkb = _kxkb()
    assert kxkb.add_option(options, "grp:caps_toggle") == expected
    assert kxkb.add_option(expected, "grp:caps_toggle") == expected


def test_remove_does_not_match_prefix():
    kxkb = _kxkb()
    assert kxkb.remove_option("grp:caps_toggle_x", "grp:caps_toggle") == "grp:caps_toggle_x"


@pytest.mark.parametrize("args, expected", [
    (["remove", "grp:caps_toggle", "a:b,grp:caps_toggle,c:d"], "a:b,c:d\n"),
    (["add", "grp:caps_toggle", "a:b"], "a:b,grp:caps_toggle\n"),
    (["remove", "grp:caps_toggle", ""], "\n"),
])
def test_kxkb_cli(args, expected):
    out = subprocess.run([sys.executable, "-I", str(INSTALL / "kxkb_options.py"), *args],
                         capture_output=True, text=True, timeout=2)
    assert out.returncode == 0, out.stderr
    assert out.stdout == expected


def test_kxkb_cli_bad_usage():
    out = subprocess.run([sys.executable, "-I", str(INSTALL / "kxkb_options.py"), "drop", "x", ""],
                         capture_output=True, text=True, timeout=2)
    assert out.returncode == 2
