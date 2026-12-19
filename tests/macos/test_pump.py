import logging
import threading

import pytest

from switcher.core.engine import Engine
from switcher.core.events import Act, Click, FocusChanged, Key, LayoutChanged
from switcher.core.rules import DEFAULT_APPS, DEFAULT_PREFIXES, AppRules
from switcher.core.store import ExceptionStore, StateStore
from switcher.macos.pump import MAX_AGE, Pump
from switcher.macos.tap import TapLost

GHBDTN = [f"Key{c}" for c in "GHBDTN"]
APP = FocusChanged("org.telegram.desktop")
SECRET = "тайна"  # сообщение исключения: в логе его быть не должно


class FakeDict:
    def __init__(self, *words):
        self._words = set(words)

    def check(self, word):
        return word.lower() in self._words


class World:
    """Настоящий Engine и Pump; порты и часы подставные (как Recorder в tests/core)."""

    def __init__(self, tmp_path, layout="us", selection=None, first_drain=True):
        self.now = 10.0
        self.layout = layout
        self.secure = False
        self.selection = selection
        self.selection_calls = 0
        self.sets = []
        self.replaces = 0
        self.edits = []  # окна правки, которые сообщит отправитель печати
        self.on_replace = lambda: None
        self.handled = []
        self.exceptions = ExceptionStore(tmp_path / "exceptions.txt")
        self.engine = Engine(
            emitter=self, layouts=self, selection=self,
            dicts={"us": FakeDict("hello"), "ru": FakeDict("привет")},
            rules=AppRules(dict(DEFAULT_APPS), dict(DEFAULT_PREFIXES)),
            exceptions=self.exceptions, state=StateStore(tmp_path / "state.json"),
            may_edit=lambda: self.pump.may_edit(),
        )
        real = self.engine.handle

        def handle(event):
            self.handled.append(event)
            real(event)

        self.engine.handle = handle
        self.pump = Pump(self.engine, self, lambda: self.secure_input(), clock=lambda: self.now)
        self.pump.focus(APP)
        if first_drain:
            self.pump.drain()
            self.handled.clear()

    def secure_input(self):
        return self.secure

    # Emitter
    def replace(self, n, strokes, *, before=()):
        self.replaces += 1
        for window in self.edits:
            self.pump.edited(*window)
        self.on_replace()

    # Layouts
    def current(self):
        return self.layout

    def set(self, code):
        self.layout = code
        self.sets.append(code)

    # Selection
    def convert_if_selected(self):
        self.selection_calls += 1
        return self.selection

    def key(self, code, act=Act.DOWN, t=None):
        self.pump.put(Key(code, act, self.now if t is None else t))

    def press(self, *codes):
        for code in codes:
            self.key(code)
            self.key(code, Act.UP)

    def type(self, *codes):
        """Нажать и сразу разобрать, как при обычном наборе."""
        for code in codes:
            self.now += 0.1
            self.key(code)
            self.pump.drain()
            self.key(code, Act.UP)
            self.pump.drain()

    def tap_shift(self):
        self.now += 0.05
        self.key("ShiftLeft")
        self.pump.drain()
        self.now += 0.05
        self.key("ShiftLeft", Act.UP)
        self.pump.drain()

    def change_layout(self, code):
        self.layout = code
        self.pump.put(LayoutChanged(code))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


# --- когда правку можно начать


def test_fix_when_queue_empty(world):
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert (world.replaces, world.sets) == (1, ["ru"])


@pytest.mark.parametrize("late", [
    Key("KeyH", Act.DOWN, 10.0), Key("Space", Act.REPEAT, 10.0), Click(10.0),
    Key("Unidentified", Act.DOWN, 10.0),
    # окно, раскладка или сам перехват сменились: печатать уже некуда или неизвестно куда
    FocusChanged("com.example.other"), LayoutChanged("us"), TapLost(),
])
def test_no_fix_when_next_key_already_pressed(world, late):
    world.press(*GHBDTN, "Space")
    world.pump.put(late)
    world.pump.drain()
    assert (world.replaces, world.sets) == (0, [])


def test_space_release_does_not_block_fix(world):
    world.press(*GHBDTN)
    world.key("Space")
    world.key("Space", Act.UP)
    world.key("ShiftLeft")  # модификатор ещё не печатает
    world.pump.drain()
    assert world.replaces == 1


@pytest.mark.parametrize("age, replaces", [(0.31, 0), (0.29, 1)])
def test_no_fix_when_event_is_stale(world, age, replaces):
    world.press(*GHBDTN)
    world.key("Space")
    world.now += age
    world.pump.drain()
    assert MAX_AGE == 0.3
    assert world.replaces == replaces


def test_may_edit_is_false_outside_of_event(world):
    assert world.pump.may_edit() is False


def test_key_put_while_event_is_handled_blocks_fix(world):
    """Нажатие пришло из потока перехвата, когда may_edit уже проверяет условия."""
    world.press(*GHBDTN)
    world.pump.drain()
    world.key("Space")
    asked = []

    def secure():
        asked.append(1)
        if len(asked) == 2:  # первый вопрос — до разбора пробела, второй — из may_edit
            thread = threading.Thread(target=world.key, args=("KeyH",))
            thread.start()
            thread.join()
        return False

    world.secure_input = secure
    world.pump.drain()
    assert len(asked) > 1 and world.replaces == 0


# --- нажатия во время правки


def test_key_during_edit_loses_position(world):
    world.pump.edited(10.0, 10.1)
    world.now = 10.2
    world.key("KeyG", t=10.05)
    world.press(*GHBDTN[1:], "Space")
    world.pump.drain()
    assert world.replaces == 0
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1


def test_key_after_edit_keeps_position(world):
    world.pump.edited(9.8, 9.9)
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1


def test_edits_of_one_event_are_one_window(world):
    world.edits = [(10.0, 10.02), (10.08, 10.1)]
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1
    world.now = 10.2
    world.key("KeyG", t=10.05)  # между отрезками
    world.press(*GHBDTN[1:], "Space")
    world.pump.drain()
    assert world.replaces == 1


def test_late_key_pressed_just_before_edit_loses_position(world):
    """Нажатие получено до правки, а в очередь попало уже после проверки may_edit."""
    world.pump.edited(10.0, 10.1)
    world.now = 10.2
    world.key("KeyG", t=9.999)
    world.press(*GHBDTN[1:], "Space")
    world.pump.drain()
    assert world.replaces == 0


def test_space_during_edit_does_not_start_another(world):
    world.press(*GHBDTN)
    world.pump.drain()
    world.pump.edited(10.0, 10.1)
    world.now = 10.2
    world.key("Space", t=10.05)
    world.pump.drain()
    assert (world.replaces, world.sets) == (0, [])
    assert world.handled[-1] == Key("Space", Act.DOWN, 10.05)  # движок нажатие видел


def test_double_tap_during_edit_does_not_start_another(world):
    world.type(*GHBDTN)
    end = world.now + 1.0
    world.pump.edited(world.now, end)
    world.tap_shift()
    world.tap_shift()
    assert world.now < end
    assert world.replaces == 0


def test_release_during_edit_keeps_word(world):
    world.press(*GHBDTN)
    world.pump.drain()
    world.pump.edited(9.8, 10.0)
    world.key("KeyN", Act.UP, t=9.9)
    world.now = 10.1
    world.key("Space")
    world.pump.drain()
    assert world.replaces == 1


def test_own_edit_can_be_undone(world):
    """Пробел, с которого началась правка, сам раньше её конца, но места он не теряет."""
    world.press(*GHBDTN, "Space")
    world.edits = [(10.0, 10.1)]
    world.pump.drain()
    world.now = 10.2
    world.edits = []
    world.tap_shift()
    world.tap_shift()
    assert world.replaces == 2
    assert "ghbdtn" in world.exceptions


def test_undo_after_key_during_edit_is_blocked(world):
    """Откат стёр бы чужой текст: после правки место курсора неизвестно."""
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1
    world.pump.edited(10.0, 10.1)
    world.key("KeyH", t=10.05)
    world.key("KeyH", Act.UP, t=10.06)
    world.now = 10.2
    world.pump.drain()
    world.tap_shift()
    world.tap_shift()
    assert world.replaces == 1


# --- приостановка


def test_secure_input_drops_keys_and_resets(world):
    world.key("ShiftLeft")
    world.pump.drain()
    world.secure = True
    world.press("KeyA")
    world.key("ShiftLeft", Act.UP)
    world.pump.drain()
    assert world.handled == [Key("ShiftLeft", Act.DOWN, 10.0), APP]
    world.secure = False
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1
    assert not world.engine._shift_held


def test_secure_input_forgets_word(world):
    world.type(*GHBDTN)
    world.secure = True
    world.pump.drain()
    world.secure = False
    world.type("Space")
    assert world.replaces == 0


def test_empty_drain_sees_suspension_once(world):
    """Событий в защищённом поле может не быть совсем: drain зовёт таймер."""
    world.secure = True
    for _ in range(3):
        world.pump.drain()
    assert world.handled == [APP]
    world.secure = False
    for _ in range(3):
        world.pump.drain()
    assert world.handled == [APP, APP, LayoutChanged("us")]


def test_focus_during_suspension_is_remembered(world):
    other = FocusChanged("com.example.other")
    world.secure = True
    world.pump.drain()
    world.pump.focus(FocusChanged("com.example.first"))
    world.pump.focus(other)
    world.pump.drain()
    assert world.handled == [APP]
    world.secure = False
    world.pump.drain()
    assert world.handled == [APP, other, LayoutChanged("us")]


def test_layout_changed_during_suspension(world):
    world.secure = True
    world.pump.drain()
    world.change_layout("ru")
    world.pump.drain()
    world.secure = False
    world.pump.drain()
    assert world.handled == [APP, APP, LayoutChanged("ru")]


def test_secure_input_starts_before_edit(world):
    """Поле пароля получило фокус, пока пробел разбирался."""
    world.press(*GHBDTN)
    world.pump.drain()
    world.key("Space")
    answers = iter([False])
    world.secure_input = lambda: next(answers, True)
    world.pump.drain()
    assert (world.replaces, world.sets) == (0, [])


def test_third_layout_is_ignored(world, caplog):
    world.change_layout("")
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    world.tap_shift()
    assert world.handled == [APP]
    assert (world.replaces, world.sets) == (0, [])
    world.change_layout("us")
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1
    assert caplog.text == ""


def test_third_layout_visited_between_drains(world):
    """К разбору раскладка уже прежняя, но буквы набраны в третьей."""
    world.change_layout("")
    world.press(*GHBDTN, "Space")
    world.change_layout("us")
    world.pump.drain()
    assert world.replaces == 0
    assert LayoutChanged("") not in world.handled
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1


def test_lost_return_from_third_layout(world):
    """Уведомление о возврате потерялось: пустая очередь и обычная раскладка снимают запрет."""
    world.pump.put(LayoutChanged(""))
    world.pump.drain()
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1


def test_start_on_third_layout(tmp_path, caplog):
    world = World(tmp_path, layout="")
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    world.tap_shift()
    assert world.handled == []
    world.layout = "us"  # уведомления ещё нет, клавиши уже идут
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.handled[:2] == [APP, LayoutChanged("us")]
    assert world.replaces == 1
    assert caplog.text == ""


def test_third_layout_left_before_first_drain(tmp_path, caplog):
    """Движок создан на третьей раскладке и сам о возврате не узнал бы."""
    world = World(tmp_path, layout="", first_drain=False)
    world.layout = "us"
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1
    assert caplog.text == ""


# --- потери и ошибки


def test_tap_lost_resets_word(world):
    world.press(*GHBDTN)
    world.key("ShiftLeft")
    world.pump.put(TapLost())
    world.pump.drain()
    assert world.handled[-1] == APP
    world.press("Space")
    world.pump.drain()
    assert world.replaces == 0
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1


def test_put_from_other_thread_keeps_order(world):
    events = [Key("KeyA", Act.DOWN if i % 2 else Act.UP, float(i)) for i in range(1000)]
    thread = threading.Thread(target=lambda: [world.pump.put(event) for event in events])
    thread.start()
    while thread.is_alive():
        world.pump.drain()
    thread.join()
    world.pump.drain()
    assert world.handled == events


def test_focus_and_layout_keep_order_with_keys(world):
    other = FocusChanged("com.example.other")
    first, second = Key("KeyA", Act.DOWN, 10.0), Key("KeyB", Act.DOWN, 10.0)
    world.pump.put(first)
    world.pump.focus(other)
    world.pump.put(LayoutChanged("ru"))
    world.pump.put(second)
    world.layout = "ru"
    world.pump.drain()
    assert world.handled == [first, other, LayoutChanged("ru"), second]


def test_handler_error_does_not_stop_drain(world, caplog):
    def fail():
        world.on_replace = lambda: None
        raise RuntimeError(SECRET)

    world.on_replace = fail
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert "RuntimeError" in caplog.text
    assert SECRET not in caplog.text
    world.change_layout("us")
    world.press("KeyA", "Enter", *GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 2


@pytest.mark.parametrize("broken", ["secure_input", "current"])
def test_failed_check_blocks_edit_and_drain_goes_on(world, caplog, broken):
    def fail():
        raise OSError(SECRET)

    setattr(world, broken, fail)
    with caplog.at_level(logging.DEBUG):
        world.press(*GHBDTN, "Space")
        world.pump.drain()
        world.pump.drain()
    assert (world.replaces, world.sets) == (0, [])
    assert len(caplog.records) == 1 and "OSError" in caplog.text  # таймер не засыпает лог повторами
    assert SECRET not in caplog.text
    delattr(world, broken)
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert world.replaces == 1


def test_check_fails_inside_may_edit(world):
    world.press(*GHBDTN)
    world.pump.drain()
    world.key("Space")
    answers = iter([False])
    world.secure_input = lambda: next(answers)  # второй вопрос — StopIteration
    world.pump.drain()
    assert (world.replaces, world.sets) == (0, [])


def test_nested_drain_does_not_reorder(world):
    """Печать может прокрутить цикл Qt, и таймер позовёт drain изнутри разбора."""
    late = Key("KeyA", Act.DOWN, 10.0)

    seen = []

    def nested():
        world.pump.put(late)
        world.pump.drain()
        seen.append(late in world.handled)

    world.on_replace = nested
    world.press(*GHBDTN, "Space")
    world.pump.drain()
    assert seen == [False]
    assert world.handled[-1] == late


def test_selection_is_not_touched_in_suspension(world):
    world.secure = True
    world.tap_shift()
    world.tap_shift()
    assert world.selection_calls == 0
    world.secure = False
    world.tap_shift()
    world.tap_shift()
    assert world.selection_calls == 1
