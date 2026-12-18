from switcher.ui.autostart import AUTOSTART_ID, is_enabled, set_enabled

EXEC = "/usr/bin/python3 -I /usr/local/lib/switcher/switcher_tray.py"


def _file(home):
    return home / ".config/autostart" / f"{AUTOSTART_ID}.desktop"


def test_id_matches_installed_desktop_name():
    assert AUTOSTART_ID == "net.local.switcher-tray"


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
