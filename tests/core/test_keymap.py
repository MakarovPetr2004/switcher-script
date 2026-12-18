from convert_layout import convert_text
from switcher.core.keymap import PRINTABLE_CODES, Stroke, char, render


def S(text_us):
    """Строка us-символов -> strokes (заглавная/шифтовый символ -> shift=True)."""
    by_char = {}
    for code in PRINTABLE_CODES:
        for shift in (False, True):
            by_char[char(Stroke(code, shift), "us")] = Stroke(code, shift)
    return [by_char[c] for c in text_us]


def test_render_ru():
    assert render(S("ghbdtn"), "ru") == "привет"


def test_render_case():
    assert render(S("Ghbdtn"), "ru") == "Привет"


def test_render_punct_keys_are_letters_in_ru():
    assert render(S(",.hj"), "ru") == "бюро"


def test_shifted_digit():
    assert char(Stroke("Digit2", True), "ru") == '"'
    assert char(Stroke("Digit2", True), "us") == "@"


def test_space_in_both_layouts():
    assert char(Stroke("Space", False), "us") == " "
    assert char(Stroke("Space", False), "ru") == " "


def test_non_printable_is_none():
    assert char(Stroke("Enter", False), "us") is None
    assert char(Stroke("ShiftLeft", False), "ru") is None


def test_render_skips_non_printable():
    assert render([Stroke("KeyA", False), Stroke("Enter", False)], "us") == "a"


def test_roundtrip_all_printable():
    strokes = [Stroke(c, s) for c in sorted(PRINTABLE_CODES) for s in (False, True)]
    us = render(strokes, "us")
    assert len(us) == len(strokes)
    assert render(strokes, "ru") == convert_text(us, "en2ru")
