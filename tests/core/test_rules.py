from pathlib import Path

import pytest

from switcher.core.rules import AppRules, Mode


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
    assert rules.mode_for("что-то-новое") is Mode.MANUAL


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
