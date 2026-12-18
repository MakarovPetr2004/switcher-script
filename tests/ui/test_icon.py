import pytest

pytest.importorskip("PyQt6")

from switcher.ui.icon import render_icon  # noqa: E402


def _image(icon, size=22):
    pixmap = icon.pixmap(size, size)
    assert not pixmap.isNull()
    return pixmap.toImage()


def test_sizes_present(qapp):
    icon = render_icon("us", active=True, available=True)
    sizes = {(s.width(), s.height()) for s in icon.availableSizes()}
    assert {(22, 22), (44, 44)} <= sizes


def test_active_and_inactive_differ(qapp):
    assert _image(render_icon("ru", True, True)) != _image(render_icon("ru", False, True))


def test_layout_changes_picture(qapp):
    assert _image(render_icon("ru", True, True)) != _image(render_icon("us", True, True))
    assert _image(render_icon("", True, True)) != _image(render_icon("us", True, True))


def test_unavailable_is_marked(qapp):
    assert _image(render_icon("us", False, False)) != _image(render_icon("us", False, True))


def test_active_icon_uses_accent(qapp):
    assert _image(render_icon("us", True, True)).pixelColor(2, 11).name() == "#7c5cff"
