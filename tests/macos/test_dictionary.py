"""Словарь системы: настоящий NSSpellChecker, только чтение."""

import pytest
from AppKit import NSSpellChecker

from switcher.macos import dictionary
from switcher.macos.dictionary import load_dictionaries


@pytest.fixture(scope="module")
def d():
    return load_dictionaries()


def test_system_dictionary(d):
    assert d["ru"].check("привет")
    assert d["ru"].check("словами")
    assert d["us"].check("hello")
    assert not d["us"].check("ghbdtn")
    assert not d["ru"].check("руддщ")


@pytest.mark.parametrize("code, word, known", [
    ("us", "Hello", True),
    ("us", "HELLO", True),
    ("us", "hELLO", False),
    ("us", "london", False),
    ("us", "London", True),
    ("us", "iPhone", True),
    ("us", "Don't", True),
    ("us", "hello-World", True),
    ("ru", "Привет", True),
    ("ru", "ПРИВЕТ", True),
    ("ru", "пРИВЕТ", False),
    ("ru", "москва", False),
    ("ru", "Москва", True),
    ("ru", "Кто-то", True),
])
def test_case_as_in_hunspell(d, code, word, known):
    assert d[code].check(word) is known


@pytest.mark.parametrize("word", ["ёлка", "елка", "Ёлка", "ещё", "еще", "полёт", "полет"])
def test_yo_is_optional(d, word):
    assert d["ru"].check(word)


@pytest.mark.parametrize("word", [
    "c'h",  # «сэр»
    "v'h",  # «мэр»
    "b.k",  # «июл»
    "c]t",  # «съе»
    "f,d",
    "abc2",
])
def test_punctuation_does_not_split_word(d, word):
    # система делит такое на буквы и считает верным: «сэр» в английской раскладке не исправился бы
    assert not d["us"].check(word)


def test_other_alphabet_is_unknown(d):
    # английский словарь системы пропускает кириллицу, русский латиницу — нет
    assert not d["us"].check("привет")
    assert not d["us"].check("helloпривет")
    assert not d["ru"].check("hello")


def test_missing_language(monkeypatch):
    class Checker:
        def availableLanguages(self):
            return ["en", "en_GB"]

    monkeypatch.setattr(dictionary, "_checker", Checker)
    with pytest.raises(LookupError, match="ru"):
        load_dictionaries()


def test_system_settings_untouched(d):
    checker = NSSpellChecker.sharedSpellChecker()

    def settings():
        return checker.language(), checker.automaticallyIdentifiesLanguages()

    before = settings()
    for word in ("привет", "hello"):
        d["ru"].check(word)
        d["us"].check(word)
    assert settings() == before
