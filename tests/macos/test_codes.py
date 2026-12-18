import re
import subprocess
from pathlib import Path

import pytest

from switcher.core.keymap import PRINTABLE_CODES
from switcher.linux.codes import CODE_TO_EVDEV
from switcher.macos.codes import CODE_TO_KEYCODE, KEYCODE_TO_CODE, UNIDENTIFIED, code_for


def test_codes_cover_printable():
    assert PRINTABLE_CODES <= CODE_TO_KEYCODE.keys()
    assert len(CODE_TO_KEYCODE) == len(KEYCODE_TO_CODE)
    for number, code in KEYCODE_TO_CODE.items():
        assert CODE_TO_KEYCODE[code] == number
    assert (code_for(0), code_for(49), code_for(51), code_for(56), code_for(60)) == (
        "KeyA", "Space", "Backspace", "ShiftLeft", "ShiftRight")


def test_same_codes_as_linux():
    assert CODE_TO_KEYCODE.keys() == CODE_TO_EVDEV.keys()


def test_unmapped_code_is_unidentified():
    assert code_for(0x7A) == UNIDENTIFIED == "Unidentified"  # F1
    assert UNIDENTIFIED not in PRINTABLE_CODES


# W3C-код -> имя константы kVK_*, для сверки зашитых чисел
_KVK_NAMES = {
    "Backquote": "ANSI_Grave", "BracketLeft": "ANSI_LeftBracket",
    "BracketRight": "ANSI_RightBracket", "Space": "Space",
    "Backspace": "Delete", "Enter": "Return", "Tab": "Tab", "Escape": "Escape",
    "CapsLock": "CapsLock", "NumpadEnter": "ANSI_KeypadEnter",
    "ArrowLeft": "LeftArrow", "ArrowRight": "RightArrow", "ArrowUp": "UpArrow",
    "ArrowDown": "DownArrow", "Home": "Home", "End": "End", "PageUp": "PageUp",
    "PageDown": "PageDown", "Insert": "Help", "Delete": "ForwardDelete",
    "ShiftLeft": "Shift", "ShiftRight": "RightShift",
    "ControlLeft": "Control", "ControlRight": "RightControl",
    "AltLeft": "Option", "AltRight": "RightOption",
    "MetaLeft": "Command", "MetaRight": "RightCommand",
}


def _kvk_name(code: str) -> str:
    return "kVK_" + _KVK_NAMES.get(code, "ANSI_" + code.removeprefix("Key").removeprefix("Digit"))


def test_numbers_match_sdk_header():
    try:
        sdk = subprocess.run(["xcrun", "--show-sdk-path"], capture_output=True, text=True,
                             check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("нет SDK macOS")
    header = Path(sdk, "System/Library/Frameworks/Carbon.framework/Frameworks",
                  "HIToolbox.framework/Headers/Events.h")
    if not header.exists():
        pytest.skip("в SDK нет HIToolbox/Events.h")
    text = header.read_text(encoding="utf-8", errors="replace")
    numbers = {name: int(value, 16)
               for name, value in re.findall(r"(kVK_\w+)\s*=\s*(0x[0-9A-Fa-f]+)", text)}
    for number, code in KEYCODE_TO_CODE.items():
        assert numbers[_kvk_name(code)] == number, code
