import pytest

from switcher.core.engine import Engine
from switcher.core.events import Act, Click, FocusChanged, Key, LayoutChanged
from switcher.core.keymap import PC_TABLE, KeyTable, Stroke
from switcher.core.rules import DEFAULT_APPS, DEFAULT_PREFIXES, AppRules, Mode
from switcher.core.store import ExceptionStore, StateStore

GHBDTN = ["KeyG", "KeyH", "KeyB", "KeyD", "KeyT", "KeyN"]
# «Авто» в ru: Shift+F, D, N, J
AVTO = [("KeyF", True), ("KeyD", False), ("KeyN", False), ("KeyJ", False)]
# «исправление» набрано в us
BCGHFDKTYBT = [f"Key{c.upper()}" for c in "bcghfdktybt"]
LEFT = (Stroke("ArrowLeft", False),)
RIGHT = (Stroke("ArrowRight", False),)


def strokes(codes, shift=False):
    return tuple(Stroke(c, shift) for c in codes)


class FakeDict:
    def __init__(self, *words):
        self._words = set(words)

    def check(self, word):
        return word in self._words or word.lower() in self._words


DICTS = {
    "us": FakeDict("hello", "world"),
    "ru": FakeDict("привет", "исправление"),
}


class Recorder:
    """Все порты пишут вызовы в один список, чтобы видеть порядок."""

    def __init__(self, layout="us", selection=None):
        self.calls = []
        self.layout = layout
        self.selection_result = selection
        self.selection_calls = 0
        self.sets = 0
        self.fail_set_no = None  # номер вызова set (с 1), который падает


    # Emitter
    def replace(self, n, strokes, *, before=()):
        self.calls.append(("replace", tuple(before), n, tuple(strokes)))

    # Layouts
    def current(self):
        return self.layout

    def set(self, code):
        self.sets += 1
        if self.sets == self.fail_set_no:
            raise RuntimeError("busctl упал")
        self.layout = code
        self.calls.append(("set", code))

    # Selection
    def convert_if_selected(self):
        self.selection_calls += 1
        return self.selection_result


class Harness:
    def __init__(self, tmp_path, app="org.telegram.desktop", layout="us", selection=None,
                 apps=None, dicts=DICTS, no_selection=frozenset(), **engine_args):
        self.port = Recorder(layout, selection)
        self.exceptions = ExceptionStore(tmp_path / "exceptions.txt")
        self.state = StateStore(tmp_path / "state.json")
        self.engine = Engine(
            emitter=self.port,
            layouts=self.port,
            selection=self.port,
            dicts=dicts,
            rules=AppRules({**DEFAULT_APPS, **(apps or {})}, dict(DEFAULT_PREFIXES), no_selection),
            exceptions=self.exceptions,
            state=self.state,
            **engine_args,
        )
        self.t = 0.0
        self.engine.handle(FocusChanged(app))

    def _tick(self):
        self.t += 1.0
        return self.t

    def press(self, code):
        t = self._tick()
        self.engine.handle(Key(code, Act.DOWN, t))
        self.engine.handle(Key(code, Act.UP, t + 0.01))

    def type(self, codes, shift=False):
        if shift:
            self.engine.handle(Key("ShiftLeft", Act.DOWN, self._tick()))
        for c in codes:
            self.press(c)
        if shift:
            self.engine.handle(Key("ShiftLeft", Act.UP, self._tick()))

    def type_pairs(self, pairs):
        for code, shift in pairs:
            self.type([code], shift=shift)

    def single_tap(self):
        t = self._tick()
        self.engine.handle(Key("ShiftLeft", Act.DOWN, t))
        self.engine.handle(Key("ShiftLeft", Act.UP, t + 0.1))

    def double_tap(self):
        t = self._tick()
        for dt in (0.0, 0.2):
            self.engine.handle(Key("ShiftLeft", Act.DOWN, t + dt))
            self.engine.handle(Key("ShiftLeft", Act.UP, t + dt + 0.05))

    def layout_changed(self, layout):
        self.port.layout = layout
        self.engine.handle(LayoutChanged(layout))


AUTOFIX = [("set", "ru"), ("replace", LEFT, 6, strokes(GHBDTN) + RIGHT)]


def test_autocorrect_on_space(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX


def test_autocorrect_keeps_shift(tmp_path):
    h = Harness(tmp_path)
    h.type(["KeyG"], shift=True)
    h.type(GHBDTN[1:] + ["Space"])
    expected = (Stroke("KeyG", True),) + strokes(GHBDTN[1:]) + RIGHT
    assert h.port.calls == [("set", "ru"), ("replace", LEFT, 6, expected)]


def test_no_autocorrect_in_manual_app(tmp_path):
    h = Harness(tmp_path, app="jetbrains-pycharm")
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []


def test_no_autocorrect_when_disabled(tmp_path):
    h = Harness(tmp_path)
    assert h.engine.toggle_auto() is False
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []
    assert h.engine.toggle_auto() is True
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX


def test_enter_does_not_correct(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Enter"])
    h.type(["Space"])
    assert h.port.calls == []


def test_ctrl_combo_resets_word(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN)
    t = h._tick()
    h.engine.handle(Key("ControlLeft", Act.DOWN, t))
    h.engine.handle(Key("KeyA", Act.DOWN, t + 0.01))
    h.engine.handle(Key("KeyA", Act.UP, t + 0.02))
    h.engine.handle(Key("ControlLeft", Act.UP, t + 0.03))
    h.type(["Space"])
    assert h.port.calls == []


def test_mixed_word_tail(tmp_path):
    h = Harness(tmp_path, layout="ru")
    h.type_pairs(AVTO)
    h.layout_changed("us")  # Caps Lock посреди слова
    h.type(BCGHFDKTYBT + ["Space"])
    assert h.port.calls == [
        ("set", "ru"),
        ("replace", LEFT, 11, strokes(BCGHFDKTYBT) + RIGHT),
    ]


def test_single_tap_switches_layout(tmp_path):
    h = Harness(tmp_path)
    h.single_tap()
    assert h.port.calls == [("set", "ru")]
    h.single_tap()
    assert h.port.calls == [("set", "ru"), ("set", "us")]


def test_double_tap_undoes_autocorrect_and_learns(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.double_tap()
    assert h.port.calls[2:] == [
        ("set", "us"),  # первый тап
        ("set", "ru"),  # двойной вернул раскладку до первого тапа
        ("set", "us"),
        ("replace", LEFT, 6, strokes(GHBDTN) + RIGHT),
    ]
    assert "ghbdtn" in h.exceptions
    # повторный набор больше не исправляется
    del h.port.calls[:]
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []


def test_double_tap_undo_mixed_word(tmp_path):
    h = Harness(tmp_path, layout="ru")
    h.type_pairs(AVTO)
    h.layout_changed("us")
    h.type(BCGHFDKTYBT + ["Space"])
    h.double_tap()
    assert h.port.calls[2:] == [
        ("set", "us"),
        ("set", "ru"),
        ("set", "us"),
        ("replace", LEFT, 11, strokes(BCGHFDKTYBT) + RIGHT),
    ]
    assert "автоbcghfdktybt" in h.exceptions


def test_double_tap_undo_tail_in_two_layouts(tmp_path):
    """Хвост набран в двух раскладках: стрелка влево — в первой пачке, вправо — в последней."""
    h = Harness(tmp_path, layout="ru")
    h.type(["KeyB"])  # «и» в ru
    h.layout_changed("us")
    h.type(["KeyC", "KeyG", "KeyH", "KeyF", "KeyD"])
    h.layout_changed("ru")
    h.type(["KeyK", "KeyT", "KeyY", "KeyB", "KeyT", "Space"])
    assert h.port.calls == [
        ("set", "ru"),
        ("replace", LEFT, 10, strokes(BCGHFDKTYBT[1:]) + RIGHT),
    ]
    h.double_tap()
    assert h.port.calls[4:] == [
        ("set", "us"),
        ("replace", LEFT, 10, strokes(["KeyC", "KeyG", "KeyH", "KeyF", "KeyD"])),
        ("set", "ru"),
        ("replace", (), 0, strokes(["KeyK", "KeyT", "KeyY", "KeyB", "KeyT"]) + RIGHT),
    ]


def test_key_after_autocorrect_blocks_undo(tmp_path):
    h = Harness(tmp_path, selection=None)
    h.type(GHBDTN + ["Space"])
    h.type(["KeyA"])
    h.double_tap()
    assert not any(c[0] == "replace" and c[2] == 6 for c in h.port.calls[2:])
    assert "ghbdtn" not in h.exceptions


def test_double_tap_selection_when_tracker_empty(tmp_path):
    h = Harness(tmp_path, selection="ru")
    h.type(GHBDTN)
    h.engine.handle(Click(h._tick()))  # курсор переставлен: слова под ним не знаем
    h.double_tap()
    assert h.port.calls == [("set", "ru"), ("set", "us"), ("set", "ru")]
    assert h.port.selection_calls == 1


def test_double_tap_tracker_word_before_selection(tmp_path):
    h = Harness(tmp_path, selection="ru")
    h.type(GHBDTN)
    h.double_tap()
    assert h.port.selection_calls == 0  # буфер обмена и Ctrl+C не трогаем
    assert h.port.calls[2:] == [("set", "ru"), ("replace", (), 6, strokes(GHBDTN))]


def test_double_tap_converts_tracker_word(tmp_path):
    h = Harness(tmp_path, app="jetbrains-pycharm")
    h.type(GHBDTN)
    h.double_tap()
    assert h.port.calls[2:] == [
        ("set", "ru"),
        ("replace", (), 6, strokes(GHBDTN)),
    ]
    assert h.port.selection_calls == 0
    # слово в трекере теперь в ru: повторный двойной тап возвращает его в us
    h.double_tap()
    assert h.port.calls[-2:] == [
        ("set", "us"),
        ("replace", (), 6, strokes(GHBDTN)),
    ]


def test_double_tap_completed_last_word(tmp_path):
    h = Harness(tmp_path, app="jetbrains-pycharm")
    h.type(GHBDTN + ["Space"])
    h.double_tap()
    assert h.port.calls[2:] == [
        ("set", "ru"),
        ("replace", LEFT, 6, strokes(GHBDTN) + RIGHT),
    ]


def test_terminal_double_tap_skips_selection(tmp_path):
    h = Harness(tmp_path, app="org.kde.konsole", selection="ru")
    h.type(GHBDTN)
    h.double_tap()
    assert h.port.selection_calls == 0
    assert h.port.calls[2:] == [
        ("set", "ru"),
        ("replace", (), 6, strokes(GHBDTN)),
    ]


def test_off_mode_ignores_taps(tmp_path):
    h = Harness(tmp_path, app="steam_app_1", selection="ru")
    h.type(GHBDTN + ["Space"])
    h.single_tap()
    h.type(GHBDTN)
    h.double_tap()
    assert h.port.calls == []
    assert h.port.selection_calls == 0


def test_learning_by_retype(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.type(["Backspace"] * 7)
    h.layout_changed("us")
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX
    assert "ghbdtn" in h.exceptions


def test_partial_erase_does_not_learn(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.type(["Backspace"] * 6)  # пробел и 5 букв: слово стёрто не целиком
    h.layout_changed("us")
    h.type(GHBDTN[1:] + ["Space"])
    assert "ghbdtn" not in h.exceptions


def test_same_word_again_without_erase_is_corrected(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.layout_changed("us")
    h.type(GHBDTN + ["Space"])  # новое слово рядом, а не перенабор стёртого
    assert h.port.calls == AUTOFIX * 2
    assert "ghbdtn" not in h.exceptions


def test_retype_in_other_layout_does_not_learn(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.type(["Backspace"] * 7)
    h.type(GHBDTN + ["Space"])  # раскладка осталась ru: набрано «привет»
    assert h.port.calls == AUTOFIX
    assert "ghbdtn" not in h.exceptions


def test_click_clears_last_auto(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.engine.handle(Click(h._tick()))
    h.double_tap()
    assert h.port.calls[2:] == [("set", "us"), ("set", "ru")]
    assert "ghbdtn" not in h.exceptions


def test_focus_change_clears_last_auto(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.engine.handle(FocusChanged("org.telegram.desktop"))
    h.double_tap()
    assert h.port.calls[2:] == [("set", "us"), ("set", "ru")]
    assert "ghbdtn" not in h.exceptions


def test_layout_changed_does_not_reset_word(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN[:3])
    h.layout_changed("ru")
    h.layout_changed("us")
    h.type(GHBDTN[3:] + ["Space"])
    assert h.port.calls == AUTOFIX


@pytest.mark.parametrize("mode_app", ["org.telegram.desktop", "jetbrains-pycharm"])
def test_double_tap_with_nothing_does_only_layout(tmp_path, mode_app):
    h = Harness(tmp_path, app=mode_app)
    h.double_tap()
    assert h.port.calls == [("set", "ru"), ("set", "us")]


# --- порядок: сначала раскладка, затем одна пачка «Backspace + клавиши» ---


def test_autocorrect_set_failure_erases_nothing(tmp_path):
    h = Harness(tmp_path)
    h.port.fail_set_no = 1
    with pytest.raises(RuntimeError):
        h.type(GHBDTN + ["Space"])
    assert h.port.calls == []


def test_double_tap_set_failure_erases_nothing(tmp_path):
    h = Harness(tmp_path, app="org.kde.konsole")
    h.type(GHBDTN)
    h.port.fail_set_no = 3  # первый тап, отмена первого тапа, раскладка слова
    with pytest.raises(RuntimeError):
        h.double_tap()
    assert not any(c[0] == "replace" for c in h.port.calls)


def test_undo_set_failure_erases_nothing(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.port.fail_set_no = 4  # 1 — автоисправление, 2–3 — тапы, 4 — раскладка отката
    with pytest.raises(RuntimeError):
        h.double_tap()
    assert [c for c in h.port.calls if c[0] == "replace"] == [AUTOFIX[1]]


def test_terminal_double_tap_without_word_does_nothing_more(tmp_path):
    h = Harness(tmp_path, app="org.kde.konsole", selection="ru")
    h.double_tap()
    assert h.port.calls == [("set", "ru"), ("set", "us")]
    assert h.port.selection_calls == 0


@pytest.mark.parametrize("terminal", [
    "kitty", "org.wezfurlong.wezterm", "com.mitchellh.ghostty", "org.kde.yakuake",
])
def test_more_terminals_never_use_selection(tmp_path, terminal):
    h = Harness(tmp_path, app=terminal, selection="ru")
    h.double_tap()
    assert h.port.selection_calls == 0


def test_no_selection_program_works_like_usual_one(tmp_path):
    """Слова, откат и самообучение — как везде; выделение — никогда."""
    h = Harness(tmp_path, app="Some.Terminal", selection="ru",
                no_selection=frozenset({"some.terminal"}))
    h.double_tap()
    assert h.port.selection_calls == 0
    assert h.port.calls == [("set", "ru"), ("set", "us")]
    del h.port.calls[:]
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX
    h.double_tap()
    assert h.port.calls[-1] == ("replace", LEFT, 6, strokes(GHBDTN) + RIGHT)
    assert "ghbdtn" in h.exceptions
    h.engine.handle(FocusChanged("org.telegram.desktop"))
    h.double_tap()
    assert h.port.selection_calls == 1


# --- двойной тап на смешанном слове ---


def test_double_tap_mixed_word_rewrites_tail_into_first_layout(tmp_path):
    h = Harness(tmp_path, app="jetbrains-pycharm", layout="ru")
    h.type_pairs(AVTO)
    h.layout_changed("us")
    h.type(BCGHFDKTYBT)
    h.double_tap()
    assert h.port.calls[-2:] == [("set", "ru"), ("replace", (), 11, strokes(BCGHFDKTYBT))]
    # слово теперь однородное (ru): следующий двойной тап переводит его целиком в us
    h.double_tap()
    whole = tuple(Stroke(c, s) for c, s in AVTO) + strokes(BCGHFDKTYBT)
    assert h.port.calls[-2:] == [("set", "us"), ("replace", (), 15, whole)]


# --- слово, сконвертированное вручную, и неизвестный префикс ---


def test_manually_converted_word_not_autocorrected_back(tmp_path):
    h = Harness(tmp_path, layout="ru")
    h.type(GHBDTN)  # «привет» в ru
    h.double_tap()  # человек сам перевёл его в us: ghbdtn
    assert h.port.calls[-2:] == [("set", "us"), ("replace", (), 6, strokes(GHBDTN))]
    count = len(h.port.calls)
    h.type(["Space"])
    assert len(h.port.calls) == count


def test_word_after_backspace_past_known_text_not_autocorrected(tmp_path):
    h = Harness(tmp_path)
    h.type(["Backspace"])  # на экране было «aa»: стёрли то, чего трекер не видел
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []
    h.type(GHBDTN + ["Space"])  # после пробела слово снова полностью известно
    assert h.port.calls == AUTOFIX


def test_word_after_unseen_erase_autocorrected_when_allowed(tmp_path):
    h = Harness(tmp_path, skip_after_unseen_erase=False)
    h.type(["Backspace"])
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX


def test_lost_position_not_autocorrected_when_unseen_erase_allowed(tmp_path):
    h = Harness(tmp_path, skip_after_unseen_erase=False)
    h.engine.lose_position()
    h.type(["Backspace"])
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []


def test_repeat_backspace_erases_in_tracker(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["KeyQ", "KeyQ"])
    t = h._tick()
    h.engine.handle(Key("Backspace", Act.DOWN, t))
    h.engine.handle(Key("Backspace", Act.REPEAT, t + 0.5))
    h.engine.handle(Key("Backspace", Act.UP, t + 0.6))
    h.type(["Space"])
    assert h.port.calls == AUTOFIX


# --- игры и окна без класса ---


def test_unknown_fullscreen_window_is_off(tmp_path):
    h = Harness(tmp_path, selection="ru")
    h.engine.handle(FocusChanged("some.game", fullscreen=True))
    h.single_tap()
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []


def test_leaving_fullscreen_restores_mode(tmp_path):
    h = Harness(tmp_path)
    h.engine.handle(FocusChanged("some.game", fullscreen=True))
    h.engine.handle(FocusChanged("some.game", fullscreen=False))
    h.single_tap()
    assert h.port.calls == [("set", "ru")]  # auto: тап снова работает


def test_explicit_auto_app_fullscreen_still_auto(tmp_path):
    h = Harness(tmp_path, apps={"google-chrome": Mode.AUTO})  # запись "auto" из apps.toml
    h.engine.handle(FocusChanged("google-chrome", fullscreen=True))
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX


def test_no_window_resets_word_and_mode(tmp_path):
    h = Harness(tmp_path)  # telegram: неизвестная программа — auto
    h.type(GHBDTN)
    h.engine.handle(FocusChanged(""))  # экран блокировки
    h.type(["Space"])
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []  # слово сброшено, пустой класс — off


# --- залипшие модификаторы ---


def test_focus_change_forgets_held_ctrl(tmp_path):
    h = Harness(tmp_path)
    h.engine.handle(Key("ControlLeft", Act.DOWN, h._tick()))  # отпускание ушло другому окну
    h.engine.handle(FocusChanged("org.telegram.desktop"))
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX


def test_focus_change_forgets_held_shift(tmp_path):
    h = Harness(tmp_path)
    h.engine.handle(Key("ShiftLeft", Act.DOWN, h._tick()))
    h.engine.handle(FocusChanged("org.telegram.desktop"))
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX  # без Shift: строчные


def test_single_tap_disabled(tmp_path):
    h = Harness(tmp_path)
    h.engine.set_single_shift(False)
    h.single_tap()
    h.type(["KeyA"])
    h.single_tap()
    assert h.port.calls == []


def test_double_tap_with_single_disabled(tmp_path):
    h = Harness(tmp_path)
    h.engine.set_single_shift(False)
    h.type(GHBDTN)
    h.double_tap()
    # первый тап раскладку не трогал — откатывать нечего; set только для целевой
    assert h.port.calls == [("set", "ru"), ("replace", (), 6, strokes(GHBDTN))]


def test_double_tap_undo_with_single_disabled(tmp_path):
    h = Harness(tmp_path)
    h.engine.set_single_shift(False)
    h.type(GHBDTN + ["Space"])
    h.double_tap()
    assert h.port.calls[2:] == [("set", "us"), ("replace", LEFT, 6, strokes(GHBDTN) + RIGHT)]
    assert "ghbdtn" in h.exceptions


def test_reload_rules_applies_to_current_window(tmp_path):
    h = Harness(tmp_path, app="x")  # неизвестная программа — auto
    h.engine.reload_rules(AppRules({**DEFAULT_APPS, "x": Mode.MANUAL}, dict(DEFAULT_PREFIXES)))
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []
    h.engine.reload_rules(AppRules(dict(DEFAULT_APPS), dict(DEFAULT_PREFIXES)))
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX


def test_reload_rules_keeps_fullscreen(tmp_path):
    h = Harness(tmp_path)
    h.engine.handle(FocusChanged("game", fullscreen=True))
    h.engine.reload_rules(AppRules(dict(DEFAULT_APPS), dict(DEFAULT_PREFIXES)))
    h.single_tap()
    assert h.port.calls == []  # полноэкранное неизвестное окно по-прежнему off


def test_state(tmp_path):
    h = Harness(tmp_path)
    assert h.engine.state() == (True, True)
    h.engine.set_auto(False)
    assert h.engine.state() == (False, True)
    h.engine.set_single_shift(False)
    assert h.engine.state() == (False, False)
    assert StateStore(tmp_path / "state.json").single_shift is False
    h.engine.set_auto(True)
    assert h.engine.state() == (True, False)
    assert h.engine.toggle_auto() is False
    assert h.engine.state() == (False, False)


def test_undo_forgotten_even_if_learning_fails(tmp_path):
    """Запись исключения упала после отката: второй двойной тап ведёт себя как после
    удачного отката (переводит слово из трекера), а не откатывает то же исправление снова."""

    def second_double_tap(h):
        h.type(GHBDTN + ["Space"])
        h.double_tap()
        calls = len(h.port.calls)
        h.double_tap()
        return h.port.calls[calls:]

    expected = second_double_tap(Harness(tmp_path / "ok"))
    h = Harness(tmp_path / "fail")
    h.type(GHBDTN + ["Space"])

    def fail(word):
        raise PermissionError("exceptions.txt")

    h.exceptions.add = fail
    with pytest.raises(PermissionError):
        h.double_tap()
    calls = len(h.port.calls)
    h.double_tap()
    assert h.port.calls[calls:] == expected


# --- двойной тап по слову из исключений ---


@pytest.mark.parametrize("space", [[], ["Space"]])
def test_double_tap_returns_word_from_exceptions(tmp_path, space):
    h = Harness(tmp_path)
    h.exceptions.add("ghbdtn")
    h.exceptions.add("vbh")
    h.type(GHBDTN + space)
    assert h.port.calls == []
    h.double_tap()
    before, after = (LEFT, RIGHT) if space else ((), ())
    assert h.port.calls[-2:] == [("set", "ru"), ("replace", before, 6, strokes(GHBDTN) + after)]
    assert h.exceptions.words() == ["vbh"]
    h.type(["Space"])
    h.layout_changed("us")
    del h.port.calls[:]
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX  # снова исправляется само


def test_double_tap_exception_key_is_word_before_conversion(tmp_path):
    """Ключ — без регистра и краевых знаков, по таблице системы, как при добавлении."""
    h = Harness(tmp_path, layout="ru", dicts=YOLKA_DICTS, table=APPLE)
    h.exceptions.add("ёлка")
    h.exceptions.add("krf")
    h.type(YOLKA[:1], shift=True)
    h.type(YOLKA[1:])
    h.type(["Digit1"], shift=True)
    h.double_tap()
    assert h.exceptions.words() == ["krf"]


def test_undo_then_double_tap_takes_word_back_from_exceptions(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.double_tap()  # откат по-прежнему добавляет
    assert h.exceptions.words() == ["ghbdtn"]
    h.double_tap()  # человек передумал
    assert h.exceptions.words() == []


def test_denied_double_tap_keeps_exception(tmp_path):
    h, gate = gated(tmp_path, allowed=False)
    h.exceptions.add("ghbdtn")
    h.type(GHBDTN)
    h.double_tap()
    assert h.exceptions.words() == ["ghbdtn"]


def test_failed_conversion_keeps_exception(tmp_path):
    h = Harness(tmp_path, app="org.kde.konsole")
    h.exceptions.add("ghbdtn")
    h.type(GHBDTN)
    h.port.fail_set_no = 3
    with pytest.raises(RuntimeError):
        h.double_tap()
    assert h.exceptions.words() == ["ghbdtn"]


def test_selection_does_not_touch_exceptions(tmp_path):
    h = Harness(tmp_path, selection="ru")
    h.exceptions.add("ghbdtn")
    h.double_tap()
    assert h.port.selection_calls == 1
    assert h.exceptions.words() == ["ghbdtn"]


@pytest.mark.parametrize("error", [
    PermissionError("ghbdtn"), UnicodeDecodeError("utf-8", b"ghbdtn", 0, 1, "ghbdtn")])
def test_exceptions_file_error_does_not_stop_conversion(tmp_path, caplog, error):
    def fail(word):
        raise error

    h = Harness(tmp_path)
    h.exceptions.add("ghbdtn")
    h.exceptions.remove = fail
    h.type(GHBDTN)
    h.double_tap()
    assert h.port.calls[-1] == ("replace", (), 6, strokes(GHBDTN))
    assert type(error).__name__ in caplog.text and "ghbdtn" not in caplog.text
    h.double_tap()  # слово в трекере уже переведено: возвращается обратно
    assert h.port.calls[-2] == ("set", "us")


# --- разрешение на правку ---


class Gate:
    """may_edit с управляемым ответом; на каждый вопрос запоминает, сколько вызовов портов
    уже было — видно и число вопросов, и их место в порядке."""

    def __init__(self, allowed=True):
        self.allowed = allowed
        self.port = None
        self.asked_after = []

    def __call__(self):
        self.asked_after.append(len(self.port.calls))
        return self.allowed


def gated(tmp_path, allowed=True, **kwargs):
    gate = Gate(allowed)
    h = Harness(tmp_path, may_edit=gate, **kwargs)
    gate.port = h.port
    return h, gate


def test_autofix_skipped_when_edit_not_allowed(tmp_path):
    h, gate = gated(tmp_path, allowed=False)
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == []
    assert gate.asked_after == [0]


def test_autofix_asks_once_before_layout(tmp_path):
    h, gate = gated(tmp_path)
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX
    assert gate.asked_after == [0]


def test_next_word_fixed_after_skipped_one(tmp_path):
    h, gate = gated(tmp_path, allowed=False)
    h.type(GHBDTN + ["Space"])
    gate.allowed = True
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX


def test_skipped_word_stays_in_tracker(tmp_path):
    h, gate = gated(tmp_path, allowed=False)
    h.type(GHBDTN + ["Space"])
    gate.allowed = True
    h.double_tap()  # слово не исправлено: это не откат, а перевод слова под курсором
    assert h.port.calls == [("set", "ru"), ("set", "us")] + AUTOFIX
    assert "ghbdtn" not in h.exceptions


def test_gate_not_asked_when_nothing_to_fix(tmp_path):
    h, gate = gated(tmp_path)
    h.type(["KeyH", "KeyE", "KeyL", "KeyL", "KeyO", "Space"])
    h.engine.set_auto(False)
    h.type(GHBDTN + ["Space"])
    h.engine.set_auto(True)
    h.engine.handle(FocusChanged("jetbrains-pycharm"))  # manual
    h.type(GHBDTN + ["Space"])
    h.engine.handle(FocusChanged("org.kde.konsole"))  # терминал: слова нет, выделение нельзя
    h.double_tap()
    h.engine.handle(FocusChanged("steam_app_1"))  # off
    h.type(GHBDTN)
    h.double_tap()
    assert gate.asked_after == []


def test_learning_does_not_ask_gate(tmp_path):
    h, gate = gated(tmp_path)
    h.type(GHBDTN + ["Space"])
    gate.allowed = False
    h.type(["Backspace"] * 7)
    h.layout_changed("us")
    h.type(GHBDTN + ["Space"])
    assert "ghbdtn" in h.exceptions  # запись в исключения — не правка
    assert gate.asked_after == [0]


def test_double_tap_denied_restores_layout_only(tmp_path):
    h, gate = gated(tmp_path, allowed=False)
    h.type(GHBDTN)
    h.double_tap()
    assert h.port.calls == [("set", "ru"), ("set", "us")]
    assert len(gate.asked_after) == 1
    gate.allowed = True
    h.double_tap()  # слово в трекере осталось прежним
    assert h.port.calls[4:] == [("set", "ru"), ("replace", (), 6, strokes(GHBDTN))]


def test_double_tap_asks_once_before_word_layout(tmp_path):
    h, gate = gated(tmp_path)
    h.type(GHBDTN)
    h.double_tap()
    assert gate.asked_after == [2]  # после двух тапов, до раскладки слова


def test_denied_double_tap_does_not_mark_word_manual(tmp_path):
    h, gate = gated(tmp_path, allowed=False)
    h.type(GHBDTN)
    h.double_tap()
    gate.allowed = True
    h.type(["Space"])
    assert h.port.calls[2:] == AUTOFIX


def test_undo_denied_keeps_fix_for_retry(tmp_path):
    h, gate = gated(tmp_path)
    h.type(GHBDTN + ["Space"])
    gate.allowed = False
    h.double_tap()
    assert h.port.calls[2:] == [("set", "us"), ("set", "ru")]
    assert "ghbdtn" not in h.exceptions
    gate.allowed = True
    h.double_tap()
    assert h.port.calls[6:] == [("set", "us"), ("replace", LEFT, 6, strokes(GHBDTN) + RIGHT)]
    assert "ghbdtn" in h.exceptions
    assert gate.asked_after == [0, 4, 6]


def test_undo_in_two_layouts_asks_once(tmp_path):
    h, gate = gated(tmp_path, layout="ru")
    h.type(["KeyB"])
    h.layout_changed("us")
    h.type(["KeyC", "KeyG", "KeyH", "KeyF", "KeyD"])
    h.layout_changed("ru")
    h.type(["KeyK", "KeyT", "KeyY", "KeyB", "KeyT", "Space"])
    h.double_tap()
    assert len([c for c in h.port.calls if c[0] == "replace"]) == 3  # правка и откат в две пачки
    assert gate.asked_after == [0, 4]


def test_selection_denied_is_not_touched(tmp_path):
    h, gate = gated(tmp_path, allowed=False, selection="ru")
    h.double_tap()
    assert h.port.calls == [("set", "ru"), ("set", "us")]
    assert h.port.selection_calls == 0
    gate.allowed = True
    h.double_tap()
    assert h.port.selection_calls == 1
    assert gate.asked_after == [2, 4]


def test_single_tap_ignores_gate(tmp_path):
    h, gate = gated(tmp_path, allowed=False)
    h.single_tap()
    assert h.port.calls == [("set", "ru")]
    assert gate.asked_after == []


# --- место курсора неизвестно ---


def test_lose_position_skips_current_word_only(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN[:3])
    h.engine.lose_position()
    h.type(GHBDTN[3:] + ["Space"])
    assert h.port.calls == []
    h.type(GHBDTN + ["Space"])
    assert h.port.calls == AUTOFIX


def test_lose_position_skips_tail_that_looks_like_word(tmp_path):
    h = Harness(tmp_path)
    h.type(["KeyA"])
    h.engine.lose_position()
    h.type(GHBDTN + ["Space"])  # слева от «ghbdtn» на экране есть ещё текст
    assert h.port.calls == []


def test_lose_position_forgets_fix_for_undo(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.engine.lose_position()
    h.double_tap()
    assert h.port.calls[2:] == [("set", "us"), ("set", "ru")]  # откат стёр бы чужой текст
    assert "ghbdtn" not in h.exceptions


def test_lose_position_forgets_fix_for_learning(tmp_path):
    h = Harness(tmp_path)
    h.type(GHBDTN + ["Space"])
    h.engine.lose_position()
    h.type(["Backspace"] * 7)
    h.layout_changed("us")
    h.type(GHBDTN + ["Space"])
    assert "ghbdtn" not in h.exceptions


def test_lose_position_keeps_taps(tmp_path):
    h = Harness(tmp_path)
    h.engine.handle(Key("ShiftLeft", Act.DOWN, 1.0))
    h.engine.lose_position()
    h.engine.handle(Key("ShiftLeft", Act.UP, 1.1))
    assert h.port.calls == [("set", "ru")]
    h.engine.lose_position()
    h.engine.handle(Key("ShiftLeft", Act.DOWN, 1.2))
    h.engine.handle(Key("ShiftLeft", Act.UP, 1.3))
    assert h.port.calls == [("set", "ru"), ("set", "us")]  # двойной вернул раскладку


# --- таблица клавиш ---

APPLE = KeyTable(PC_TABLE.us, {**PC_TABLE.ru, "Backslash": ("ё", "Ё")})
YOLKA = ["Backslash", "KeyK", "KeyR", "KeyF"]  # «ёлка» на раскладке Apple
YOLKA_DICTS = {"us": FakeDict(), "ru": FakeDict("ёлка")}
YOLKA_FIX = [("set", "ru"), ("replace", LEFT, 4, strokes(YOLKA) + RIGHT)]


def test_engine_uses_table(tmp_path):
    h = Harness(tmp_path, dicts=YOLKA_DICTS, table=APPLE)
    h.type(YOLKA + ["Space"])
    assert h.port.calls == YOLKA_FIX


def test_set_table_replaces_table(tmp_path):
    h = Harness(tmp_path, dicts=YOLKA_DICTS)
    h.type(YOLKA + ["Space"])
    assert h.port.calls == []  # на ПК Backslash в ru — не «ё»
    h.engine.set_table(APPLE)
    h.type(YOLKA + ["Space"])
    assert h.port.calls == YOLKA_FIX


def yolka_typed_in_ru(tmp_path):
    """«ёлка» набрана в ru, а словарь знает только us-вариант: исправление ru -> us."""
    h = Harness(tmp_path, layout="ru", dicts={"us": FakeDict("krf"), "ru": FakeDict()},
                table=APPLE)
    h.type(YOLKA + ["Space"])
    assert h.port.calls == [("set", "us"), ("replace", LEFT, 4, strokes(YOLKA) + RIGHT)]
    return h


def test_undo_exception_key_uses_table(tmp_path):
    h = yolka_typed_in_ru(tmp_path)
    h.double_tap()
    assert "ёлка" in h.exceptions


def test_learned_exception_key_uses_table(tmp_path):
    h = yolka_typed_in_ru(tmp_path)
    h.type(["Backspace"] * 5)
    h.layout_changed("ru")
    h.type(YOLKA + ["Space"])
    assert "ёлка" in h.exceptions
