import logging
import stat
import threading
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, QThread
from PyQt6.QtWidgets import QApplication, QLabel

from switcher.core.events import Act, FocusChanged, Key, LayoutChanged
from switcher.core.keymap import PC_TABLE
from switcher.macos import app, bundle, interface, permissions, tap
from switcher.macos import service as service_module
from switcher.macos.codes import CODE_TO_KEYCODE
from switcher.macos.interface import Interface
from switcher.macos.permissions import Permissions
from switcher.macos.tap import EventTap, Press, RawEvent, TapLost
from test_tap import FakeQuartz, Keyboard

ABC, US = "com.apple.keylayout.ABC", "com.apple.keylayout.US"
RU = "com.apple.keylayout.Russian"
GHBDTN = [f"Key{c}" for c in "GHBDTN"]
EDITOR = FocusChanged("org.telegram.desktop")
SECRET = "тайна"


class FakeTis:
    """Вместо switcher.macos.tis: живая раскладка не читается и не меняется."""

    def __init__(self):
        self.enabled = [ABC, US, RU]
        self.selected = ABC
        self.secure = False
        self.tables = {US: {"KeyA": ("z", "Z")}}
        self.callback = None
        self.subscribed = False

    def current_id(self):
        return self.selected

    def enabled_ids(self):
        return list(self.enabled)

    def select(self, source_id):
        self.selected = source_id

    def symbols(self, source_id):
        return self.tables.get(source_id, {})

    def secure_input(self):
        return self.secure

    def observe(self, callback):
        self.callback, self.subscribed = callback, True
        return SimpleNamespace(stop=lambda: setattr(self, "subscribed", False))

    def change(self, source_id):
        self.selected = source_id
        self.callback()


class FakeTap:
    def __init__(self, sink):
        self.sink = sink
        self.on = False
        self.works = True
        self.starts = 0
        self.missed = True  # ответ missed_press
        self.remembers = 0

    def remember_count(self):
        self.remembers += 1

    def missed_press(self):
        return self.missed

    def listening(self):
        return self.on

    def start(self):
        self.starts += 1
        self.on = self.works
        return self.on

    def stop(self):
        self.on = False


class FakeFocus:
    def __init__(self, on_focus):
        self.send = on_focus
        self.on = False

    def start(self):
        self.on = True
        self.send(EDITOR)

    def stop(self):
        self.on = False

    def recent(self):
        return [EDITOR.app_class]


class FakeWake:
    """Вместо switcher.macos.wake: `callback()` — Mac проснулся."""

    def __init__(self):
        self.callback = None
        self.subscribed = False

    def observe(self, callback):
        self.callback, self.subscribed = callback, True
        return SimpleNamespace(stop=lambda: setattr(self, "subscribed", False))


class FakeLogin:
    def is_enabled(self):
        return False

    def set_enabled(self, enabled):
        raise AssertionError("автозапуск без просьбы человека")


class FakeDict:
    def __init__(self, *words):
        self.words = words

    def check(self, word):
        return word.lower() in self.words


class FakeSelectionSystem:
    """Вместо AxFocus и Pasteboard: о выделении программа не отвечает."""

    def __init__(self):
        self.answer = None
        self.count = 0
        self.contents = "моё"
        self.on_sleep = lambda: None

    def selected_text(self):
        return self.answer

    def sleep(self, seconds):
        self.on_sleep()

    def save(self):
        return self.contents

    def restore(self, saved):
        self.write(saved)

    def change_count(self):
        return self.count

    def text(self):
        return self.contents

    def write(self, text):
        self.contents = text
        self.count += 1


@pytest.fixture
def system(monkeypatch):
    """Всё, чем приложение касается системы, подменено."""
    state = SimpleNamespace(
        tis=FakeTis(), wake=FakeWake(), posted=[], requests=[], opened=[],
        permissions=Permissions(True, True))
    monkeypatch.setattr(app, "tis", state.tis)
    monkeypatch.setattr(service_module, "tis", state.tis)
    monkeypatch.setattr(service_module, "wake", state.wake)
    monkeypatch.setattr(interface, "LoginItem", FakeLogin)
    monkeypatch.setattr(interface, "installed_apps", list)
    monkeypatch.setattr(app, "EventTap", FakeTap)
    monkeypatch.setattr(app, "FocusWatcher", FakeFocus)
    monkeypatch.setattr(app, "load_dictionaries",
                        lambda: {"us": FakeDict("hello"), "ru": FakeDict("привет")})
    state.selection = FakeSelectionSystem()
    monkeypatch.setattr(app, "AxFocus", lambda: state.selection)
    monkeypatch.setattr(app, "Pasteboard", lambda: state.selection)
    state.timers = []
    monkeypatch.setattr(app, "_later", lambda seconds, callback: state.timers.append(callback))
    real_selection = app.MacSelection
    monkeypatch.setattr(app, "MacSelection", lambda *args, **kwargs: real_selection(
        *args, sleep=state.selection.sleep, **kwargs))
    real = app.MacEmitter
    monkeypatch.setattr(app, "MacEmitter", lambda layouts, on_edit: real(
        layouts, post=state.posted.append, on_edit=on_edit, caps_lock=lambda: False,
        sleep=lambda seconds: None))
    monkeypatch.setattr(permissions, "check", lambda: state.permissions)
    monkeypatch.setattr(permissions, "request_accessibility",
                        lambda: state.requests.append("accessibility"))
    monkeypatch.setattr(permissions, "request_input_monitoring",
                        lambda: state.requests.append("input_monitoring"))
    monkeypatch.setattr(permissions, "open_settings", state.opened.append)
    return state


@pytest.fixture
def runtime(system, tmp_path):
    return app.build_engine(tmp_path)


@pytest.fixture
def service(qapp, runtime):
    service = app.Service(runtime)
    yield service
    service.stop()


def type_word(runtime, *codes):
    now = time.monotonic
    for code in codes:
        runtime.tap.sink(Press(Key(code, Act.DOWN, now()), frozenset()))
        runtime.tap.sink(Key(code, Act.UP, now()))


def text(posted):
    return "".join(out.text for out in posted if out.down)


def deliver():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall.value)


# --- build_engine


def test_build_touches_nothing(system, runtime, tmp_path):
    assert (runtime.tap.starts, runtime.focus.on, system.tis.subscribed) == (0, False, False)
    assert system.requests == [] and system.posted == []
    assert list(tmp_path.iterdir()) == []


def test_word_is_fixed_after_wake_up(qapp, system, runtime):
    runtime.focus.send(EDITOR)
    type_word(runtime, *GHBDTN, "Space")
    assert system.posted == []  # из потока перехвата разбор не идёт
    deliver()
    assert text(system.posted) == "привет"
    assert system.tis.selected == RU


def test_word_after_unseen_erase_is_fixed(system, runtime):
    """Человек стёр старый текст и начал печатать: первое слово исправляется."""
    runtime.focus.send(EDITOR)
    type_word(runtime, "Backspace", *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


def test_queue_is_drained_in_main_thread(qapp, runtime, monkeypatch):
    threads = []
    monkeypatch.setattr(runtime.pump, "drain", lambda: threads.append(QThread.currentThread()))
    thread = threading.Thread(target=lambda: runtime.tap.sink(TapLost()))
    thread.start()
    thread.join()
    assert threads == []
    deliver()
    assert threads == [qapp.thread()]


def test_focus_is_handled_at_once(system, runtime, monkeypatch):
    seen = []
    monkeypatch.setattr(runtime.engine, "handle", seen.append)
    runtime.focus.send(EDITOR)
    assert EDITOR in seen


def test_macos_rules_and_user_file(system, tmp_path):
    path = tmp_path / "Library/Application Support/MSwitcher/apps.toml"
    path.parent.mkdir(parents=True)
    path.write_text('[apps]\n"org.telegram.desktop" = "off"\n')
    runtime = app.build_engine(tmp_path)
    for name in ("com.apple.dt.Xcode", "org.telegram.desktop"):
        runtime.focus.send(FocusChanged(name))
        type_word(runtime, *GHBDTN, "Space")
        runtime.pump.drain()
    assert system.posted == []


def test_engine_uses_system_symbols(system, tmp_path, monkeypatch):
    system.tis.tables = {RU: {"Backslash": ("ё", "Ё")}}
    monkeypatch.setattr(app, "load_dictionaries",
                        lambda: {"us": FakeDict(), "ru": FakeDict("ёлка")})
    runtime = app.build_engine(tmp_path)
    runtime.focus.send(EDITOR)
    type_word(runtime, "Backslash", "KeyK", "KeyR", "KeyF", "Space")
    runtime.pump.drain()
    assert text(system.posted) == "ёлка"


def double_shift(runtime):
    for act in (Act.DOWN, Act.UP, Act.DOWN, Act.UP):
        runtime.tap.sink(Key("ShiftLeft", act, time.monotonic()))
    runtime.pump.drain()


def test_selection_is_converted(system, runtime):
    system.selection.answer = "ghbdtn"
    runtime.focus.send(EDITOR)
    double_shift(runtime)
    assert text(system.posted) == "привет"
    assert system.tis.selected == RU


def test_no_selection_presses_nothing(system, runtime):
    system.selection.answer = ""
    runtime.focus.send(EDITOR)
    double_shift(runtime)
    assert system.posted == []


def test_selection_is_not_touched_in_secure_input(system, runtime):
    """Защищённый ввод включился, пока программа отвечала про выделение."""
    def answer():
        system.tis.secure = True
        return "ghbdtn"

    system.selection.selected_text = answer
    runtime.focus.send(EDITOR)
    double_shift(runtime)
    assert system.posted == []


@pytest.mark.parametrize("event", [None, "key", "focus"])
def test_late_copy_is_undone_unless_human_acted(system, runtime, event):
    runtime.focus.send(EDITOR)
    double_shift(runtime)
    assert len(system.timers) == 1
    if event == "key":
        type_word(runtime, "KeyC")
    elif event == "focus":
        runtime.focus.send(FocusChanged("com.apple.Safari"))
    system.selection.write("ghbdtn")
    system.timers.pop()()
    assert system.selection.contents == ("моё" if event is None else "ghbdtn")
    assert system.timers == []


def test_later_uses_main_loop(qapp):
    calls = []
    app._later(0.01, lambda: calls.append(QThread.currentThread()))
    assert calls == []
    deadline = time.monotonic() + 2
    while not calls and time.monotonic() < deadline:
        qapp.processEvents()
    assert calls == [qapp.thread()]


@pytest.mark.parametrize("interrupted", [True, False])
def test_typing_during_clipboard_exchange_stops_paste(system, runtime, interrupted):
    """Нажатие между Cmd+C и Cmd+V: вставка попала бы уже не в выделение."""
    selection = system.selection
    waits = []

    def on_sleep():
        waits.append(True)
        if len(waits) == 1:
            if interrupted:
                type_word(runtime, "Backspace")
            selection.write("ghbdtn")  # ответ программы на Cmd+C

    selection.on_sleep = on_sleep
    runtime.focus.send(EDITOR)
    double_shift(runtime)
    # Cmd+C и Cmd+V
    assert len([out for out in system.posted if out.down]) == (1 if interrupted else 2)
    # после нажатия в буфере мог быть и собственный Cmd+C человека: не возвращаем
    assert selection.contents == ("ghbdtn" if interrupted else "моё")
    system.posted.clear()
    system.tis.selected = ABC
    runtime.pump.put(LayoutChanged("us"))
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"  # не вставляли — место курсора не потеряно


@pytest.mark.parametrize("mode", [None, "manual", "auto"])
@pytest.mark.parametrize(("name", "copies"), [
    ("com.microsoft.VSCode", False), ("com.jetbrains.pycharm", False),
    ("org.telegram.desktop", True),
])
def test_copy_is_not_pressed_in_code_editors(system, tmp_path, name, copies, mode):
    """Режим, который выбрал человек, на это не влияет, как и добавленная им программа."""
    if mode is not None:
        path = tmp_path / "Library/Application Support/MSwitcher/apps.toml"
        path.parent.mkdir(parents=True)
        path.write_text(f'[apps]\n"{name}" = "{mode}"\n')
    runtime = app.build_engine(tmp_path)
    runtime.focus.send(FocusChanged(name))
    double_shift(runtime)
    assert bool(system.posted) is copies
    system.posted.clear()
    system.selection.answer = "ghbdtn"
    double_shift(runtime)
    assert text(system.posted) == "привет"


def test_no_dictionary(system, tmp_path, monkeypatch):
    def fail():
        raise LookupError(SECRET)

    monkeypatch.setattr(app, "load_dictionaries", fail)
    with pytest.raises(app.NotReady) as info:
        app.build_engine(tmp_path)
    assert "словар" in info.value.reason and SECRET not in info.value.reason


def test_engine_is_built_without_layout(system, tmp_path):
    """Раскладку человек может добавить и потом: это не повод не запускаться."""
    system.tis.enabled = [ABC]
    assert app.build_engine(tmp_path).layouts.missing() == ["ru"]


def test_reload_rules_uses_macos_defaults(system, runtime, tmp_path):
    def type_in(name):
        system.posted.clear()
        system.tis.selected = ABC
        runtime.pump.put(LayoutChanged("us"))
        runtime.focus.send(FocusChanged(name))
        type_word(runtime, *GHBDTN, "Space")
        runtime.pump.drain()
        return text(system.posted)

    path = tmp_path / "Library/Application Support/MSwitcher/apps.toml"
    path.parent.mkdir(parents=True)
    path.write_text('[apps]\n"org.telegram.desktop" = "off"\n')
    assert type_in("org.telegram.desktop") == "привет"
    runtime.control.reload_rules()
    assert type_in("org.telegram.desktop") == ""
    assert type_in("com.apple.dt.Xcode") == ""
    assert type_in("com.apple.Notes") == "привет"


def test_terminal_words_are_fixed_and_selection_is_not_touched(system, runtime):
    system.selection.answer = "ghbdtn"
    runtime.focus.send(FocusChanged("com.apple.Terminal"))
    double_shift(runtime)
    assert system.posted == [] and system.selection.count == 0
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


# --- раскладка


def test_layout_change_reaches_engine(system, runtime, service, monkeypatch):
    service.start()
    seen = []
    monkeypatch.setattr(runtime.engine, "handle", seen.append)
    system.tis.change(RU)
    assert seen == [LayoutChanged("ru")]


def test_table_follows_variant_of_same_language(system, runtime, service, monkeypatch):
    """ABC -> США: код тот же, событие None, а символы другие."""
    service.start()
    tables, lost = [], []
    monkeypatch.setattr(runtime.engine, "set_table", tables.append)
    monkeypatch.setattr(runtime.engine, "lose_position", lambda: lost.append(True))
    system.tis.change(US)
    assert [table.us["KeyA"] for table in tables] == [("z", "Z")]
    assert lost == [True]


def test_same_table_keeps_word(system, runtime, service, monkeypatch):
    service.start()
    lost = []
    monkeypatch.setattr(runtime.engine, "lose_position", lambda: lost.append(True))
    system.tis.change(RU)
    system.tis.change(ABC)
    assert lost == []


def test_layout_error_does_not_leave_callback(system, service, caplog):
    """Исключение ушло бы в Objective-C, а оттуда с сообщением в системный журнал."""
    service.start()

    def fail():
        raise OSError(SECRET)

    system.tis.enabled_ids = fail
    system.tis.callback()
    assert "OSError" in caplog.text and SECRET not in caplog.text


def test_added_layout_updates_table(system, runtime, service, monkeypatch):
    """Набор раскладок изменился без смены текущей: уведомления нет, замечает таймер."""
    service.start()
    tables, lost = [], []
    monkeypatch.setattr(runtime.engine, "set_table", tables.append)
    monkeypatch.setattr(runtime.engine, "lose_position", lambda: lost.append(True))
    system.tis.enabled = [US, RU]
    service.watch()
    service.watch()
    assert [table.us["KeyA"] for table in tables] == [("z", "Z")]
    assert lost == [True]


def test_typed_word_is_parsed_with_previous_table(system, runtime, service, monkeypatch):
    service.start()
    steps = []
    monkeypatch.setattr(runtime.engine, "handle", lambda event: steps.append("key"))
    monkeypatch.setattr(runtime.engine, "set_table", lambda table: steps.append("table"))
    runtime.tap.sink(Key("KeyG", Act.UP, time.monotonic()))
    system.tis.enabled = [US, RU]
    service.watch()
    assert steps == ["key", "table"]


def test_missing_layout_sets_reason(system, tmp_path, qapp):
    system.tis.enabled = [ABC]
    runtime = app.build_engine(tmp_path)
    service = app.Service(runtime)
    service.start()
    state = runtime.control.state()
    assert not state.available and state.reason == "Нет раскладки «Русская»"
    assert service.needs_setup and runtime.tap.starts == 0
    system.tis.enabled = [ABC, RU]  # человек добавил раскладку
    service.watch()
    assert runtime.control.state().available and runtime.tap.on and not service.needs_setup
    type_word(runtime, "Space", *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"
    system.tis.enabled = [RU]
    service.watch()
    assert runtime.control.state().reason == "Нет раскладки «ABC»" and not runtime.tap.on
    service.stop()


# --- перехват и разрешения


def test_start_and_stop(system, runtime, service):
    service.start()
    assert runtime.tap.on and runtime.focus.on and system.tis.subscribed and system.wake.subscribed
    assert service.listening
    service.stop()
    service.stop()
    assert not (runtime.tap.on or runtime.focus.on or system.tis.subscribed)
    assert not system.wake.subscribed
    assert not (service.drain_timer.isActive() or service.watch_timer.isActive())


def test_timers(service):
    service.start()
    assert service.drain_timer.interval() == 250 and service.drain_timer.isActive()
    assert service.watch_timer.interval() == 2000 and service.watch_timer.isActive()


def test_dead_tap_is_restarted(system, runtime, service):
    service.start()
    type_word(runtime, "Space", *GHBDTN)
    runtime.tap.on = False  # поток закончился сам
    service.watch()
    assert runtime.tap.on
    type_word(runtime, "Space")
    runtime.pump.drain()
    assert system.posted == []  # часть слова могла пройти мимо
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


def test_word_started_before_launch_is_skipped(system, runtime, service):
    service.start()
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert system.posted == []


def test_working_tap_is_left_alone(system, runtime, service):
    service.start()
    type_word(runtime, "Space", *GHBDTN)
    runtime.pump.drain()
    service.watch()
    assert runtime.tap.starts == 1
    type_word(runtime, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


def test_permissions_are_never_requested(system, runtime, service):
    """Системные окна вызывает только кнопка «Открыть» в окне разрешений."""
    for granted in (Permissions(False, False), Permissions(True, False)):
        system.permissions = granted
        service.start()
        service.watch()
    assert system.requests == [] and system.opened == []
    assert runtime.tap.starts == 0  # сам запуск перехвата тоже показал бы запрос


@pytest.mark.parametrize(("granted", "reason"), [
    ((False, True), "Нужно разрешение «Универсальный доступ»"),
    ((True, False), "Нужно разрешение «Мониторинг ввода»"),
    ((False, False), "Нужны разрешения «Универсальный доступ» и «Мониторинг ввода»"),
])
def test_revoked_permission_stops_tap_and_sets_reason(system, runtime, service, granted, reason):
    service.start()
    system.permissions = Permissions(*granted)
    service.watch()
    assert not runtime.tap.on and not service.listening
    state = runtime.control.state()
    assert (state.available, state.reason) == (False, reason)
    assert service.needs_setup


def test_restored_permission_starts_tap(system, runtime, service):
    service.start()
    type_word(runtime, "Space", *GHBDTN[:3])
    system.permissions = Permissions(True, False)
    service.watch()
    system.permissions = Permissions(True, True)
    service.watch()
    assert runtime.tap.on and runtime.control.state().available
    type_word(runtime, *GHBDTN[3:], "Space", *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"  # начатое до перерыва слово пропущено


def test_wrong_location_stops_work(system, runtime):
    service = app.Service(runtime, located=False)
    service.start()
    assert runtime.tap.starts == 0 and service.needs_setup
    assert "«Программы»" in runtime.control.state().reason
    service.stop()


def test_failed_tap_offers_restart(system, runtime, service):
    runtime.tap.works = False
    failures = []
    service.tap_failed.connect(lambda: failures.append(True))
    service.start()
    service.watch()
    assert len(failures) == 2  # и для окна, которое открыли позже
    assert service.needs_setup and service.needs_restart
    assert "перезапустите" in runtime.control.state().reason
    system.permissions = Permissions(True, False)
    service.watch()
    assert service.needs_setup and not service.needs_restart


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(service_module, "time", SimpleNamespace(monotonic=lambda: clock.now),
                        raising=False)
    return clock


def attempts(runtime, service, clock, seconds):
    """Таймер службы отработал столько секунд; паузы перед каждой новой попыткой."""
    pauses, last = [], clock.now
    for _ in range(seconds // 2):
        clock.now += 2
        starts = runtime.tap.starts
        service.watch()
        if runtime.tap.starts > starts:
            pauses.append(clock.now - last)
            last = clock.now
    return pauses


def test_failed_tap_is_retried_less_often(system, runtime, service, clock):
    """Зависший запуск держит главный поток: меню должно успевать отвечать."""
    runtime.tap.works = False
    service.start()
    assert attempts(runtime, service, clock, 90) == [2, 4, 8, 16, 30, 30]


def test_changes_are_noticed_between_attempts(system, runtime, service, clock):
    runtime.tap.works = False
    service.start()
    attempts(runtime, service, clock, 30)
    starts = runtime.tap.starts
    system.tis.enabled = [ABC]
    service.watch()
    assert runtime.control.state().reason == "Нет раскладки «Русская»"
    system.permissions = Permissions(True, False)
    service.watch()
    assert runtime.control.state().reason == "Нужно разрешение «Мониторинг ввода»"
    assert runtime.tap.starts == starts


@pytest.mark.parametrize("event", ["permission", "wake", "success"])
def test_retry_pause_is_reset(system, runtime, service, clock, event):
    runtime.tap.works = False
    service.start()
    attempts(runtime, service, clock, 30)
    starts = runtime.tap.starts
    if event == "permission":
        system.permissions = Permissions(True, False)
        service.watch()
        system.permissions = Permissions(True, True)
        service.watch()
    elif event == "wake":
        system.wake.callback()
    else:
        runtime.tap.works = True
        clock.now += 30
        service.watch()
        assert runtime.tap.on
        runtime.tap.on = runtime.tap.works = False
        starts = runtime.tap.starts
        service.watch()
    assert runtime.tap.starts == starts + 1
    assert attempts(runtime, service, clock, 6) == [2, 4]


def test_wake_restarts_tap(system, runtime, service):
    service.start()
    type_word(runtime, "Space", *GHBDTN)
    system.wake.callback()
    assert runtime.tap.on and runtime.tap.starts == 2
    type_word(runtime, "Space")
    runtime.pump.drain()
    assert system.posted == []  # за время сна нажатия могли пройти мимо


def test_first_word_after_wake_is_fixed(system, runtime, service):
    """Пока перехват стоял, клавиш не нажимали: пропускать слово незачем."""
    service.start()
    type_word(runtime, "Space")
    runtime.tap.missed = False
    system.wake.callback()
    service.drain_timer.timeout.emit()
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


def test_first_word_after_tap_lost_is_skipped_despite_focus(system, runtime, service):
    """Система отключала перехват: в отличие от остановки службой, могло пройти мимо."""
    service.start()
    type_word(runtime, "Space")
    runtime.tap.sink(TapLost())
    runtime.focus.send(FocusChanged(""))
    runtime.focus.send(EDITOR)
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert system.posted == []


def test_first_word_after_wake_is_skipped_if_key_was_missed(system, runtime, service):
    service.start()
    type_word(runtime, "Space")
    system.wake.callback()
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert system.posted == []


def test_word_started_before_sleep_is_forgotten(system, runtime, service):
    service.start()
    type_word(runtime, "Space", "KeyA")
    runtime.tap.missed = False
    system.wake.callback()
    service.drain_timer.timeout.emit()
    type_word(runtime, *GHBDTN, "Space")  # хвост слова, начатого до сна
    runtime.pump.drain()
    assert system.posted == []


AWAY = FocusChanged("")
ORDERS = {
    "focus, wake": (AWAY, EDITOR, "wake"),
    "wake between": (AWAY, "wake", EDITOR),
    "wake, focus": ("wake", AWAY, EDITOR),
    "wake, lock": (AWAY, "wake", EDITOR, AWAY, EDITOR),
    "two pauses": (AWAY, AWAY, "wake", EDITOR),
    "other window first": (FocusChanged("com.apple.Safari"), AWAY, "wake", EDITOR),
}


def sleep_and_wake(system, runtime, service, order):
    for step in ORDERS[order]:
        if step == "wake":
            system.wake.callback()
        else:
            runtime.focus.send(step)
    service.drain_timer.timeout.emit()


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("reason", ["word was started", "press was missed"])
def test_first_word_after_sleep_is_skipped_in_any_order(system, runtime, service, order, reason):
    """Смена окна снимает метку движка, а начало слова на экране остаётся."""
    service.start()
    started = reason == "word was started"
    type_word(runtime, "Space", *(["KeyA"] if started else []))
    runtime.tap.missed = not started
    sleep_and_wake(system, runtime, service, order)
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert system.posted == []
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("last", ["Space", "Enter"])
def test_first_word_after_sleep_is_fixed_in_any_order(system, runtime, service, order, last):
    service.start()
    type_word(runtime, "KeyA", last)
    runtime.tap.missed = False
    sleep_and_wake(system, runtime, service, order)
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


def test_started_word_is_remembered_through_password_field(system, runtime, service):
    """Экран блокировки включает защищённый ввод раньше, чем приходит смена окна."""
    service.start()
    type_word(runtime, "Space", "KeyA")
    runtime.pump.drain()
    runtime.tap.missed = False
    system.tis.secure = True
    runtime.focus.send(AWAY)
    system.wake.callback()
    system.tis.secure = False
    runtime.focus.send(EDITOR)
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert system.posted == []


def test_press_outside_programs_does_not_use_up_skip(system, runtime, service):
    """Клавиша, нажатая до возврата фокуса, в слово не попала."""
    service.start()
    type_word(runtime, "Space", "KeyA")
    runtime.tap.missed = False
    runtime.focus.send(AWAY)
    system.wake.callback()
    type_word(runtime, "Enter")
    runtime.focus.send(EDITOR)
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert system.posted == []


def test_window_change_without_sleep_is_as_before(system, runtime, service):
    service.start()
    type_word(runtime, "Space", "KeyA")
    runtime.focus.send(AWAY)
    runtime.focus.send(EDITOR)
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


def test_word_after_wake_is_fixed_when_tap_starts_later(system, runtime, service):
    service.start()
    type_word(runtime, "Space")
    runtime.tap.missed = runtime.tap.works = False
    system.wake.callback()
    service.drain_timer.timeout.emit()
    runtime.tap.works = True
    service.watch()
    service.drain_timer.timeout.emit()
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == "привет"


@pytest.mark.parametrize("event", ["launch", "dead tap", "permission", "permission after wake"])
def test_other_starts_skip_word_as_before(system, runtime, service, event):
    runtime.tap.missed = False
    service.start()
    if event != "launch":
        type_word(runtime, "Space")
    if event == "dead tap":
        runtime.tap.on = False
    elif event.startswith("permission"):
        system.permissions = Permissions(True, False)
        if event == "permission after wake":
            system.wake.callback()
        else:
            service.watch()
        system.permissions = Permissions(True, True)
    service.watch()
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert system.posted == []


def fixed(system, runtime):
    """Что напечатала правка после ghbdtn и пробела."""
    system.posted.clear()
    system.tis.selected = ABC
    system.tis.callback()
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    return text(system.posted)


def press_with(runtime, code, *held):
    """Сочетание: модификаторы зажали, нажали клавишу и всё отпустили."""
    now = time.monotonic
    for modifier in held:
        runtime.tap.sink(Key(modifier, Act.DOWN, now()))
    runtime.tap.sink(Press(Key(code, Act.DOWN, now()), frozenset(held)))
    for released in (code, *held):
        runtime.tap.sink(Key(released, Act.UP, now()))


def test_word_typed_before_answer_is_skipped(system, runtime, service):
    """Счётчик нажатий опаздывает: пока он не сверен, слово не исправляем."""
    service.start()
    type_word(runtime, "Space")
    runtime.tap.missed = None
    system.wake.callback()
    service.drain_timer.timeout.emit()
    assert fixed(system, runtime) == ""
    runtime.tap.missed = True  # перехват видел нажатие раньше сверки
    service.drain_timer.timeout.emit()
    assert fixed(system, runtime) == "привет"  # пропуск был один


def test_presses_outside_programs_keep_answer(system, runtime, service):
    service.start()
    type_word(runtime, "Space")
    runtime.focus.send(AWAY)
    runtime.tap.missed = False
    system.wake.callback()
    service.drain_timer.timeout.emit()
    runtime.tap.missed = True  # после сверки ввели пароль
    type_word(runtime, "KeyA", "Enter")
    service.drain_timer.timeout.emit()
    runtime.focus.send(EDITOR)
    assert fixed(system, runtime) == "привет"


def test_missed_press_is_remembered_through_second_sleep(system, runtime, service):
    """Мимо прошло нажатие в первом сне, а второй сон прошёл без нажатий."""
    service.start()
    type_word(runtime, "Space")
    runtime.focus.send(AWAY)
    system.wake.callback()
    runtime.tap.missed = True
    system.wake.callback()  # таймер между пробуждениями не успел
    runtime.tap.missed = False
    service.drain_timer.timeout.emit()
    runtime.focus.send(EDITOR)
    assert fixed(system, runtime) == ""


def test_count_is_remembered_by_timer(runtime, service):
    service.start()
    service.drain_timer.timeout.emit()
    assert runtime.tap.remembers == 1


@pytest.mark.parametrize("missed", [False, True])
def test_first_word_after_real_tap_restart(qapp, system, tmp_path, monkeypatch, missed):
    """Настоящий EventTap: от нажатия в системе до правки."""
    monkeypatch.setattr(tap, "Quartz", FakeQuartz())
    keyboard = Keyboard()
    monkeypatch.setattr(app, "EventTap", lambda sink: EventTap(
        sink, moment=keyboard.moment, press_count=keyboard.count))
    runtime = app.build_engine(tmp_path)
    service = app.Service(runtime)

    def work():
        for _ in range(4):
            keyboard.wait(0.25)
            service.drain_timer.timeout.emit()

    def type_codes(*codes):
        for code in codes:
            keyboard.press()
            tap.Quartz.send(RawEvent(tap.Quartz.kCGEventKeyDown, CODE_TO_KEYCODE[code],
                                     0, False, 0, 0))
        runtime.pump.drain()

    try:
        service.start()
        type_codes("KeyA", "Space")
        work()
        runtime.focus.send(AWAY)
        keyboard.wait(3600, asleep=True)
        if missed:
            keyboard.press()
        system.wake.callback()
        work()
        for _ in range(8):  # пароль: перехват его не видит
            keyboard.press()
        runtime.focus.send(EDITOR)
        work()
        type_codes(*GHBDTN, "Space")
        assert text(system.posted) == ("" if missed else "привет")
    finally:
        service.stop()


COMBOS = {"lock": ("KeyQ", "ControlLeft", "MetaLeft"), "save": ("KeyS", "MetaRight"),
          "control": ("KeyA", "ControlRight"), "option": ("Backspace", "AltLeft")}


@pytest.mark.parametrize("combo", COMBOS)
def test_started_word_is_remembered_through_combo(system, runtime, service, combo):
    """По сочетанию движок забывает слово, а начало его на экране осталось."""
    service.start()
    type_word(runtime, "Space", "KeyA")
    press_with(runtime, *COMBOS[combo])
    runtime.tap.missed = False
    sleep_and_wake(system, runtime, service, "wake between")
    assert fixed(system, runtime) == ""
    assert fixed(system, runtime) == "привет"


@pytest.mark.parametrize("combo", COMBOS)
@pytest.mark.parametrize("reason", ["word was started", "press was missed", "not checked yet"])
def test_combo_after_sleep_does_not_use_up_skip(system, runtime, service, combo, reason):
    service.start()
    type_word(runtime, "Space", *(["KeyA"] if reason == "word was started" else []))
    runtime.tap.missed = {"word was started": False, "press was missed": True}.get(reason)
    sleep_and_wake(system, runtime, service, "wake between")
    press_with(runtime, *COMBOS[combo])
    runtime.tap.missed = runtime.tap.missed is not False
    service.drain_timer.timeout.emit()
    assert fixed(system, runtime) == ""
    assert fixed(system, runtime) == "привет"


@pytest.mark.parametrize("combo", COMBOS)
def test_combo_without_sleep_is_as_before(system, runtime, service, combo):
    service.start()
    type_word(runtime, "Space", "KeyA")
    press_with(runtime, *COMBOS[combo])
    assert fixed(system, runtime) == "привет"


def test_press_after_combo_forgets_started_word(system, runtime, service):
    """После сочетания начали и закончили другое слово: после сна пропускать нечего."""
    service.start()
    type_word(runtime, "Space", "KeyA")
    press_with(runtime, *COMBOS["save"])
    type_word(runtime, "KeyA", "Space")
    runtime.tap.missed = False
    sleep_and_wake(system, runtime, service, "wake between")
    assert fixed(system, runtime) == "привет"


def test_wake_error_does_not_leave_callback(system, service, monkeypatch, caplog):
    def fail():
        raise RuntimeError(SECRET)

    service.start()
    monkeypatch.setattr(permissions, "check", fail)
    system.wake.callback()
    assert "RuntimeError" in caplog.text and SECRET not in caplog.text


@pytest.mark.parametrize("stopped", [False, True])
def test_late_copy_after_watch_and_stop(system, runtime, service, stopped):
    """Отложенный возврат буфера переживает проверки службы, но не её остановку."""
    service.start()
    double_shift(runtime)
    service.watch()
    if stopped:
        service.stop()
    system.selection.write("ghbdtn")
    system.timers.pop()()
    assert system.selection.contents == ("ghbdtn" if stopped else "моё")


def test_permissions_are_logged_on_change_only(system, service, caplog):
    caplog.set_level(logging.INFO)
    service.start()
    service.watch()
    assert caplog.text.count("разрешения") == 1


def test_failed_tap_is_logged_once(system, runtime, service, caplog):
    runtime.tap.works = False
    service.start()
    service.watch()
    assert caplog.text.count("перехват не запустился") == 1
    assert runtime.tap.starts == 2


def test_password_field_is_noticed_by_timer(system, runtime, service):
    service.start()
    type_word(runtime, "Space", *GHBDTN)
    runtime.pump.drain()
    system.tis.secure = True
    service.drain_timer.timeout.emit()
    system.tis.secure = False
    type_word(runtime, "Space")
    runtime.pump.drain()
    assert system.posted == []


# --- значок и окна


@pytest.fixture
def ui(service, runtime, tmp_path):
    restarts = []
    ui = Interface(tmp_path, runtime.control, service,
                   restart=lambda: restarts.append(True) or True)
    ui.restarts = restarts
    yield ui
    for window in (ui.settings, ui.exceptions, ui.permissions):
        if window is not None:
            window.close()


def choose(ui, name):
    [action] = [a for a in ui.tray.contextMenu().actions() if a.text() == name]
    action.trigger()


def test_menu_and_click(system, service, ui):
    service.start()
    ui.show()
    names = [a.text() for a in ui.tray.contextMenu().actions() if not a.isSeparator()]
    assert names == ["Настройки", "Исключения", "Автозапуск", "Выйти"]
    ui.tray.activated.emit(ui.tray.ActivationReason.Trigger)  # щелчок только открывает меню
    assert not ui.settings.isVisible()
    choose(ui, "Настройки")
    assert ui.settings.isVisible() and ui.permissions is None


def test_missing_permission_opens_permissions_window(qapp, system, service, ui):
    system.permissions = Permissions(True, False)
    service.start()
    ui.show()
    window = ui.permissions
    assert window.isVisible()  # при запуске — само
    window.close()
    choose(ui, "Настройки")
    assert ui.permissions is window and window.isVisible() and not ui.settings.isVisible()
    assert system.requests == []
    window.rows["input_monitoring"].button.click()
    assert system.requests == ["input_monitoring"] and system.opened == ["input_monitoring"]
    system.permissions = Permissions(True, True)
    window.refresh()  # не дожидаясь своего таймера, служба узнаёт по ready
    assert service.listening
    assert window.isVisible() and not window.close_button.isHidden()  # «Всё готово», само не закрылось
    window.close_button.click()
    assert not window.isVisible()
    choose(ui, "Настройки")
    assert ui.settings.isVisible() and not window.isVisible()


def test_revoked_permission_is_shown_in_open_window(system, service, ui):
    system.permissions = Permissions(True, False)
    service.start()
    ui.show()
    system.permissions = Permissions(True, True)
    ui.permissions.refresh()
    system.permissions = Permissions(False, True)
    ui.permissions.refresh()
    assert ui.permissions.close_button.isHidden()
    assert ui.permissions.rows["accessibility"].mark.text() == "○"


def test_window_is_not_shown_when_everything_is_granted(system, service, ui):
    service.start()
    ui.show()
    assert ui.permissions is None


def test_missing_layout_opens_permissions_window(system, service, ui):
    system.tis.enabled = [ABC]
    service.start()
    ui.show()
    assert any("«Русская»" in label.text() for label in ui.permissions.findChildren(QLabel))


def test_window_does_not_pop_up_during_work(system, service, ui):
    """Право отобрали: окно поверх печати не появляется, причину показывает значок."""
    service.start()
    ui.show()
    system.permissions = Permissions(True, False)
    service.watch()
    assert ui.permissions is None
    assert ui.tray.toolTip() == "MSwitcher: Нужно разрешение «Мониторинг ввода»"


def test_restart_is_offered_when_tap_fails(system, runtime, service, ui):
    system.permissions = Permissions(True, False)
    runtime.tap.works = False
    service.start()
    ui.show()
    system.permissions = Permissions(True, True)
    ui.permissions.refresh()
    assert ui.permissions.isVisible() and not ui.permissions.restart_button.isHidden()
    ui.permissions.restart_button.click()
    assert ui.restarts == [True]


def test_restart_is_offered_in_window_opened_later(system, runtime, service, ui):
    service.start()
    ui.show()
    runtime.tap.on = runtime.tap.works = False
    service.watch()
    choose(ui, "Настройки")
    assert not ui.permissions.restart_button.isHidden()


def start_on_second_attempt(tap):
    """Подмена start(): первая попытка не удаётся, вторая — да."""
    tap.starts += 1
    tap.on = tap.starts > 1
    return tap.on


def test_second_attempt_succeeds_at_launch(system, service, ui, monkeypatch):
    """Перехват поднялся со второго раза: просить человека не о чем, окна нет."""
    monkeypatch.setattr(FakeTap, "start", start_on_second_attempt)
    service.start()
    assert service.needs_restart
    ui.show()
    assert service.listening and ui.permissions is None
    assert ui.tray.toolTip() == "MSwitcher: Автопереключение включено"


def test_second_attempt_succeeds_from_menu(system, runtime, service, ui, monkeypatch):
    service.start()
    ui.show()
    runtime.tap.on, runtime.tap.starts = False, 0
    monkeypatch.setattr(FakeTap, "start", start_on_second_attempt)
    service.watch()
    assert service.needs_restart
    choose(ui, "Настройки")
    assert service.listening and ui.permissions is None
    assert ui.settings.isVisible()


def test_tap_failure_after_closed_window(system, runtime, service, ui, clock):
    """Закрытое окно о новой неудаче не помнит и повторных запусков не вызывает."""
    system.permissions = Permissions(True, False)
    service.start()
    ui.show()
    system.permissions = Permissions(True, True)
    ui.permissions.refresh()
    ui.permissions.close_button.click()
    runtime.tap.on = runtime.tap.works = False
    starts = runtime.tap.starts
    service.watch()
    assert runtime.tap.starts == starts + 1
    choose(ui, "Настройки")
    assert ui.permissions.isVisible() and not ui.permissions.restart_button.isHidden()


def test_quit_item(system, service, runtime, tmp_path, monkeypatch):
    quits = []
    monkeypatch.setattr(QApplication, "quit", lambda: quits.append(True))  # до создания меню
    ui = Interface(tmp_path, runtime.control, service, restart=lambda: True)
    choose(ui, "Выйти")
    assert quits == [True]


def test_icon_is_drawn_in_any_state(system, service, ui):
    service.start()
    working = ui.tray.icon()
    system.permissions = Permissions(True, False)
    service.watch()
    broken = ui.tray.icon()
    assert not working.isNull() and not broken.isNull()
    assert working.pixmap(22, 22).toImage() != broken.pixmap(22, 22).toImage()


def test_failed_restart_is_explained(system, runtime, service, tmp_path, monkeypatch):
    """Помощник не запустился: кнопка не должна молчать."""
    monkeypatch.setattr(bundle, "reopen_after_exit", lambda: False)
    runtime.tap.works = False
    ui = Interface(tmp_path, runtime.control, service, app.restart)
    service.start()
    ui.show()
    ui.permissions.restart_button.click()
    assert ui.permissions.restart_hint.isVisible()
    ui.permissions.close()


def test_window_forgets_tap_failure_after_success(system, runtime, service, ui, clock):
    """О неудаче перехвата, которой больше нет, окно не напоминает."""
    runtime.tap.works = False
    service.start()
    ui.show()
    assert not ui.permissions.restart_button.isHidden()
    runtime.tap.works = True
    clock.now += 4  # показ окна уже потратил вторую попытку, дальше пауза
    service.watch()
    assert ui.permissions.isVisible() and not ui.permissions.close_button.isHidden()
    ui.permissions.close_button.click()
    runtime.tap.on = False
    system.tis.enabled = [ABC]
    service.watch()
    choose(ui, "Настройки")
    assert ui.permissions.isVisible()
    assert ui.permissions.restart_button.isHidden() and ui.permissions.close_button.isHidden()


def test_exceptions_window_uses_macos_catalog(system, service, ui, monkeypatch):
    service.start()
    choose(ui, "Исключения")
    rows = [ui.exceptions.programs_list.item(i).toolTip()
            for i in range(ui.exceptions.programs_list.count())]
    assert "com.microsoft.vscode" in rows
    assert "com.apple.terminal" not in rows and "org.kde.konsole" not in rows
    assert ui.exceptions._icon is interface.bundle_icon


def test_broken_start_is_explained_in_settings(qapp, system, tmp_path):
    ui = Interface(tmp_path, app.BrokenControl("Нет словаря"), None, restart=lambda: None)
    ui.show()
    assert ui.permissions is None
    choose(ui, "Настройки")
    assert ui.settings.down_label.text() == "Нет словаря" and ui.settings.isVisible()
    assert ui.tray.toolTip() == "MSwitcher: Нет словаря"
    ui.settings.close()


@pytest.mark.parametrize("reopened", [True, False])
def test_restart_quits_only_if_app_will_reopen(monkeypatch, reopened):
    quits = []
    monkeypatch.setattr(bundle, "reopen_after_exit", lambda: reopened)
    monkeypatch.setattr(QApplication, "quit", lambda: quits.append(True))
    assert app.restart() is reopened
    assert quits == [True] * reopened


# --- состояние и один экземпляр


def test_service_reports_state(system, service):
    states = []
    service.changed.connect(lambda layout, problem: states.append((layout, problem)))
    system.permissions = Permissions(True, False)
    service.start()
    assert states[-1][0] == "us" and "разрешени" in states[-1][1]
    system.permissions = Permissions(True, True)
    service.watch()
    assert states[-1] == ("us", "")
    system.tis.change(RU)
    assert states[-1] == ("ru", "")
    count = len(states)
    service.watch()
    assert len(states) == count


def test_single_instance(tmp_path):
    first = app.lock_instance(tmp_path)
    data = tmp_path / "Library/Application Support/MSwitcher"
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    assert stat.S_IMODE((data / app.LOCK_NAME).stat().st_mode) == 0o600
    assert app.lock_instance(tmp_path) is None
    first.unlock()
    second = app.lock_instance(tmp_path)
    assert second is not None
    second.unlock()


def test_copy_outside_applications_gives_way(qapp, tmp_path):
    """Человек перенёс приложение в «Программы» и открыл: прежний экземпляр не мешает."""
    quits = []
    lock = app.lock_instance(tmp_path)
    timer = app.give_way(tmp_path, lock, lambda: quits.append(True))
    assert timer.isActive()
    timer.timeout.emit()
    assert quits == []
    second = app.lock_instance(tmp_path)
    assert second is not None
    timer.timeout.emit()
    assert quits == [True]
    timer.stop()
    second.unlock()


def test_lock_failure_is_an_error(tmp_path):
    data = tmp_path / "Library/Application Support/MSwitcher"
    data.parent.mkdir(parents=True)
    data.touch()  # файл на месте каталога
    with pytest.raises(OSError):
        app.lock_instance(tmp_path)


def test_build_failure_becomes_reason(system, tmp_path, monkeypatch, caplog):
    def fail(home):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(app, "build_engine", fail)
    service, problem = app.create_service(tmp_path)
    assert service is None and problem
    assert "RuntimeError" in caplog.text and SECRET not in caplog.text


def test_missing_dictionary_becomes_reason(system, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(app, "load_dictionaries", lambda: (_ for _ in ()).throw(LookupError(SECRET)))
    service, problem = app.create_service(tmp_path)
    assert service is None and "словар" in problem
    assert "словар" in caplog.text and SECRET not in caplog.text


# --- main: система, QApplication и домашний каталог подставные


class FakeApplication:
    """Вместо QApplication: цикл событий не крутится, exec сразу возвращается."""

    quit = staticmethod(lambda: None)
    announces_quit = False  # True — exec шлёт aboutToQuit, как настоящий

    def __init__(self, argv):
        self.argv = argv
        self.quit_slots = []
        self.aboutToQuit = SimpleNamespace(connect=self.quit_slots.append)
        FakeApplication.last = self

    def exec(self):
        assert self.themed
        self.tooltip = FakeApplication.ui.tray.toolTip()
        self.service_listens = FakeApplication.ui.tap_is_on()
        if self.announces_quit:
            for slot in self.quit_slots:
                slot()
            self.listens_after_quit = FakeApplication.ui.tap_is_on()
        return 0


@pytest.fixture
def run_main(qapp, system, tmp_path, monkeypatch, restore_logging, capfd):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(app, "QApplication", FakeApplication)

    monkeypatch.setattr(app, "setup_app", lambda target: setattr(target, "themed", True))

    class SpyInterface(Interface):
        def __init__(self, home, control, service, restart):
            super().__init__(home, control, service, restart)
            self.tap_is_on = lambda: service is not None and service.listening
            FakeApplication.ui = self

    monkeypatch.setattr(app, "Interface", SpyInterface)

    def run():
        code = app.main()
        journal = (tmp_path / "Library/Logs/MSwitcher/mswitcher.log").read_text()
        assert SECRET not in journal + "".join(capfd.readouterr())
        return code, FakeApplication.last, journal

    return run


def test_main_works_and_stops(system, run_main):
    code, application, journal = run_main()
    assert (code, application.tooltip) == (0, "MSwitcher: Автопереключение включено")
    assert application.service_listens
    assert "запуск" in journal and "остановлен" in journal
    assert not system.tis.subscribed


def test_quit_stops_tap(system, run_main):
    """«Выйти» завершает цикл Qt, а с ним перехват и процесс."""
    application = run_main()[1]
    assert application.service_listens
    assert not FakeApplication.ui.tap_is_on()


def test_about_to_quit_stops_tap(system, run_main, monkeypatch):
    """При выходе из системы exec может и не вернуться: останавливает сам сигнал."""
    monkeypatch.setattr(FakeApplication, "announces_quit", True)
    application = run_main()[1]
    assert application.service_listens and not application.listens_after_quit


def test_main_survives_success_of_second_attempt(system, run_main, monkeypatch):
    monkeypatch.setattr(FakeTap, "start", start_on_second_attempt)
    code, application, _ = run_main()
    assert code == 0 and application.service_listens
    assert application.tooltip == "MSwitcher: Автопереключение включено"


def test_main_without_dictionary(system, run_main, monkeypatch):
    def fail():
        raise LookupError(SECRET)

    monkeypatch.setattr(app, "load_dictionaries", fail)
    code, application, _ = run_main()
    assert code == 0 and "словар" in application.tooltip


def test_main_outside_applications(system, run_main, monkeypatch, tmp_path):
    monkeypatch.setattr(bundle, "location_ok", lambda: False)
    code, application, _ = run_main()
    assert code == 0 and "«Программы»" in application.tooltip
    assert not application.service_listens


def test_main_ignores_qt_arguments(run_main, monkeypatch):
    """-platformpluginpath загрузил бы чужой код так же, как переменная окружения."""
    monkeypatch.setattr("sys.argv", ["MSwitcher", "-platformpluginpath", "/чужое"])
    assert run_main()[1].argv == ["MSwitcher"]


@pytest.mark.parametrize("step", ["observe", "focus", "watch"])
def test_main_shows_failed_start(system, run_main, monkeypatch, step):
    def fail(*args):
        raise RuntimeError(SECRET)

    owner, name = {"observe": (system.tis, "observe"), "focus": (FakeFocus, "start"),
                   "watch": (permissions, "check")}[step]
    monkeypatch.setattr(owner, name, fail)
    code, application, journal = run_main()
    assert code == 0
    assert application.tooltip == "MSwitcher: Ошибка запуска, подробности в журнале"
    assert "RuntimeError" in journal and "in fail" in journal
    assert not system.tis.subscribed


def test_stop_goes_on_after_error(system, runtime, service, monkeypatch, caplog):
    def fail():
        raise RuntimeError(SECRET)

    service.start()
    monkeypatch.setattr(runtime.tap, "stop", fail)
    service.stop()
    assert not runtime.focus.on and not system.tis.subscribed
    assert "RuntimeError" in caplog.text and SECRET not in caplog.text
