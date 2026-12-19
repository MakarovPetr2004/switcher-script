"""Словарь системы (NSSpellChecker). Только чтение: язык передаётся в каждую проверку,
настройки правописания и словарь человека не меняются."""

import re

from AppKit import NSSpellChecker

from switcher.core.dictionary import Dictionary

# Что вообще считать словом, кроме дефиса между частями. Без этого система делит "c'h" («сэр»
# в английской раскладке) и "b.k" («июл») на буквы и считает верными, а английский словарь
# ещё и пропускает кириллицу: слово не в той раскладке осталось бы неисправленным.
_PART = {
    "en": re.compile(r"(o['’])?[a-z]+(['’](s|t|re|ve|ll|d|m))?", re.IGNORECASE),
    "ru": re.compile(r"[а-яё]+", re.IGNORECASE),
}


def _checker():
    return NSSpellChecker.sharedSpellChecker()


def _mixed_case(part: str) -> bool:
    """Не «слово», не «Слово» и не «СЛОВО»."""
    return not part.isupper() and not part[1:].islower() and len(part) > 1


class SystemDictionary:
    """Вызывать из главного потока. Слова, которые человек добавил в словарь macOS, известны."""

    def __init__(self, language: str) -> None:
        self._checker = _checker()
        if language not in self._checker.availableLanguages():
            raise LookupError(f"в системе нет словаря {language}")
        self._language = language

    def _known(self, text: str) -> bool:
        misspelled, _ = (
            self._checker
            .checkSpellingOfString_startingAt_language_wrap_inSpellDocumentWithTag_wordCount_(
                text, 0, self._language, False, 0, None))
        return misspelled.length == 0

    def check(self, word: str) -> bool:
        parts = word.split("-")
        if not all(_PART[self._language].fullmatch(part) for part in parts):
            return False
        if not self._known(word):
            return False
        # Система прощает любой регистр, hunspell — нет: «пРИВЕТ» ему незнаком, а iPhone
        # записан именно так. Отличаем по тому, знакомо ли слово строчными.
        return not any(_mixed_case(part) and self._known(part.lower()) for part in parts)


def load_dictionaries() -> dict[str, Dictionary]:
    """{"us": en, "ru": ru}; языка нет в системе — LookupError."""
    return {code: SystemDictionary(language) for code, language in (("us", "en"), ("ru", "ru"))}
