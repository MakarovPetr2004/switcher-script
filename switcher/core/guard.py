"""Защита цикла событий: ошибка обработки одного события не останавливает программу."""

import logging
import traceback
from collections.abc import Callable

from switcher.core.events import Click, FocusChanged, Key, LayoutChanged

log = logging.getLogger("switcher")

Event = Key | Click | LayoutChanged | FocusChanged


def log_failure(what: str, exc: Exception) -> None:
    """В лог — тип и стек без сообщения: сообщение исключения может содержать
    код клавиши (KeyError, argv ydotool)."""
    log.error("%s: %s\n%s", what, type(exc).__name__,
              "".join(traceback.format_tb(exc.__traceback__)))


def guarded(handle: Callable[[Event], None]) -> Callable[[Event], None]:
    """Ошибка одного события не роняет демон."""

    def wrapper(event: Event) -> None:
        try:
            handle(event)
        except Exception as exc:
            log_failure("ошибка обработки события", exc)

    return wrapper
