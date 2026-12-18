import pytest

pytest.importorskip("PyQt6")

from switcher.ui import app_icon as app_icon_module  # noqa: E402
from switcher.ui.app_icon import ICON_PATH, app_icon  # noqa: E402


def test_icon_file_is_in_package():
    assert ICON_PATH.name == "mswitcher.svg"
    assert ICON_PATH.parent.name == "assets" and ICON_PATH.is_file()


def test_icon_colors(qapp):
    image = app_icon().pixmap(256, 256).toImage()
    assert image.pixelColor(60, 40).name() == "#7c5cff"    # верхний левый — фиолетовый
    assert image.pixelColor(200, 220).name() == "#2bb39b"  # нижний правый — бирюзовый
    assert image.pixelColor(128, 150).name() == "#ffffff"  # буква M
    assert image.pixelColor(20, 20).alpha() == 0           # скруглённый угол прозрачный


def test_missing_file_gives_null_icon(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(app_icon_module, "ICON_PATH", tmp_path / "нет.svg")
    assert app_icon_module.app_icon().isNull()
