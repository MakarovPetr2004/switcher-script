#!/usr/bin/env bash
# Пользовательская часть установки: скрипт KWin, трей, обычный Caps Lock, уборка Pause.
# Запускать БЕЗ sudo, после root-части (sudo -A make -C install install).
# Повторный запуск безопасен. `--uninstall` — откатить (кроме Pause: см. README).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$HERE")"
SCRIPT_ID="switcher-activewindow"
SCRIPT_DIR="$REPO/kwin/$SCRIPT_ID"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
APPS="$DATA_HOME/applications"
DATA="$DATA_HOME/switcher"
BACKUP="$DATA/backup"

TRAY_ID="net.local.switcher-tray"
TRAY_DESKTOP="$TRAY_ID.desktop"
TRAY_PYTHON="/usr/bin/python3"
TRAY_SCRIPT="/usr/local/lib/switcher/switcher_tray.py"
# Командная строка трея целиком (как Exec в .desktop): pgrep/pkill -f не задевают
# less/редактор с тем же путём. Точки экранированы для регулярки pgrep.
TRAY_PATTERN="^${TRAY_PYTHON//./\\.} -I ${TRAY_SCRIPT//./\\.}\$"
AUTOSTART="$CONFIG_HOME/autostart"
# Иконка приложения: один источник в пакете, в теме пользователя — имя mswitcher (Icon= в .desktop).
ICON_SRC="$REPO/switcher/ui/assets/mswitcher.svg"
ICON_DST="$DATA_HOME/icons/hicolor/scalable/apps/mswitcher.svg"

CONVERT_DESKTOP="net.local.switcher-convert.desktop"
TOGGLE_DESKTOP="net.local.switcher-toggle.desktop"
# Старая привязка Pause (convert) и Ctrl+Pause (toggle): файлы и сочетания убираются.
OLD_FILES=(
    "$APPS/$CONVERT_DESKTOP"
    "$APPS/switcher-convert.desktop"
    "$HOME/.local/bin/switcher-convert"
)
OLD_SHORTCUTS=("$CONVERT_DESKTOP" "$TOGGLE_DESKTOP")

CAPS_OPTION="grp:caps_toggle"

if [[ $EUID -eq 0 ]]; then
    echo "user-setup.sh: запускать от своего пользователя, без sudo" >&2
    exit 1
fi

reload_kwin() {
    timeout 2 qdbus6 org.kde.KWin /KWin reconfigure >/dev/null || true
}

# --- KWin-скрипт ---

install_kwin_script() {
    if kpackagetool6 --type=KWin/Script --show "$SCRIPT_ID" >/dev/null 2>&1; then
        kpackagetool6 --type=KWin/Script --upgrade "$SCRIPT_DIR"
    else
        kpackagetool6 --type=KWin/Script --install "$SCRIPT_DIR"
    fi
    kwriteconfig6 --file kwinrc --group Plugins --key "${SCRIPT_ID}Enabled" true
    reload_kwin
}

remove_kwin_script() {
    if kpackagetool6 --type=KWin/Script --show "$SCRIPT_ID" >/dev/null 2>&1; then
        kpackagetool6 --type=KWin/Script --remove "$SCRIPT_ID"
    fi
    kwriteconfig6 --file kwinrc --group Plugins --key "${SCRIPT_ID}Enabled" --delete
    reload_kwin
}

# --- Pause / Ctrl+Pause ---

# Бэкап никогда не перезаписывается: повторный запуск (файлы уже удалены, сочетаний уже
# нет) не должен затереть первую копию пустотой.
backup_pause() {
    [[ -d "$DATA" ]] || install -d -m 700 "$DATA"
    install -d -m 700 "$BACKUP"
    local src dst id value
    for src in "${OLD_FILES[@]}"; do
        dst="$BACKUP/$(basename "$src")"
        if [[ -e "$src" || -L "$src" ]] && [[ ! -e "$dst" && ! -L "$dst" ]]; then
            cp -a -- "$src" "$dst"
        fi
    done
    for id in "${OLD_SHORTCUTS[@]}"; do
        value="$(kreadconfig6 --file kglobalshortcutsrc --group services --group "$id" \
            --key _launch)"
        [[ -n "$value" ]] || continue
        # Строка «id=сочетание»; уже сохранённая строка для id не меняется.
        if ! awk -F= -v id="$id" '$1 == id { found = 1 } END { exit !found }' \
                "$BACKUP/shortcuts.txt" 2>/dev/null; then
            printf '%s=%s\n' "$id" "$value" >>"$BACKUP/shortcuts.txt"
            chmod 600 "$BACKUP/shortcuts.txt"
        fi
    done
}

remove_pause() {
    local id
    rm -f -- "${OLD_FILES[@]}" "$APPS/$TOGGLE_DESKTOP"
    for id in "${OLD_SHORTCUTS[@]}"; do
        kwriteconfig6 --file kglobalshortcutsrc --group services --group "$id" \
            --key _launch --delete
    done
}

# --- Caps Lock (kxkbrc) ---

# $1: remove|add. Остальные опции и их порядок сохраняет kxkb_options.py.
edit_caps_option() {
    local old new
    old="$(kreadconfig6 --file kxkbrc --group Layout --key Options)"
    new="$(/usr/bin/python3 -I "$HERE/kxkb_options.py" "$1" "$CAPS_OPTION" "$old")"
    if [[ "$new" != "$old" ]]; then
        # --notify: KWin 6.8 перечитывает kxkbrc по уведомлению KConfig, сигнал
        # reloadConfig он игнорирует (без уведомления Caps Lock до перезахода прежний)
        kwriteconfig6 --file kxkbrc --group Layout --key Options --notify "$new"
        timeout 2 dbus-send --session --type=signal /Layouts \
            org.kde.keyboard.reloadConfig || true
    fi
    if [[ "$1" == remove ]]; then
        echo "Если Caps Lock всё ещё переключает раскладку — перезайдите в сессию."
    else
        echo "Если Caps Lock не переключает раскладку — перезайдите в сессию."
    fi
}

# --- трей ---

tray_running() {
    pgrep -u "$EUID" -f "$TRAY_PATTERN" >/dev/null
}

# Завершить трей и дождаться выхода (не дольше 2 с). Код 1 — ещё работает.
kill_tray() {
    local i
    pkill -u "$EUID" -f "$TRAY_PATTERN" || true
    for ((i = 0; i < 20; i++)); do
        tray_running || return 0
        sleep 0.1
    done
    return 1
}

start_tray() {
    install -d "$AUTOSTART"
    install -m 644 "$HERE/$TRAY_DESKTOP" "$AUTOSTART/$TRAY_DESKTOP"
    if [[ ! -f "$TRAY_SCRIPT" ]]; then
        echo "Нет $TRAY_SCRIPT: сначала root-часть (make install)." >&2
        return 0
    fi
    # Запущенный трей работает на старом коде до перезахода — перезапустить на новом.
    if tray_running && ! kill_tray; then
        echo "Старый трей не завершился за 2 с: новый не запущен, перезайдите в сессию." >&2
        return 0
    fi
    setsid -f "$TRAY_PYTHON" -I "$TRAY_SCRIPT" </dev/null >/dev/null 2>&1
}

install_icon() {
    install -D -m 644 "$ICON_SRC" "$ICON_DST"
}

remove_icon() {
    rm -f -- "$ICON_DST"
}

stop_tray() {
    rm -f -- "$AUTOSTART/$TRAY_DESKTOP"
    kill_tray || echo "Трей не завершился за 2 с — завершится при выходе из сессии." >&2
}

install_all() {
    install_kwin_script
    backup_pause
    remove_pause
    edit_caps_option remove
    install_icon
    start_tray

    echo "Готово: скрипт KWin $SCRIPT_ID включён, трей MSwitcher в автозапуске и (пере)запущен."
    echo "Pause и Ctrl+Pause убраны (бэкап: $BACKUP), Caps Lock — обычный."
}

uninstall_all() {
    stop_tray
    remove_icon
    edit_caps_option add
    remove_kwin_script
    # Остатки старой установки, если install_all не запускался; Pause не восстанавливаем.
    rm -f -- "$APPS/$TOGGLE_DESKTOP"
    kwriteconfig6 --file kglobalshortcutsrc --group services --group "$TOGGLE_DESKTOP" \
        --key _launch --delete

    echo "Удалено: трей из автозапуска, скрипт KWin $SCRIPT_ID; Caps Lock снова"
    echo "переключает раскладку. Pause не восстановлен — бэкап остался в $BACKUP."
}

case "${1:-}" in
    "") install_all ;;
    --uninstall) uninstall_all ;;
    *) echo "использование: $0 [--uninstall]" >&2; exit 2 ;;
esac
