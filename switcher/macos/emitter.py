"""Порт Emitter для macOS: нажатия печатает CGEventPost.

Символьная клавиша несёт и код, и сам символ: программа, не успевшая заметить смену раскладки,
напечатает верно. Флаги заданы явно у каждого события: клавиши, которые человек держит в этот
момент, к печати не примешиваются. Отдельных нажатий модификаторов нет, хватает флага: иначе
сбой посередине оставил бы Shift или Cmd зажатым.
"""

import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass

import Quartz

from switcher.core.keymap import KeyTable, Stroke, char
from switcher.macos.codes import CODE_TO_KEYCODE
from switcher.macos.layouts import MacLayouts
from switcher.macos.tap import MAGIC

KEY_DELAY = 0.001  # пауза после каждого события клавиши: программа успевает их разобрать

_CAPS_LOCK = Quartz.kCGEventFlagMaskAlphaShift

# Общий бит модификатора и бит самой клавиши (NX_DEVICE*KEYMASK из IOLLEvent.h): у настоящих
# нажатий есть оба, и некоторые программы смотрят на второй.
_MODIFIER_FLAGS = {
    "ControlLeft": Quartz.kCGEventFlagMaskControl | 0x0001,
    "ControlRight": Quartz.kCGEventFlagMaskControl | 0x2000,
    "ShiftLeft": Quartz.kCGEventFlagMaskShift | 0x0002,
    "ShiftRight": Quartz.kCGEventFlagMaskShift | 0x0004,
    "AltLeft": Quartz.kCGEventFlagMaskAlternate | 0x0020,
    "AltRight": Quartz.kCGEventFlagMaskAlternate | 0x0040,
    "MetaLeft": Quartz.kCGEventFlagMaskCommand | 0x0008,
    "MetaRight": Quartz.kCGEventFlagMaskCommand | 0x0010,
}

# Эти флаги macOS сама ставит настоящим стрелкам.
_ARROW_FLAGS = Quartz.kCGEventFlagMaskNumericPad | Quartz.kCGEventFlagMaskSecondaryFn
_ARROWS = frozenset({"ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"})


class EmitterError(RuntimeError):
    """Напечатать не удалось. В сообщении только тип ошибки — никаких клавиш."""


@dataclass(frozen=True)
class Out:
    """Событие клавиши; text пуст — символ не задан, его определит система."""

    keycode: int
    down: bool
    flags: int
    text: str


def _source() -> Quartz.CGEventSourceRef:
    """Источник со своим состоянием клавиш, который не глушит клавиатуру и мышь человека."""
    source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
    if source is None:
        raise OSError("система не создала источник событий")
    # у нового источника фильтр пуст: 0,25 с после каждого события система могла бы
    # выбрасывать настоящие нажатия
    Quartz.CGEventSourceSetLocalEventsFilterDuringSuppressionState(
        source,
        Quartz.kCGEventFilterMaskPermitLocalMouseEvents
        | Quartz.kCGEventFilterMaskPermitLocalKeyboardEvents
        | Quartz.kCGEventFilterMaskPermitSystemDefinedEvents,
        Quartz.kCGEventSuppressionStateSuppressionInterval,
    )
    return source


def post_event(out: Out) -> None:
    """Отправить событие с меткой MAGIC, по которой перехват узнаёт свои."""
    event = Quartz.CGEventCreateKeyboardEvent(_source(), out.keycode, out.down)
    if event is None:
        raise OSError("система не создала событие")
    Quartz.CGEventSetFlags(event, out.flags)
    if out.text:
        units = len(out.text.encode("utf-16-le")) // 2
        Quartz.CGEventKeyboardSetUnicodeString(event, units, out.text)
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGEventSourceUserData, MAGIC)
    Quartz.CGEventPost(Quartz.kCGSessionEventTap, event)


def caps_lock_on() -> bool:
    """Включён ли Caps Lock на клавиатуре; свои события на ответ не влияют."""
    flags = Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateHIDSystemState)
    return bool(flags & _CAPS_LOCK)


def _strokes_for(text: str, layout: str, table: KeyTable) -> list[Stroke] | None:
    """Клавиши, которые дают этот текст в раскладке; хоть одной нет — None."""
    keys: dict[str, Stroke] = {}
    for shift in (False, True):  # символ есть на двух клавишах — берём ту, что без Shift
        for code in table.us:
            stroke = Stroke(code, shift)
            keys.setdefault(char(stroke, layout, table) or "", stroke)
    strokes = [keys.get(symbol) for symbol in text]
    return None if None in strokes else strokes


def _tap(keycode: int, flags: int = 0, text: str = "") -> list[Out]:
    return [Out(keycode, True, flags, text), Out(keycode, False, flags, text)]


def _stroke_tap(stroke: Stroke, symbol: str, caps: bool) -> list[Out]:
    flags = _MODIFIER_FLAGS["ShiftLeft"] if stroke.shift else 0
    if stroke.code in _ARROWS:
        flags |= _ARROW_FLAGS
    if caps:
        # как у настоящих нажатий; саму клавишу Caps Lock флаг не переключает
        flags |= _CAPS_LOCK
        if symbol.isalpha():
            symbol = symbol.upper()  # и с Shift тоже: в macOS он Caps Lock не отменяет
    return _tap(CODE_TO_KEYCODE[stroke.code], flags, symbol)


@contextmanager
def _without_keys() -> Iterator[None]:
    """Любую ошибку сводит к её типу: в сообщении могли быть клавиши и символы."""
    try:
        yield
    except Exception as exc:
        raise EmitterError(f"печать: {type(exc).__name__}") from None


class MacEmitter:
    """Порт Emitter. on_edit(start, end) — когда шла печать, по часам clock."""

    def __init__(self, layouts: MacLayouts, post: Callable[[Out], None] = post_event,
                 on_edit: Callable[[float, float], None] = lambda start, end: None,
                 caps_lock: Callable[[], bool] = caps_lock_on,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._layouts = layouts
        self._post = post
        self._on_edit = on_edit
        self._caps_lock = caps_lock
        self._sleep = sleep
        self._clock = clock

    def replace(self, n_backspace: int, strokes: Sequence[Stroke], *,
                before: Sequence[Stroke] = ()) -> None:
        """before, Backspace×n и затем клавиши — одной пачкой, в текущей раскладке.

        Всё, что может отказать, делается до первой отправки: половина правки хуже, чем ничего.
        """
        with _without_keys():
            # current первым: он запоминает выбранный вариант раскладки, по нему table берёт символы
            layout = self._layouts.current()
            table = self._layouts.table()
            caps = self._caps_lock()

            def taps(keys: Sequence[Stroke]) -> list[Out]:
                return [out for key in keys
                        for out in _stroke_tap(key, char(key, layout, table) or "", caps)]

            backspaces = [Stroke("Backspace", False)] * max(n_backspace, 0)
            self._send(taps(before) + taps(backspaces) + taps(strokes))

    def combo(self, *codes: str) -> None:
        """Сочетание (Cmd+C): модификаторы становятся флагами остальных клавиш."""
        with _without_keys():
            flags = 0
            keycodes = []
            for code in codes:
                if code in _MODIFIER_FLAGS:
                    flags |= _MODIFIER_FLAGS[code]
                else:
                    keycodes.append(CODE_TO_KEYCODE[code])
            self._send([Out(k, True, flags, "") for k in keycodes]
                       + [Out(k, False, flags, "") for k in reversed(keycodes)])

    def type_text(self, text: str, layout: str) -> bool:
        """Напечатать готовый текст клавишами раскладки layout; она остаётся выбранной.

        False — для какого-то символа клавиши нет: ничего не напечатано, раскладка прежняя.
        События без настоящего кода клавиши программы отбрасывают, поэтому иначе никак.
        Регистр — как в тексте: Caps Lock на него не влияет.
        """
        with _without_keys():
            previous = self._layouts.current()  # до table, как и в replace
            strokes = _strokes_for(text, layout, self._layouts.table())
            if strokes is None:
                return False
            events = [out for stroke, symbol in zip(strokes, text)
                      for out in _stroke_tap(stroke, symbol, caps=False)]
            self._layouts.set(layout)
            try:
                self._send(events)
            except Exception:
                with suppress(Exception):  # важнее причина, по которой не напечатали
                    self._layouts.set(previous)  # о новой раскладке движок не узнает
                raise
            return True

    def _send(self, events: list[Out]) -> None:
        if not events:
            return
        start = end = self._clock()
        try:
            for out in events:
                self._post(out)
                end = self._clock()
                self._sleep(KEY_DELAY)
        finally:
            # и после сбоя: часть событий уже ушла, текст изменился
            self._on_edit(start, end)
