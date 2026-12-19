import sys

import pytest

from convert_layout import RU_TO_EN
from switcher.core.detector import Fix, TypedKey, as_typed_core, decide, other
from switcher.core.keymap import PC_TABLE, PRINTABLE_CODES, KeyTable, Stroke, char


def _us_strokes():
    by_char = {}
    for code in PRINTABLE_CODES:
        for shift in (False, True):
            by_char[char(Stroke(code, shift), "us")] = Stroke(code, shift)
    return by_char


_BY_US = _us_strokes()


def W(text, layout):
    """Строка, как она выглядит в раскладке layout -> список TypedKey."""
    keys = []
    for c in text:
        us = RU_TO_EN.get(c, c) if layout == "ru" else c
        keys.append(TypedKey(_BY_US[us], layout))
    return keys


class FakeDict:
    def __init__(self, *words):
        self._words = set(words)

    def check(self, word):
        # как hunspell: слово с заглавной буквы допустимо, если есть строчное
        return word in self._words or word.lower() in self._words


D = {
    "us": FakeDict("hello", "world"),
    "ru": FakeDict("привет", "автобус", "бюро", "то", "апи", "мир"),
}


def test_other():
    assert other("us") == "ru"
    assert other("ru") == "us"


def test_wrong_layout_word():
    assert decide(W("ghbdtn", "us"), D, set()) == Fix(0, "ru")


def test_wrong_layout_word_in_ru():
    # «hello», набранное в ru, -> руиш; словарь us знает hello
    assert decide(W("руддщ", "ru"), D, set()) == Fix(0, "us")


def test_correct_english_untouched():
    assert decide(W("hello", "us"), D, set()) is None


def test_correct_russian_untouched():
    assert decide(W("привет", "ru"), D, set()) is None


def test_mixed_word():
    word = W("Авто", "ru") + W(",ec", "us")  # «Авто» + «бус»
    assert decide(word, D, set()) == Fix(4, "ru")


def test_mixed_compound_only_tail_in_dict():
    # «автоисправление» нет в словаре, но «исправление» есть
    d = {"us": FakeDict(), "ru": FakeDict("исправление")}
    word = W("Авто", "ru") + W("bcghfdktybt", "us")
    assert decide(word, d, set()) == Fix(4, "ru")


def test_mixed_tail_valid_in_its_layout():
    d = {"us": FakeDict("bus"), "ru": FakeDict("иус")}
    word = W("Авто", "ru") + W("bus", "us")
    assert decide(word, d, set()) is None


def test_mixed_word_unknown_candidate():
    word = W("Авто", "ru") + W("qqqqqq", "us")
    assert decide(word, D, set()) is None


def test_more_than_two_switches():
    word = W("пр", "ru") + W("bd", "us") + W("ет", "ru") + W("x", "us")
    assert decide(word, D, set()) is None


def test_two_switches_allowed():
    word = W("ghb", "us") + W("dtn", "ru") + W("ghb", "us")
    # ghb|вут|ghb: кандидат целиком в us «ghbdtnghb» -> нет в словаре
    assert decide(word, D, set()) is None


def test_short():
    assert decide(W("nj", "us"), D, set()) is None  # «то»


def test_short_measured_on_candidate():
    # «абв» в ru — 3 буквы, но кандидат «f,d» в us — 2 буквы (`,` не буква): не трогаем
    d = {"us": FakeDict("f,d"), "ru": FakeDict()}
    assert decide(W("абв", "ru"), d, set()) is None


def test_all_caps():
    assert decide(W("FGB", "us"), D, set()) is None


def test_capitalized():
    assert decide(W("Ghbdtn", "us"), D, set()) == Fix(0, "ru")


def test_digits():
    assert decide(W("ghbdtn2", "us"), D, set()) is None


def test_url():
    assert decide(W("https://ya.ru", "us"), D, set()) is None


def test_www():
    assert decide(W("www.ghbdtn", "us"), D, set()) is None


def test_email():
    assert decide(W("ghbdtn@yandex", "us"), D, set()) is None


def test_exception():
    assert decide(W("ghbdtn", "us"), D, {"ghbdtn"}) is None


def test_exception_case_insensitive():
    assert decide(W("Ghbdtn", "us"), D, {"ghbdtn"}) is None


def test_as_typed_core():
    assert as_typed_core(W("(Ghbdtn!", "us")) == "ghbdtn"
    assert as_typed_core(W("Авто", "ru") + W("bcghfdktybt", "us")) == "автоbcghfdktybt"


def test_exception_matches_as_typed_core():
    word = W("(Ghbdtn!", "us")
    assert decide(word, D, {as_typed_core(word)}) is None


def test_trailing_punct():
    assert decide(W("ghbdtn!", "us"), D, set()) == Fix(0, "ru")


def test_leading_punct():
    assert decide(W("(ghbdtn", "us"), D, set()) == Fix(0, "ru")


def test_punct_keys_are_letters_in_ru():
    # ",.hj" в us — знаки и буквы, в ru — «бюро»
    assert decide(W(",.hj", "us"), D, set()) == Fix(0, "ru")


def test_empty():
    assert decide([], D, set()) is None


def real_dictionaries():
    """Настоящие словари платформы (macOS — NSSpellChecker, Linux — hunspell) или skip."""
    if sys.platform == "darwin":
        from switcher.macos.dictionary import load_dictionaries

        return load_dictionaries()
    try:
        from switcher.linux.hunspell import load_dictionaries

        return load_dictionaries()
    except (FileNotFoundError, OSError, RuntimeError):
        pytest.skip("словари hunspell не установлены")


def test_real_dictionaries():
    real = real_dictionaries()
    assert decide(W("ghbdtn", "us"), real, set()) == Fix(0, "ru")
    assert decide(W("Авто", "ru") + W("bcghfdktybt", "us"), real, set()) == Fix(4, "ru")
    assert decide(W("Авто", "ru") + W("vfnbpfwbz", "us"), real, set()) == Fix(4, "ru")
    assert decide(W("hello", "us"), real, set()) is None


def test_mixed_tail_shorter_than_three_letters():
    # «Привет» + «nj» («то»): «приветто» нет в словаре, а хвост из двух букв не в счёт
    assert decide(W("Привет", "ru") + W("nj", "us"), D, set()) is None


def test_real_dictionaries_mixed_negative():
    real = real_dictionaries()
    assert decide(W("Авто", "ru") + W("bus", "us"), real, set()) is None


APPLE = KeyTable(PC_TABLE.us, {**PC_TABLE.ru, "Backslash": ("ё", "Ё")})


def W_codes(codes, layout):
    return [TypedKey(Stroke(code, False), layout) for code in codes]


def test_decide_uses_table():  # «ёлка» на Apple: \krf
    words = W_codes(["Backslash", "KeyK", "KeyR", "KeyF"], "us")
    assert decide(words, {"us": D["us"], "ru": FakeDict("ёлка")}, set(), APPLE) == Fix(0, "ru")


def test_as_typed_core_uses_table():
    assert as_typed_core(W_codes(["Backslash", "KeyK", "KeyR", "KeyF"], "ru"), APPLE) == "ёлка"
