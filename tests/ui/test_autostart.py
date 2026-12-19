import configparser
from pathlib import Path

import pytest

from switcher.ui.linux.autostart import AUTOSTART_ID, is_enabled, set_enabled

INSTALLED = Path(__file__).resolve().parents[2] / "install" / f"{AUTOSTART_ID}.desktop"

EXEC = "/usr/bin/python3 -I /usr/local/lib/switcher/switcher_tray.py"


def _file(home):
    return home / ".config/autostart" / f"{AUTOSTART_ID}.desktop"


def test_id_matches_installed_desktop_name():
    assert AUTOSTART_ID == "net.local.switcher-tray"


def test_id_matches_window_desktop_name():
    """По имени .desktop Plasma находит значок окна, поэтому имена обязаны совпадать."""
    pytest.importorskip("PyQt6.QtWidgets")
    from switcher.ui.app import DESKTOP_ID

    assert DESKTOP_ID == AUTOSTART_ID


def test_enable_creates_desktop_file(tmp_path):
    assert not is_enabled(tmp_path)
    set_enabled(True, tmp_path, EXEC)
    text = _file(tmp_path).read_text(encoding="utf-8")
    assert "[Desktop Entry]" in text
    assert "Type=Application" in text
    assert f"Exec={EXEC}\n" in text
    assert is_enabled(tmp_path)


def test_disable_removes_file(tmp_path):
    set_enabled(True, tmp_path, EXEC)
    set_enabled(False, tmp_path, EXEC)
    assert not _file(tmp_path).exists()
    assert not is_enabled(tmp_path)
    set_enabled(False, tmp_path, EXEC)  # повторно — без ошибки


def test_hidden_entry_is_disabled(tmp_path):
    path = _file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("[Desktop Entry]\nType=Application\nExec=x\nHidden=true\n", encoding="utf-8")
    assert not is_enabled(tmp_path)
    set_enabled(True, tmp_path, EXEC)
    assert is_enabled(tmp_path)


def _keys(text):
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read_string(text)
    return {section: dict(parser[section]) for section in parser.sections()}


def test_written_file_matches_installed_one(tmp_path):
    """Трей и user-setup.sh пишут один и тот же файл автозапуска (M2)."""
    set_enabled(True, tmp_path, EXEC)
    assert _keys(_file(tmp_path).read_text(encoding="utf-8")) == _keys(
        INSTALLED.read_text(encoding="utf-8"))


def test_xdg_config_home_is_respected(tmp_path, monkeypatch):
    config = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    set_enabled(True, tmp_path, EXEC)
    assert (config / "autostart" / f"{AUTOSTART_ID}.desktop").is_file()
    assert not _file(tmp_path).exists()
    assert is_enabled(tmp_path)
    set_enabled(False, tmp_path, EXEC)
    assert not (config / "autostart" / f"{AUTOSTART_ID}.desktop").exists()


def test_relative_xdg_config_home_is_ignored(tmp_path, monkeypatch):
    """По XDG относительный путь недействителен и игнорируется: не писать относительно cwd."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", "rel")
    set_enabled(True, tmp_path, EXEC)
    assert _file(tmp_path).is_file()
    assert not (tmp_path / "rel").exists()


def test_desktop_file_name(tmp_path):
    set_enabled(True, tmp_path, EXEC)
    assert "Name=MSwitcher\n" in _file(tmp_path).read_text(encoding="utf-8")


def test_desktop_file_icon(tmp_path):
    set_enabled(True, tmp_path, EXEC)
    assert "Icon=mswitcher\n" in _file(tmp_path).read_text(encoding="utf-8")
