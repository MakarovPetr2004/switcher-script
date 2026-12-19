"""Перехват ввода: свой поток CGEventTap, который только слушает.

Поток переводит событие в Key или Click и отдаёт его в sink. Нажатия живут только в памяти:
в лог попадают лишь тип и стек ошибки.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import objc
import Quartz

from switcher.core.events import Act, Click, Key
from switcher.core.guard import log_failure
from switcher.macos.codes import UNIDENTIFIED, code_for

log = logging.getLogger("switcher")

MAGIC = 0x4D535750  # метка своих событий (kCGEventSourceUserData), "MSWP"

START_TIMEOUT = 2.0  # сколько ждать, пока поток поднимет перехват
_STOP_TIMEOUT = 2.0
_LOOP_SECONDS = 1.0
# Секунды: событие доходит до перехвата с задержкой, и время одного нажатия у нас и у системы
# расходится. Заметно меньше промежутка между клавишами при быстром наборе (0,1 с).
_SAME_PRESS = 0.05
_NOT_STOPPED = (float("inf"), float("inf"))

# Биты NX_DEVICE*KEYMASK из IOKit/hidsystem/IOLLEvent.h: у каждой клавиши свой, общий
# kCGEventFlagMaskShift не скажет, какой из двух Shift отпущен. PyObjC их не даёт.
# Caps Lock здесь нет: его бит — «включён», а не «зажат», и включённый Caps Lock выглядел бы
# вечно зажатой клавишей, с которой тапы Shift не работают. Fn (Globe) слова не меняет.
_MODIFIER_BITS = {
    "ControlLeft": 0x0001, "ShiftLeft": 0x0002, "ShiftRight": 0x0004, "MetaLeft": 0x0008,
    "MetaRight": 0x0010, "AltLeft": 0x0020, "AltRight": 0x0040, "ControlRight": 0x2000,
}
MODIFIERS = frozenset(_MODIFIER_BITS)
# Общий бит модификатора и его клавиши, левая первой.
_MODIFIER_PAIRS = (
    (Quartz.kCGEventFlagMaskControl, ("ControlLeft", "ControlRight")),
    (Quartz.kCGEventFlagMaskShift, ("ShiftLeft", "ShiftRight")),
    (Quartz.kCGEventFlagMaskAlternate, ("AltLeft", "AltRight")),
    (Quartz.kCGEventFlagMaskCommand, ("MetaLeft", "MetaRight")),
)

_CLICKS = frozenset({
    Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown, Quartz.kCGEventOtherMouseDown,
})
_LISTENED = _CLICKS | {
    Quartz.kCGEventKeyDown, Quartz.kCGEventKeyUp, Quartz.kCGEventFlagsChanged,
}
_DISABLED = frozenset({
    Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput,
})


@dataclass(frozen=True)
class RawEvent:
    """Поля CGEvent, которые нужны для перевода."""

    type: int
    keycode: int
    flags: int
    repeat: bool
    user_data: int
    source_pid: int


@dataclass(frozen=True)
class Press:
    """Нажатие обычной клавиши на клавиатуре и модификаторы, зажатые в этот момент."""

    key: Key
    held: frozenset[str]


@dataclass(frozen=True)
class TapLost:
    """Перехват отключался: часть нажатий могла пройти мимо."""


def translate(raw: RawEvent, t: float) -> Key | Click | None:
    """Событие системы -> событие движка; None — движку оно не нужно."""
    if raw.user_data == MAGIC:
        return None
    if raw.type in _CLICKS:
        return Click(t)
    code = code_for(raw.keycode)
    if raw.type == Quartz.kCGEventFlagsChanged:
        bit = _MODIFIER_BITS.get(code)
        if bit is None:
            return None
        act = Act.DOWN if raw.flags & bit else Act.UP
    elif raw.type == Quartz.kCGEventKeyDown:
        act = Act.REPEAT if raw.repeat else Act.DOWN
    elif raw.type == Quartz.kCGEventKeyUp:
        act = Act.UP
    else:
        return None
    if raw.source_pid:
        # печатает другая программа: код клавиши там условный, символ мог быть любым.
        # Отпускание остаётся отпусканием, иначе детектор тапов считал бы клавишу зажатой.
        return Key(UNIDENTIFIED, Act.UP if act is Act.UP else Act.DOWN, t)
    return Key(code, act, t)


def held_modifiers(flags: int) -> frozenset[str]:
    """Модификаторы, зажатые по флагам события. Сторона не указана (виртуальная
    клавиатура) — считаем, что зажат левый."""
    held: set[str] = set()
    for common, codes in _MODIFIER_PAIRS:
        sides = [code for code in codes if flags & _MODIFIER_BITS[code]]
        if not sides and flags & common:
            sides = [codes[0]]
        held.update(sides)
    return frozenset(held)


def _read(kind: int, event) -> RawEvent:
    def field(number: int) -> int:
        return Quartz.CGEventGetIntegerValueField(event, number)

    return RawEvent(
        type=kind,
        keycode=field(Quartz.kCGKeyboardEventKeycode),
        flags=Quartz.CGEventGetFlags(event),
        repeat=bool(field(Quartz.kCGKeyboardEventAutorepeat)),
        user_data=field(Quartz.kCGEventSourceUserData),
        source_pid=field(Quartz.kCGEventSourceUnixProcessID),
    )


def moment() -> tuple[float, float]:
    """Сейчас по двум часам: первые во сне стоят, вторые идут."""
    return time.monotonic(), time.clock_gettime(time.CLOCK_MONOTONIC)


def seconds_since_press() -> float:
    """Сколько секунд назад нажали клавишу на клавиатуре; перехват для этого не нужен."""
    return Quartz.CGEventSourceSecondsSinceLastEventType(
        Quartz.kCGEventSourceStateHIDSystemState, Quartz.kCGEventKeyDown)


class _Session:
    """Один запуск перехвата: поток, порт и цикл. Повторный запуск — новый объект, поэтому
    опоздавший поток прошлого запуска не мешает следующему."""

    def __init__(self, sink: Callable[[object], None], clock: Callable[[], float],
                 on_press: Callable[[], None]) -> None:
        self._sink = sink
        self._clock = clock
        self._on_press = on_press
        self._stopping = threading.Event()
        self._ready = threading.Event()  # исход запуска известен
        self._listening = False
        self._port = None
        self._loop = None
        self._failed = False  # об ошибке в callback уже записано
        self._thread = threading.Thread(target=self._run, name="event-tap", daemon=True)

    def start(self) -> bool:
        self._thread.start()
        return self._ready.wait(START_TIMEOUT) and self._listening

    def listening(self) -> bool:
        return self._listening

    def stop(self) -> None:
        self._stopping.set()
        if self._loop is not None:
            Quartz.CFRunLoopStop(self._loop)
        if self._thread is not threading.current_thread():
            self._thread.join(_STOP_TIMEOUT if self._ready.is_set() else 0)

    def _run(self) -> None:
        try:
            self._listen()
        except Exception as exc:
            log_failure("ошибка потока перехвата", exc)
        finally:
            # до TapLost: получатель вправе сразу звать start()
            listened, self._listening = self._listening, False
            if self._port is not None:
                Quartz.CFMachPortInvalidate(self._port)  # снимает и источник с цикла
            self._ready.set()
            if listened and not self._stopping.is_set():
                self._report_end()

    def _listen(self) -> None:
        mask = 0
        for kind in _LISTENED:
            mask |= Quartz.CGEventMaskBit(kind)
        self._port = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionListenOnly, mask, self._callback, None)
        if self._port is None or self._stopping.is_set():
            return  # нет разрешения или запуск уже отменён
        source = Quartz.CFMachPortCreateRunLoopSource(None, self._port, 0)
        self._loop = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(self._loop, source, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._port, True)
        self._listening = True
        self._ready.set()
        # Не CFRunLoopRun: CFRunLoopStop до входа в цикл теряется, и поток остался бы навсегда.
        while not self._stopping.is_set():
            with objc.autorelease_pool():
                result = Quartz.CFRunLoopRunInMode(
                    Quartz.kCFRunLoopDefaultMode, _LOOP_SECONDS, False)
            if result == Quartz.kCFRunLoopRunFinished:
                return  # порт закрыла система: слушать больше нечего

    def _callback(self, _proxy, kind, event, _info):
        if not self._stopping.is_set():
            try:
                self._receive(kind, event)
            except Exception as exc:
                self._lose(exc)
        return event

    def _receive(self, kind: int, event) -> None:
        t = self._clock()
        if kind in _DISABLED:
            Quartz.CGEventTapEnable(self._port, True)
            self._sink(TapLost())
            return
        raw = _read(kind, event)
        translated = translate(raw, t)
        if translated is None:
            return
        if kind == Quartz.kCGEventKeyDown and not raw.source_pid:
            self._on_press()
            self._sink(Press(translated, held_modifiers(raw.flags)))
        else:
            self._sink(translated)

    def _lose(self, exc: Exception) -> None:
        """Событие пропало: движок должен забыть слово, иначе сотрёт не те символы."""
        if not self._failed:
            self._failed = True  # одна запись на запуск: повторы выдали бы ритм набора
            log_failure("ошибка перехвата", exc)
        try:
            self._sink(TapLost())
        except Exception:
            pass  # sink сломан, причина уже в логе

    def _report_end(self) -> None:
        """Слушать перестали не по stop(): нажатия дальше идут мимо."""
        log.error("перехват прекратился: цикл потока закончился сам")
        try:
            self._sink(TapLost())
        except Exception as exc:
            log_failure("ошибка перехвата", exc)


class EventTap:
    """Перехват ввода. sink зовётся из потока перехвата и не должен его задерживать.

    start и stop — из одного (главного) потока.
    """

    def __init__(self, sink: Callable[[object], None],
                 clock: Callable[[], float] = time.monotonic,
                 moment: Callable[[], tuple[float, float]] = moment,
                 since_press: Callable[[], float] = seconds_since_press) -> None:
        self._sink = sink
        self._clock = clock
        self._moment = moment
        self._since_press = since_press
        self._last_press: tuple[float, float] | None = None
        self._stopped = _NOT_STOPPED  # когда остановили; закончился сам — неизвестно
        self._session: _Session | None = None
        # могли ли до последнего start() нажать клавишу, которой перехват не видел
        self.missed_press = True

    def start(self) -> bool:
        """Начать слушать; False — нет разрешения или поток не поднялся."""
        if self.listening():
            return True
        last_press = self._last_press  # до запуска: новый перехват сразу может получить другое
        session = _Session(self._sink, self._clock, self._on_press)
        if not session.start():
            session.stop()
            return False
        self._session = session
        self.missed_press = not self._is_last(last_press)
        self._stopped = _NOT_STOPPED
        return True

    def _on_press(self) -> None:
        self._last_press = self._moment()

    def _is_last(self, press: tuple[float, float] | None) -> bool:
        """Было ли это нажатие на клавиатуре последним; узнать не удалось — False.

        Нажатие после остановки — уже другое, каким бы близким оно ни было. Считает ли система
        время сна, в документации не сказано: годится совпадение по любым из двух часов."""
        if press is None:
            return False
        try:
            since = self._since_press()
            return any(abs(since - (now - then)) <= _SAME_PRESS and since >= now - stopped
                       for now, then, stopped in zip(self._moment(), press, self._stopped))
        except Exception as exc:
            log_failure("не удалось узнать время последнего нажатия", exc)
            return False

    def listening(self) -> bool:
        """Слушает ли сейчас; поток мог закончиться и сам, без stop()."""
        return self._session is not None and self._session.listening()

    def stop(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            self._stopped = self._moment()  # до остановки: дальше нажатия могут пройти мимо
            session.stop()
