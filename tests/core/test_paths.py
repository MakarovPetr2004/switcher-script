from pathlib import Path

from switcher.core.paths import paths
from switcher.linux import daemon


def test_paths_from_home():
    apps, exceptions, state = paths(Path("/home/u"))
    assert apps == Path("/home/u/.config/switcher/apps.toml")
    assert exceptions == Path("/home/u/.local/share/switcher/exceptions.txt")
    assert state == Path("/home/u/.local/share/switcher/state.json")


def test_daemon_uses_same_paths():
    assert daemon.paths is paths
