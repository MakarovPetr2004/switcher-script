import pytest

from switcher.core.keymap import PRINTABLE_CODES
from switcher.linux.codes import CODE_TO_EVDEV, EVDEV_TO_CODE, UNIDENTIFIED, code_for

# Клавиши, которые демон обязан различать помимо печатных.
SERVICE_CODES = {
    "Backspace", "Enter", "Tab", "Escape", "CapsLock",
    "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown",
    "Home", "End", "PageUp", "PageDown", "Delete",
    "ShiftLeft", "ShiftRight", "ControlLeft", "ControlRight",
    "AltLeft", "AltRight", "MetaLeft", "MetaRight",
}


def test_all_printable_and_service_codes_mapped():
    mapped = set(EVDEV_TO_CODE.values())
    assert PRINTABLE_CODES <= mapped
    assert SERVICE_CODES <= mapped


def test_reverse_map_is_inverse():
    assert len(CODE_TO_EVDEV) == len(EVDEV_TO_CODE)
    for number, code in EVDEV_TO_CODE.items():
        assert CODE_TO_EVDEV[code] == number


def test_known_numbers():
    assert EVDEV_TO_CODE[34] == "KeyG"
    assert EVDEV_TO_CODE[42] == "ShiftLeft"
    assert EVDEV_TO_CODE[14] == "Backspace"
    assert EVDEV_TO_CODE[57] == "Space"


def test_unmapped_code_is_unidentified():
    assert code_for(59) == UNIDENTIFIED  # F1
    assert code_for(34) == "KeyG"
    assert UNIDENTIFIED not in PRINTABLE_CODES


# W3C-код -> имя константы evdev (KEY_*), для сверки зашитых чисел
_EVDEV_NAMES = {
    "Backquote": "KEY_GRAVE", "Minus": "KEY_MINUS", "Equal": "KEY_EQUAL",
    "BracketLeft": "KEY_LEFTBRACE", "BracketRight": "KEY_RIGHTBRACE",
    "Semicolon": "KEY_SEMICOLON", "Quote": "KEY_APOSTROPHE", "Backslash": "KEY_BACKSLASH",
    "Comma": "KEY_COMMA", "Period": "KEY_DOT", "Slash": "KEY_SLASH", "Space": "KEY_SPACE",
    "Backspace": "KEY_BACKSPACE", "Enter": "KEY_ENTER", "Tab": "KEY_TAB",
    "Escape": "KEY_ESC", "CapsLock": "KEY_CAPSLOCK",
    "ArrowLeft": "KEY_LEFT", "ArrowRight": "KEY_RIGHT", "ArrowUp": "KEY_UP",
    "ArrowDown": "KEY_DOWN", "Home": "KEY_HOME", "End": "KEY_END",
    "PageUp": "KEY_PAGEUP", "PageDown": "KEY_PAGEDOWN", "Delete": "KEY_DELETE",
    "Insert": "KEY_INSERT", "NumpadEnter": "KEY_KPENTER",
    "ShiftLeft": "KEY_LEFTSHIFT", "ShiftRight": "KEY_RIGHTSHIFT",
    "ControlLeft": "KEY_LEFTCTRL", "ControlRight": "KEY_RIGHTCTRL",
    "AltLeft": "KEY_LEFTALT", "AltRight": "KEY_RIGHTALT",
    "MetaLeft": "KEY_LEFTMETA", "MetaRight": "KEY_RIGHTMETA",
}


def _evdev_name(code: str) -> str:
    if code.startswith("Key"):
        return f"KEY_{code[3:]}"
    if code.startswith("Digit"):
        return f"KEY_{code[5:]}"
    return _EVDEV_NAMES[code]


def test_numbers_match_evdev_ecodes():
    ecodes = pytest.importorskip("evdev").ecodes
    for number, code in EVDEV_TO_CODE.items():
        assert getattr(ecodes, _evdev_name(code)) == number, code
