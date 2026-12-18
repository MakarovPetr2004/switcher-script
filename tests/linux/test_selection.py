import subprocess

import pytest

from switcher.linux.selection import ClipboardSelection

COPY = ("combo", "ControlLeft", "KeyC")
PASTE = ("combo", "ControlLeft", "KeyV")


class FakeDesktop:
    """Буфер обмена в памяти; Ctrl+C кладёт в него `selected`, если выделение есть."""

    def __init__(self, clipboard: bytes, selected: bytes | None, fail_on=None,
                 sensitive=True):
        self.sensitive = sensitive  # wl-copy знает --sensitive
        self.clipboard = clipboard
        self.selected = selected
        self.fail_on = fail_on
        self.calls = []
        self.timeouts = []
        self.pasted = []

    def combo(self, *codes):
        """Эмиттер: сочетания клавиш."""
        self.calls.append(("combo", *codes))
        if self.fail_on == self.calls[-1]:
            raise RuntimeError("ydotoold: ConnectionRefusedError")
        if self.calls[-1] == COPY and self.selected is not None:
            self.clipboard = self.selected
        elif self.calls[-1] == PASTE:
            self.pasted.append(self.clipboard)

    def run(self, argv, **kwargs):
        self.calls.append(argv)
        self.timeouts.append(kwargs.get("timeout"))
        if self.fail_on == argv:
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
        stdout = b""
        if argv == ["wl-copy", "--help"]:
            stdout = b"  -o, --paste-once\n" + (b"  --sensitive  Hint\n" if self.sensitive else b"")
        elif argv[0] == "wl-paste":
            stdout = self.clipboard
        elif argv == ["wl-copy", "--clear"]:
            self.clipboard = b""
        elif argv[0] == "wl-copy":
            self.clipboard = kwargs["input"]
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr=b"")


def selection(desktop):
    return ClipboardSelection(desktop, run=desktop.run, sleep=lambda s: None)


def test_no_selection_marker_unchanged_returns_none_and_restores():
    desktop = FakeDesktop(b"user data", selected=None)
    assert selection(desktop).convert_if_selected() is None
    assert desktop.clipboard == b"user data"
    assert desktop.pasted == []
    assert COPY in desktop.calls


def test_marker_is_unique_per_call():
    desktop = FakeDesktop(b"x", selected=None)
    markers = []
    orig = desktop.run

    def run(argv, **kwargs):
        if argv[0] == "wl-copy" and kwargs.get("input", b"x") != b"x":
            markers.append(kwargs["input"])
        return orig(argv, **kwargs)

    sel = ClipboardSelection(desktop, run=run, sleep=lambda s: None)
    sel.convert_if_selected()
    sel.convert_if_selected()
    assert len(markers) == 2 and markers[0] != markers[1]


def test_selection_converted_pasted_and_clipboard_restored():
    desktop = FakeDesktop(b"user data", selected=b"ghbdtn")
    assert selection(desktop).convert_if_selected() == "ru"
    assert desktop.pasted == ["привет".encode()]
    assert desktop.clipboard == b"user data"


def test_latin_result_language():
    desktop = FakeDesktop(b"user data", selected="руддщ".encode())
    assert selection(desktop).convert_if_selected() == "us"
    assert desktop.pasted == [b"hello"]


def test_binary_clipboard_restored_bytewise():
    png = b"\x89PNG\r\n\x1a\n"
    desktop = FakeDesktop(png, selected=b"ghbdtn")
    selection(desktop).convert_if_selected()
    assert desktop.clipboard == png


def test_empty_clipboard_is_cleared_not_left_with_marker():
    desktop = FakeDesktop(b"", selected=None)
    assert selection(desktop).convert_if_selected() is None
    assert desktop.clipboard == b""
    assert desktop.calls[-1] == ["wl-copy", "--clear"]


def test_non_text_selection_returns_none_and_restores():
    desktop = FakeDesktop(b"user data", selected=b"\xff\xfe\x00")
    assert selection(desktop).convert_if_selected() is None
    assert desktop.clipboard == b"user data"
    assert desktop.pasted == []


def test_clipboard_restored_when_paste_fails():
    desktop = FakeDesktop(b"user data", selected=b"ghbdtn", fail_on=PASTE)
    with pytest.raises(RuntimeError):
        selection(desktop).convert_if_selected()
    assert desktop.clipboard == b"user data"


def test_clipboard_restored_when_copy_fails():
    desktop = FakeDesktop(b"user data", selected=b"ghbdtn", fail_on=COPY)
    with pytest.raises(RuntimeError):
        selection(desktop).convert_if_selected()
    assert desktop.clipboard == b"user data"


def test_waits_after_copy():
    desktop = FakeDesktop(b"x", selected=None)
    sleeps = []
    ClipboardSelection(desktop, run=desktop.run, sleep=sleeps.append).convert_if_selected()
    assert 0.15 in sleeps


def marker_writes(desktop):
    return [argv for argv in desktop.calls
            if isinstance(argv, list) and argv[0] == "wl-copy" and argv[-1] != "--help"]


def test_marker_is_sensitive_when_wl_copy_supports_it():
    desktop = FakeDesktop(b"user data", selected=None)
    selection(desktop).convert_if_selected()
    writes = marker_writes(desktop)
    assert writes[0] == ["wl-copy", "--sensitive"]  # маркер не попадает в историю Klipper
    assert writes[-1] == ["wl-copy"]  # буфер человека возвращается как обычно


def test_marker_plain_when_flag_unsupported():
    desktop = FakeDesktop(b"user data", selected=None, sensitive=False)
    selection(desktop).convert_if_selected()
    assert marker_writes(desktop)[0] == ["wl-copy"]


def test_flag_support_checked_once():
    desktop = FakeDesktop(b"x", selected=None)
    sel = selection(desktop)
    sel.convert_if_selected()
    sel.convert_if_selected()
    assert desktop.calls.count(["wl-copy", "--help"]) == 1


def test_every_clipboard_call_has_timeout():
    desktop = FakeDesktop(b"user data", selected=b"ghbdtn")
    selection(desktop).convert_if_selected()
    desktop2 = FakeDesktop(b"", selected=None)
    selection(desktop2).convert_if_selected()
    assert set(desktop.timeouts) | set(desktop2.timeouts) == {2}


def test_clipboard_timeout_is_error_and_restores():
    desktop = FakeDesktop(b"user data", selected=b"ghbdtn", fail_on=["wl-paste", "--no-newline"])
    with pytest.raises(subprocess.TimeoutExpired):
        selection(desktop).convert_if_selected()
    assert desktop.pasted == []
