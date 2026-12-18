"""Защита цикла событий: ошибка обработки одного события не останавливает программу."""

import logging
import traceback
from collections.abc import Callable

from switcher.core.events import Click, FocusChanged, Key, LayoutChanged

log = logging.getLogger("switcher")

Event = Key | Click | LayoutChanged | FocusChanged


def guarded(handle: Callable[[Event], None]) -> Callable[[Event], None]:
    """Ошибка одного события не роняет демон. В лог — тип и стек без сообщения:
    сообщение исключения может содержать код клавиши (KeyError, argv ydotool)."""

    def wrapper(event: Event) -> None:
        try:
            handle(event)
        except Exception as exc:
            log.error("ошибка обработки события: %s\n%s", type(exc).__name__,
                      "".join(traceback.format_tb(exc.__traceback__)))

    return wrapper
