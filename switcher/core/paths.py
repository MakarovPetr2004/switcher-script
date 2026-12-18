"""Пути данных демона и трея: один источник для обоих процессов."""

from pathlib import Path


def paths(home: Path) -> tuple[Path, Path, Path]:
    """apps.toml, exceptions.txt, state.json."""
    data = home / ".local/share/switcher"
    return home / ".config/switcher/apps.toml", data / "exceptions.txt", data / "state.json"
