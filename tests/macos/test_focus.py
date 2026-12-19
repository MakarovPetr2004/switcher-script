"""Слежение за активной программой на подменённых NSWorkspace, центрах уведомлений и сеансе."""

import gc
from types import SimpleNamespace

import pytest
from AppKit import (
    NSWorkspaceApplicationKey,
    NSWorkspaceDidActivateApplicationNotification,
    NSWorkspaceDidWakeNotification,
    NSWorkspaceSessionDidBecomeActiveNotification,
    NSWorkspaceSessionDidResignActiveNotification,
    NSWorkspaceWillSleepNotification,
)
from Foundation import NSNotification, NSNotificationSuspensionBehaviorDeliverImmediately

from switcher.core.events import FocusChanged
from switcher.macos import focus
from switcher.macos.focus import FocusWatcher

LOCKED = "com.apple.screenIsLocked"
UNLOCKED = "com.apple.screenIsUnlocked"
LOGIN = "com.apple.loginwindow"
NOTES = FocusChanged("com.apple.Notes", False)
MAIL = FocusChanged("com.apple.mail", False)
NOBODY = FocusChanged("", False)


class FakeCenter:
    def __init__(self):
        self.observers = []  # (наблюдатель, селектор, имя)
        self.behaviors = set()

    def addObserver_selector_name_object_(self, observer, selector, name, sender):
        assert sender is None
        self.observers.append((observer, selector, name))

    def addObserver_selector_name_object_suspensionBehavior_(
            self, observer, selector, name, sender, behavior):
        self.addObserver_selector_name_object_(observer, selector, name, sender)
        self.behaviors.add(behavior)

    def removeObserver_(self, observer):
        self.observers = [item for item in self.observers if item[0] is not observer]

    def post(self, name, info=None):
        note = NSNotification.notificationWithName_object_userInfo_(name, None, info)
        for observer, selector, wanted in list(self.observers):
            if wanted == name:
                observer.performSelector_withObject_(selector, note)


def running_app(bundle_id):
    return SimpleNamespace(bundleIdentifier=lambda: bundle_id)


class FakeMac:
    """Система: программа на переднем плане, сеанс и оба центра уведомлений."""

    def __init__(self):
        self.workspace_center = FakeCenter()
        self.distributed_center = FakeCenter()
        self.front = running_app("com.apple.Notes")
        self.session = {"kCGSSessionOnConsoleKey": True}

    def notificationCenter(self):
        return self.workspace_center

    def frontmostApplication(self):
        return self.front

    def activate(self, bundle_id):
        self.front = running_app(bundle_id)
        self.workspace_center.post(
            NSWorkspaceDidActivateApplicationNotification, {NSWorkspaceApplicationKey: self.front})

    def lock(self):
        self.session["CGSSessionScreenIsLocked"] = True
        self.distributed_center.post(LOCKED)

    def unlock(self, notify=True):
        self.session.pop("CGSSessionScreenIsLocked", None)
        if notify:
            self.distributed_center.post(UNLOCKED)

    def power(self, name):
        self.workspace_center.post(name)


@pytest.fixture
def mac(monkeypatch):
    fake = FakeMac()
    monkeypatch.setattr(focus, "NSWorkspace", SimpleNamespace(sharedWorkspace=lambda: fake))
    monkeypatch.setattr(focus, "NSDistributedNotificationCenter",
                        SimpleNamespace(defaultCenter=lambda: fake.distributed_center))
    monkeypatch.setattr(focus, "Quartz", SimpleNamespace(
        CGSessionCopyCurrentDictionary=lambda: fake.session,
        kCGSessionOnConsoleKey="kCGSSessionOnConsoleKey"))
    return fake


@pytest.fixture
def sent():
    return []


@pytest.fixture
def watcher(mac, sent):
    watcher = FocusWatcher(sent.append)
    watcher.start()
    yield watcher
    watcher.stop()


def test_start_sends_current(watcher, sent):
    assert sent == [NOTES]


def test_activation_sends_bundle_id(mac, watcher, sent):
    mac.activate("com.apple.mail")
    mac.activate("com.apple.Notes")
    assert sent == [NOTES, MAIL, NOTES]


def test_app_without_bundle_id_is_empty(mac, watcher, sent):
    mac.activate(None)
    assert sent == [NOTES, NOBODY]
    assert watcher.recent() == ["com.apple.Notes"]


def test_no_front_app(mac, sent):
    mac.front = None
    watcher = FocusWatcher(sent.append)
    watcher.start()
    assert sent == [NOBODY]
    watcher.stop()


def test_lock_and_unlock(mac, watcher, sent):
    mac.lock()
    assert sent == [NOTES, NOBODY]
    mac.unlock()
    assert sent == [NOTES, NOBODY, NOTES]


@pytest.mark.parametrize("pause, resume", [
    (NSWorkspaceWillSleepNotification, NSWorkspaceDidWakeNotification),
    (NSWorkspaceSessionDidResignActiveNotification, NSWorkspaceSessionDidBecomeActiveNotification),
])
def test_sleep_and_user_switch(mac, watcher, sent, pause, resume):
    mac.power(pause)
    assert sent == [NOTES, NOBODY]
    mac.power(resume)
    assert sent == [NOTES, NOBODY, NOTES]


def test_overlapping_pauses_end_together(mac, watcher, sent):
    mac.lock()
    mac.power(NSWorkspaceWillSleepNotification)
    mac.power(NSWorkspaceDidWakeNotification)
    assert sent == [NOTES, NOBODY]  # проснулся, но экран ещё заблокирован
    mac.unlock()
    assert sent == [NOTES, NOBODY, NOTES]


def test_unlock_before_wake(mac, watcher, sent):
    mac.lock()
    mac.power(NSWorkspaceWillSleepNotification)
    mac.unlock()
    assert sent == [NOTES, NOBODY]
    mac.power(NSWorkspaceDidWakeNotification)
    assert sent == [NOTES, NOBODY, NOTES]


def test_wake_to_locked_screen_without_lock_notification(mac, watcher, sent):
    mac.power(NSWorkspaceWillSleepNotification)
    mac.session["CGSSessionScreenIsLocked"] = True  # уведомление о блокировке ещё не дошло
    mac.power(NSWorkspaceDidWakeNotification)
    assert sent == [NOTES, NOBODY]
    mac.unlock()
    assert sent == [NOTES, NOBODY, NOTES]


def test_session_return_is_trusted(mac, watcher, sent):
    mac.session["kCGSSessionOnConsoleKey"] = False
    mac.power(NSWorkspaceSessionDidResignActiveNotification)
    mac.power(NSWorkspaceSessionDidBecomeActiveNotification)  # сеанс ещё не обновился
    assert sent == [NOTES, NOBODY, NOTES]


def test_activation_behind_lock_is_silent(mac, watcher, sent):
    mac.lock()
    mac.activate("com.apple.mail")
    assert sent == [NOTES, NOBODY]
    mac.unlock()
    assert sent == [NOTES, NOBODY, MAIL]


def test_activation_heals_lost_unlock(mac, watcher, sent):
    mac.lock()
    mac.unlock(notify=False)
    mac.activate("com.apple.mail")
    assert sent == [NOTES, NOBODY, MAIL]
    mac.lock()  # следующая блокировка снова видна
    assert sent[-1] == NOBODY


def test_activation_heals_lost_wake(mac, watcher, sent):
    mac.power(NSWorkspaceWillSleepNotification)
    mac.activate("com.apple.mail")
    assert sent == [NOTES, NOBODY, MAIL]


def test_activation_in_background_session_does_not_heal(mac, watcher, sent):
    mac.session["kCGSSessionOnConsoleKey"] = False
    mac.power(NSWorkspaceSessionDidResignActiveNotification)
    mac.activate("com.apple.mail")
    assert sent == [NOTES, NOBODY]


def test_login_window_is_not_an_app(mac, watcher, sent):
    mac.activate(LOGIN)
    assert sent == [NOTES, NOBODY]
    mac.activate("com.apple.Notes")
    assert sent == [NOTES, NOBODY, NOTES]
    assert watcher.recent() == ["com.apple.Notes"]


def test_login_window_does_not_heal(mac, watcher, sent):
    mac.lock()
    mac.unlock(notify=False)
    mac.activate(LOGIN)
    assert sent == [NOTES, NOBODY]


def test_login_window_still_in_front_after_unlock(mac, watcher, sent):
    mac.lock()
    mac.activate(LOGIN)
    mac.unlock()
    mac.activate("com.apple.Notes")
    assert sent[-1] == NOTES
    assert set(sent[1:-1]) == {NOBODY}


def test_start_on_locked_screen(mac, sent):
    mac.session["CGSSessionScreenIsLocked"] = True
    watcher = FocusWatcher(sent.append)
    watcher.start()
    assert sent == [NOBODY]
    mac.unlock()
    assert sent == [NOBODY, NOTES]
    watcher.stop()


def test_start_without_session(mac, sent):
    mac.session = None
    watcher = FocusWatcher(sent.append)
    watcher.start()
    assert sent == [NOBODY]
    watcher.stop()


def test_recent_order_limit_and_self(mac, watcher):
    mac.activate("com.apple.mail")
    mac.activate("net.local.mswitcher")
    mac.activate("com.apple.Notes")
    assert watcher.recent() == ["com.apple.Notes", "com.apple.mail"]
    for number in range(60):
        mac.activate(f"app.{number}")
    assert watcher.recent() == [f"app.{number}" for number in range(59, 9, -1)]


def test_recent_is_a_copy(watcher):
    watcher.recent().clear()
    assert watcher.recent() == ["com.apple.Notes"]


def test_own_window_is_sent(mac, watcher, sent):
    mac.activate("net.local.mswitcher")
    assert sent[-1] == FocusChanged("net.local.mswitcher", False)


def test_stop_and_start_again(mac, watcher, sent):
    mac.lock()
    watcher.stop()
    watcher.stop()
    assert mac.workspace_center.observers == mac.distributed_center.observers == []
    mac.unlock()
    assert sent == [NOTES, NOBODY]
    watcher.start()
    watcher.start()  # второй раз — без двойной подписки
    del sent[:]
    mac.activate("com.apple.mail")
    assert sent == [MAIL]


def test_error_does_not_leave_callback(mac, caplog):
    """Исключение ушло бы в Objective-C, а оттуда с сообщением в системный журнал."""
    secret = "тайна"
    sent = []

    def on_focus(event):
        sent.append(event)
        if event == MAIL:
            raise RuntimeError(secret)

    watcher = FocusWatcher(on_focus)
    watcher.start()
    mac.activate("com.apple.mail")
    assert "RuntimeError" in caplog.text and "in on_focus" in caplog.text
    assert secret not in caplog.text
    mac.activate("com.apple.Notes")
    assert sent == [NOTES, MAIL, NOTES]
    watcher.stop()


def test_dropped_watcher_unsubscribes(mac, sent):
    watcher = FocusWatcher(sent.append)
    watcher.start()
    del watcher
    gc.collect()
    assert mac.workspace_center.observers == mac.distributed_center.observers == []


def test_lock_notifications_come_to_background_app(mac, watcher):
    # иначе AppKit придержит их, пока MSwitcher не активен
    assert mac.distributed_center.behaviors == {NSNotificationSuspensionBehaviorDeliverImmediately}
