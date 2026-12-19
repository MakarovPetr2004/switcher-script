"""Пробуждение Mac: после сна перехват надо поднимать заново."""

import weakref
from collections.abc import Callable

from AppKit import NSWorkspace, NSWorkspaceDidWakeNotification


def _center():
    return NSWorkspace.sharedWorkspace().notificationCenter()


class _Subscription:
    """Подписка живёт, пока жив объект; stop() снимает её раньше."""

    def __init__(self, callback: Callable[[], None]) -> None:
        center = _center()
        # без очереди блок выполняется там, где пришло уведомление, — в главном потоке
        token = center.addObserverForName_object_queue_usingBlock_(
            NSWorkspaceDidWakeNotification, None, None, lambda _notification: callback())
        self.stop = weakref.finalize(self, center.removeObserver_, token)


def observe(callback: Callable[[], None]) -> _Subscription:
    """Звать callback после каждого пробуждения. Возвращённый объект хранить."""
    return _Subscription(callback)
