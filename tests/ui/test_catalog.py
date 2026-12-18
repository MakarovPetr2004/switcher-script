from switcher.ui.linux.catalog import AppEntry, entry_for_class, installed_apps


def desktop(directory, name, body):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(body, encoding="utf-8")


def entry(**fields):
    lines = ["[Desktop Entry]", "Type=Application"]
    lines += [f"{key}={value}" for key, value in fields.items()]
    return "\n".join(lines) + "\n"


def test_reads_entries_with_class_name_icon_terminal(tmp_path):
    apps = tmp_path / "apps"
    desktop(apps, "org.kde.konsole.desktop", entry(
        Name="Konsole", **{"Name[ru]": "Консоль"}, Icon="utilities-terminal",
        Categories="Qt;KDE;System;TerminalEmulator;"))
    desktop(apps, "firefox.desktop", entry(
        Name="Firefox", Icon="firefox", StartupWMClass="Navigator", Categories="Network;"))
    result = installed_apps([apps])
    assert sorted(result, key=lambda a: a.app_class) == [
        AppEntry(name="Firefox", icon="firefox", app_class="Navigator", terminal=False),
        AppEntry(name="Консоль", icon="utilities-terminal", app_class="org.kde.konsole",
                 terminal=True),
    ]


def test_skips_hidden_nodisplay_non_application_and_broken(tmp_path):
    apps = tmp_path / "apps"
    desktop(apps, "hidden.desktop", entry(Name="Hidden", Hidden="true"))
    desktop(apps, "nodisplay.desktop", entry(Name="NoDisplay", NoDisplay="true"))
    desktop(apps, "link.desktop", "[Desktop Entry]\nType=Link\nName=Link\nURL=http://x\n")
    desktop(apps, "broken.desktop", "это не ini\n[[[\n")
    desktop(apps, "nogroup.desktop", "Name=Bare\n")
    (apps / "binary.desktop").write_bytes(b"\xff\xfe\x00[Desktop Entry]")
    desktop(apps, "notes.txt", entry(Name="Notes"))
    desktop(apps, "ok.desktop", entry(Name="Ok"))
    assert [a.app_class for a in installed_apps([apps])] == ["ok"]


def test_duplicates_by_class_collapse_and_missing_dirs_ignored(tmp_path):
    first, second = tmp_path / "local", tmp_path / "system"
    desktop(first, "kitty.desktop", entry(Name="Kitty local", Categories="TerminalEmulator;"))
    desktop(second, "kitty.desktop", entry(Name="Kitty system"))
    desktop(second, "other.desktop", entry(Name="Other", StartupWMClass="KITTY"))
    result = installed_apps([first, tmp_path / "missing", second])
    assert result == [AppEntry(name="Kitty local", icon="", app_class="kitty", terminal=True)]


def test_entry_for_class_case_insensitive_and_by_file_name(tmp_path):
    apps = tmp_path / "apps"
    desktop(apps, "firefox.desktop", entry(Name="Firefox", StartupWMClass="Navigator"))
    desktop(apps, "org.telegram.desktop.desktop", entry(Name="Telegram"))
    found = installed_apps([apps])
    assert entry_for_class("navigator", found).name == "Firefox"
    assert entry_for_class("firefox", found).name == "Firefox"
    assert entry_for_class("ORG.TELEGRAM.DESKTOP", found).name == "Telegram"
    assert entry_for_class("unknown", found) is None
    assert entry_for_class("", found) is None


def test_default_dirs_are_standard(monkeypatch, tmp_path):
    import switcher.ui.linux.catalog as catalog

    monkeypatch.setenv("HOME", str(tmp_path))
    seen = []
    monkeypatch.setattr(catalog, "_read_dir", lambda d: seen.append(d) or [])
    catalog.installed_apps()
    assert seen == [
        tmp_path / ".local/share/applications",
        tmp_path / ".local/share/flatpak/exports/share/applications",
        catalog.Path("/var/lib/flatpak/exports/share/applications"),
        catalog.Path("/usr/share/applications"),
    ]
