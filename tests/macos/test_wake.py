from AppKit import NSWorkspaceDidWakeNotification, NSWorkspaceWillSleepNotification
from Foundation import NSNotificationCenter

from switcher.macos import wake


def test_callback_on_wake_until_stopped(monkeypatch):
    center = NSNotificationCenter.alloc().init()  # свой центр: системных уведомлений в нём нет
    monkeypatch.setattr(wake, "_center", lambda: center)
    calls = []
    subscription = wake.observe(lambda: calls.append(True))
    center.postNotificationName_object_(NSWorkspaceWillSleepNotification, None)
    assert calls == []
    center.postNotificationName_object_(NSWorkspaceDidWakeNotification, None)
    assert calls == [True]
    subscription.stop()
    subscription.stop()
    center.postNotificationName_object_(NSWorkspaceDidWakeNotification, None)
    assert calls == [True]
