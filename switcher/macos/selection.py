"""Порт Selection для macOS: перевод выделенного текста (двойной тап Shift).

Выделение читаем через «Универсальный доступ» и печатаем поверх него, не трогая буфер обмена.
Через буфер идёт то, что печатать нельзя, и программы, которые о выделении не рассказывают:
им нажимаем Cmd+C и Cmd+V. Буфер человека потом возвращается, а если программа ответила
на Cmd+C, когда её уже не ждали, — чуть позже, по таймеру. Не возвращается он, если новое
в буфере могло быть собственным Cmd+C человека: буфер сменился после нашей записи или до неё
дело не дошло, а человек нажал клавишу или щёлкнул.

Человек что-то сделал, пока мы спрашивали или копировали, — ничего не печатаем и не вставляем:
выделения уже может не быть, и текст попал бы не туда.

Вызывать только из главного потока.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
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
from switcher.core.guard import guarded
from switcher.macos.emitter import MacEmitter
from switcher.macos.layouts import MacLayouts

log = logging.getLogger("switcher")

AX_TIMEOUT = 0.2  # секунды на весь ответ о выделении: главный поток в это время стоит
COPY_STEP = 0.01
COPY_STEPS = 15  # вместе 0,15 с: столько ждём, пока программа ответит на Cmd+C
LATE_STEP = 0.05
LATE_STEPS = 20  # вместе 1 с: столько таймер ждёт ответа, опоздавшего к COPY_STEPS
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
    def save(self) -> object:
        """Содержимое для restore; прочитать не удалось — исключение."""
        ...

    def restore(self, saved: object) -> None: ...

    def change_count(self) -> int: ...

    def text(self) -> str | None: ...

    def write(self, text: str) -> None: ...


@dataclass
class _Unanswered:
    """Cmd+C, на которые программа ещё не ответила: ответ затрёт буфер человека."""

    saved: object
    count: int  # счётчик буфера, пока ответа нет
    activity: int
    answers: int  # сколько ответов ещё может прийти
    steps: int = LATE_STEPS


class MacSelection:
    """Порт Selection.

    secure_input — включён ли защищённый ввод: тогда ничего не нажимаем.
    may_copy — можно ли узнавать выделение через Cmd+C. Редакторы кода без выделения копируют
    всю строку, и её перевод вставился бы у курсора.
    later(секунды, функция) — вызвать позже в главном потоке.
    activity — счётчик действий человека: по нему чужое изменение буфера отличаем от ответа
    программы на наш Cmd+C.
    """

    def __init__(self, emitter: MacEmitter, layouts: MacLayouts, ax: Ax, pasteboard: Clipboard,
                 sleep: Callable[[float], None] = time.sleep,
                 secure_input: Callable[[], bool] = lambda: False, *,
                 may_copy: Callable[[], bool] = lambda: True,
                 later: Callable[[float, Callable[[], None]], None],
                 activity: Callable[[], int]) -> None:
        self._emitter = emitter
        self._layouts = layouts
        self._ax = ax
        self._pasteboard = pasteboard
        self._sleep = sleep
        self._secure_input = secure_input
        self._may_copy = may_copy
        self._later = later
        self._activity = activity
        self._unanswered: _Unanswered | None = None
        self._tick = guarded(self._check_unanswered)  # исключение из таймера завершило бы Qt

    def convert_if_selected(self) -> str | None:
        activity = self._activity()
        text = self._ax.selected_text()
        # пока программа отвечала, человек мог снять выделение или перейти в поле пароля
        if text == "" or self._interrupted(activity):
            return None
        if text is None and not self._may_copy():
            return None
        if text is None or len(text) > MAX_TYPED or not _NOT_TYPED.isdisjoint(text):
            return self._through_clipboard(text, activity)
        result = self._convert(text)
        language = result_language(result)
        if not self._emitter.type_text(result, language):
            return self._through_clipboard(text, activity)
        return language

    def _interrupted(self, activity: int) -> bool:
        """Человек что-то сделал после отсчёта activity или включился защищённый ввод."""
        return self._activity() != activity or self._secure_input()

    def _convert(self, text: str) -> str:
        return convert_text(text, mapping=self._layouts.table().en_to_ru())

    def _through_clipboard(self, text: str | None, activity: int) -> str | None:
        """Вставить перевод через буфер; text None — сначала скопировать выделение."""
        self._settle()  # ответ на прошлый Cmd+C мог уже прийти: это не буфер человека
        before = self._pasteboard.change_count()
        saved = self._pasteboard.save()
        # большой буфер читается долго: за это время он и поле ввода могли смениться, а ответ
        # программы на Cmd+C человека — ещё не прийти
        if self._pasteboard.change_count() != before or self._interrupted(activity):
            return None
        # ждать прошлых ответов дальше будем вместе с новым: буфер человека тот же самый
        previous, self._unanswered = self._unanswered, None
        answers = previous.answers if previous else 0
        copying, writing, written = text is None, False, None
        try:
            if text is None:
                text = self._copy(before)
                if text is None:
                    return None
            result = self._convert(text)
            if self._interrupted(activity):
                return None
            writing = True
            self._pasteboard.write(result)
            written = self._pasteboard.change_count()
            if self._interrupted(activity):
                return None
            self._emitter.combo("MetaLeft", "KeyV")
            self._sleep(PASTED_DELAY)
            return result_language(result)
        finally:
            count = self._pasteboard.change_count()
            if copying and count == before:
                answers += 1
            if writing:  # после нашей записи сменился ещё раз — там уже чужое
                ours = written in (None, count)
            else:  # ответ на наш Cmd+C или на Cmd+C человека, если он успел что-то нажать
                ours = self._activity() == activity
            # не менялся — возвращать нечего
            if count != before and ours:
                self._pasteboard.restore(saved)
                count = self._pasteboard.change_count()
            elif written is not None:
                count = written
            if answers:
                self._watch(_Unanswered(saved, count, activity, answers))

    def _watch(self, unanswered: _Unanswered) -> None:
        self._unanswered = unanswered
        self._later(LATE_STEP, lambda: self._tick(unanswered))

    def _check_unanswered(self, unanswered: _Unanswered) -> None:
        if unanswered is not self._unanswered:  # его сменил новый перевод
            return
        self._settle()
        if self._unanswered is None:
            return
        unanswered.steps -= 1
        if unanswered.steps:
            self._watch(unanswered)
        else:
            self._unanswered = None

    def _settle(self) -> None:
        """Вернуть буфер, если опоздавший ответ уже пришёл; иначе ждать дальше.

        Человек что-то сделал — больше не ждём: новое в буфере могло быть его собственным
        Cmd+C. При защищённом вводе его нажатия не видны, поэтому и тогда не ждём.
        """
        unanswered, self._unanswered = self._unanswered, None
        if (unanswered is None or self._activity() != unanswered.activity
                or self._secure_input()):
            return
        if self._pasteboard.change_count() != unanswered.count:
            self._pasteboard.restore(unanswered.saved)
            unanswered.count = self._pasteboard.change_count()
            unanswered.answers -= 1
        if unanswered.answers:
            self._unanswered = unanswered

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
        """Все элементы со всеми типами; тип, данных которого программа уже не даёт, пропущен.

        Не прочитан весь буфер или целый элемент — OSError: вернуть его мы бы не смогли.
        """
        items = _general_pasteboard().pasteboardItems()
        if items is None:  # не пустой буфер, а ошибка чтения (NSPasteboard.h)
            raise OSError("система не отдала буфер обмена")
        saved = []
        for item in items:
            kinds = item.types()
            contents = {kind: data for kind in kinds
                        if (data := item.dataForType_(kind)) is not None}
            if kinds and not contents:
                raise OSError("элемент буфера обмена не прочитан")
            saved.append(contents)
        return saved

    def restore(self, saved: list[dict[str, NSData]]) -> None:
        items = []
        refused = 0
        for contents in saved:
            item = NSPasteboardItem.alloc().init()
            for kind, data in contents.items():
                refused += not item.setData_forType_(data, kind)
            if item.types():  # пустой элемент система могла бы не принять вместе с остальными
                items.append(item)
        if refused:  # остальное возвращаем всё равно
            log.error("буфер обмена возвращён не полностью: не принято типов: %d", refused)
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
