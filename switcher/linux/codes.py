"""Коды клавиш evdev (linux/input-event-codes.h) -> W3C KeyboardEvent.code.

Числа зашиты константами: демону модуль evdev не нужен. Сверка с evdev.ecodes — в тестах.
"""

UNIDENTIFIED = "Unidentified"  # клавиша без соответствия: трекер слова на ней сбрасывается

EVDEV_TO_CODE: dict[int, str] = {
    1: "Escape",
    2: "Digit1", 3: "Digit2", 4: "Digit3", 5: "Digit4", 6: "Digit5",
    7: "Digit6", 8: "Digit7", 9: "Digit8", 10: "Digit9", 11: "Digit0",
    12: "Minus", 13: "Equal", 14: "Backspace", 15: "Tab",
    16: "KeyQ", 17: "KeyW", 18: "KeyE", 19: "KeyR", 20: "KeyT",
    21: "KeyY", 22: "KeyU", 23: "KeyI", 24: "KeyO", 25: "KeyP",
    26: "BracketLeft", 27: "BracketRight", 28: "Enter", 29: "ControlLeft",
    30: "KeyA", 31: "KeyS", 32: "KeyD", 33: "KeyF", 34: "KeyG",
    35: "KeyH", 36: "KeyJ", 37: "KeyK", 38: "KeyL",
    39: "Semicolon", 40: "Quote", 41: "Backquote", 42: "ShiftLeft", 43: "Backslash",
    44: "KeyZ", 45: "KeyX", 46: "KeyC", 47: "KeyV", 48: "KeyB", 49: "KeyN", 50: "KeyM",
    51: "Comma", 52: "Period", 53: "Slash", 54: "ShiftRight",
    56: "AltLeft", 57: "Space", 58: "CapsLock",
    96: "NumpadEnter", 97: "ControlRight", 100: "AltRight",
    102: "Home", 103: "ArrowUp", 104: "PageUp", 105: "ArrowLeft", 106: "ArrowRight",
    107: "End", 108: "ArrowDown", 109: "PageDown", 110: "Insert", 111: "Delete",
    125: "MetaLeft", 126: "MetaRight",
}

CODE_TO_EVDEV: dict[str, int] = {code: number for number, code in EVDEV_TO_CODE.items()}


def code_for(number: int) -> str:
    return EVDEV_TO_CODE.get(number, UNIDENTIFIED)
