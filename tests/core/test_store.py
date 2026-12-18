import json
from pathlib import Path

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
    assert json.loads(path.read_text()) == {"auto": False}
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]  # temp не остаётся


def test_state_broken_file_is_default(tmp_path: Path):
    path = tmp_path / "state.json"
    path.write_text("{обрыв")
    assert StateStore(path).auto_enabled is True
    path.write_text('["не", "объект"]')
    assert StateStore(path).auto_enabled is True
