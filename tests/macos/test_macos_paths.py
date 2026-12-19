from pathlib import Path

from switcher.macos.paths import paths


def test_paths():
    apps, exceptions, state = paths(Path("/Users/u"))
    data = Path("/Users/u/Library/Application Support/MSwitcher")
    assert apps == data / "apps.toml"
    assert exceptions == data / "exceptions.txt"
    assert state == data / "state.json"
