"""Тесты словарей hunspell (нужны установленные словари в /usr/share/hunspell)."""
from pathlib import Path

import pytest

from switcher.linux.hunspell import DICT_DIR, load_dictionaries

pytestmark = pytest.mark.skipif(
    not all((DICT_DIR / f"{n}.{e}").exists() for n in ("ru_RU", "en_US") for e in ("aff", "dic")),
    reason="словари hunspell не установлены",
)


@pytest.fixture(scope="module")
def d():
    dicts = load_dictionaries()
    yield dicts
    for x in dicts.values():
        x.close()


def test_ru_inflected(d):
    assert d["ru"].check("исправление") and d["ru"].check("исправлениями")


def test_en(d):
    assert d["us"].check("hello")


def test_garbage(d):
    assert not d["us"].check("ghbdtn") and not d["ru"].check("руддщ")


def test_case_insensitive_capitalized(d):
    assert d["ru"].check("Привет")


def test_close_is_idempotent(d):
    from switcher.linux.hunspell import Hunspell
    h = Hunspell(DICT_DIR / "en_US.aff", DICT_DIR / "en_US.dic")
    assert h.check("hello")
    h.close()
    h.close()


def test_missing_files_raise(tmp_path):
    from switcher.linux.hunspell import Hunspell
    with pytest.raises(FileNotFoundError):
        Hunspell(tmp_path / "x.aff", tmp_path / "x.dic")
