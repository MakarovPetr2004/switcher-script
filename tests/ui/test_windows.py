import gc
import os
import subprocess
import sys
import tempfile
import tomllib
import weakref
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QLockFile, Qt, QTimer  # noqa: E402
from PyQt6.QtGui import QColor, QIcon, QPixmap  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QInputDialog, QMessageBox  # noqa: E402

import switcher  # noqa: E402
from switcher.core.program_exceptions import ProgramExceptions  # noqa: E402
from switcher.core.store import ExceptionStore  # noqa: E402
from switcher.ui import app as tray_app  # noqa: E402
from switcher.ui.app import setup_app  # noqa: E402
from switcher.ui.app_picker import AppPicker  # noqa: E402
from switcher.ui.control import State  # noqa: E402
from switcher.ui.exceptions_window import ExceptionsWindow  # noqa: E402
from switcher.ui.icon import render_icon  # noqa: E402
from switcher.ui.linux.autostart import DesktopAutostart, is_enabled  # noqa: E402
from switcher.ui.linux.catalog import AppEntry, installed_apps  # noqa: E402
from switcher.ui.settings_window import SettingsWindow  # noqa: E402
from switcher.ui.tray import Tray  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXEC = "/usr/bin/python3 -I /usr/local/lib/switcher/switcher_tray.py"


class FakeControl:
    """Control в памяти: без шины."""

    def __init__(self, state=State(available=True, auto=True, single_shift=False, layout="us")):
        self.current = state
        self.calls = []
        self.callbacks = []
        self.windows = []
        self.state_calls = 0

    def state(self):
        self.state_calls += 1
        return self.current

    def set_auto(self, enabled):
        self.calls.append(("set_auto", enabled))

    def set_single_shift(self, enabled):
        self.calls.append(("set_single_shift", enabled))

    def reload_rules(self):
        self.calls.append(("reload_rules",))

    def recent_windows(self):
        return list(self.windows)

    def subscribe(self, callback):
        self.callbacks.append(callback)

    def push(self, state):
        self.current = state
        for callback in self.callbacks:
            callback(state)


def _texts(widget):
    return [widget.item(i).text() for i in range(widget.count())]


def _image(icon):
    return icon.pixmap(22, 22).toImage()


@pytest.fixture
def errors(monkeypatch):
    """Сообщения об ошибках вместо модального QMessageBox."""
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kw: seen.append(args[2]))
    return seen


# --- версия ---

def test_version_matches_pyproject():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert switcher.__version__ == data["project"]["version"]


# --- настройки ---

def test_settings_auto_toggle_calls_set_auto(qapp, tmp_path):
    control = FakeControl()
    window = SettingsWindow(control, DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    window.refresh()
    assert window.auto_box.isChecked()
    window.auto_box.click()
    assert control.calls == [("set_auto", False)]
    window.single_shift_box.click()
    assert control.calls[-1] == ("set_single_shift", True)


def test_settings_follows_subscribe_without_calling_back(qapp, tmp_path):
    control = FakeControl()
    window = SettingsWindow(control, DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    control.push(State(available=True, auto=False, single_shift=True, layout="ru"))
    assert not window.auto_box.isChecked()
    assert window.single_shift_box.isChecked()
    assert control.calls == []


def test_settings_unavailable_disables_toggles(qapp, tmp_path):
    control = FakeControl(State(available=False, auto=False, single_shift=False, layout=""))
    window = SettingsWindow(control, DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    window.show()
    try:
        assert control.state_calls >= 1  # R11: состояние перечитывается при показе
        assert not window.auto_box.isEnabled()
        assert not window.single_shift_box.isEnabled()
        assert not window.down_label.isHidden()
        assert window.down_label.text() == "Служба не работает"
        control.push(State(available=True, auto=True, single_shift=False, layout="us"))
        assert window.auto_box.isEnabled()
        assert window.down_label.isHidden()
    finally:
        window.close()


def test_settings_shows_reason_instead_of_service_down(qapp, tmp_path):
    down = State(available=False, auto=False, single_shift=False, layout="",
                 reason="Нет раскладки «Русская»")
    control = FakeControl(down)
    window = SettingsWindow(control, DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    window.refresh()
    assert window.down_label.text() == "Нет раскладки «Русская»"
    assert not window.down_label.isHidden()
    # причина ушла, а служба всё ещё не работает — прежняя надпись возвращается
    control.push(State(available=False, auto=False, single_shift=False, layout=""))
    assert window.down_label.text() == "Служба не работает"


class FakeAutostart:
    """Autostart в памяти; failing — система отказала."""

    def __init__(self, failing=False):
        self.enabled = False
        self.failing = failing

    def is_enabled(self):
        return self.enabled

    def set_enabled(self, enabled):
        if self.failing:
            raise OSError("отказано")
        self.enabled = enabled


def test_autostart_adapter_is_used_by_window_and_tray(qapp, tmp_path):
    control, autostart = FakeControl(), FakeAutostart()
    window = SettingsWindow(control, autostart, open_exceptions=lambda: None)
    tray = Tray(control, window, window, autostart)
    window.autostart_box.click()
    assert autostart.enabled
    tray.contextMenu().aboutToShow.emit()
    assert tray.autostart_action.isChecked()
    tray.autostart_action.trigger()
    assert not autostart.enabled


def test_autostart_error_is_shown_and_mark_returns(qapp, errors):
    control, autostart = FakeControl(), FakeAutostart(failing=True)
    window = SettingsWindow(control, autostart, open_exceptions=lambda: None)
    tray = Tray(control, window, window, autostart)
    window.autostart_box.click()
    tray.autostart_action.trigger()
    assert len(errors) == 2
    assert not window.autostart_box.isChecked()
    assert not tray.autostart_action.isChecked()


def test_settings_texts_version_and_buttons(qapp, tmp_path):
    opened = []
    window = SettingsWindow(FakeControl(), DesktopAutostart(tmp_path, EXEC),
                            open_exceptions=lambda: opened.append(1))
    assert window.windowTitle() == "MSwitcher"
    assert window.auto_box.text() == "Автопереключение"
    assert window.single_shift_box.text() == "Single Shift"
    assert window.header_label.text() == "MSWITCHER"
    assert window.header_label.objectName() == "header"
    assert window.header_label.height() == 130 or window.header_label.minimumHeight() == 130
    hints = window.hint_label.text()
    assert "<b>Double Shift</b> — исправить слово или выделение" in hints
    assert "<b>Single Shift</b> — поменять раскладку клавиатуры" in hints
    assert window.version_label.text() == f"ВЕРСИЯ {switcher.__version__}"
    assert window.version_label.objectName() == "muted"
    assert window.exceptions_button.text() == "ИСКЛЮЧЕНИЯ"
    assert window.exceptions_button.objectName() == "link"
    assert window.down_label.objectName() == "danger"
    assert window.minimumWidth() == window.maximumWidth() == 720
    window.exceptions_button.click()
    assert opened == [1]


def test_settings_link_takes_focus_only_from_keyboard(qapp, tmp_path):
    """Как у круглых кнопок: у ссылки без рамки фокус от щелчка (или от macOS, где
    первый фокус получают только StrongFocus-виджеты) был бы невидим, а пробел
    открывал бы «Исключения»."""
    opened = []
    window = SettingsWindow(FakeControl(), DesktopAutostart(tmp_path, EXEC),
                            open_exceptions=lambda: opened.append(1))
    window.show()
    window.activateWindow()
    qapp.processEvents()
    try:
        assert window.exceptions_button.focusPolicy() == Qt.FocusPolicy.TabFocus
        QTest.mouseClick(window.exceptions_button, Qt.MouseButton.LeftButton)
        assert opened == [1]
        assert not window.exceptions_button.hasFocus()
    finally:
        window.close()


def test_settings_link_focus_is_visible(qapp, tmp_path):
    setup_app(qapp)  # вид ссылки задают стили приложения
    window = SettingsWindow(FakeControl(), DesktopAutostart(tmp_path, EXEC),
                            open_exceptions=lambda: None)
    window.show()
    window.activateWindow()
    qapp.processEvents()
    try:
        link = window.exceptions_button
        plain = link.grab().toImage()
        link.setFocus(Qt.FocusReason.TabFocusReason)
        qapp.processEvents()
        assert link.hasFocus()
        assert link.grab().toImage() != plain
    finally:
        window.close()


def test_settings_toggles_are_round(qapp, tmp_path):
    window = SettingsWindow(FakeControl(), DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    assert [type(b).__name__ for b in (window.auto_box, window.single_shift_box,
                                       window.autostart_box)] == ["RoundToggle"] * 3
    assert window.autostart_box.text() == "Автозапуск"


def test_settings_unavailable_click_does_not_call_control(qapp, tmp_path):  # Review Focus 1
    control = FakeControl(State(available=False, auto=False, single_shift=False, layout=""))
    window = SettingsWindow(control, DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    window.show()
    try:
        QTest.mouseClick(window.auto_box, Qt.MouseButton.LeftButton)
        QTest.mouseClick(window.single_shift_box, Qt.MouseButton.LeftButton)
        assert control.calls == []
        assert not window.auto_box.isChecked()
    finally:
        window.close()


def test_settings_first_show_has_no_animation(qapp, tmp_path):  # Review Focus 3
    window = SettingsWindow(FakeControl(), DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    window.show()
    try:
        assert window.auto_box.isChecked() and window.auto_box.progress() == 1.0
    finally:
        window.close()


def test_settings_autostart_checkbox(qapp, tmp_path):
    window = SettingsWindow(FakeControl(), DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    window.refresh()
    assert not window.autostart_box.isChecked()
    window.autostart_box.click()
    assert is_enabled(tmp_path)
    window.autostart_box.click()
    assert not is_enabled(tmp_path)


# --- исключения ---

def _exceptions_window(tmp_path, control=None, apps=()):
    programs = ProgramExceptions(tmp_path / "apps.toml")
    words = ExceptionStore(tmp_path / "exceptions.txt")
    window = ExceptionsWindow(control or FakeControl(), programs, words, apps=lambda: list(apps))
    window.refresh()
    return window, programs, words


def _select(widget, text):
    items = widget.findItems(text, Qt.MatchFlag.MatchExactly)
    assert items, (text, _texts(widget))
    widget.setCurrentItem(items[0])


def test_exceptions_tabs_and_captions(qapp, tmp_path):
    window, _, _ = _exceptions_window(tmp_path)
    tabs = window.tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Для слов", "В программах"]
    assert [b.text() for b in window.segments.buttons] == ["Для слов", "В программах"]
    assert window.tabs.tabBar().isHidden()
    assert window.title_label.text() == "Правила автопереключения"
    assert window.title_label.objectName() == "title"
    assert window.words_caption.text() == "MSwitcher не будет исправлять эти слова"
    assert window.programs_caption.text() == "Здесь автоисправление выключено"
    assert window.words_caption.objectName() == window.programs_caption.objectName() == "muted"
    assert window.error_label.objectName() == "danger"
    assert window.words_list.alternatingRowColors() and window.programs_list.alternatingRowColors()
    off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert window.programs_list.horizontalScrollBarPolicy() == off
    assert window.words_plus.parent().objectName() == "plusMinus"
    assert window.words_minus.parent() is window.words_plus.parent()


def test_segments_switch_tabs(qapp, tmp_path):
    window, _, _ = _exceptions_window(tmp_path)
    window.segments.buttons[1].click()
    assert window.tabs.currentIndex() == 1
    window.segments.buttons[0].click()
    assert window.tabs.currentIndex() == 0


def test_keyboard_tab_switch_keeps_segments_in_sync(qapp, tmp_path):
    """Ctrl+Tab у QTabWidget работает и со скрытой полосой: сегменты должны следовать."""
    window, _, _ = _exceptions_window(tmp_path)
    window.show()
    try:
        window.words_list.setFocus()
        QTest.keyClick(window.words_list, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
        assert window.tabs.currentIndex() == 1
        assert window.segments.currentIndex() == 1
        window.segments.buttons[0].click()
        assert window.tabs.currentIndex() == 0
    finally:
        window.close()


def test_exceptions_show_words_and_programs(qapp, tmp_path):
    (tmp_path / "exceptions.txt").write_text("привет\nhello\n", encoding="utf-8")
    (tmp_path / "apps.toml").write_text('[apps]\n"org.gnome.gedit" = "manual"\n', encoding="utf-8")
    konsole = AppEntry("Konsole", "utilities-terminal", "org.kde.konsole", True)
    window, _, _ = _exceptions_window(tmp_path, apps=[konsole])
    assert _texts(window.words_list) == ["hello", "привет"]
    programs = _texts(window.programs_list)
    assert "Konsole (по умолчанию)" in programs  # имя из каталога
    assert "org.gnome.gedit" in programs  # нет в каталоге — класс, без пометки
    assert "steam_app_* (по умолчанию)" in programs


def test_minus_removes_selected_word_from_file(qapp, tmp_path):
    (tmp_path / "exceptions.txt").write_text("hello\nworld\n", encoding="utf-8")
    window, _, words = _exceptions_window(tmp_path)
    _select(window.words_list, "hello")
    window.words_minus.click()
    assert words.words() == ["world"]
    assert _texts(window.words_list) == ["world"]


def test_plus_adds_word_from_dialog(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kw: ("Слово", True))
    window, _, words = _exceptions_window(tmp_path)
    window.words_plus.click()
    assert words.words() == ["слово"]
    assert _texts(window.words_list) == ["слово"]


def test_plus_word_error_is_shown_not_raised(qapp, tmp_path, monkeypatch, errors):
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kw: ("два слова", True))
    window, _, words = _exceptions_window(tmp_path)
    window.words_plus.click()
    assert words.words() == []
    assert len(errors) == 1


def test_minus_word_unreadable_file_is_shown(qapp, tmp_path, errors):
    path = tmp_path / "exceptions.txt"
    path.write_text("hello\n", encoding="utf-8")
    window, _, _ = _exceptions_window(tmp_path)
    path.write_bytes(b"\xff\xfe\n")  # не UTF-8 — ValueError
    _select(window.words_list, "hello")
    window.words_minus.click()
    assert len(errors) == 1
    assert path.read_bytes() == b"\xff\xfe\n"


def _select_many(widget, *texts):
    """Щелчок, а дальше щелчки с Ctrl (на Mac Qt так называет Cmd)."""
    modifier = Qt.KeyboardModifier.NoModifier
    for text in texts:
        [item] = widget.findItems(text, Qt.MatchFlag.MatchExactly)
        widget.scrollToItem(item)
        QTest.mouseClick(widget.viewport(), Qt.MouseButton.LeftButton, modifier,
                         widget.visualItemRect(item).center())
        modifier = Qt.KeyboardModifier.ControlModifier


def test_minus_removes_all_selected_words(qapp, tmp_path, monkeypatch):
    (tmp_path / "exceptions.txt").write_text("a\nb\nc\nd\n", encoding="utf-8")
    window, _, words = _exceptions_window(tmp_path)
    writes = []
    save = words._save
    monkeypatch.setattr(words, "_save", lambda rest: writes.append(rest) or save(rest))
    window.show()
    try:
        _select_many(window.words_list, "a", "c")
        window.words_minus.click()
        assert words.words() == _texts(window.words_list) == ["b", "d"]
        assert len(writes) == 1
    finally:
        window.close()


def test_shift_click_selects_range(qapp, tmp_path):
    (tmp_path / "exceptions.txt").write_text("a\nb\nc\nd\n", encoding="utf-8")
    window, _, words = _exceptions_window(tmp_path)
    window.show()
    try:
        _select_many(window.words_list, "b")
        [last] = window.words_list.findItems("d", Qt.MatchFlag.MatchExactly)
        QTest.mouseClick(window.words_list.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.ShiftModifier,
                         window.words_list.visualItemRect(last).center())
        window.words_minus.click()
        assert words.words() == ["a"]
    finally:
        window.close()


def test_minus_removes_all_selected_programs_and_reloads_once(qapp, tmp_path):
    (tmp_path / "apps.toml").write_text('[apps]\n"foot" = "terminal"\n', encoding="utf-8")
    control = FakeControl()
    window, programs, _ = _exceptions_window(tmp_path, control)
    window.tabs.setCurrentIndex(1)
    window.show()
    try:
        _select_many(window.programs_list, "foot", "steam (по умолчанию)",
                     "steam_app_* (по умолчанию)")
        window.programs_minus.click()
        left = [program.app_class for program in programs.list()]
        assert not {"foot", "steam", "steam_app_*"} & set(left) and "code" in left
        assert control.calls == [("reload_rules",)]
    finally:
        window.close()


def test_minus_without_selection_does_nothing(qapp, tmp_path):
    (tmp_path / "exceptions.txt").write_text("a\n", encoding="utf-8")
    control = FakeControl()
    window, _, words = _exceptions_window(tmp_path, control)
    window.words_minus.click()
    window.programs_minus.click()
    assert words.words() == ["a"]
    assert control.calls == [] and not (tmp_path / "apps.toml").exists()


def test_remove_builtin_program_writes_auto_and_reloads(qapp, tmp_path):
    control = FakeControl()
    window, programs, _ = _exceptions_window(tmp_path, control)
    _select(window.programs_list, "steam (по умолчанию)")
    window.programs_minus.click()
    assert "steam" not in [p.app_class for p in programs.list()]
    assert control.calls == [("reload_rules",)]
    assert "steam (по умолчанию)" not in _texts(window.programs_list)


def test_add_program_from_picker_and_reload(qapp, tmp_path, monkeypatch):
    control = FakeControl()
    window, programs, _ = _exceptions_window(tmp_path, control)
    monkeypatch.setattr(window, "_pick_program", lambda: ("foot", True))
    window.programs_plus.click()
    assert ("foot", "terminal") in [(p.app_class, p.mode.value) for p in programs.list()]
    assert control.calls == [("reload_rules",)]
    assert "foot" in _texts(window.programs_list)


def test_program_edit_error_is_shown_without_reload(qapp, tmp_path, monkeypatch, errors):
    control = FakeControl()
    window, _, _ = _exceptions_window(tmp_path, control)
    # файл испорчен после открытия окна: список ещё виден, записать без потерь нельзя
    (tmp_path / "apps.toml").write_text("version = 1\n", encoding="utf-8")
    monkeypatch.setattr(window, "_pick_program", lambda: ("foot", False))
    window.programs_plus.click()
    _select(window.programs_list, "steam (по умолчанию)")
    window.programs_minus.click()
    assert len(errors) == 2
    assert control.calls == []
    assert (tmp_path / "apps.toml").read_text(encoding="utf-8") == "version = 1\n"


# --- выбор программы ---

def _desktop(directory, name, body):
    (directory / f"{name}.desktop").write_text(
        "[Desktop Entry]\nType=Application\n" + body, encoding="utf-8")


def test_app_picker_hides_excluded_and_detects_terminal(qapp, tmp_path):
    _desktop(tmp_path, "foot", "Name=Foot\nCategories=System;TerminalEmulator;\n")
    _desktop(tmp_path, "org.kde.konsole", "Name=Konsole\nCategories=System;TerminalEmulator;\n")
    _desktop(tmp_path, "org.kde.kate", "Name=Kate\nCategories=Utility;\n")
    _desktop(tmp_path, "gedit", "Name=Gedit\nStartupWMClass=org.gnome.gedit\n")
    apps = installed_apps([tmp_path])
    control = FakeControl()
    control.windows = ["org.kde.dolphin", "steam_app_42", "org.kde.kate"]
    excluded = ["org.kde.konsole", "org.gnome.gedit", "steam_app_*"]
    picker = AppPicker(control, apps, excluded)
    texts = _texts(picker.list)
    assert texts == ["Открытые окна", "org.kde.dolphin", "Kate", "Установленные", "Foot"]
    _select(picker.list, "Foot")
    picker.accept()
    assert picker.selected() == ("foot", True)


def test_app_picker_search_and_open_window_class(qapp, tmp_path):
    _desktop(tmp_path, "org.kde.kate", "Name=Kate\nCategories=Utility;\n")
    control = FakeControl()
    control.windows = ["org.kde.Kate"]  # точный класс окна из KWin
    picker = AppPicker(control, installed_apps([tmp_path]), [])
    picker.search.setText("kat")
    visible = [picker.list.item(i).text() for i in range(picker.list.count())
               if not picker.list.item(i).isHidden()]
    assert visible == ["Открытые окна", "Kate"]
    picker.search.setText("zzz")
    assert all(picker.list.item(i).isHidden() for i in range(picker.list.count()))
    picker.search.setText("")
    _select(picker.list, "Kate")
    picker.accept()
    assert picker.selected() == ("org.kde.Kate", False)


def test_app_picker_header_is_not_a_result(qapp):
    control = FakeControl()
    control.windows = ["org.kde.dolphin"]
    picker = AppPicker(control, [], [])
    _select(picker.list, "Открытые окна")
    picker.accept()
    assert picker.selected() is None


def _red_icon(name):
    pixmap = QPixmap(22, 22)
    pixmap.fill(QColor("red"))
    return QIcon(pixmap)


def test_icon_source_is_injected_into_list_and_picker(qapp, tmp_path, monkeypatch):
    """Имя иконки у каждой платформы своё: рисует его переданная функция."""
    (tmp_path / "apps.toml").write_text('[apps]\n"foot" = "terminal"\n', encoding="utf-8")
    names = []

    def icon(name):
        names.append(name)
        return _red_icon(name)

    apps = [AppEntry("Foot", "foot-icon", "foot", True), AppEntry("Kate", "kate-icon", "kate", False)]
    window = ExceptionsWindow(FakeControl(), ProgramExceptions(tmp_path / "apps.toml"),
                              ExceptionStore(tmp_path / "exceptions.txt"), lambda: apps, icon)
    window.refresh()
    assert "foot-icon" in names
    shown = []

    def accept(picker):
        _select(picker.list, "Kate")
        shown.append(_image(picker.list.currentItem().icon()))
        picker.accept()
        return AppPicker.DialogCode.Accepted

    monkeypatch.setattr(AppPicker, "exec", accept)
    assert window._pick_program() == ("kate", False)
    assert "kate-icon" in names
    assert shown == [_image(_red_icon(""))]


# --- трей ---

def _tray(control, tmp_path):
    settings = SettingsWindow(control, DesktopAutostart(tmp_path, EXEC), open_exceptions=lambda: None)
    exceptions, _, _ = _exceptions_window(tmp_path, control)
    return Tray(control, settings, exceptions, DesktopAutostart(tmp_path, EXEC)), settings, exceptions


def test_tray_menu_and_icon_follow_state(qapp, tmp_path):
    control = FakeControl()
    tray, _, _ = _tray(control, tmp_path)
    menu = tray.contextMenu()
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts == ["Настройки", "Исключения", "Автозапуск", "Выйти"]
    assert _image(tray.icon()) == _image(render_icon("us", True, True))
    control.push(State(available=True, auto=False, single_shift=False, layout="ru"))
    assert _image(tray.icon()) == _image(render_icon("ru", False, True))


def test_tray_tooltip_uses_app_name(qapp, tmp_path):
    tray, _, _ = _tray(FakeControl(), tmp_path)
    assert tray.toolTip() == "MSwitcher: Автопереключение включено"


def test_tray_tooltip_when_unavailable(qapp, tmp_path):
    control = FakeControl(State(available=False, auto=False, single_shift=False, layout=""))
    tray, _, _ = _tray(control, tmp_path)
    assert tray.toolTip() == "MSwitcher: Служба не работает"
    control.push(State(available=False, auto=False, single_shift=False, layout="",
                       reason="Нет раскладки «Русская»"))
    assert tray.toolTip() == "MSwitcher: Нет раскладки «Русская»"


def test_tray_menu_rereads_state_and_autostart(qapp, tmp_path):
    control = FakeControl()
    tray, _, _ = _tray(control, tmp_path)
    control.current = State(available=False, auto=False, single_shift=False, layout="")
    before = control.state_calls
    tray.contextMenu().aboutToShow.emit()
    assert control.state_calls == before + 1  # R11
    assert _image(tray.icon()) == _image(render_icon("", False, False))
    autostart = tray.autostart_action
    assert autostart.isCheckable() and not autostart.isChecked()
    autostart.trigger()
    assert is_enabled(tmp_path)


def test_tray_click_opens_settings(qapp, tmp_path):
    tray, settings, _ = _tray(FakeControl(), tmp_path)
    tray.activated.emit(tray.ActivationReason.Trigger)
    try:
        assert settings.isVisible()
    finally:
        settings.close()


def test_tray_click_can_only_open_menu(qapp, tmp_path):
    control, opened = FakeControl(), []
    settings = SettingsWindow(control, FakeAutostart(), open_exceptions=lambda: None)
    tray = Tray(control, settings, settings, FakeAutostart(), click_opens_settings=False,
                open_settings=lambda: opened.append(True))
    tray.activated.emit(tray.ActivationReason.Trigger)
    assert opened == [] and not settings.isVisible()
    tray.contextMenu().actions()[0].trigger()  # «Настройки» открывает то, что решит платформа
    assert opened == [True] and not settings.isVisible()


def test_long_reason_is_wrapped(qapp):
    reason = "Нужны разрешения «Универсальный доступ» и «Мониторинг ввода». " * 4
    control = FakeControl(State(False, False, False, "", reason))
    window = SettingsWindow(control, FakeAutostart(), open_exceptions=lambda: None)
    window.show()
    try:
        label = window.down_label
        assert label.wordWrap() and window.width() == 720
        assert label.height() >= label.heightForWidth(label.width())
    finally:
        window.close()


# --- приложение ---

def test_second_instance_exits_without_tray(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    created = []
    monkeypatch.setattr(tray_app, "Tray", lambda *a, **kw: created.append(a))
    held = QLockFile(str(tmp_path / "switcher-tray.lock"))
    held.setStaleLockTime(0)
    assert held.tryLock(0)
    try:
        assert tray_app.main() == 0
    finally:
        held.unlock()
    assert created == []


def test_run_does_not_build_when_lock_is_busy(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # вернуть после теста
    built = []
    held = QLockFile(str(tmp_path / "switcher-tray.lock"))
    held.setStaleLockTime(0)
    assert held.tryLock(0)
    try:
        assert tray_app.run(built.append) == 0
    finally:
        held.unlock()
    assert built == []


def test_run_keeps_build_result_alive_during_loop(qapp, tmp_path, monkeypatch):
    """Родителя у трея и окон нет: без ссылки их соберёт GC, пока крутится цикл."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # вернуть после теста

    class Built:
        pass

    refs, alive = [], []

    def check():
        gc.collect()
        alive.append(refs[0]() is not None)
        qapp.quit()

    def build(app):
        assert app is qapp
        built = Built()
        refs.append(weakref.ref(built))
        QTimer.singleShot(0, check)
        return built

    assert tray_app.run(build) == 0
    assert alive == [True]
    lock = QLockFile(str(tmp_path / "switcher-tray.lock"))
    assert lock.tryLock(0)  # после цикла lock отпущен
    lock.unlock()


def test_main_builds_linux_tray(qapp, tmp_path, monkeypatch):
    """Сборка для Linux целиком, но с Control в памяти вместо шины."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # вернуть после теста
    monkeypatch.setattr("switcher.ui.linux.dbus_control.DbusControl", FakeControl)
    trays, menus = [], []

    class SpyTray(Tray):
        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            trays.append(weakref.ref(self))
            QTimer.singleShot(0, check)

    def check():
        gc.collect()
        tray = trays[0]()
        if tray is not None:
            menus.append([a.text() for a in tray.contextMenu().actions() if not a.isSeparator()])
            tray.autostart_action.trigger()
        qapp.quit()

    monkeypatch.setattr(tray_app, "Tray", SpyTray)
    assert tray_app.main() == 0
    assert menus == [["Настройки", "Исключения", "Автозапуск", "Выйти"]]
    desktop = tmp_path / ".config/autostart/net.local.switcher-tray.desktop"
    assert f"Exec={EXEC}\n" in desktop.read_text(encoding="utf-8")


def test_linux_tray_adapters_do_not_load_input_or_dbus_fast():
    """Адаптеры main() импортирует внутри: проверка модуля app их уже не видит."""
    code = ("import sys; import switcher.ui.linux.autostart, switcher.ui.linux.catalog, "
            "switcher.ui.linux.dbus_control; "
            "print(sorted(m for m in ('evdev', 'dbus_fast') if m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                         text=True, timeout=10, check=True)
    assert out.stdout.strip() == "[]"


def test_tray_app_does_not_load_input_or_dbus_fast():
    code = ("import sys; import switcher.ui.app; "
            "print(sorted(m for m in ('evdev', 'dbus_fast') if m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                         text=True, timeout=10, check=True)
    assert out.stdout.strip() == "[]"


def test_exceptions_window_shows_with_non_utf8_words_file(qapp, tmp_path):
    (tmp_path / "exceptions.txt").write_bytes(b"\xff\xfe\n")
    window = ExceptionsWindow(FakeControl(), ProgramExceptions(tmp_path / "apps.toml"),
                              ExceptionStore(tmp_path / "exceptions.txt"), apps=list)
    window.show()
    try:
        assert _texts(window.words_list) == []
        assert not window.error_label.isHidden()
        assert "Не удалось прочитать слова" in window.error_label.text()
        assert "steam (по умолчанию)" in _texts(window.programs_list)
    finally:
        window.close()


def test_exceptions_window_shows_error_for_unserializable_apps(qapp, tmp_path):
    """Демон применяет my.game = off; окно не подменяет список встроенными молча (M1)."""
    (tmp_path / "apps.toml").write_text('version = 1\n[apps]\n"my.game" = "off"\n',
                                        encoding="utf-8")
    window, _, _ = _exceptions_window(tmp_path)
    assert not window.error_label.isHidden()
    assert "Не удалось прочитать программы" in window.error_label.text()
    assert _texts(window.programs_list) == []


def test_pick_program_with_unreadable_apps_gets_empty_exclusions(qapp, tmp_path, monkeypatch):
    window, _, _ = _exceptions_window(tmp_path)
    (tmp_path / "apps.toml").write_text("[apps\nне toml", encoding="utf-8")
    seen = []

    class Picker:
        DialogCode = AppPicker.DialogCode

        def __init__(self, control, apps, excluded, parent, icon):
            seen.append(excluded)

        def exec(self):
            return AppPicker.DialogCode.Rejected

    monkeypatch.setattr("switcher.ui.exceptions_window.AppPicker", Picker)
    assert window._pick_program() is None
    assert seen == [[]]


def test_exceptions_window_error_label_hidden_when_files_ok(qapp, tmp_path):
    window, _, _ = _exceptions_window(tmp_path)
    assert window.error_label.isHidden()


def test_excepthook_logs_type_and_stack_without_message(capsys):
    """Как guarded() демона: сообщение исключения может содержать нажатую клавишу (M5)."""
    secret = "".join(["клавиша-", "42"])  # не литералом: строка raise попадает в стек
    try:
        raise KeyError(secret)
    except KeyError as exc:
        tray_app._log_exception(type(exc), exc, exc.__traceback__)
    err = capsys.readouterr().err
    assert "KeyError" in err
    assert "test_windows.py" in err  # стек есть
    assert secret not in err


class _Stop(Exception):
    pass


class _NoApp:
    """Вместо QApplication: main() останавливается сразу после lock и хука."""

    @staticmethod
    def instance():
        raise _Stop


def test_main_installs_excepthook(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # вернуть после теста
    monkeypatch.setattr(tray_app, "QApplication", _NoApp)
    with pytest.raises(_Stop):
        tray_app.main()
    assert sys.excepthook is tray_app._log_exception


def test_lock_fallback_is_per_user(monkeypatch):
    """Без XDG_RUNTIME_DIR общий /tmp: lock чужого пользователя не должен мешать (M9)."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    path = tray_app._lock_path()
    assert path.parent == Path(tempfile.gettempdir())
    assert path.name == f"switcher-tray-{os.getuid()}.lock"


def test_lock_error_other_than_busy_exits_1(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "missing"))
    created = []
    monkeypatch.setattr(tray_app, "Tray", lambda *a, **kw: created.append(a))
    assert tray_app.main() == 1
    assert created == []
    assert str(tmp_path / "missing") in capsys.readouterr().err
