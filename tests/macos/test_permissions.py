import pytest

from switcher.macos import permissions
from switcher.macos.permissions import Permissions


@pytest.fixture(autouse=True)
def system(monkeypatch):
    """Ни один тест не доходит до настоящих запросов и системных настроек."""
    calls = []
    monkeypatch.setattr(permissions, "AXIsProcessTrusted", lambda: True)
    monkeypatch.setattr(permissions, "CGPreflightListenEventAccess", lambda: True)
    monkeypatch.setattr(permissions, "AXIsProcessTrustedWithOptions",
                        lambda options: calls.append(("accessibility", dict(options))))
    monkeypatch.setattr(permissions, "CGRequestListenEventAccess",
                        lambda: calls.append("input_monitoring"))
    monkeypatch.setattr(permissions, "_open_url", calls.append)
    return calls


@pytest.mark.parametrize(("accessibility", "input_monitoring", "ok"), [
    (True, True, True), (True, False, False), (False, True, False), (False, False, False),
])
def test_ok_needs_both(accessibility, input_monitoring, ok):
    assert Permissions(accessibility, input_monitoring).ok is ok


@pytest.mark.parametrize("trusted", [True, False])
@pytest.mark.parametrize("listen", [True, False])
def test_check_only_asks_state(monkeypatch, system, trusted, listen):
    monkeypatch.setattr(permissions, "AXIsProcessTrusted", lambda: trusted)
    monkeypatch.setattr(permissions, "CGPreflightListenEventAccess", lambda: listen)
    assert permissions.check() == Permissions(accessibility=trusted, input_monitoring=listen)
    assert system == []


def test_request_accessibility_shows_prompt(system):
    permissions.request_accessibility()
    assert system == [("accessibility", {"AXTrustedCheckOptionPrompt": True})]


def test_request_input_monitoring(system):
    permissions.request_input_monitoring()
    assert system == ["input_monitoring"]


def test_request_by_kind(system):
    permissions.request("accessibility")
    assert system == [("accessibility", {"AXTrustedCheckOptionPrompt": True})]
    system.clear()
    permissions.request("input_monitoring")
    assert system == ["input_monitoring"]


@pytest.mark.parametrize(("kind", "section"), [
    ("accessibility", "Privacy_Accessibility"), ("input_monitoring", "Privacy_ListenEvent"),
])
def test_open_settings(system, kind, section):
    permissions.open_settings(kind)
    assert system == [f"x-apple.systempreferences:com.apple.preference.security?{section}"]
