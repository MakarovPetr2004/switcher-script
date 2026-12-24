import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtGui import QPalette  # noqa: E402
from PyQt6.QtWidgets import QInputDialog, QMessageBox  # noqa: E402

from switcher.ui import theme  # noqa: E402
from switcher.ui.app import setup_app  # noqa: E402
from switcher.ui.app_picker import AppPicker  # noqa: E402
from switcher.ui.theme import apply_theme  # noqa: E402
from test_windows import FakeControl  # noqa: E402


def test_colors():
    assert (theme.ACCENT, theme.ICON_SECOND, theme.BG, theme.SURFACE, theme.ROW_ALT, theme.LINE,
            theme.TEXT, theme.MUTED, theme.OFF, theme.DANGER) == (
        "#7c5cff", "#2bb39b", "#1e1f22", "#26282c", "#2b2e33", "#34363b",
        "#e8e8ea", "#8b8d93", "#55585e", "#da4453")


def test_apply_theme_is_dark_and_independent_of_system_style(qapp):
    apply_theme(qapp)
    assert qapp.styleSheet() == theme.STYLESHEET
    # со стилями Qt оборачивает стиль в QStyleSheetStyle без имени: базовый виден без них
    qapp.setStyleSheet("")
    try:
        assert qapp.style().name().lower() == "fusion"
    finally:
        qapp.setStyleSheet(theme.STYLESHEET)
    palette = qapp.palette()
    assert palette.color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert palette.color(QPalette.ColorRole.Base).name() == "#1e1f22"
    assert palette.color(QPalette.ColorRole.AlternateBase).name() == "#2b2e33"
    assert palette.color(QPalette.ColorRole.Text).name() == "#e8e8ea"
    assert palette.color(QPalette.ColorRole.WindowText).name() == "#e8e8ea"
    assert palette.color(QPalette.ColorRole.Highlight).name() == "#7c5cff"
    for selector in ("#header", "#link", "#muted", "#danger", "#title", "#plusMinus", "QListWidget"):
        assert selector in theme.STYLESHEET, selector


def test_dialogs_inherit_theme(qapp):  # Review Focus 4
    apply_theme(qapp)
    dialogs = (QInputDialog(), QMessageBox(), AppPicker(FakeControl(), [], []))
    for dialog in dialogs:
        assert dialog.palette().color(QPalette.ColorRole.Window).name() == "#1e1f22"
    # базовый стиль виден без стилей (их обёртка безымянна): у диалогов — Fusion приложения
    qapp.setStyleSheet("")
    try:
        for dialog in dialogs:
            assert dialog.style().name().lower() == "fusion", type(dialog).__name__
    finally:
        qapp.setStyleSheet(theme.STYLESHEET)


def test_setup_app(qapp):
    setup_app(qapp)
    assert qapp.applicationName() == "MSwitcher"
    assert qapp.desktopFileName() == "net.local.switcher-tray"
    assert not qapp.quitOnLastWindowClosed()
    assert not qapp.windowIcon().isNull()
    assert qapp.palette().color(QPalette.ColorRole.Window).name() == "#1e1f22"
