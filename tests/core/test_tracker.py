from switcher.core.detector import TypedKey
from switcher.core.keymap import Stroke
from switcher.core.tracker import WordEnd, WordTracker

GHBDTN = ["KeyG", "KeyH", "KeyB", "KeyD", "KeyT", "KeyN"]


def feed_all(tr, codes, layout="us"):
    for c in codes:
        tr.feed_key(c, False, layout)


def test_space_ends_word():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    end = tr.feed_key("Space", False, "us")
    assert isinstance(end, WordEnd)
    assert end.word == [TypedKey(Stroke(c, False), "us") for c in GHBDTN]
    assert tr.current == []
    assert tr.last_word == end.word


def test_backspace():
    tr = WordTracker()
    feed_all(tr, GHBDTN + ["KeyN"])
    tr.feed_key("Backspace", False, "us")
    end = tr.feed_key("Space", False, "us")
    assert len(end.word) == 6


def test_repeat_counts():
    tr = WordTracker()
    for _ in range(3):  # DOWN + 2 REPEAT приходят как три вызова
        tr.feed_key("KeyN", False, "us")
    assert len(tr.current) == 3


def test_layout_switch_midword():
    tr = WordTracker()
    feed_all(tr, GHBDTN[:4], "ru")
    feed_all(tr, GHBDTN[4:] + ["KeyA"] * 5, "us")
    end = tr.feed_key("Space", False, "us")
    assert [k.layout for k in end.word] == ["ru"] * 4 + ["us"] * 7


def test_shift_flag_kept():
    tr = WordTracker()
    tr.feed_key("KeyG", True, "us")
    assert tr.current == [TypedKey(Stroke("KeyG", True), "us")]


def test_enter_resets_without_word_end():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    tr.feed_key("Space", False, "us")
    feed_all(tr, ["KeyA"])
    assert tr.feed_key("Enter", False, "us") is None
    assert tr.current == [] and tr.last_word == [] and tr.erased_since_end == 0


def test_other_nonprintable_reset():
    for code in ("Tab", "Escape", "ArrowLeft", "Home", "PageDown", "Delete", "F5", "Weird"):
        tr = WordTracker()
        feed_all(tr, ["KeyA"])
        assert tr.feed_key(code, False, "us") is None
        assert tr.current == []


def test_modifiers_ignored():
    tr = WordTracker()
    feed_all(tr, ["KeyA"])
    for code in ("ShiftLeft", "ShiftRight", "ControlLeft", "AltRight", "MetaLeft", "CapsLock"):
        assert tr.feed_key(code, False, "us") is None
    assert len(tr.current) == 1


def test_backspace_into_previous_word():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    tr.feed_key("Space", False, "us")
    tr.feed_key("Backspace", False, "us")
    assert len(tr.current) == 6
    assert tr.last_word == []
    assert tr.erased_since_end == 1


def test_erased_since_end_counts_and_resets_on_space():
    tr = WordTracker()
    feed_all(tr, ["KeyA", "KeyB"])
    tr.feed_key("Backspace", False, "us")
    tr.feed_key("Backspace", False, "us")
    assert tr.erased_since_end == 2
    feed_all(tr, ["KeyA"])
    tr.feed_key("Space", False, "us")
    assert tr.erased_since_end == 0


def test_space_on_empty_current_clears_last_word():
    tr = WordTracker()
    feed_all(tr, ["KeyA"])
    tr.feed_key("Space", False, "us")
    assert tr.feed_key("Space", False, "us") is None
    assert tr.last_word == []


def test_backspace_on_empty_everything():
    tr = WordTracker()
    assert tr.feed_key("Backspace", False, "us") is None
    assert tr.current == []


def test_relayout_current_word():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    tr.relayout(["ru"] * 6)
    assert [k.layout for k in tr.current] == ["ru"] * 6
    assert [k.stroke.code for k in tr.current] == GHBDTN


def test_relayout_last_word_when_current_empty():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    tr.feed_key("Space", False, "us")
    tr.relayout(["us", "us", "ru", "ru", "ru", "ru"])
    assert [k.layout for k in tr.last_word] == ["us", "us", "ru", "ru", "ru", "ru"]
    tr.feed_key("Backspace", False, "ru")  # стёрт пробел: слово снова текущее, раскладки те же
    assert [k.layout for k in tr.current] == ["us", "us", "ru", "ru", "ru", "ru"]


def test_relayout_length_mismatch():
    import pytest

    tr = WordTracker()
    feed_all(tr, GHBDTN)
    with pytest.raises(ValueError):
        tr.relayout(["ru"])


# --- слова, которые не автоисправляем ---


def test_plain_word_end_is_not_skipped():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is False


def test_backspace_past_known_text_marks_word_until_space():
    tr = WordTracker()
    tr.feed_key("Backspace", False, "us")  # стёрт символ, которого трекер не видел
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is True
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is False


def test_unknown_prefix_survives_erasing_own_letters():
    tr = WordTracker()
    tr.feed_key("Backspace", False, "us")
    feed_all(tr, ["KeyA"])
    tr.feed_key("Backspace", False, "us")  # стёрта своя буква — слева всё ещё неизвестное
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is True


def test_word_after_unseen_erase_is_plain_when_allowed():
    tr = WordTracker(skip_after_unseen_erase=False)
    tr.feed_key("Backspace", False, "us")
    assert tr.erased_since_end == 1  # стирание считается и здесь
    feed_all(tr, GHBDTN)
    end = tr.feed_key("Space", False, "us")
    assert len(end.word) == 6 and end.skip is False


def test_lost_position_survives_allowed_unseen_erase():
    tr = WordTracker(skip_after_unseen_erase=False)
    tr.mark_unknown()
    tr.feed_key("Backspace", False, "us")
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is True
    tr.feed_key("Backspace", False, "us")  # стёрт пробел: слово вернулось вместе с меткой
    assert tr.feed_key("Space", False, "us").skip is True
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is False


def test_reset_clears_unknown_prefix():
    tr = WordTracker()
    tr.feed_key("Backspace", False, "us")
    tr.reset()
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is False


def test_manual_mark_on_current_word():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    tr.mark_manual()
    assert tr.feed_key("Space", False, "us").skip is True


def test_manual_mark_follows_word_back_from_last():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    tr.feed_key("Space", False, "us")
    tr.mark_manual()  # слово под курсором — завершённое
    tr.feed_key("Backspace", False, "us")  # стёрт пробел: слово снова текущее
    assert tr.feed_key("Space", False, "us").skip is True


def test_manual_mark_dropped_when_word_erased():
    tr = WordTracker()
    feed_all(tr, ["KeyA"])
    tr.mark_manual()
    tr.feed_key("Backspace", False, "us")
    feed_all(tr, GHBDTN)  # новое слово на месте стёртого
    assert tr.feed_key("Space", False, "us").skip is False


def test_mark_unknown_drops_word_and_marks_next_until_space():
    tr = WordTracker()
    feed_all(tr, GHBDTN + ["Space", "KeyA"])
    tr.mark_unknown()
    assert tr.word() == [] and tr.erased_since_end == 0
    feed_all(tr, GHBDTN)
    end = tr.feed_key("Space", False, "us")
    assert end.skip is True
    assert len(end.word) == 6  # прежние буквы в слово не вошли
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is False


def test_mark_unknown_clears_manual_mark():
    tr = WordTracker()
    feed_all(tr, GHBDTN)
    tr.mark_manual()
    tr.mark_unknown()
    assert tr.feed_key("Space", False, "us") is None  # слова нет, пробел снимает и флаг
    feed_all(tr, GHBDTN)
    assert tr.feed_key("Space", False, "us").skip is False
