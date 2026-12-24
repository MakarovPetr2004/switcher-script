import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QEnterEvent  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from switcher.ui.widgets import RoundToggle, SegmentedControl  # noqa: E402


def finish(toggle):
    toggle.animation.setCurrentTime(toggle.animation.duration())


def test_click_toggles_and_emits(qapp):
    t = RoundToggle("auto", "Автопереключение")
    t.show()
    seen = []
    t.clicked.connect(seen.append)
    t.click()
    finish(t)
    assert t.isChecked() and seen == [True] and t.progress() == 1.0
    assert t.text() == "Автопереключение"
    assert t.isCheckable()
    assert t.animation.duration() == 200


def test_visible_toggle_animates(qapp):
    t = RoundToggle("auto", "Автопереключение")
    t.show()
    t.setChecked(True)
    t.animation.setCurrentTime(100)
    assert 0.0 < t.progress() < 1.0
    finish(t)
    assert t.progress() == 1.0


def test_set_checked_does_not_emit_clicked(qapp):
    t = RoundToggle("shift", "Single Shift")
    seen = []
    t.clicked.connect(seen.append)
    t.setChecked(True)
    assert seen == []


def test_hidden_toggle_jumps_without_animation(qapp):  # Review Focus 3
    t = RoundToggle("power", "Автозапуск")
    t.setChecked(True)
    assert t.progress() == 1.0
    t.setChecked(False)
    assert t.progress() == 0.0


def test_state_flip_during_animation_ends_in_final_state(qapp):  # Review Focus 2
    t = RoundToggle("auto", "Автопереключение")
    t.show()
    t.setChecked(True)
    t.animation.setCurrentTime(80)
    t.setChecked(False)
    finish(t)
    assert not t.isChecked() and t.progress() == 0.0


def test_disabled_does_not_toggle(qapp):  # Review Focus 1
    t = RoundToggle("auto", "Автопереключение")
    t.show()
    seen = []
    t.clicked.connect(seen.append)
    t.setEnabled(False)
    QTest.mouseClick(t, Qt.MouseButton.LeftButton)
    assert not t.isChecked() and seen == []


def test_disabled_looks_dimmed(qapp):
    on, off = RoundToggle("auto", "x"), RoundToggle("auto", "x")
    off.setEnabled(False)
    assert on.grab().toImage() != off.grab().toImage()


def _focus_pair(qapp):
    """Окно с двумя кнопками: при показе фокус получает первая (как в «Настройках»)."""
    window = QWidget()
    layout = QVBoxLayout(window)
    first, second = RoundToggle("auto", "x"), RoundToggle("auto", "x")
    layout.addWidget(first)
    layout.addWidget(second)
    window.show()
    window.activateWindow()
    qapp.processEvents()
    return window, first, second


def test_focus_is_visible(qapp):
    """Пробел переключает кнопку с фокусом: фокус должен быть виден."""
    window, first, second = _focus_pair(qapp)
    try:
        assert first.hasFocus() and not second.hasFocus()
        assert first.grab().toImage() != second.grab().toImage()
    finally:
        window.close()


def test_mouse_click_does_not_take_focus(qapp):
    """Рамка фокуса — для клавиатуры: щелчок мышью её не включает."""
    window, first, second = _focus_pair(qapp)
    try:
        QTest.mouseClick(second, Qt.MouseButton.LeftButton)
        assert first.hasFocus() and not second.hasFocus()
    finally:
        window.close()


def test_disabled_has_arrow_cursor(qapp):
    t = RoundToggle("auto", "x")
    assert t.cursor().shape() == Qt.CursorShape.PointingHandCursor
    t.setEnabled(False)
    assert t.cursor().shape() == Qt.CursorShape.ArrowCursor
    t.setEnabled(True)
    assert t.cursor().shape() == Qt.CursorShape.PointingHandCursor


def _hover(t):
    point = QPointF(10, 10)
    QApplication.sendEvent(t, QEnterEvent(point, point, point))
    t._hover_animation.setCurrentTime(t._hover_animation.duration())


def test_disabled_does_not_light_up_on_hover(qapp):
    plain, hovered = RoundToggle("auto", "x"), RoundToggle("auto", "x")
    for t in (plain, hovered):
        t.setEnabled(False)
        t.show()
    _hover(hovered)
    assert plain.grab().toImage() == hovered.grab().toImage()


def test_reenabled_under_cursor_lights_up(qapp):
    """Служба вернулась, пока курсор на кнопке: подсветка появляется без нового наведения."""
    plain, hovered = RoundToggle("auto", "x"), RoundToggle("auto", "x")
    for t in (plain, hovered):
        t.setEnabled(False)
        t.show()
    _hover(hovered)
    for t in (plain, hovered):
        t.setEnabled(True)
    assert plain.grab().toImage() != hovered.grab().toImage()


def test_enabled_lights_up_on_hover(qapp):
    plain, hovered = RoundToggle("auto", "x"), RoundToggle("auto", "x")
    for t in (plain, hovered):
        t.show()
    _hover(hovered)
    assert plain.grab().toImage() != hovered.grab().toImage()


def test_on_and_off_look_different(qapp):
    on, off = RoundToggle("auto", "x"), RoundToggle("auto", "x")
    on.setChecked(True)
    assert on.grab().toImage() != off.grab().toImage()


@pytest.mark.parametrize("kind", ["auto", "shift", "power"])
def test_kinds_paint(qapp, kind):
    t = RoundToggle(kind, "x")
    assert not t.grab().toImage().isNull()


def test_kinds_differ(qapp):
    images = [RoundToggle(kind, "x").grab().toImage() for kind in ("auto", "shift", "power")]
    assert images[0] != images[1] != images[2] != images[0]


def test_caption_fits(qapp):
    t = RoundToggle("auto", "Автопереключение")
    hint = t.sizeHint()
    assert hint.width() >= t.fontMetrics().horizontalAdvance("Автопереключение")
    assert hint.width() >= 170 and hint.height() >= 150


def test_unknown_kind(qapp):
    with pytest.raises(ValueError):
        RoundToggle("sound", "Звук")


def test_settle_jumps_to_final_state(qapp):
    t = RoundToggle("auto", "x")
    t.show()
    t.setChecked(True)
    t.animation.setCurrentTime(40)
    t.settle()
    assert t.progress() == 1.0
    assert t.animation.state() == t.animation.State.Stopped


def test_segments_switch_and_signal(qapp):
    s = SegmentedControl(["Для слов", "В программах"])
    s.show()
    seen = []
    s.currentChanged.connect(seen.append)
    assert s.currentIndex() == 0 and s.buttons[0].isChecked()
    s.buttons[1].click()
    assert s.currentIndex() == 1 and seen == [1]
    assert not s.buttons[0].isChecked()
    s.setCurrentIndex(1)
    assert seen == [1]  # без смены — без сигнала
    assert s.animation.duration() == 200
    s.animation.setCurrentTime(s.animation.duration())
    assert s.highlight.geometry().center().x() == s.buttons[1].geometry().center().x()
    s.setCurrentIndex(0)
    assert seen == [1, 0] and s.buttons[0].isChecked()


def test_segment_click_on_current_keeps_it_checked(qapp):
    s = SegmentedControl(["a", "b"])
    s.buttons[0].click()
    assert s.buttons[0].isChecked() and s.currentIndex() == 0


def test_segments_highlight_under_buttons(qapp):
    s = SegmentedControl(["a", "b"])
    s.show()
    qapp.processEvents()
    assert s.highlight.geometry() == s.buttons[0].geometry()
    children = s.children()
    assert children.index(s.highlight) < children.index(s.buttons[0])
