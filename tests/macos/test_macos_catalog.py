import plistlib
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QFileIconProvider

from switcher.ui.catalog import AppEntry
from switcher.ui.macos import catalog
from switcher.ui.macos.catalog import bundle_icon, installed_apps


def bundle(directory, name, **info):
    """Пустая программа: только Contents/Info.plist."""
    path = directory / f"{name}.app"
    (path / "Contents/Resources").mkdir(parents=True)
    (path / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    return path


def names(*dirs):
    return [app.name for app in installed_apps(dirs)]


def test_catalog_reads_plists(tmp_path):
    notes = bundle(tmp_path, "Notes", CFBundleIdentifier="com.example.Notes",
                   CFBundleName="Notes", CFBundleDisplayName="My Notes")
    nested = bundle(tmp_path / "Utilities", "Disk", CFBundleIdentifier="com.example.disk")
    bundle(tmp_path / "a/b", "TooDeep", CFBundleIdentifier="com.example.deep")
    bundle(notes / "Contents", "Helper", CFBundleIdentifier="com.example.helper")
    bundle(tmp_path, "NoId", CFBundleName="NoId")
    bundle(tmp_path, "EmptyId", CFBundleIdentifier=" ")
    bundle(tmp_path, "NumberId", CFBundleIdentifier=5)
    broken = bundle(tmp_path, "Broken", CFBundleIdentifier="com.example.broken")
    (broken / "Contents/Info.plist").write_bytes(b"bplist00\xff\xff<plist>")
    listed = bundle(tmp_path, "List", CFBundleIdentifier="com.example.list")
    (listed / "Contents/Info.plist").write_bytes(plistlib.dumps(["com.example.list"]))
    (tmp_path / "Empty.app").mkdir()
    (tmp_path / "file.app").write_text("не каталог", encoding="utf-8")
    (tmp_path / "readme.txt").write_text("не программа", encoding="utf-8")

    assert installed_apps([tmp_path]) == [
        AppEntry(name="Disk", icon=str(nested), app_class="com.example.disk", terminal=False),
        AppEntry(name="My Notes", icon=str(notes), app_class="com.example.Notes",
                 terminal=False),
    ]


def test_catalog_prefers_russian_name(tmp_path):
    table = bundle(tmp_path, "Calculator", CFBundleIdentifier="c.calc", CFBundleName="Calculator")
    (table / "Contents/Resources/InfoPlist.loctable").write_bytes(plistlib.dumps(
        {"en": {"CFBundleName": "Calculator"}, "ru": {"CFBundleDisplayName": "Калькулятор"}}))
    strings = bundle(tmp_path, "Maps", CFBundleIdentifier="c.maps", CFBundleDisplayName="Maps")
    (strings / "Contents/Resources/ru.lproj").mkdir()
    (strings / "Contents/Resources/ru.lproj/InfoPlist.strings").write_text(
        '/* имя */\n"CFBundleName" = "Карты";\n', encoding="utf-16")
    damaged = bundle(tmp_path, "Zoo", CFBundleIdentifier="c.zoo", CFBundleName="Zoo")
    (damaged / "Contents/Resources/InfoPlist.loctable").write_bytes(b"\x00\xff")
    odd = bundle(tmp_path, "Zzz", CFBundleIdentifier="c.zzz", CFBundleName=7)
    (odd / "Contents/Resources/InfoPlist.loctable").write_bytes(plistlib.dumps({"ru": 1}))

    assert names(tmp_path) == ["Zoo", "Zzz", "Калькулятор", "Карты"]


def test_catalog_name_is_searchable(tmp_path):
    """В именах Apple встречается неразрывный пробел: поиск по «App Store» его не нашёл бы."""
    bundle(tmp_path, "Store", CFBundleIdentifier="c.store", CFBundleName="App\xa0Store")
    assert names(tmp_path) == ["App Store"]


def test_catalog_marks_terminal(tmp_path):
    for app_class in ("com.apple.Terminal", "com.microsoft.VSCode", "org.example.unknown"):
        bundle(tmp_path, app_class, CFBundleIdentifier=app_class)
    assert {app.app_class: app.terminal for app in installed_apps([tmp_path])} == {
        "com.apple.Terminal": True, "com.microsoft.VSCode": False, "org.example.unknown": False}


def test_catalog_collapses_duplicates_and_survives_bad_dirs(tmp_path):
    first, second, closed = tmp_path / "first", tmp_path / "second", tmp_path / "closed"
    bundle(first, "Kitty", CFBundleIdentifier="net.kovidgoyal.kitty")
    bundle(second, "Old Kitty", CFBundleIdentifier="NET.KOVIDGOYAL.KITTY")
    bundle(second, "Other", CFBundleIdentifier="c.other")
    bundle(closed, "Closed", CFBundleIdentifier="c.closed")
    bundle(second / "locked", "Locked", CFBundleIdentifier="c.locked")
    closed.chmod(0)
    (second / "locked").chmod(0)
    try:
        assert names(first, tmp_path / "missing", closed, second) == ["Kitty", "Other"]
    finally:
        closed.chmod(0o700)
        (second / "locked").chmod(0o700)


def test_default_dirs_are_standard(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    seen = []
    monkeypatch.setattr(catalog, "_bundles", lambda directory: seen.append(directory) or [])
    installed_apps()
    assert seen == [Path("/Applications"), Path("/System/Applications"),
                    tmp_path / "Applications"]


@pytest.mark.usefixtures("qapp")
def test_bundle_icon_asks_system_for_bundle(monkeypatch, tmp_path):
    asked = []
    real = QFileIconProvider.icon

    def icon(self, info):
        asked.append(info.filePath())
        return real(self, info)

    monkeypatch.setattr(QFileIconProvider, "icon", icon)
    path = str(bundle(tmp_path, "Notes", CFBundleIdentifier="c.notes"))
    assert not bundle_icon(path).isNull()
    assert asked == [path]
    assert bundle_icon("").isNull()
    assert asked == [path]
