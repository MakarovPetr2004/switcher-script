"""Пути данных на macOS; порядок — как в core.paths."""

from pathlib import Path


def paths(home: Path) -> tuple[Path, Path, Path]:
    """apps.toml, exceptions.txt, state.json."""
    data = home / "Library/Application Support/MSwitcher"
    return data / "apps.toml", data / "exceptions.txt", data / "state.json"
