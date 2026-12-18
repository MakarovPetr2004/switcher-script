"""Text Input Sources: раскладки системы через Carbon (ctypes — PyObjC этих функций не даёт).

Вызывать только из главного потока: TIS не потокобезопасен. Объекты из функций Copy/Create
освобождаем сами (_owned); значения из Get живут, пока жив их владелец.
"""

import ctypes
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import objc
from Foundation import (
    NSDictionary,
    NSDistributedNotificationCenter,
    NSNotificationSuspensionBehaviorDeliverImmediately,
    NSObject,
)

from switcher.core.keymap import PRINTABLE_CODES
from switcher.macos.codes import CODE_TO_KEYCODE

_carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

_ref = ctypes.c_void_p
_UniChar = ctypes.c_uint16

for _lib, _name, _result, _args in (
    (_carbon, "TISCopyCurrentKeyboardInputSource", _ref, []),
    (_carbon, "TISCreateInputSourceList", _ref, [_ref, ctypes.c_bool]),
    (_carbon, "TISGetInputSourceProperty", _ref, [_ref, _ref]),
    (_carbon, "TISSelectInputSource", ctypes.c_int32, [_ref]),
    (_carbon, "IsSecureEventInputEnabled", ctypes.c_bool, []),
    (_carbon, "LMGetKbdType", ctypes.c_uint8, []),
    (_carbon, "UCKeyTranslate", ctypes.c_int32, [
        _ref, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(_UniChar)]),
    (_cf, "CFArrayGetCount", ctypes.c_long, [_ref]),
    (_cf, "CFArrayGetValueAtIndex", _ref, [_ref, ctypes.c_long]),
    (_cf, "CFDataGetBytePtr", _ref, [_ref]),
    (_cf, "CFRelease", None, [_ref]),
):
    _function = getattr(_lib, _name)
    _function.restype = _result
    _function.argtypes = _args


def _constant(name: str) -> ctypes.c_void_p:
    return _ref.in_dll(_carbon, name)


def _string(pointer: int) -> str:
    return str(objc.objc_object(c_void_p=pointer))


_PROPERTY_ID = _constant("kTISPropertyInputSourceID")
_PROPERTY_LAYOUT_DATA = _constant("kTISPropertyUnicodeKeyLayoutData")
_SELECTED_CHANGED = _string(_constant("kTISNotifySelectedKeyboardInputSourceChanged").value)

_KEY_ACTION_DOWN = 0  # kUCKeyActionDown
_SHIFT_STATE = 0x02  # shiftKey >> 8: так UCKeyTranslate ждёт модификаторы


@contextmanager
def _owned(reference: int | None) -> Iterator[int | None]:
    """Объект из Copy/Create: освобождается на выходе. None — система ничего не дала."""
    try:
        yield reference
    finally:
        if reference:
            _cf.CFRelease(reference)


@contextmanager
def _sources(source_id: str | None = None, *, installed: bool = False) -> Iterator[list[int]]:
    """Включённые источники ввода (installed — и невключённые); действительны внутри with."""
    wanted = None
    if source_id is not None:
        key = objc.objc_object(c_void_p=_PROPERTY_ID.value)
        wanted = NSDictionary.dictionaryWithObject_forKey_(source_id, key)
    with _owned(_carbon.TISCreateInputSourceList(
            None if wanted is None else wanted.__c_void_p__(), installed)) as array:
        count = _cf.CFArrayGetCount(array) if array else 0
        yield [_cf.CFArrayGetValueAtIndex(array, i) for i in range(count)]


def _source_id(source: int) -> str:
    pointer = _carbon.TISGetInputSourceProperty(source, _PROPERTY_ID)
    return _string(pointer) if pointer else ""


def current_id() -> str:
    """Выбранный источник ввода; "" — система не ответила."""
    with _owned(_carbon.TISCopyCurrentKeyboardInputSource()) as source:
        return _source_id(source) if source else ""


def enabled_ids() -> list[str]:
    with _sources() as sources:
        return [_source_id(source) for source in sources]


def select(source_id: str) -> None:
    """Выбрать включённую раскладку; не включена или система отказала — OSError."""
    with _sources(source_id) as sources:
        if not sources:
            raise OSError(f"раскладка {source_id} не включена")
        status = _carbon.TISSelectInputSource(sources[0])
    if status != 0:
        raise OSError(f"TISSelectInputSource({source_id}): код {status}")


def _translate(layout_data: int, keycode: int, shift: bool) -> str | None:
    """Символ клавиши; None — мёртвая клавиша, пустой ответ или не один печатный символ."""
    dead_keys = ctypes.c_uint32(0)
    length = ctypes.c_ulong(0)
    units = (_UniChar * 8)()
    status = _carbon.UCKeyTranslate(
        layout_data, keycode, _KEY_ACTION_DOWN, _SHIFT_STATE if shift else 0,
        _carbon.LMGetKbdType(), 0, ctypes.byref(dead_keys), len(units),
        ctypes.byref(length), units)
    if status != 0 or dead_keys.value:
        return None
    text = bytes(units)[:length.value * 2].decode("utf-16-le", errors="ignore")
    return text if len(text) == 1 and text.isprintable() else None


def symbols(source_id: str) -> dict[str, tuple[str, str]]:
    """Код -> (без Shift, с Shift) для печатных клавиш раскладки, в том числе невключённой.

    Клавиш без обычного символа в словаре нет; нет раскладки или её таблицы — словарь пуст.
    """
    # сначала среди включённых: перебор всех установленных дороже (см. TextInputSources.h)
    for installed in (False, True):
        with _sources(source_id, installed=installed) as sources:
            if not sources:
                continue
            data = _carbon.TISGetInputSourceProperty(sources[0], _PROPERTY_LAYOUT_DATA)
            if not data:
                return {}
            layout_data = _cf.CFDataGetBytePtr(data)
            result = {}
            for code in PRINTABLE_CODES:
                keycode = CODE_TO_KEYCODE[code]
                plain = _translate(layout_data, keycode, False)
                shifted = _translate(layout_data, keycode, True)
                if plain is not None and shifted is not None:
                    result[code] = (plain, shifted)
            return result
    return {}


def secure_input() -> bool:
    """Включён ли защищённый ввод (поле пароля)."""
    return bool(_carbon.IsSecureEventInputEnabled())


class _Observer(NSObject):
    def initWithCallback_(self, callback):
        self = objc.super(_Observer, self).init()
        if self is not None:
            self._callback = callback
        return self

    def layoutChanged_(self, _notification):
        self._callback()


def _center():
    return NSDistributedNotificationCenter.defaultCenter()


class _Subscription:
    """Подписка живёт, пока жив объект; stop() снимает её раньше."""

    def __init__(self, callback: Callable[[], None]) -> None:
        center = _center()
        observer = _Observer.alloc().initWithCallback_(callback)
        # По умолчанию AppKit придерживает уведомления, пока программа не активна,
        # а MSwitcher не активен почти всегда.
        center.addObserver_selector_name_object_suspensionBehavior_(
            observer, "layoutChanged:", _SELECTED_CHANGED, None,
            NSNotificationSuspensionBehaviorDeliverImmediately)
        # центр наблюдателя не удерживает: снять до освобождения обязательно
        self.stop = weakref.finalize(self, center.removeObserver_, observer)


def observe(callback: Callable[[], None]) -> object:
    """Звать callback при смене раскладки, в главном потоке. Возвращённый объект хранить."""
    return _Subscription(callback)
