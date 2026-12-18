import json
from pathlib import Path

import pytest

from switcher.core.store import ExceptionStore, StateStore


def test_exceptions_survive_recreation(tmp_path: Path):
    path = tmp_path / "a" / "b" / "exceptions.txt"
    ExceptionStore(path).add("Привет")
    store = ExceptionStore(path)
    assert "привет" in store
    assert "ПРИВЕТ" in store
    assert "другое" not in store
    assert path.read_text() == "привет\n"


def test_exceptions_missing_file_empty(tmp_path: Path):
    assert "x" not in ExceptionStore(tmp_path / "нет.txt")


def test_exceptions_add_visible_immediately_and_no_duplicates(tmp_path: Path):
    path = tmp_path / "e.txt"
    store = ExceptionStore(path)
    store.add("Word")
    store.add("word")
    assert "word" in store
    assert path.read_text() == "word\n"


def test_state_default_true(tmp_path: Path):
    assert StateStore(tmp_path / "state.json").auto_enabled is True


def test_state_persists_false(tmp_path: Path):
    path = tmp_path / "d" / "state.json"
    store = StateStore(path)
    store.set_auto(False)
    assert store.auto_enabled is False
    assert StateStore(path).auto_enabled is False
    assert json.loads(path.read_text()) == {"auto": False, "single_shift": True}
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]  # temp не остаётся


def test_state_broken_file_is_default(tmp_path: Path):
    path = tmp_path / "state.json"
    path.write_text("{обрыв")
    assert StateStore(path).auto_enabled is True
    path.write_text('["не", "объект"]')
    assert StateStore(path).auto_enabled is True


def test_exceptions_file_and_dir_private(tmp_path: Path):
    path = tmp_path / "data" / "exceptions.txt"
    ExceptionStore(path).add("слово")
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_existing_exceptions_file_made_private(tmp_path: Path):
    path = tmp_path / "exceptions.txt"
    path.write_text("старое\n")
    path.chmod(0o644)
    ExceptionStore(path).add("слово")
    assert path.stat().st_mode & 0o777 == 0o600


def test_existing_data_dir_made_private(tmp_path: Path):
    data = tmp_path / "data"
    data.mkdir(mode=0o755)
    data.chmod(0o755)
    StateStore(data / "state.json").set_auto(True)
    assert data.stat().st_mode & 0o777 == 0o700


def test_state_file_and_dir_private(tmp_path: Path):
    path = tmp_path / "data" / "state.json"
    StateStore(path).set_auto(False)
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_single_shift_default_true(tmp_path: Path):
    assert StateStore(tmp_path / "state.json").single_shift is True


def test_set_single_shift_keeps_auto(tmp_path: Path):
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.set_auto(False)
    store.set_single_shift(False)
    assert store.auto_enabled is False
    assert store.single_shift is False
    assert json.loads(path.read_text()) == {"auto": False, "single_shift": False}
    store.set_auto(True)
    assert StateStore(path).single_shift is False  # запись auto сохраняет второй ключ
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]


def test_old_state_file(tmp_path: Path):
    path = tmp_path / "state.json"
    path.write_text('{"auto": false}')
    store = StateStore(path)
    assert store.auto_enabled is False
    assert store.single_shift is True


def test_words_add_normalizes(tmp_path: Path):
    store = ExceptionStore(tmp_path / "e.txt")
    store.add("  Ghbdtn ")
    assert store.words() == ["ghbdtn"]


def test_words_ignore_empty_and_dup(tmp_path: Path):
    path = tmp_path / "e.txt"
    store = ExceptionStore(path)
    store.add("b")
    store.add("a")
    store.add("   ")
    store.add("")
    store.add("B")
    assert store.words() == ["a", "b"]
    assert path.read_text() == "a\nb\n"


def test_words_reject_inner_space(tmp_path: Path):
    path = tmp_path / "e.txt"
    store = ExceptionStore(path)
    with pytest.raises(ValueError):
        store.add("a b")
    with pytest.raises(ValueError):
        store.add("a\tb")
    assert not path.exists()


def test_words_missing_file_empty(tmp_path: Path):
    assert ExceptionStore(tmp_path / "нет.txt").words() == []


def test_remove_word_keeps_others(tmp_path: Path):
    path = tmp_path / "data" / "e.txt"
    path.parent.mkdir()
    path.write_text("Привет\nghbdtn\n\nslovo\n")  # строки, добавленные руками
    store = ExceptionStore(path)
    store.remove(" GHBDTN ")
    assert store.words() == ["slovo", "привет"]
    assert "ghbdtn" not in store
    assert path.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in path.parent.iterdir()] == ["e.txt"]  # temp не остаётся
    store.remove("нет-такого")
    assert store.words() == ["slovo", "привет"]


@pytest.mark.parametrize("op", ["add", "remove"])
def test_unreadable_exceptions_file_not_overwritten(tmp_path: Path, op):
    path = tmp_path / "e.txt"
    path.write_text("старое\nслово\n")
    path.chmod(0o200)  # есть, но не читается; каталог доступен на запись
    store = ExceptionStore(path)
    try:
        with pytest.raises(OSError):
            getattr(store, op)("слово" if op == "remove" else "новое")
        assert "старое" not in store  # проверка вхождения по-прежнему не падает
    finally:
        path.chmod(0o600)
    assert path.read_text() == "старое\nслово\n"
    assert [p.name for p in tmp_path.iterdir()] == ["e.txt"]
