import pytest
import Quartz

from switcher.core.events import Act
from switcher.core.keymap import PC_TABLE, KeyTable, Stroke
from switcher.macos import emitter as module
from switcher.macos.codes import CODE_TO_KEYCODE, KEYCODE_TO_CODE
from switcher.macos.emitter import KEY_DELAY, EmitterError, MacEmitter, Out, post_event
from switcher.macos.tap import MAGIC, MODIFIERS, RawEvent, translate

SHIFT = Quartz.kCGEventFlagMaskShift
COMMAND = Quartz.kCGEventFlagMaskCommand
CAPS = Quartz.kCGEventFlagMaskAlphaShift
ARROW = Quartz.kCGEventFlagMaskNumericPad | Quartz.kCGEventFlagMaskSecondaryFn

G = Stroke("KeyG", False)
LEFT = Stroke("ArrowLeft", False)
RIGHT = Stroke("ArrowRight", False)


@pytest.fixture(autouse=True)
def posted(monkeypatch):
    """Настоящая отправка в тестах невозможна: она напечатала бы в чужое окно."""
    events = []
    monkeypatch.setattr(Quartz, "CGEventPost", lambda tap, event: events.append((tap, event)))
    return events


class FakeLayouts:
    def __init__(self, layout="ru", table=PC_TABLE):
        self.layout = layout
        self.symbols = table
        self.calls = []
        self.on_set = lambda: None

    def set(self, code):
        self.on_set()
        self.layout = code

    def current(self):
        self.calls.append("current")
        return self.layout

    def table(self):
        self.calls.append("table")
        return self.symbols


class Rig:
    """Отправитель с подменой системы: что ушло, какие были паузы и окна правки."""

    def __init__(self, layouts=None, caps=False, fail_at=None):
        self.layouts = layouts or FakeLayouts()
        self.sent = []
        self.sleeps = []
        self.edits = []
        self.caps_reads = 0
        self.now = 100.0
        self._caps = caps
        self._fail_at = fail_at
        self.emitter = MacEmitter(
            self.layouts, post=self._post, on_edit=lambda start, end: self.edits.append((start, end)),
            caps_lock=self._caps_lock, sleep=self.sleeps.append, clock=lambda: self.now)

    def _post(self, out):
        if len(self.sent) == self._fail_at:
            raise OSError(f"не ушло: {out}")
        self.sent.append(out)
        self.now += 1

    def _caps_lock(self):
        self.caps_reads += 1
        return self._caps

    def taps(self):
        """Нажатия (код, флаги, символ); заодно проверяет, что у каждого есть отпускание."""
        downs, ups = self.sent[::2], self.sent[1::2]
        assert all(out.down for out in downs) and not any(out.down for out in ups)
        fields = [(KEYCODE_TO_CODE.get(o.keycode), o.flags, o.text) for o in downs]
        assert fields == [(KEYCODE_TO_CODE.get(o.keycode), o.flags, o.text) for o in ups]
        return fields


# --- replace

def test_replace_order():
    rig = Rig()
    rig.emitter.replace(2, [G, RIGHT], before=[LEFT])
    assert [code for code, _, _ in rig.taps()] == [
        "ArrowLeft", "Backspace", "Backspace", "KeyG", "ArrowRight"]


def test_pause_after_every_event():
    rig = Rig()
    rig.emitter.replace(1, [G])
    assert rig.sleeps == [KEY_DELAY] * 4


@pytest.mark.parametrize("layout, shift, text", [
    ("ru", False, "п"), ("ru", True, "П"), ("us", False, "g"), ("us", True, "G"),
])
def test_text_follows_current_layout(layout, shift, text):
    rig = Rig(FakeLayouts(layout))
    rig.emitter.replace(0, [Stroke("KeyG", shift)])
    [(code, flags, sent)] = rig.taps()
    assert (code, sent) == ("KeyG", text)
    assert bool(flags & SHIFT) is shift


def test_text_comes_from_system_table():
    """Раскладка Apple ставит знаки иначе, чем ПК: символ берём из её таблицы."""
    table = KeyTable(us=PC_TABLE.us, ru={**PC_TABLE.ru, "Digit4": ("4", "%")})
    rig = Rig(FakeLayouts("ru", table))
    rig.emitter.replace(0, [Stroke("Digit4", True)])
    assert rig.taps()[0][2] == "%"


def test_plain_keys_have_no_flags():
    """Флаги явные: зажатые человеком клавиши в событие не попадают."""
    rig = Rig()
    rig.emitter.replace(1, [G, Stroke("Space", False)])
    assert [flags for _, flags, _ in rig.taps()] == [0, 0, 0]


def test_backspace_and_arrows_have_no_text():
    rig = Rig(caps=True)
    rig.emitter.replace(1, [RIGHT], before=[LEFT])
    assert [text for _, _, text in rig.taps()] == ["", "", ""]


def test_arrows_look_like_real_ones():
    rig = Rig()
    rig.emitter.replace(1, [RIGHT], before=[LEFT])
    assert [flags for _, flags, _ in rig.taps()] == [ARROW, 0, ARROW]


def test_caps_lock_makes_letters_upper():
    rig = Rig(caps=True)
    rig.emitter.replace(0, [G, Stroke("KeyG", True), Stroke("BracketLeft", False),
                            Stroke("Digit1", False), Stroke("Digit1", True)])
    assert [text for _, _, text in rig.taps()] == ["П", "П", "Х", "1", "!"]
    # программа, которая читает код вместо символа, должна получить тот же регистр
    assert all(flags & CAPS for _, flags, _ in rig.taps())


def test_caps_lock_keeps_sign_on_letter_key_of_other_layout():
    rig = Rig(FakeLayouts("us"), caps=True)
    rig.emitter.replace(0, [Stroke("BracketLeft", False)])
    assert rig.taps()[0][2] == "["


def test_system_is_asked_once_per_replace():
    rig = Rig()
    rig.emitter.replace(3, [G] * 5, before=[LEFT])
    assert rig.layouts.calls == ["current", "table"]  # current уточняет, чью таблицу отдать
    assert rig.caps_reads == 1


# --- combo

def test_combo_sets_command_flag():
    rig = Rig(caps=True)
    rig.emitter.combo("MetaLeft", "KeyC")
    [(code, flags, text)] = rig.taps()
    assert (code, text) == ("KeyC", "")
    assert flags & COMMAND and not flags & (SHIFT | CAPS)


@pytest.mark.parametrize("code", sorted(MODIFIERS))
def test_combo_knows_every_modifier(code):
    """Флаги читаются перехватом как зажатая именно эта клавиша."""
    rig = Rig()
    rig.emitter.combo(code, "KeyC")
    [(sent, flags, _)] = rig.taps()
    assert sent == "KeyC"
    raw = RawEvent(Quartz.kCGEventFlagsChanged, CODE_TO_KEYCODE[code], flags, False, 0, 0)
    assert translate(raw, 1.0).act is Act.DOWN


# --- type_text

APPLE = KeyTable(us=PC_TABLE.us, ru={**PC_TABLE.ru, "Backslash": ("ё", "Ё"), "Digit4": ("4", "%")})
SHIFT_LEFT = SHIFT | 0x0002


def test_type_text_presses_real_keys():
    """Событие с условным кодом программы отбрасывали: нужен код клавиши, которая даёт символ."""
    rig = Rig(FakeLayouts("us"))
    assert rig.emitter.type_text("Да, ё", "ru") is True
    assert rig.taps() == [
        ("KeyL", SHIFT_LEFT, "Д"), ("KeyF", 0, "а"), ("Slash", SHIFT_LEFT, ","),
        ("Space", 0, " "), ("Backquote", 0, "ё")]
    assert rig.sleeps == [KEY_DELAY] * 10


def test_type_text_uses_system_table():
    rig = Rig(FakeLayouts("us", APPLE))
    assert rig.emitter.type_text("%", "ru")
    assert rig.taps() == [("Digit4", SHIFT_LEFT, "%")]


def test_type_text_prefers_key_without_shift():
    table = KeyTable(us={**PC_TABLE.us, "KeyA": ("a", "."), "Period": (".", ">")}, ru=PC_TABLE.ru)
    rig = Rig(FakeLayouts("us", table))
    assert rig.emitter.type_text(".", "us")
    assert rig.taps() == [("Period", 0, ".")]


def test_type_text_sets_layout_before_first_key():
    rig = Rig(FakeLayouts("us"))
    seen = []
    rig.layouts.on_set = lambda: seen.append(len(rig.sent))
    rig.emitter.type_text("привет", "ru")
    assert (rig.layouts.layout, seen) == ("ru", [0])


@pytest.mark.parametrize("text", [
    "привет — мир", "привет hello", "привет😀", "и\N{COMBINING BREVE}", "а\nб"])
def test_type_text_refuses_symbol_without_key(text):
    """Печатать нечем: ни одной клавиши, и раскладка прежняя."""
    rig = Rig(FakeLayouts("us"))
    assert rig.emitter.type_text(text, "ru") is False
    assert (rig.sent, rig.edits, rig.layouts.layout) == ([], [], "us")


def test_type_text_ignores_caps_lock():
    rig = Rig(FakeLayouts("us"), caps=True)
    rig.emitter.type_text("Привет", "ru")
    assert "".join(text for _, _, text in rig.taps()) == "Привет"
    assert not any(flags & CAPS for _, flags, _ in rig.taps())


def test_type_text_needs_layout():
    """Раскладка не переключилась: выделенный текст остаётся нетронутым."""
    def fail():
        raise LookupError("ru")

    rig = Rig(FakeLayouts("us"))
    rig.layouts.on_set = fail
    with pytest.raises(EmitterError) as info:
        rig.emitter.type_text("привет", "ru")
    assert str(info.value) == "печать: LookupError"
    assert rig.sent == [] and rig.edits == []


def test_type_text_failure_returns_layout():
    """О новой раскладке движок ещё не знает: оставить её значило бы разойтись с ним."""
    rig = Rig(FakeLayouts("us"), fail_at=3)
    with pytest.raises(EmitterError) as info:
        rig.emitter.type_text("привет", "ru")
    assert_silent(info)
    assert rig.layouts.layout == "us"
    assert rig.edits == [(100.0, 103.0)]


def test_type_text_empty_sends_nothing():
    rig = Rig()
    assert rig.emitter.type_text("", "ru") is True
    assert rig.sent == [] and rig.edits == []


# --- окно правки и ошибки

@pytest.mark.parametrize("act", [
    lambda e: e.replace(1, [G]), lambda e: e.combo("MetaLeft", "KeyV"), lambda e: e.type_text("ф", "ru"),
])
def test_on_edit_reports_window(act):
    rig = Rig()
    act(rig.emitter)
    assert rig.edits == [(100.0, 100.0 + len(rig.sent))]


def test_nothing_to_do_sends_nothing():
    rig = Rig()
    rig.emitter.replace(0, [])
    assert rig.sent == [] and rig.edits == []


def test_on_edit_reports_partial_edit():
    rig = Rig(fail_at=3)
    with pytest.raises(EmitterError):
        rig.emitter.replace(2, [G])
    assert rig.edits == [(100.0, 103.0)]


def assert_silent(info):
    assert str(info.value) in ("печать: OSError", "печать: KeyError", "печать: ValueError")
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_error_has_no_keys():
    rig = Rig(fail_at=0)
    with pytest.raises(EmitterError) as info:
        rig.emitter.replace(0, [G])
    assert_silent(info)


@pytest.mark.parametrize("broken", ["current", "table"])
def test_layout_failure_sends_nothing(broken):
    def fail():
        raise OSError("п")

    rig = Rig()
    setattr(rig.layouts, broken, fail)
    with pytest.raises(EmitterError) as info:
        rig.emitter.replace(2, [G])
    assert_silent(info)
    assert rig.sent == [] and rig.edits == []


def test_third_layout_sends_nothing():
    rig = Rig(FakeLayouts(""))
    with pytest.raises(EmitterError) as info:
        rig.emitter.replace(2, [G])
    assert_silent(info)
    assert rig.sent == [] and rig.edits == []


def test_unknown_key_sends_nothing():
    rig = Rig()
    with pytest.raises(EmitterError) as info:
        rig.emitter.replace(2, [G, Stroke("F13", False)])
    assert_silent(info)
    assert rig.sent == []


# --- post_event: события создаются настоящие, отправка подменена

def read(event):
    return (Quartz.CGEventGetType(event),
            Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode),
            Quartz.CGEventGetFlags(event),
            Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUserData))


@pytest.mark.parametrize("down, type_", [
    (True, Quartz.kCGEventKeyDown), (False, Quartz.kCGEventKeyUp),
])
def test_post_event_fills_fields(posted, down, type_):
    post_event(Out(5, down, SHIFT, "П"))
    [(tap, event)] = posted
    assert tap == Quartz.kCGSessionEventTap
    assert read(event) == (type_, 5, SHIFT, MAGIC)
    assert Quartz.CGEventKeyboardGetUnicodeString(event, 20, None, None) == (1, "П")


def test_post_event_counts_utf16_units(posted):
    post_event(Out(0xFF, True, 0, "а😀"))
    [(_, event)] = posted
    assert Quartz.CGEventKeyboardGetUnicodeString(event, 20, None, None) == (3, "а😀")


def test_post_event_clears_default_flags(posted):
    """Новое событие стрелки приходит со своими флагами: остаться должны только наши."""
    post_event(Out(CODE_TO_KEYCODE["ArrowLeft"], True, 0, ""))
    assert read(posted[0][1])[2] == 0


def test_post_event_keeps_system_text_without_own(posted):
    post_event(Out(CODE_TO_KEYCODE["Backspace"], True, 0, ""))
    assert Quartz.CGEventKeyboardGetUnicodeString(posted[0][1], 20, None, None)[0] == 1


def test_own_events_do_not_mute_keyboard():
    """Иначе система на 0,25 с глотает настоящие нажатия после каждого нашего."""
    permitted = Quartz.CGEventSourceGetLocalEventsFilterDuringSuppressionState(
        module._source(), Quartz.kCGEventSuppressionStateSuppressionInterval)
    assert permitted & Quartz.kCGEventFilterMaskPermitLocalKeyboardEvents
    assert permitted & Quartz.kCGEventFilterMaskPermitLocalMouseEvents


@pytest.mark.parametrize("name", ["CGEventSourceCreate", "CGEventCreateKeyboardEvent"])
def test_post_event_reports_refusal(posted, monkeypatch, name):
    """Молча пропущенное событие испортило бы слово."""
    monkeypatch.setattr(Quartz, name, lambda *args: None)
    with pytest.raises(OSError):
        post_event(Out(5, True, 0, "п"))
    assert posted == []


@pytest.mark.parametrize("flags, on", [(CAPS, True), (CAPS | SHIFT, True), (SHIFT, False), (0, False)])
def test_default_caps_lock_reads_hardware_state(monkeypatch, flags, on):
    asked = []
    monkeypatch.setattr(Quartz, "CGEventSourceFlagsState", lambda s: asked.append(s) or flags)
    sent = []
    MacEmitter(FakeLayouts(), post=sent.append, sleep=lambda s: None).replace(0, [G])
    assert [out.text for out in sent] == (["П", "П"] if on else ["п", "п"])
    assert asked == [Quartz.kCGEventSourceStateHIDSystemState]
