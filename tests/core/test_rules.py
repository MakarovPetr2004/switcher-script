from pathlib import Path

import pytest

from switcher.core.rules import DEFAULT_APPS, DEFAULT_PREFIXES, LINUX_RULES, AppRules, BuiltinRules, Mode


def test_defaults_without_file(tmp_path: Path):
    rules = AppRules.load(tmp_path / "нет.toml")
    assert rules.mode_for("org.telegram.desktop") is Mode.AUTO
    assert rules.mode_for("jetbrains-pycharm") is Mode.MANUAL
    assert rules.mode_for("org.kde.konsole") is Mode.TERMINAL
    assert rules.mode_for("steam") is Mode.OFF


def test_case_insensitive(tmp_path: Path):
    rules = AppRules.load(tmp_path / "нет.toml")
    assert rules.mode_for("CLAUDE") is Mode.AUTO
    assert rules.mode_for("alacritty") is Mode.TERMINAL


def test_prefix_and_unknown(tmp_path: Path):
    rules = AppRules.load(tmp_path / "нет.toml")
    assert rules.mode_for("steam_app_123") is Mode.OFF
    assert rules.mode_for("что-то-новое") is Mode.AUTO


def test_toml_overrides_and_extends(tmp_path: Path):
    path = tmp_path / "apps.toml"
    path.write_text(
        '[apps]\n"org.telegram.desktop" = "manual"\n"my.app" = "terminal"\n'
        '[prefixes]\n"game_" = "off"\n'
    )
    rules = AppRules.load(path)
    assert rules.mode_for("org.telegram.desktop") is Mode.MANUAL
    assert rules.mode_for("my.app") is Mode.TERMINAL
    assert rules.mode_for("game_42") is Mode.OFF
    assert rules.mode_for("google-chrome") is Mode.AUTO  # умолчания сохранены


def test_broken_toml_falls_back_to_defaults(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    path = tmp_path / "apps.toml"
    path.write_text("[apps\nэто не toml")
    rules = AppRules.load(path)
    assert rules.mode_for("org.telegram.desktop") is Mode.AUTO
    assert capsys.readouterr().err != ""


def test_unknown_mode_skips_only_bad_entry(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    path = tmp_path / "apps.toml"
    path.write_text('[apps]\n"org.telegram.desktop" = "bogus"\n"my.app" = "terminal"\n')
    rules = AppRules.load(path)
    assert rules.mode_for("org.telegram.desktop") is Mode.AUTO  # умолчание
    assert rules.mode_for("my.app") is Mode.TERMINAL
    assert "bogus" in capsys.readouterr().err


def test_unknown_fullscreen_is_off(tmp_path: Path):
    rules = AppRules.load(tmp_path / "нет.toml")
    assert rules.mode_for("some.game", fullscreen=True) is Mode.OFF
    assert rules.mode_for("some.game", fullscreen=False) is Mode.AUTO


def test_explicit_rule_beats_fullscreen(tmp_path: Path):
    path = tmp_path / "apps.toml"
    path.write_text('[apps]\n"my.game" = "auto"\n[prefixes]\n"gm_" = "terminal"\n',
                    encoding="utf-8")
    rules = AppRules.load(path)
    # белого списка нет: браузер на весь экран без явной записи — неизвестная программа
    assert rules.mode_for("google-chrome", fullscreen=True) is Mode.OFF
    assert rules.mode_for("my.game", fullscreen=True) is Mode.AUTO
    assert rules.mode_for("gm_1", fullscreen=True) is Mode.TERMINAL


def test_empty_class_off(tmp_path: Path):
    # экран блокировки / нет активного окна: KWin-скрипт шлёт пустой класс
    assert AppRules.load(tmp_path / "нет.toml").mode_for("") is Mode.OFF


def test_real_window_classes_are_auto(tmp_path: Path):
    rules = AppRules.load(tmp_path / "нет.toml")
    assert rules.mode_for("TelegramDesktop") is Mode.AUTO
    assert rules.mode_for("com.anthropic.Claude") is Mode.AUTO


def test_unknown_is_auto(tmp_path: Path):
    assert AppRules.load(tmp_path / "нет.toml").mode_for("org.kde.dolphin") is Mode.AUTO


def test_password_surfaces_off(tmp_path: Path):
    rules = AppRules.load(tmp_path / "нет.toml")
    assert rules.mode_for("pinentry-qt") is Mode.OFF
    assert rules.mode_for("org.kde.polkit-kde-authentication-agent-1") is Mode.OFF
    assert rules.mode_for("org.kde.kwalletd6") is Mode.OFF
    assert rules.mode_for("org.keepassxc.KeePassXC") is Mode.OFF


def test_plasmashell_auto(tmp_path: Path):
    assert AppRules.load(tmp_path / "нет.toml").mode_for("plasmashell") is Mode.AUTO


def test_terminal_builtin(tmp_path: Path):
    assert AppRules.load(tmp_path / "нет.toml").mode_for("org.kde.konsole") is Mode.TERMINAL


def test_defaults_have_no_auto_entries():
    # белого списка больше нет: умолчания — только исключения
    assert Mode.AUTO not in DEFAULT_APPS.values()
    assert Mode.AUTO not in DEFAULT_PREFIXES.values()


def test_linux_rules_are_defaults():
    assert LINUX_RULES == BuiltinRules(DEFAULT_APPS, DEFAULT_PREFIXES)


def test_custom_builtin_rules(tmp_path: Path):
    mine = BuiltinRules({"com.apple.terminal": Mode.TERMINAL}, {"com.jetbrains.": Mode.MANUAL})
    rules = AppRules.load(tmp_path / "нет.toml", mine)
    assert rules.mode_for("com.apple.Terminal") is Mode.TERMINAL
    assert rules.mode_for("com.jetbrains.pycharm") is Mode.MANUAL
    assert rules.mode_for("org.kde.konsole") is Mode.AUTO
