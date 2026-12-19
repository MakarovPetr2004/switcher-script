"""Порт Selection для macOS: перевод выделенного текста (двойной тап Shift).

Выделение читаем через «Универсальный доступ» и печатаем поверх него, не трогая буфер обмена.
Через буфер идёт то, что печатать нельзя, и программы, которые о выделении не рассказывают:
им нажимаем Cmd+C и Cmd+V. Буфер человека возвращается на любом пути.

Вызывать только из главного потока.
"""

import time
from collections.abc import Callable
from typing import Protocol

from AppKit import (
    NSPasteboard,
    NSPasteboardContentsCurrentHostOnly,
    NSPasteboardItem,
    NSPasteboardTypeString,
)
from ApplicationServices import (
    AXUIElementCopyAttributeValue,
    AXUIElementCreateSystemWide,
    AXUIElementSetMessagingTimeout,
    kAXErrorNoValue,
    kAXErrorSuccess,
    kAXFocusedUIElementAttribute,
    kAXSelectedTextAttribute,
)
from Foundation import NSData

from convert_layout import convert_text, result_language
from switcher.macos.emitter import MacEmitter
from switcher.macos.layouts import MacLayouts

AX_TIMEOUT = 0.2  # секунды на весь ответ о выделении: главный поток в это время стоит
COPY_STEP = 0.01
COPY_STEPS = 15  # вместе 0,15 с: столько ждём, пока программа ответит на Cmd+C
PASTED_DELAY = 0.1  # программа забирает вставку из буфера асинхронно
MAX_TYPED = 200  # символов; длиннее — быстрее и надёжнее вставить

# Менеджеры буфера не пишут в историю запись с этим типом (nspasteboard.org).
TRANSIENT = "org.nspasteboard.TransientType"

# Печатью не передаются: программа ждёт клавишу Return или Tab, а не символ.
_NOT_TYPED = frozenset("\n\r\t\v\f\N{NEXT LINE}\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}")


class Ax(Protocol):
    def selected_text(self) -> str | None:
        """Выделенный текст; "" — выделения нет, None — программа не отвечает или не умеет."""
        ...


class Clipboard(Protocol):
    def save(self) -> object: ...

    def restore(self, saved: object) -> None: ...

    def change_count(self) -> int: ...

    def text(self) -> str | None: ...

    def write(self, text: str) -> None: ...


class MacSelection:
    """Порт Selection. secure_input — включён ли защищённый ввод: тогда ничего не нажимаем."""

    def __init__(self, emitter: MacEmitter, layouts: MacLayouts, ax: Ax, pasteboard: Clipboard,
                 sleep: Callable[[float], None] = time.sleep,
                 secure_input: Callable[[], bool] = lambda: False) -> None:
        self._emitter = emitter
        self._layouts = layouts
        self._ax = ax
        self._pasteboard = pasteboard
        self._sleep = sleep
        self._secure_input = secure_input

    def convert_if_selected(self) -> str | None:
        text = self._ax.selected_text()
        # пока программа отвечала, человек мог перейти в поле пароля
        if text == "" or self._secure_input():
            return None
        if text is None or len(text) > MAX_TYPED or not _NOT_TYPED.isdisjoint(text):
            return self._through_clipboard(text)
        result = self._convert(text)
        self._emitter.type_text(result)
        return result_language(result)

    def _convert(self, text: str) -> str:
        return convert_text(text, mapping=self._layouts.table().en_to_ru())

    def _through_clipboard(self, text: str | None) -> str | None:
        """Вставить перевод через буфер; text None — сначала скопировать выделение."""
        saved = self._pasteboard.save()
        before = self._pasteboard.change_count()
        written = None
        try:
            if text is None:
                text = self._copy(before)
                if text is None or self._secure_input():
                    return None
            result = self._convert(text)
            self._pasteboard.write(result)
            written = self._pasteboard.change_count()
            self._emitter.combo("MetaLeft", "KeyV")
            self._sleep(PASTED_DELAY)
            return result_language(result)
        finally:
            count = self._pasteboard.change_count()
            # не менялся — возвращать нечего; после нашей записи сменился ещё раз — там уже чужое
            if count != before and written in (None, count):
                self._pasteboard.restore(saved)

    def _copy(self, before: int) -> str | None:
        """Текст, который программа положила в буфер по Cmd+C; None — выделен не текст или ничего.

        Смены счётчика мало: программа могла очистить буфер, а текст ещё не записать.
        """
        self._emitter.combo("MetaLeft", "KeyC")
        for _ in range(COPY_STEPS):
            if text := self._copied(before):
                return text
            self._sleep(COPY_STEP)
        return self._copied(before)

    def _copied(self, before: int) -> str | None:
        if self._pasteboard.change_count() == before:
            return None
        return self._pasteboard.text() or None


class AxFocus:
    """Выделение в элементе, где сейчас курсор, через «Универсальный доступ»."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock

    def selected_text(self) -> str | None:
        deadline = self._clock() + AX_TIMEOUT
        status, element = self._ask(AXUIElementCreateSystemWide(), kAXFocusedUIElementAttribute,
                                    AX_TIMEOUT)
        left = deadline - self._clock()
        if status != kAXErrorSuccess or element is None or left <= 0:
            return None
        status, text = self._ask(element, kAXSelectedTextAttribute, left)
        if status == kAXErrorNoValue:  # о выделении программа знает, но его нет
            return ""
        return str(text) if status == kAXErrorSuccess and isinstance(text, str) else None

    @staticmethod
    def _ask(element, attribute: str, timeout: float) -> tuple[int, object]:
        # у системного элемента это предел всего процесса; других запросов у нас нет
        AXUIElementSetMessagingTimeout(element, timeout)
        return AXUIElementCopyAttributeValue(element, attribute, None)


def _general_pasteboard():
    return NSPasteboard.generalPasteboard()


class Pasteboard:
    """Буфер обмена системы. В ошибках нет содержимого."""

    def save(self) -> list[dict[str, NSData]]:
        """Все элементы со всеми типами; тип, данных которого программа уже не даёт, пропущен."""
        return [{kind: data for kind in item.types()
                 if (data := item.dataForType_(kind)) is not None}
                for item in _general_pasteboard().pasteboardItems() or ()]

    def restore(self, saved: list[dict[str, NSData]]) -> None:
        items = []
        for contents in saved:
            item = NSPasteboardItem.alloc().init()
            for kind, data in contents.items():
                item.setData_forType_(data, kind)
            items.append(item)
        board = _general_pasteboard()
        board.clearContents()
        if items:
            self._put(board, items)

    def change_count(self) -> int:
        return _general_pasteboard().changeCount()

    def text(self) -> str | None:
        text = _general_pasteboard().stringForType_(NSPasteboardTypeString)
        return None if text is None else str(text)

    def write(self, text: str) -> None:
        """Временная запись: мимо истории буфера и других устройств человека."""
        item = NSPasteboardItem.alloc().init()
        item.setString_forType_(text, NSPasteboardTypeString)
        item.setData_forType_(NSData.data(), TRANSIENT)
        board = _general_pasteboard()
        board.prepareForNewContentsWithOptions_(NSPasteboardContentsCurrentHostOnly)
        self._put(board, [item])

    @staticmethod
    def _put(board, items: list[NSPasteboardItem]) -> None:
        if not board.writeObjects_(items):
            raise OSError("система не приняла запись в буфер обмена")
