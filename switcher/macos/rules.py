"""Встроенные правила программ macOS. Классы — bundle ID; рядом с каждым, откуда он взят."""

from switcher.core.rules import BuiltinRules, Mode

# Ключи в нижнем регистре, как в core.rules.
MACOS_RULES = BuiltinRules(
    apps={
        "com.apple.terminal": Mode.TERMINAL,  # mdls Terminal.app
        "com.googlecode.iterm2": Mode.TERMINAL,  # Info.plist в архиве с iterm2.com
        "com.mitchellh.ghostty": Mode.TERMINAL,  # ghostty: src/build_config.zig
        "net.kovidgoyal.kitty": Mode.TERMINAL,  # kitty: setup.py
        "com.github.wez.wezterm": Mode.TERMINAL,  # wezterm: assets/macos/WezTerm.app
        "org.alacritty": Mode.TERMINAL,  # alacritty: extra/osx/Alacritty.app
        "dev.warp.warp-stable": Mode.TERMINAL,  # docs.warp.dev, удаление программы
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
)
