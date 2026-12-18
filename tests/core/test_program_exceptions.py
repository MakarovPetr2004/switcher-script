import stat
import tomllib
from pathlib import Path

import pytest

from switcher.core.program_exceptions import ExcludedProgram, ProgramExceptions
from switcher.core.rules import AppRules, BuiltinRules, Mode


def _toml(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def test_list_shows_builtins(tmp_path: Path):
    items = ProgramExceptions(tmp_path / "apps.toml").list()
    assert ExcludedProgram("org.kde.konsole", Mode.TERMINAL, True) in items
    assert ExcludedProgram("pinentry*", Mode.OFF, True) in items
    assert ExcludedProgram("code", Mode.MANUAL, True) in items
    assert all(item.mode is not Mode.AUTO for item in items)
    classes = [item.app_class for item in items]
    assert classes == sorted(classes)


def test_add_manual_and_terminal(tmp_path: Path):
    path = tmp_path / "cfg" / "apps.toml"
    pe = ProgramExceptions(path)
    pe.add("foo", False)
    pe.add("foot", True)
    assert _toml(path) == {"apps": {"foo": "manual", "foot": "terminal"}}
    rules = AppRules.load(path)
    assert rules.mode_for("foo") is Mode.MANUAL
    assert rules.mode_for("foot") is Mode.TERMINAL
    items = pe.list()
    assert ExcludedProgram("foo", Mode.MANUAL, False) in items
    assert ExcludedProgram("foot", Mode.TERMINAL, False) in items


def test_written_file_is_private(tmp_path: Path):
    path = tmp_path / "cfg" / "apps.toml"
    ProgramExceptions(path).add("foo", False)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert [p.name for p in path.parent.iterdir()] == ["apps.toml"]  # временных файлов нет


def test_remove_user_entry_deletes_line(tmp_path: Path):
    path = tmp_path / "apps.toml"
    pe = ProgramExceptions(path)
    pe.add("foo", False)
    pe.add("bar", True)
    pe.remove("foo")
    assert _toml(path) == {"apps": {"bar": "terminal"}}
    assert "foo" not in path.read_text(encoding="utf-8")
    assert AppRules.load(path).mode_for("foo") is Mode.AUTO
    assert all(item.app_class != "foo" for item in pe.list())


def test_remove_builtin_writes_auto(tmp_path: Path):
    path = tmp_path / "apps.toml"
    pe = ProgramExceptions(path)
    pe.remove("code")
    assert '"code" = "auto"' in path.read_text(encoding="utf-8")
    assert all(item.app_class != "code" for item in pe.list())
    assert AppRules.load(path).mode_for("code") is Mode.AUTO


def test_remove_builtin_overridden_by_user_writes_auto(tmp_path: Path):
    path = tmp_path / "apps.toml"
    path.write_text('[apps]\n"code" = "off"\n', encoding="utf-8")
    ProgramExceptions(path).remove("code")
    assert _toml(path) == {"apps": {"code": "auto"}}


def test_remove_builtin_prefix_writes_auto(tmp_path: Path):
    path = tmp_path / "apps.toml"
    pe = ProgramExceptions(path)
    pe.remove("pinentry*")
    assert _toml(path) == {"prefixes": {"pinentry": "auto"}}
    assert all(item.app_class != "pinentry*" for item in pe.list())
    assert AppRules.load(path).mode_for("pinentry-qt") is Mode.AUTO


def test_remove_user_prefix_deletes_entry(tmp_path: Path):
    path = tmp_path / "apps.toml"
    path.write_text('[apps]\n"x" = "off"\n[prefixes]\n"game_" = "off"\n', encoding="utf-8")
    pe = ProgramExceptions(path)
    assert ExcludedProgram("game_*", Mode.OFF, False) in pe.list()
    pe.remove("game_*")
    assert _toml(path) == {"apps": {"x": "off"}}


def test_remove_unknown_is_noop(tmp_path: Path):
    path = tmp_path / "apps.toml"
    ProgramExceptions(path).remove("nothing")
    assert not path.exists()


def test_readd_builtin_clears_auto(tmp_path: Path):
    path = tmp_path / "apps.toml"
    pe = ProgramExceptions(path)
    pe.remove("code")
    pe.add("code", True)  # флаг terminal игнорируется: возвращается встроенный режим
    assert "code" not in path.read_text(encoding="utf-8")
    assert AppRules.load(path).mode_for("code") is Mode.MANUAL
    assert ExcludedProgram("code", Mode.MANUAL, True) in pe.list()


def test_add_already_excluded_is_noop(tmp_path: Path):
    path = tmp_path / "apps.toml"
    path.write_text('[apps]\n"x" = "off"\n', encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    pe = ProgramExceptions(path)
    pe.add("x", False)  # ручной off не превращается в manual
    pe.add("steam", True)  # встроенный
    pe.add("steam_app_42", False)  # исключён встроенным префиксом
    assert path.read_text(encoding="utf-8") == before


def test_preserves_manual_entries(tmp_path: Path):
    path = tmp_path / "apps.toml"
    path.write_text(
        '# комментарий\n[apps]\n"x" = "off"\n"y" = "bogus"\n[prefixes]\n"game_" = "off"\n',
        encoding="utf-8",
    )
    pe = ProgramExceptions(path)
    pe.add("foo", False)
    pe.remove("code")
    assert _toml(path) == {
        "apps": {"x": "off", "y": "bogus", "foo": "manual", "code": "auto"},
        "prefixes": {"game_": "off"},
    }


def test_case_insensitive(tmp_path: Path):
    path = tmp_path / "apps.toml"
    path.write_text('[apps]\n"Bar" = "manual"\n', encoding="utf-8")
    pe = ProgramExceptions(path)
    pe.add("Foo", False)
    assert _toml(path) == {"apps": {"bar": "manual", "foo": "manual"}}
    assert AppRules.load(path).mode_for("FOO") is Mode.MANUAL
    pe.remove("foo")
    pe.remove("BAR")
    assert _toml(path) == {}


def test_escapes_quotes_and_backslashes(tmp_path: Path):
    path = tmp_path / "apps.toml"
    weird = 'a"b\\c\td'
    ProgramExceptions(path).add(weird, False)
    assert _toml(path) == {"apps": {weird: "manual"}}


@pytest.mark.parametrize(
    "content",
    [
        "[apps\nне toml",
        'top = "x"\n[apps]\n"a" = "off"\n',
        '[other]\n"a" = "off"\n',
        '[apps]\n"a" = 1\n',
        '[apps.sub]\n"a" = "off"\n',
        'apps = "off"\n',
    ],
)
def test_unserializable_file_raises_and_is_untouched(tmp_path: Path, content: str):
    path = tmp_path / "apps.toml"
    path.write_text(content, encoding="utf-8")
    pe = ProgramExceptions(path)
    with pytest.raises(ValueError):
        pe.add("foo", False)
    with pytest.raises(ValueError):
        pe.remove("code")
    assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize(
    "content",
    ["[apps\nне toml", 'version = 1\n[apps]\n"my.game" = "off"\n'],
)
def test_list_raises_on_unreadable_file(tmp_path: Path, content: str):
    """Окно не подменяет файл встроенными молча: ошибку показывает окно (M1)."""
    path = tmp_path / "apps.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        ProgramExceptions(path).list()


def test_list_raises_on_os_error(tmp_path: Path):
    path = tmp_path / "apps.toml"
    path.mkdir()  # IsADirectoryError
    with pytest.raises(OSError):
        ProgramExceptions(path).list()


def test_custom_builtin_rules(tmp_path: Path):
    mine = BuiltinRules({"com.apple.terminal": Mode.TERMINAL}, {"com.jetbrains.": Mode.MANUAL})
    exceptions = ProgramExceptions(tmp_path / "нет.toml", mine)
    assert [p.app_class for p in exceptions.list()] == ["com.apple.terminal", "com.jetbrains.*"]
    exceptions.remove("com.apple.terminal")
    assert [p.app_class for p in exceptions.list()] == ["com.jetbrains.*"]
    exceptions.add("org.kde.konsole", terminal=True)
    assert "org.kde.konsole" in [p.app_class for p in exceptions.list()]
