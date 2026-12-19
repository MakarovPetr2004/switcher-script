import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from switcher.macos.control import BrokenControl, EngineControl
from switcher.ui.control import State

ROOT = Path(__file__).resolve().parents[2]
SECRET = "тайна"


class FakeEngine:
    def __init__(self):
        self.auto, self.single_shift = True, True
        self.error = None

    def state(self):
        return self.auto, self.single_shift

    def set_auto(self, enabled):
        self._fail()
        self.auto = enabled

    def set_single_shift(self, enabled):
        self._fail()
        self.single_shift = enabled

    def _fail(self):
        if self.error is not None:
            raise self.error


@pytest.fixture
def parts():
    layouts = SimpleNamespace(code="us")
    layouts.current = lambda: layouts.code
    return SimpleNamespace(
        engine=FakeEngine(), layouts=layouts, reloads=[],
        focus=SimpleNamespace(recent=lambda: ["com.apple.Safari", "org.telegram.desktop"]))


@pytest.fixture
def control(parts):
    return EngineControl(parts.engine, parts.layouts, parts.focus,
                         lambda: parts.reloads.append(True))


@pytest.fixture
def seen(control):
    states = []
    control.subscribe(states.append)
    return states


def test_control_state_and_subscribers(control, seen):
    assert control.state() == State(True, True, True, "us")
    control.set_auto(False)
    assert seen == [State(True, False, True, "us")] == [control.state()]
    control.set_single_shift(False)
    assert seen[1:] == [State(True, False, False, "us")]


def test_layout_change_updates_icon_state(parts, control, seen):
    parts.layouts.code = "ru"
    control.notify()
    assert [state.layout for state in seen] == ["ru"]


def test_problem_makes_control_unavailable(control, seen):
    control.set_problem("Нет раскладки «Русская»")
    control.notify()
    assert (seen[-1].available, seen[-1].reason) == (False, "Нет раскладки «Русская»")
    control.set_problem("")
    assert control.state() == State(True, True, True, "us")


def test_failed_write_is_not_raised(parts, control, seen, caplog):
    """Control ошибок наружу не бросает; отметка в окне возвращается по уведомлению."""
    parts.engine.error = OSError(SECRET)
    control.set_auto(False)
    assert seen == [State(True, True, True, "us")]
    assert "OSError" in caplog.text and SECRET not in caplog.text


def test_rules_and_recent_programs(parts, control):
    control.reload_rules()
    assert parts.reloads == [True]
    assert control.recent_windows() == ["com.apple.Safari", "org.telegram.desktop"]


def test_broken_control_names_reason():
    control = BrokenControl("Нет словаря")
    control.subscribe(lambda state: None)
    control.set_auto(True)
    control.set_single_shift(True)
    control.reload_rules()
    assert control.state() == State(False, False, False, "", "Нет словаря")
    assert control.recent_windows() == []


def test_app_does_not_import_linux_modules():
    code = ("import sys; import switcher.macos.app; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('evdev', 'dbus_fast') "
            "or m.startswith(('switcher.linux', 'switcher.ui.linux'))))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                         text=True, timeout=30, check=True)
    assert out.stdout.strip() == "[]"
