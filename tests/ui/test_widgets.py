import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

from switcher.ui.widgets import RoundToggle  # noqa: E402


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
