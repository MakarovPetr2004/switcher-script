"""Коды клавиш macOS (kVK_* из HIToolbox/Events.h) -> W3C KeyboardEvent.code.

Числа зашиты константами: PyObjC их не даёт. Сверка с заголовком SDK — в тестах.
"""

UNIDENTIFIED = "Unidentified"  # клавиша без соответствия: трекер слова на ней сбрасывается

KEYCODE_TO_CODE: dict[int, str] = {
    0x00: "KeyA", 0x01: "KeyS", 0x02: "KeyD", 0x03: "KeyF", 0x04: "KeyH", 0x05: "KeyG",
    0x06: "KeyZ", 0x07: "KeyX", 0x08: "KeyC", 0x09: "KeyV", 0x0B: "KeyB",
    0x0C: "KeyQ", 0x0D: "KeyW", 0x0E: "KeyE", 0x0F: "KeyR", 0x10: "KeyY", 0x11: "KeyT",
    0x12: "Digit1", 0x13: "Digit2", 0x14: "Digit3", 0x15: "Digit4", 0x16: "Digit6",
    0x17: "Digit5", 0x18: "Equal", 0x19: "Digit9", 0x1A: "Digit7", 0x1B: "Minus",
    0x1C: "Digit8", 0x1D: "Digit0",
    0x1E: "BracketRight", 0x1F: "KeyO", 0x20: "KeyU", 0x21: "BracketLeft", 0x22: "KeyI",
    0x23: "KeyP", 0x24: "Enter", 0x25: "KeyL", 0x26: "KeyJ", 0x27: "Quote", 0x28: "KeyK",
    0x29: "Semicolon", 0x2A: "Backslash", 0x2B: "Comma", 0x2C: "Slash", 0x2D: "KeyN",
    0x2E: "KeyM", 0x2F: "Period",
    0x30: "Tab", 0x31: "Space", 0x32: "Backquote", 0x33: "Backspace", 0x35: "Escape",
    0x36: "MetaRight", 0x37: "MetaLeft", 0x38: "ShiftLeft", 0x39: "CapsLock",
    0x3A: "AltLeft", 0x3B: "ControlLeft", 0x3C: "ShiftRight", 0x3D: "AltRight",
    0x3E: "ControlRight", 0x4C: "NumpadEnter",
    0x72: "Insert",  # kVK_Help: на этом месте у клавиатур ПК стоит Insert
    0x73: "Home", 0x74: "PageUp", 0x75: "Delete", 0x77: "End", 0x79: "PageDown",
    0x7B: "ArrowLeft", 0x7C: "ArrowRight", 0x7D: "ArrowDown", 0x7E: "ArrowUp",
}

CODE_TO_KEYCODE: dict[str, int] = {code: number for number, code in KEYCODE_TO_CODE.items()}


def code_for(keycode: int) -> str:
    return KEYCODE_TO_CODE.get(keycode, UNIDENTIFIED)
