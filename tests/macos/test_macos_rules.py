import pytest

from switcher.core.rules import AppRules, Mode
from switcher.macos.rules import MACOS_RULES


@pytest.fixture
def rules(tmp_path):
    return AppRules.load(tmp_path / "apps.toml", MACOS_RULES)


@pytest.mark.parametrize("app, mode", [
    ("com.apple.Terminal", Mode.TERMINAL),
    ("com.googlecode.iterm2", Mode.TERMINAL),
    ("com.mitchellh.ghostty", Mode.TERMINAL),
    ("net.kovidgoyal.kitty", Mode.TERMINAL),
    ("com.github.wez.wezterm", Mode.TERMINAL),
    ("org.alacritty", Mode.TERMINAL),
    ("dev.warp.Warp-Stable", Mode.TERMINAL),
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


def test_keys_are_lowercase():
    # mode_for сравнивает с классом в нижнем регистре: ключ с заглавной не сработал бы
    for key in (*MACOS_RULES.apps, *MACOS_RULES.prefixes):
        assert key == key.lower()
