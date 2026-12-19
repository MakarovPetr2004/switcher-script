import pytest

from switcher.core.program_exceptions import ExcludedProgram, ProgramExceptions
from switcher.core.rules import AppRules, Mode
from switcher.macos.rules import MACOS_RULES, copy_takes_line


TERMINALS = ["com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty",
             "net.kovidgoyal.kitty", "com.github.wez.wezterm", "org.alacritty",
             "dev.warp.Warp-Stable"]


@pytest.fixture
def rules(tmp_path):
    return AppRules.load(tmp_path / "apps.toml", MACOS_RULES)


@pytest.mark.parametrize("app, mode", [
    ("com.jetbrains.pycharm", Mode.MANUAL),
    ("com.jetbrains.intellij.ce", Mode.MANUAL),
    ("com.apple.dt.Xcode", Mode.MANUAL),
    ("com.microsoft.VSCode", Mode.MANUAL),
    ("com.todesktop.230313mzl4w4u92", Mode.MANUAL),
    ("dev.zed.Zed", Mode.MANUAL),
    ("com.google.android.studio", Mode.MANUAL),
    ("com.sublimetext.4", Mode.MANUAL),
    ("com.sublimetext.3", Mode.MANUAL),
    ("com.valvesoftware.steam", Mode.OFF),
    ("com.1password.1password", Mode.OFF),
    ("com.bitwarden.desktop", Mode.OFF),
    ("org.keepassxc.keepassxc", Mode.OFF),
    ("com.apple.Passwords", Mode.OFF),
    ("com.apple.keychainaccess", Mode.OFF),
    ("com.apple.SecurityAgent", Mode.OFF),
    ("com.apple.Notes", Mode.AUTO),
    ("ru.keepcoder.Telegram", Mode.AUTO),
    ("", Mode.OFF),
])
def test_rules(rules, app, mode):
    assert rules.mode_for(app) is mode


@pytest.mark.parametrize("app", TERMINALS)
def test_terminal_is_corrected_but_selection_is_not_touched(rules, app):
    assert rules.mode_for(app) is Mode.AUTO
    assert not rules.selection_allowed(app)


@pytest.mark.parametrize("app", ["com.apple.Notes", "com.microsoft.VSCode", "org.kde.konsole"])
def test_selection_is_allowed_elsewhere(rules, app):
    assert rules.selection_allowed(app)


@pytest.mark.parametrize("mode", ["terminal", "manual", "auto"])
def test_user_record_for_terminal_works_without_selection(tmp_path, mode):
    path = tmp_path / "apps.toml"
    path.write_text(f'[apps]\n"com.apple.Terminal" = "{mode}"\n')
    rules = AppRules.load(path, MACOS_RULES)
    assert rules.mode_for("com.apple.Terminal") is Mode(mode)
    assert not rules.selection_allowed("com.apple.Terminal")


def test_broken_user_file_keeps_selection_rule(tmp_path):
    path = tmp_path / "apps.toml"
    path.write_text("[")
    assert not AppRules.load(path, MACOS_RULES).selection_allowed("com.apple.Terminal")


@pytest.mark.parametrize("before", ["", '[apps]\n"com.apple.terminal" = "auto"\n'])
def test_terminal_is_added_and_removed_by_human(tmp_path, before):
    path = tmp_path / "apps.toml"
    path.write_text(before)
    programs = ProgramExceptions(path, MACOS_RULES)

    def mode():
        return AppRules.load(path, MACOS_RULES).mode_for("com.apple.Terminal")

    listed = {program.app_class for program in programs.list()}
    assert not listed & {name.lower() for name in TERMINALS}
    programs.add("com.apple.Terminal", terminal=True)
    assert ExcludedProgram("com.apple.terminal", Mode.TERMINAL, False) in programs.list()
    assert mode() is Mode.TERMINAL
    programs.remove("com.apple.terminal")
    assert mode() is Mode.AUTO
    assert "com.apple.terminal" not in [program.app_class for program in programs.list()]


@pytest.mark.parametrize(("app", "expected"), [
    *((name, True) for name, mode in MACOS_RULES.apps.items() if mode is Mode.MANUAL),
    ("com.microsoft.VSCode", True), ("com.jetbrains.PyCharm", True),
    ("com.valvesoftware.steam", False), ("com.apple.Notes", False), ("", False),
])
def test_copy_takes_line_in_code_editors(app, expected):
    assert copy_takes_line(app) is expected


def test_keys_are_lowercase():
    # mode_for сравнивает с классом в нижнем регистре: ключ с заглавной не сработал бы
    for key in (*MACOS_RULES.apps, *MACOS_RULES.prefixes, *MACOS_RULES.no_selection):
        assert key == key.lower()
