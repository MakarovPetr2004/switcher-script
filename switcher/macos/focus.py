"""Активная программа: NSWorkspace, блокировка экрана, сон и смена пользователя.

Вызывать только из главного потока: уведомления приходят в его цикл.
"""

import weakref
from collections.abc import Callable

import objc
import Quartz
from AppKit import (
    NSWorkspace,
    NSWorkspaceApplicationKey,
    NSWorkspaceDidActivateApplicationNotification,
    NSWorkspaceDidWakeNotification,
    NSWorkspaceSessionDidBecomeActiveNotification,
    NSWorkspaceSessionDidResignActiveNotification,
    NSWorkspaceWillSleepNotification,
)
from Foundation import (
    NSDistributedNotificationCenter,
    NSNotificationSuspensionBehaviorDeliverImmediately,
    NSObject,
)

from switcher.core.events import FocusChanged
from switcher.core.guard import log_failure

OWN_BUNDLE_ID = "net.local.mswitcher"
RECENT_LIMIT = 50

_LOGIN_WINDOW = "com.apple.loginwindow"  # экран блокировки и входа, не программа человека
# Имён блокировки в заголовках SDK нет, но система шлёт их давно и другого способа не даёт.
_SCREEN_LOCKED = "com.apple.screenIsLocked"
_SCREEN_UNLOCKED = "com.apple.screenIsUnlocked"
_SESSION_LOCKED_KEY = "CGSSessionScreenIsLocked"

# Причины, по которым программы у человека сейчас нет.
_LOCK, _SLEEP, _SESSION = "lock", "sleep", "session"
_PAUSES = {
    _SCREEN_LOCKED: _LOCK,
    NSWorkspaceWillSleepNotification: _SLEEP,
    NSWorkspaceSessionDidResignActiveNotification: _SESSION,
}
_RESUMES = {
    _SCREEN_UNLOCKED: _LOCK,
    NSWorkspaceDidWakeNotification: _SLEEP,
    NSWorkspaceSessionDidBecomeActiveNotification: _SESSION,
}


def _session_pauses() -> set[str]:
    """Причины паузы по состоянию сеанса, а не по уведомлениям: те могли потеряться."""
    session = Quartz.CGSessionCopyCurrentDictionary()
    if session is None:
        return {_SESSION}
    pauses = set()
    if session.get(_SESSION_LOCKED_KEY, False):
        pauses.add(_LOCK)
    if not session.get(Quartz.kCGSessionOnConsoleKey, True):
        pauses.add(_SESSION)
    return pauses


def _bundle_id(app) -> str:
    """"" — программы нет, у неё нет bundle ID или это окно входа."""
    name = str(app.bundleIdentifier() or "") if app is not None else ""
    return "" if name == _LOGIN_WINDOW else name


class _FocusObserver(NSObject):
    # имя класса Objective-C общее на процесс: в tis.py уже есть _Observer

    def initWithHandler_(self, handler):
        self = objc.super(_FocusObserver, self).init()
        if self is not None:
            self._handler = handler  # слабая ссылка на метод: наблюдатель не держит FocusWatcher
        return self

    def received_(self, notification):
        # исключение ушло бы в Objective-C, а оттуда вместе с сообщением — в системный журнал
        try:
            handler = self._handler()
            if handler is not None:
                handler(notification)
        except Exception as exc:
            log_failure("ошибка смены программы", exc)


def _subscribe(observer: _FocusObserver) -> None:
    center = NSWorkspace.sharedWorkspace().notificationCenter()
    for name in (NSWorkspaceDidActivateApplicationNotification, *_PAUSES, *_RESUMES):
        if name not in (_SCREEN_LOCKED, _SCREEN_UNLOCKED):
            center.addObserver_selector_name_object_(observer, "received:", name, None)
    for name in (_SCREEN_LOCKED, _SCREEN_UNLOCKED):
        # по умолчанию AppKit придерживает такие уведомления, пока программа не активна
        center = NSDistributedNotificationCenter.defaultCenter()
        center.addObserver_selector_name_object_suspensionBehavior_(
            observer, "received:", name, None, NSNotificationSuspensionBehaviorDeliverImmediately)


def _unsubscribe(observer: _FocusObserver) -> None:
    NSWorkspace.sharedWorkspace().notificationCenter().removeObserver_(observer)
    NSDistributedNotificationCenter.defaultCenter().removeObserver_(observer)


class FocusWatcher:
    """Шлёт каждую смену программы; при блокировке, сне и смене пользователя — пустой класс."""

    def __init__(self, on_focus: Callable[[FocusChanged], None]) -> None:
        self._on_focus = on_focus
        self._recent: list[str] = []
        self._pauses: set[str] = set()
        self._unsubscribe: Callable[[], object] | None = None

    def start(self) -> None:
        """Подписаться и сразу послать текущую программу."""
        self.stop()
        observer = _FocusObserver.alloc().initWithHandler_(weakref.WeakMethod(self._received))
        _subscribe(observer)
        # центры наблюдателя не удерживают: снять до освобождения обязательно
        self._unsubscribe = weakref.finalize(self, _unsubscribe, observer)
        self._pauses = _session_pauses()
        if self._pauses:
            self._send("")
        else:
            self._send_front()

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def recent(self) -> list[str]:
        """Bundle ID недавних программ, последняя первой, без самого MSwitcher."""
        return list(self._recent)

    def _received(self, notification) -> None:
        name = notification.name()
        if name in _PAUSES:
            self._pause(_PAUSES[name])
        elif name in _RESUMES:
            self._resume(_RESUMES[name])
        else:
            self._activated(_bundle_id(notification.userInfo()[NSWorkspaceApplicationKey]))

    def _pause(self, reason: str) -> None:
        first = not self._pauses
        self._pauses.add(reason)
        if first:
            self._send("")

    def _resume(self, reason: str) -> None:
        self._pauses.discard(reason)
        if reason != _LOCK:
            # Мак проснулся на экране блокировки, а уведомление о ней ещё не дошло
            self._pauses |= _session_pauses() - {reason}
        if not self._pauses:
            self._send_front()

    def _activated(self, app_class: str) -> None:
        if self._pauses:
            # Программа активна, экран открыт: конец паузы потерялся. За экраном блокировки
            # программы тоже активируются, поэтому спрашиваем сеанс.
            if not app_class or _session_pauses():
                return
            self._pauses.clear()
        self._send(app_class)

    def _send_front(self) -> None:
        self._send(_bundle_id(NSWorkspace.sharedWorkspace().frontmostApplication()))

    def _send(self, app_class: str) -> None:
        if app_class and app_class != OWN_BUNDLE_ID:
            if app_class in self._recent:
                self._recent.remove(app_class)
            self._recent.insert(0, app_class)
            del self._recent[RECENT_LIMIT:]
        self._on_focus(FocusChanged(app_class))
