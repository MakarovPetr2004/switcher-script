import logging
import threading
from types import SimpleNamespace

import pytest
import Quartz

from switcher.core.events import Act, Click, Key
from switcher.macos import tap
from switcher.macos.tap import MAGIC, MODIFIERS, EventTap, Press, RawEvent, TapLost, translate

DOWN, UP, FLAGS = Quartz.kCGEventKeyDown, Quartz.kCGEventKeyUp, Quartz.kCGEventFlagsChanged
SHIFT = Quartz.kCGEventFlagMaskShift
SECRET = "тайна"  # сообщение исключения: в логе его быть не должно
L_SHIFT, R_SHIFT = 0x2, 0x4  # NX_DEVICELSHIFTKEYMASK, NX_DEVICERSHIFTKEYMASK


def raw(kind, keycode=0, flags=0, repeat=False, user_data=0, source_pid=0):
    return RawEvent(kind, keycode, flags, repeat, user_data, source_pid)


# --- перевод события


def test_key_down_and_up():
    assert translate(raw(DOWN, 0x05), 1.5) == Key("KeyG", Act.DOWN, 1.5)
    assert translate(raw(UP, 0x05), 1.6) == Key("KeyG", Act.UP, 1.6)


def test_own_event_ignored():
    for kind in (DOWN, UP, FLAGS, Quartz.kCGEventLeftMouseDown):
        assert translate(raw(kind, 5, user_data=MAGIC, source_pid=500), 1.0) is None


def test_foreign_synthetic_key_is_unidentified():
    assert translate(raw(DOWN, 0, source_pid=500), 1.0) == Key("Unidentified", Act.DOWN, 1.0)
    assert translate(raw(DOWN, 0, repeat=True, source_pid=500), 1.0) == Key(
        "Unidentified", Act.DOWN, 1.0)


def test_foreign_release_is_not_a_press():
    # иначе «зажатая» чужая клавиша навсегда выключила бы тапы Shift
    assert translate(raw(UP, 0, source_pid=500), 1.0) == Key("Unidentified", Act.UP, 1.0)
    assert translate(raw(FLAGS, 0x38, 0, source_pid=500), 1.0) == Key("Unidentified", Act.UP, 1.0)


def test_left_and_right_shift_are_separate():
    both = SHIFT | L_SHIFT | R_SHIFT
    assert translate(raw(FLAGS, 0x38, SHIFT | L_SHIFT), 1.0) == Key("ShiftLeft", Act.DOWN, 1.0)
    assert translate(raw(FLAGS, 0x3C, both), 1.1) == Key("ShiftRight", Act.DOWN, 1.1)
    assert translate(raw(FLAGS, 0x38, SHIFT | R_SHIFT), 1.2) == Key("ShiftLeft", Act.UP, 1.2)
    assert translate(raw(FLAGS, 0x3C, 0), 1.3) == Key("ShiftRight", Act.UP, 1.3)


@pytest.mark.parametrize("keycode, bit, code", [
    (0x3B, 0x1, "ControlLeft"), (0x3E, 0x2000, "ControlRight"),
    (0x38, 0x2, "ShiftLeft"), (0x3C, 0x4, "ShiftRight"),
    (0x37, 0x8, "MetaLeft"), (0x36, 0x10, "MetaRight"),
    (0x3A, 0x20, "AltLeft"), (0x3D, 0x40, "AltRight"),
])
def test_modifier_bits(keycode, bit, code):
    assert translate(raw(FLAGS, keycode, bit), 1.0) == Key(code, Act.DOWN, 1.0)
    assert translate(raw(FLAGS, keycode, 0xFFFFFFFF & ~bit), 1.0) == Key(code, Act.UP, 1.0)
    assert code in MODIFIERS


@pytest.mark.parametrize("flags, held", [
    (0, set()),
    (SHIFT | L_SHIFT, {"ShiftLeft"}),
    (SHIFT | R_SHIFT, {"ShiftRight"}),
    (SHIFT | L_SHIFT | R_SHIFT, {"ShiftLeft", "ShiftRight"}),
    (Quartz.kCGEventFlagMaskCommand | 0x10 | SHIFT | L_SHIFT, {"MetaRight", "ShiftLeft"}),
    # виртуальная клавиатура: сторона не указана
    (SHIFT, {"ShiftLeft"}),
    (Quartz.kCGEventFlagMaskControl, {"ControlLeft"}),
    (Quartz.kCGEventFlagMaskAlternate, {"AltLeft"}),
    (Quartz.kCGEventFlagMaskCommand | SHIFT | R_SHIFT, {"MetaLeft", "ShiftRight"}),
    (Quartz.kCGEventFlagMaskAlphaShift | Quartz.kCGEventFlagMaskSecondaryFn, set()),
])
def test_held_modifiers(flags, held):
    assert tap.held_modifiers(flags) == held


def test_caps_lock_and_fn_are_ignored():
    # бит Caps Lock — «включён», а не «зажат»; Fn (Globe) переключает раскладку посреди слова
    assert translate(raw(FLAGS, 0x39, Quartz.kCGEventFlagMaskAlphaShift), 1.0) is None
    assert translate(raw(FLAGS, 0x3F, Quartz.kCGEventFlagMaskSecondaryFn), 1.0) is None


def test_autorepeat_is_repeat():
    assert translate(raw(DOWN, 0x33, repeat=True), 1.0) == Key("Backspace", Act.REPEAT, 1.0)


@pytest.mark.parametrize("kind", [
    Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown, Quartz.kCGEventOtherMouseDown,
])
def test_mouse_down_is_click(kind):
    assert translate(raw(kind), 2.0) == Click(2.0)
    assert translate(raw(kind, source_pid=500), 2.0) == Click(2.0)


def test_other_events_are_ignored():
    assert translate(raw(Quartz.kCGEventMouseMoved), 1.0) is None


# --- поток перехвата: система подменена целиком


class FakeQuartz:
    """Quartz без перехвата: CGEventTapCreate настоящий не зовётся никогда."""

    def __init__(self, *, permitted=True):
        self.permitted = permitted
        self.created = []
        self.enabled = []
        self.invalidated = []
        self.callback = None
        self.hold = None  # Event: создание перехвата зависло
        self.finished = False  # цикл остался без источников
        self.threads = []

    def __getattr__(self, name):
        if name.startswith("k"):
            return getattr(Quartz, name)
        raise AttributeError(name)  # неподменённый вызов в систему не уходит

    def CGEventMaskBit(self, kind):
        return 1 << kind

    def CGEventTapCreate(self, where, place, options, mask, callback, info):
        self.threads.append(threading.current_thread())
        if self.hold is not None:
            self.hold.wait(10)
        if not self.permitted:
            return None
        self.created.append((where, options, mask))
        self.callback = callback
        return f"port{len(self.created)}"

    def CFMachPortCreateRunLoopSource(self, allocator, port, order):
        return "source"

    def CFRunLoopGetCurrent(self):
        return threading.Event()

    def CFRunLoopAddSource(self, loop, source, mode):
        self.loop = loop

    def CFRunLoopRunInMode(self, mode, seconds, once):
        if self.finished:
            return Quartz.kCFRunLoopRunFinished
        self.loop.wait(seconds)
        return Quartz.kCFRunLoopRunStopped

    def CFRunLoopStop(self, loop):
        loop.set()

    def CGEventTapEnable(self, port, on):
        self.enabled.append((port, on))

    def CFMachPortInvalidate(self, port):
        self.invalidated.append(port)

    def CGEventGetFlags(self, event):
        return event.flags

    def CGEventGetIntegerValueField(self, event, field):
        return {
            Quartz.kCGKeyboardEventKeycode: event.keycode,
            Quartz.kCGKeyboardEventAutorepeat: int(event.repeat),
            Quartz.kCGEventSourceUserData: event.user_data,
            Quartz.kCGEventSourceUnixProcessID: event.source_pid,
        }[field]

    def send(self, event):
        return self.callback(None, event.type, event, None)


@pytest.fixture
def quartz(monkeypatch):
    fake = FakeQuartz()
    monkeypatch.setattr(tap, "Quartz", fake)
    return fake


@pytest.fixture
def make(quartz):
    taps = []

    def build(sink, **kwargs):
        taps.append(EventTap(sink, **kwargs))
        return taps[-1]

    yield build
    for item in taps:
        item.stop()


def test_start_listens_only(quartz, make):
    assert make(lambda _: None).start() is True
    (where, options, mask), = quartz.created
    assert where == Quartz.kCGSessionEventTap
    assert options == Quartz.kCGEventTapOptionListenOnly
    for kind in (DOWN, UP, FLAGS, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown,
                 Quartz.kCGEventOtherMouseDown):
        assert mask & (1 << kind)
    assert quartz.enabled == [("port1", True)]


def test_callback_stamps_time_and_returns_event(quartz, make):
    got = []
    make(got.append, clock=lambda: 42.0).start()
    event = raw(DOWN, 0x05)
    assert quartz.send(event) is event
    quartz.send(raw(DOWN, 0x05, user_data=MAGIC))
    assert got == [Press(Key("KeyG", Act.DOWN, 42.0), frozenset())]


def test_press_carries_held_modifiers(quartz, make):
    got = []
    make(got.append, clock=lambda: 1.0).start()
    quartz.send(raw(DOWN, 0x09, Quartz.kCGEventFlagMaskCommand | 0x10, repeat=True))
    assert got == [Press(Key("KeyV", Act.REPEAT, 1.0), frozenset({"MetaRight"}))]


def test_only_keyboard_presses_carry_modifiers(quartz, make):
    got = []
    make(got.append, clock=lambda: 1.0).start()
    quartz.send(raw(DOWN, 0x09, SHIFT | L_SHIFT, source_pid=500))
    quartz.send(raw(UP, 0x09, SHIFT | L_SHIFT))
    quartz.send(raw(FLAGS, 0x38, SHIFT | L_SHIFT))
    assert got == [Key("Unidentified", Act.DOWN, 1.0), Key("KeyV", Act.UP, 1.0),
                   Key("ShiftLeft", Act.DOWN, 1.0)]


def test_stop_is_not_reported_as_loss(quartz, make, caplog):
    got = []
    item = make(got.append)
    item.start()
    item.stop()
    assert got == []
    assert caplog.records == []


@pytest.mark.parametrize("kind", [
    Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput,
])
def test_tap_disabled_is_reenabled_and_reported(quartz, make, kind):
    got = []
    make(got.append).start()
    quartz.enabled.clear()
    quartz.callback(None, kind, None, None)
    assert quartz.enabled == [("port1", True)]
    assert got == [TapLost()]


def test_unreadable_event_is_reported_as_lost(quartz, make, caplog):
    # нажатие пропало: без сброса слова исправление стёрло бы не те символы
    got = []
    make(got.append).start()

    def broken(event, field):
        raise RuntimeError(SECRET)

    quartz.CGEventGetIntegerValueField = broken
    event = raw(DOWN, 0x05)
    with caplog.at_level(logging.DEBUG):
        assert quartz.send(event) is event
        quartz.send(event)
    assert got == [TapLost(), TapLost()]
    assert len(caplog.records) == 1 and "RuntimeError" in caplog.text  # не по записи на каждое нажатие
    assert SECRET not in caplog.text


def test_sink_error_stays_inside(quartz, make, caplog):
    def sink(event):
        raise ValueError(SECRET)

    make(sink).start()
    event = raw(DOWN, 0x05)
    assert quartz.send(event) is event
    assert "ValueError" in caplog.text
    assert SECRET not in caplog.text


def test_start_returns_false_without_permission(quartz, make):
    quartz.permitted = False
    item = make(lambda _: None)
    assert item.start() is False
    item.stop()
    item.stop()
    quartz.permitted = True  # разрешение выдали
    assert item.start() is True


def test_start_survives_error_in_thread(quartz, make, caplog):
    def broken(*args):
        raise OSError(SECRET)

    quartz.CFMachPortCreateRunLoopSource = broken
    assert make(lambda _: None).start() is False
    assert quartz.invalidated == ["port1"]
    assert "OSError" in caplog.text
    assert SECRET not in caplog.text


def test_start_does_not_hang(quartz, make, monkeypatch):
    monkeypatch.setattr(tap, "START_TIMEOUT", 0.05)
    quartz.hold = threading.Event()
    item = make(lambda _: None)
    assert item.start() is False
    # опоздавший поток не остаётся вторым перехватом
    quartz.hold.set()
    quartz.threads[0].join(5)
    assert not quartz.threads[0].is_alive()
    assert quartz.enabled == []
    assert quartz.invalidated == ["port1"]


def test_start_twice_keeps_one_tap(quartz, make):
    item = make(lambda _: None)
    assert item.start() is True
    assert item.start() is True
    assert len(quartz.created) == 1


def test_stop_before_start(make):
    make(lambda _: None).stop()


def test_stop_ends_thread_and_start_works_again(quartz, make):
    got = []
    item = make(got.append, clock=lambda: 1.0)
    item.start()
    old_callback = quartz.callback
    item.stop()
    assert not quartz.threads[0].is_alive()
    assert quartz.invalidated == ["port1"]
    old_callback(None, DOWN, raw(DOWN, 0x05), None)  # запоздавшее событие старого перехвата
    assert got == []
    item.stop()
    assert item.start() is True
    quartz.send(raw(DOWN, 0x04))
    assert got == [Press(Key("KeyH", Act.DOWN, 1.0), frozenset())]


def test_start_after_loop_died(quartz, make, caplog):
    quartz.finished = True  # система закрыла порт: цикл закончился сам
    got = []
    item = make(got.append)
    item.start()
    quartz.threads[0].join(5)
    assert not quartz.threads[0].is_alive()
    assert got == [TapLost()]
    assert len(caplog.records) == 1
    assert not item.listening()
    quartz.finished = False
    assert item.start() is True
    assert item.listening()
    assert len(quartz.created) == 2


# --- нажатия, пока перехват не работал


class Keyboard:
    """Часы и счётчик нажатий системы.

    uptime во сне стоит, total идёт. Новое нажатие видно в счётчике не сразу, а через lag секунд.
    """

    def __init__(self, lag=0.5):
        self.uptime, self.total = 100.0, 5000.0
        self.lag = lag
        self.presses = [0.0] * 700  # нажимали и до запуска программы
        self.reads = 0

    def moment(self):
        return self.uptime, self.total

    def press(self):
        self.presses.append(self.uptime)

    def wait(self, seconds, asleep=False):
        self.uptime += 0 if asleep else seconds
        self.total += seconds

    def count(self):
        self.reads += 1
        return sum(pressed + self.lag <= self.uptime for pressed in self.presses)


@pytest.fixture(params=[0.0, 0.25, 0.5], ids=lambda lag: f"lag {lag}")
def keyboard(request):
    return Keyboard(request.param)


class Desk:
    """Перехват, клавиатура и таймер службы раз в 0,25 с."""

    def __init__(self, quartz, item, keyboard):
        self.quartz, self.item, self.keyboard = quartz, item, keyboard

    def press(self, **fields):
        """Нажатие, которое перехват увидел."""
        self.keyboard.press()
        self.keyboard.wait(0.03)  # событие дошло до перехвата не сразу
        self.quartz.send(raw(DOWN, 0x05, **fields))

    def work(self, seconds):
        for _ in range(round(seconds / 0.25)):
            self.keyboard.wait(0.25)
            self.item.remember_count()

    def sleep(self, between=lambda: None):
        """Сон, between() и перезапуск перехвата при пробуждении."""
        self.keyboard.wait(3600, asleep=True)
        between()
        self.restart()

    def restart(self):
        self.item.stop()
        self.item.start()

    def verdict(self):
        """Ответ, когда он готов; раньше 0,75 с хорошего ответа не бывает."""
        for tick in range(4):
            answer = self.item.missed_press()
            if answer is not None:
                assert answer or tick == 3
                return answer
            self.work(0.25)
        raise AssertionError("ответа нет")


@pytest.fixture
def desk(quartz, make, keyboard):
    item = make(lambda _: None, moment=keyboard.moment, press_count=keyboard.count)
    item.start()
    return Desk(quartz, item, keyboard)


def test_sleep_without_presses_misses_nothing(desk):
    desk.press()
    desk.work(1)
    desk.sleep()
    assert desk.verdict() is False


def test_answer_waits_for_late_count(desk):
    desk.press()
    desk.work(1)
    desk.sleep()
    for _ in range(2):
        assert desk.item.missed_press() is None
        desk.work(0.25)
    assert desk.item.missed_press() is None  # прошло 0,5 с


@pytest.mark.parametrize("when", ["asleep", "before stop", "restart"])
def test_press_without_tap_is_noticed(desk, when):
    desk.press()
    desk.work(1)
    if when == "before stop":  # система нажатие приняла, а до перехвата оно дойти не успело
        desk.keyboard.press()
    if when == "restart":
        desk.item.stop()
        desk.keyboard.press()
        desk.item.start()
    else:
        desk.sleep(desk.keyboard.press if when == "asleep" else lambda: None)
    assert desk.verdict() is True


@pytest.mark.parametrize("quiet", [0, 0.5])
@pytest.mark.parametrize("pressed", [False, True])
@pytest.mark.parametrize("timer_first", [False, True])
def test_sleep_soon_after_press_is_treated_as_missed(desk, quiet, pressed, timer_first):
    """Запомнить счётчик не успели: нажатие во сне от последнего уже не отличить."""
    desk.press()
    desk.work(quiet)
    desk.keyboard.wait(3600, asleep=True)
    if pressed:
        desk.keyboard.press()
    if timer_first:  # таймер сработал раньше, чем пришло уведомление о пробуждении
        desk.work(1)
    desk.restart()
    desk.work(1)
    assert desk.verdict() is True


def test_restart_soon_after_press_is_treated_as_missed(desk):
    """Счётчик запомнили бы уже после перезапуска, вместе с прошедшим мимо нажатием."""
    desk.press()
    desk.item.stop()
    desk.keyboard.press()
    desk.item.start()
    desk.work(2)
    assert desk.item.missed_press() is True


def test_count_is_remembered_once_after_press(desk):
    """Нажатие, которого перехват не видел, в запомненный счётчик попасть не должно."""
    desk.press()
    desk.work(1)
    reads = desk.keyboard.reads
    desk.keyboard.press()
    desk.work(5)
    assert desk.keyboard.reads == reads == 1
    desk.sleep()
    assert desk.verdict() is True


def test_count_is_not_read_before_silence(desk):
    for _ in range(5):
        desk.press()
        desk.work(0.5)
    assert desk.keyboard.reads == 0


@pytest.mark.parametrize("fields", [{"user_data": MAGIC}, {"source_pid": 500}, {"repeat": True}])
def test_printing_moves_remembered_count(desk, fields):
    """Печать, своя и чужая, может увеличить счётчик: ждать и её конца."""
    desk.press()
    desk.work(1)
    desk.press(**fields)
    desk.work(0.5)
    assert desk.keyboard.reads == 1
    desk.work(0.5)
    desk.sleep()
    assert desk.verdict() is False


def test_press_before_answer_is_treated_as_missed(desk):
    desk.press()
    desk.work(1)
    desk.sleep()
    desk.work(0.5)
    desk.press()
    assert desk.item.missed_press() is True
    desk.work(2)  # новое нажатие запомнено, но о прошедшем мимо оно ничего не говорит
    assert desk.item.missed_press() is True


def test_password_typed_before_answer_is_noticed(desk):
    """В защищённом вводе перехват нажатий не видит, а счётчик растёт."""
    desk.press()
    desk.work(1)
    desk.sleep()
    desk.keyboard.press()
    assert desk.verdict() is True


def test_two_sleeps_without_presses(desk):
    desk.press()
    desk.work(1)
    for _ in range(2):
        desk.sleep()
        assert desk.verdict() is False


@pytest.mark.parametrize("missed", [None, "first", "second"])
def test_second_sleep_before_answer(desk, missed):
    desk.press()
    desk.work(1)
    desk.sleep(desk.keyboard.press if missed == "first" else lambda: None)
    desk.work(0.5)
    assert desk.item.missed_press() is None
    desk.sleep(desk.keyboard.press if missed == "second" else lambda: None)
    assert desk.verdict() is (missed is not None)


def test_no_answer_until_restart_after_second_sleep(desk):
    """Мак снова уснул и проснулся, а уведомление ещё не пришло: счётчику верить рано."""
    desk.press()
    desk.work(1)
    desk.sleep()
    desk.keyboard.wait(3600, asleep=True)
    desk.keyboard.press()
    desk.keyboard.wait(0.75)
    assert desk.item.missed_press() is None
    desk.restart()
    assert desk.verdict() is True


def test_no_answer_while_stopped(desk):
    desk.press()
    desk.work(1)
    desk.sleep()
    desk.item.stop()
    desk.work(1)
    assert desk.item.missed_press() is None


@pytest.mark.parametrize(("quiet", "missed"), [(0.5, True), (1, False)])
def test_tap_disabled_before_count_is_remembered(desk, quiet, missed):
    """Перехват прервался: запомнить счётчик уже нельзя, а запомненный годится."""
    desk.press()
    desk.work(quiet)
    desk.quartz.callback(None, Quartz.kCGEventTapDisabledByTimeout, None, None)
    desk.work(1)
    desk.sleep()
    desk.work(1)
    assert desk.item.missed_press() is missed


def test_first_start_may_have_missed_press(desk):
    desk.work(1)
    assert desk.item.missed_press() is True


def test_press_right_after_start_does_not_hide_missed_one(desk):
    desk.press()
    desk.work(1)
    enable = desk.quartz.CGEventTapEnable

    def press_at_once(port, on):
        enable(port, on)
        desk.press()

    desk.quartz.CGEventTapEnable = press_at_once
    desk.sleep(desk.keyboard.press)
    desk.work(2)
    assert desk.item.missed_press() is True


def fail():
    raise OSError(SECRET)


@pytest.mark.parametrize("answer", [lambda: None, lambda: 0, lambda: float("nan"), fail])
@pytest.mark.parametrize("when", ["always", "before sleep", "after sleep"])
def test_unknown_count_is_treated_as_missed(quartz, make, caplog, answer, when):
    keyboard = Keyboard()
    broken = when != "after sleep"
    item = make(lambda _: None, moment=keyboard.moment,
                press_count=lambda: answer() if broken else keyboard.count())
    item.start()
    desk = Desk(quartz, item, keyboard)
    for _ in range(3):
        desk.press()
        desk.work(1)
    broken = when != "before sleep"
    desk.sleep()
    assert desk.verdict() is True
    assert len(caplog.records) == 1  # повторы выдали бы ритм набора
    assert SECRET not in caplog.text


def test_count_is_asked_from_keyboard(monkeypatch):
    asked = []
    monkeypatch.setattr(Quartz, "CGEventSourceCounterForEventType",
                        lambda *args: asked.append(args) or 15)
    assert tap.press_count() == 15
    assert asked == [(Quartz.kCGEventSourceStateHIDSystemState, Quartz.kCGEventKeyDown)]


def test_moment_has_clock_that_runs_in_sleep():
    import time

    uptime, total = tap.moment()
    assert uptime == pytest.approx(time.monotonic(), abs=1)
    assert total == pytest.approx(time.clock_gettime(time.CLOCK_MONOTONIC), abs=1)


def test_stop_from_callback_does_not_deadlock(quartz, make):
    item = make(lambda _: item.stop())
    item.start()
    quartz.send(raw(DOWN, 0x05))
    quartz.threads[0].join(5)
    assert not quartz.threads[0].is_alive()


def test_real_run_loop_stops_promptly(monkeypatch):
    """Настоящий CFRunLoop с обычным портом вместо перехвата: ни событий, ни разрешений."""
    threads = []

    def plain_port(*args):
        threads.append(threading.current_thread())
        return Quartz.CFMachPortCreate(None, lambda *_: None, None, None)[0]

    names = ("CFMachPortCreateRunLoopSource", "CFRunLoopGetCurrent", "CFRunLoopAddSource",
             "CFRunLoopRunInMode", "CFRunLoopStop", "CFMachPortInvalidate", "CGEventMaskBit")
    constants = {name: getattr(Quartz, name) for name in (
        "kCGSessionEventTap", "kCGHeadInsertEventTap", "kCGEventTapOptionListenOnly",
        "kCFRunLoopCommonModes", "kCFRunLoopDefaultMode", "kCFRunLoopRunFinished")}
    monkeypatch.setattr(tap, "Quartz", SimpleNamespace(
        CGEventTapCreate=plain_port, CGEventTapEnable=lambda port, on: None,
        **{name: getattr(Quartz, name) for name in names}, **constants))
    item = EventTap(lambda _: None)
    for _ in range(3):
        assert item.start() is True
        item.stop()
    assert len(threads) == 3
    assert not any(thread.is_alive() for thread in threads)
