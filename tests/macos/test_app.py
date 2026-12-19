import logging
import stat
import threading
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, QThread
from PyQt6.QtWidgets import QApplication

from switcher.core.events import Act, FocusChanged, Key, LayoutChanged
from switcher.core.keymap import PC_TABLE
from switcher.macos import app, permissions
from switcher.macos.permissions import Permissions
from switcher.macos.tap import Press, TapLost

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
        tis=FakeTis(), posted=[], requests=[], permissions=Permissions(True, True))
    monkeypatch.setattr(app, "tis", state.tis)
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
    for name in ("com.apple.Terminal", "org.telegram.desktop"):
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
def test_typing_during_clipboard_exchange_loses_position(system, runtime, interrupted):
    """Нажатие между Cmd+C и Cmd+V: где курсор, неизвестно, следующее слово не исправляем."""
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
    assert len([out for out in system.posted if out.down]) == 2  # Cmd+C и Cmd+V
    assert selection.contents == "моё"
    system.posted.clear()
    system.tis.selected = ABC
    runtime.pump.put(LayoutChanged("us"))
    type_word(runtime, *GHBDTN, "Space")
    runtime.pump.drain()
    assert text(system.posted) == ("" if interrupted else "привет")


def test_no_dictionary(system, tmp_path, monkeypatch):
    def fail():
        raise LookupError(SECRET)

    monkeypatch.setattr(app, "load_dictionaries", fail)
    with pytest.raises(app.NotReady) as info:
        app.build_engine(tmp_path)
    assert "словар" in info.value.reason and SECRET not in info.value.reason


def test_no_layout(system, tmp_path):
    system.tis.enabled = [ABC]
    with pytest.raises(app.NotReady) as info:
        app.build_engine(tmp_path)
    assert "русск" in info.value.reason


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


# --- перехват и разрешения


def test_start_and_stop(system, runtime, service):
    service.start()
    assert runtime.tap.on and runtime.focus.on and system.tis.subscribed
    assert service.listening
    service.stop()
    service.stop()
    assert not (runtime.tap.on or runtime.focus.on or system.tis.subscribed)
    assert not (service.drain_timer.isActive() or service.watch_timer.isActive())


def test_timers(service):
    service.start()
    assert service.drain_timer.interval() == 250 and service.drain_timer.isActive()
    assert service.watch_timer.interval() >= 1000 and service.watch_timer.isActive()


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


def test_each_request_is_shown_once(system, runtime, service):
    system.permissions = Permissions(False, False)
    service.start()
    for _ in range(3):
        service.watch()
    assert system.requests == ["accessibility"]
    system.permissions = Permissions(True, False)
    for _ in range(3):
        service.watch()
    assert system.requests == ["accessibility", "input_monitoring"]
    assert runtime.tap.starts == 0  # сам запуск перехвата тоже показал бы запрос
    system.permissions = Permissions(True, True)
    service.watch()
    assert runtime.tap.on


def test_revoked_permission_stops_tap(system, runtime, service):
    service.start()
    system.permissions = Permissions(False, True)
    service.watch()
    assert not runtime.tap.on and not service.listening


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


# --- значок и один экземпляр


def test_icon_has_only_quit(qapp, monkeypatch):
    icon = app.StatusIcon()
    actions = icon.contextMenu().actions()
    assert [action.text() for action in actions] == ["Выйти"]
    quits = []
    monkeypatch.setattr(QApplication, "quit", lambda: quits.append(True))
    icon = app.StatusIcon()
    icon.contextMenu().actions()[0].trigger()
    assert quits == [True]


def test_icon_shows_problem(qapp):
    icon = app.StatusIcon()
    icon.show_state("ru", "")
    assert icon.toolTip() == "MSwitcher: работает"
    icon.show_state("", "нет словаря")
    assert icon.toolTip() == "MSwitcher: нет словаря"
    assert not icon.icon().isNull()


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

    def __init__(self, argv):
        self.argv = argv
        self.aboutToQuit = SimpleNamespace(connect=lambda slot: None)
        FakeApplication.last = self

    def setApplicationName(self, name):
        pass

    def setQuitOnLastWindowClosed(self, quit_on_close):
        pass

    def exec(self):
        self.tooltip = FakeApplication.icon.toolTip()
        return 0


@pytest.fixture
def run_main(qapp, system, tmp_path, monkeypatch, restore_logging, capfd):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(app, "QApplication", FakeApplication)

    class Icon(app.StatusIcon):
        def __init__(self):
            super().__init__()
            FakeApplication.icon = self

    monkeypatch.setattr(app, "StatusIcon", Icon)

    def run():
        code = app.main()
        journal = (tmp_path / "Library/Logs/MSwitcher/mswitcher.log").read_text()
        assert SECRET not in journal + "".join(capfd.readouterr())
        return code, FakeApplication.last, journal

    return run


def test_main_works_and_stops(system, run_main):
    code, application, journal = run_main()
    assert (code, application.tooltip) == (0, "MSwitcher: работает")
    assert "запуск" in journal and "остановлен" in journal
    assert not system.tis.subscribed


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
    assert application.tooltip == "MSwitcher: ошибка запуска, подробности в журнале"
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
