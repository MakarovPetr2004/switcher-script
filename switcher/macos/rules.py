"""Встроенные правила программ macOS. Классы — bundle ID; рядом с каждым, откуда он взят."""

from switcher.core.rules import BuiltinRules, Mode

# Ключи в нижнем регистре, как в core.rules.

# Терминалы: слова исправляются, как везде, а выделенный текст не трогаем. Добавленный
# в «Исключения» терминал получает режим terminal.
TERMINALS = frozenset({
    "com.apple.terminal",  # mdls Terminal.app
    "com.googlecode.iterm2",  # Info.plist в архиве с iterm2.com
    "com.mitchellh.ghostty",  # ghostty: src/build_config.zig
    "net.kovidgoyal.kitty",  # kitty: setup.py
    "com.github.wez.wezterm",  # wezterm: assets/macos/WezTerm.app
    "org.alacritty",  # alacritty: extra/osx/Alacritty.app
    "dev.warp.warp-stable",  # docs.warp.dev, удаление программы
})

MACOS_RULES = BuiltinRules(
    apps={
        "com.apple.dt.xcode": Mode.MANUAL,  # macOS: CoreTypes.bundle, Exceptions.plist
        "com.microsoft.vscode": Mode.MANUAL,  # Info.plist в архиве с code.visualstudio.com
        "com.todesktop.230313mzl4w4u92": Mode.MANUAL,  # Cursor: cursor.com/docs, MDM
        "dev.zed.zed": Mode.MANUAL,  # zed: crates/zed/Cargo.toml
        "com.google.android.studio": Mode.MANUAL,  # Homebrew cask android-studio
        "com.sublimetext.4": Mode.MANUAL,  # Homebrew cask sublime-text
        "com.sublimetext.3": Mode.MANUAL,  # Homebrew cask sublime-text
        "com.valvesoftware.steam": Mode.OFF,  # Info.plist в steam.dmg
        # пароли
        "com.1password.1password": Mode.OFF,  # Info.plist в архиве с 1password.com
        "com.bitwarden.desktop": Mode.OFF,  # bitwarden: apps/desktop/electron-builder.json
        "org.keepassxc.keepassxc": Mode.OFF,  # keepassxc: src/CMakeLists.txt
        "com.apple.passwords": Mode.OFF,  # mdls Passwords.app
        "com.apple.keychainaccess": Mode.OFF,  # mdls Keychain Access.app
        "com.apple.securityagent": Mode.OFF,  # Info.plist SecurityAgent.bundle
    },
    prefixes={
        "com.jetbrains.": Mode.MANUAL,  # intellij-community: bundleIdentifier в *Properties.kt
    },
    no_selection=TERMINALS,
)


def copy_takes_line(app_class: str) -> bool:
    """Редактор кода: без выделения Cmd+C копирует там всю строку. Режим, который для него
    выбрал человек, этого не меняет, поэтому смотрим только на встроенные правила."""
    name = app_class.lower()
    return MACOS_RULES.apps.get(name) is Mode.MANUAL or any(
        name.startswith(prefix) for prefix, mode in MACOS_RULES.prefixes.items()
        if mode is Mode.MANUAL)
