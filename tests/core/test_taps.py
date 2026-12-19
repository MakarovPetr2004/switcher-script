from switcher.core.events import Act, Click, Key
from switcher.core.taps import TapDetector


def run(events):
    td = TapDetector()
    return [td.feed(e) for e in events]


def d(code, t):
    return Key(code, Act.DOWN, t)


def u(code, t):
    return Key(code, Act.UP, t)


def test_single_tap():
    assert run([d("ShiftLeft", 0), u("ShiftLeft", 0.1)]) == [None, "single"]


def test_shift_with_letter_not_tap():
    evs = [d("ShiftLeft", 0), d("KeyG", 0.05), u("KeyG", 0.08), u("ShiftLeft", 0.1)]
    assert run(evs) == [None] * 4


def test_long_hold_not_tap():
    assert run([d("ShiftLeft", 0), u("ShiftLeft", 0.35)]) == [None, None]


def test_click_cancels():
    assert run([d("ShiftLeft", 0), Click(0.05), u("ShiftLeft", 0.1)]) == [None] * 3


def test_double_tap():
    evs = [d("ShiftLeft", 0), u("ShiftLeft", 0.1), d("ShiftLeft", 0.3), u("ShiftLeft", 0.35)]
    assert run(evs) == [None, "single", None, "double"]


def test_third_tap_is_single_again():
    evs = [
        d("ShiftLeft", 0), u("ShiftLeft", 0.1),
        d("ShiftLeft", 0.2), u("ShiftLeft", 0.25),
        d("ShiftLeft", 0.3), u("ShiftLeft", 0.35),
    ]
    assert run(evs)[1::2] == ["single", "double", "single"]


def test_slow_second_tap_is_single():
    evs = [d("ShiftLeft", 0), u("ShiftLeft", 0.1), d("ShiftLeft", 0.45), u("ShiftLeft", 0.5)]
    assert run(evs) == [None, "single", None, "single"]


def test_right_shift_same():
    assert run([d("ShiftRight", 0), u("ShiftRight", 0.1)]) == [None, "single"]


def test_mixed_shifts_double():
    evs = [d("ShiftLeft", 0), u("ShiftLeft", 0.1), d("ShiftRight", 0.2), u("ShiftRight", 0.25)]
    assert run(evs)[-1] == "double"


def test_repeat_ignored():
    evs = [d("ShiftLeft", 0), Key("ShiftLeft", Act.REPEAT, 0.05), u("ShiftLeft", 0.1)]
    assert run(evs) == [None, None, "single"]


def test_letter_between_taps_breaks_double():
    evs = [
        d("ShiftLeft", 0), u("ShiftLeft", 0.1),
        d("KeyA", 0.15), u("KeyA", 0.18),
        d("ShiftLeft", 0.2), u("ShiftLeft", 0.25),
    ]
    assert run(evs)[-1] == "single"


def test_shift_pressed_while_key_held_not_tap():
    evs = [d("KeyA", 0), d("ShiftLeft", 0.05), u("ShiftLeft", 0.1)]
    assert run(evs)[-1] is None


def test_reset_drops_pending_tap():
    td = TapDetector()
    assert td.feed(d("ShiftLeft", 0)) is None
    assert td.feed(u("ShiftLeft", 0.1)) == "single"
    td.reset()
    td.feed(d("ShiftLeft", 0.2))
    assert td.feed(u("ShiftLeft", 0.25)) == "single"


def test_reset_forgets_lost_shift_release():
    td = TapDetector()
    td.feed(d("ShiftLeft", 0))
    td.reset()  # отпускание Shift потерялось
    events = [d("ShiftLeft", 1.0), u("ShiftLeft", 1.05), d("ShiftLeft", 1.1), u("ShiftLeft", 1.15)]
    assert [td.feed(e) for e in events] == [None, "single", None, "double"]


def test_shift_held_through_reset_is_not_tap():
    td = TapDetector()
    td.feed(d("ShiftLeft", 0))
    td.reset()
    assert td.feed(Key("ShiftLeft", Act.REPEAT, 0.05)) is None
    assert td.feed(u("ShiftLeft", 0.1)) is None
    # и первым тапом двойного это отпускание не считается
    td.feed(d("ShiftLeft", 0.2))
    assert td.feed(u("ShiftLeft", 0.25)) == "single"


def test_reset_drops_candidate_and_held_keys():
    td = TapDetector()
    td.feed(d("KeyA", 0))
    td.reset()
    # зажатая до сброса клавиша больше не мешает тапу
    td.feed(d("ShiftLeft", 0.1))
    assert td.feed(u("ShiftLeft", 0.15)) == "single"
    td.feed(d("ShiftLeft", 1.0))
    td.reset()
    assert td.feed(u("ShiftLeft", 1.05)) is None
