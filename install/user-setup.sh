#!/usr/bin/env bash
# Пользовательская часть установки: скрипт KWin и сочетание Ctrl+Pause.
# Запускать БЕЗ sudo, после root-части (sudo -A make -C install install).
# Повторный запуск безопасен. `--uninstall` — откатить всё обратно.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$HERE")"
SCRIPT_ID="switcher-activewindow"
SCRIPT_DIR="$REPO/kwin/$SCRIPT_ID"
DESKTOP="net.local.switcher-toggle.desktop"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
SHORTCUT="Ctrl+Pause"

if [[ $EUID -eq 0 ]]; then
    echo "user-setup.sh: запускать от своего пользователя, без sudo" >&2
    exit 1
fi

reload_kwin() {
    qdbus6 org.kde.KWin /KWin reconfigure >/dev/null
}

install_all() {
    if kpackagetool6 --type=KWin/Script --show "$SCRIPT_ID" >/dev/null 2>&1; then
        kpackagetool6 --type=KWin/Script --upgrade "$SCRIPT_DIR"
    else
        kpackagetool6 --type=KWin/Script --install "$SCRIPT_DIR"
    fi
    kwriteconfig6 --file kwinrc --group Plugins --key "${SCRIPT_ID}Enabled" true
    reload_kwin

    mkdir -p "$APPS"
    install -m 644 "$HERE/$DESKTOP" "$APPS/$DESKTOP"
    # Так же, как хранится привязка Pause у net.local.switcher-convert.desktop.
    kwriteconfig6 --file kglobalshortcutsrc --group services --group "$DESKTOP" \
        --key _launch "$SHORTCUT"

    echo "Готово: скрипт KWin $SCRIPT_ID включён, $SHORTCUT → вкл/выкл автопереключение."
    echo "Если $SHORTCUT не срабатывает — перезайти в сессию."
}

uninstall_all() {
    if kpackagetool6 --type=KWin/Script --show "$SCRIPT_ID" >/dev/null 2>&1; then
        kpackagetool6 --type=KWin/Script --remove "$SCRIPT_ID"
    fi
    kwriteconfig6 --file kwinrc --group Plugins --key "${SCRIPT_ID}Enabled" --delete
    reload_kwin

    rm -f "$APPS/$DESKTOP"
    kwriteconfig6 --file kglobalshortcutsrc --group services --group "$DESKTOP" \
        --key _launch --delete

    echo "Удалено: скрипт KWin $SCRIPT_ID и привязка $SHORTCUT."
}

case "${1:-}" in
    "") install_all ;;
    --uninstall) uninstall_all ;;
    *) echo "использование: $0 [--uninstall]" >&2; exit 2 ;;
esac
