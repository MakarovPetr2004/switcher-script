#!/bin/bash
# Готовит к раздаче два архива: программу и её исходники (по GPL v3 они идут вместе).
#
#   install/macos/package.sh   → dist/MSwitcher-<версия>.zip и dist/MSwitcher-<версия>-src.zip
#
# Приложение берётся готовым из dist/: сначала build.sh, сразу после него package.sh. Иначе
# в архив исходников попадёт не тот код, из которого собрана программа.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
cd "$ROOT"
readonly ROOT
readonly APP="$ROOT/dist/MSwitcher.app"

fail() {
    printf 'package.sh: %s\n' "$*" >&2
    exit 1
}

[[ $# -eq 0 ]] || fail "аргументов нет"

version="$(sed -n 's/^__version__ = "\([0-9][0-9.]*\)"$/\1/p' switcher/__init__.py)"
[[ -n "$version" ]] || fail "не найдена версия в switcher/__init__.py"
readonly APP_ZIP="$ROOT/dist/MSwitcher-$version.zip"
readonly SOURCE_ZIP="$ROOT/dist/MSwitcher-$version-src.zip"

# Прежние архивы не должны сойти за новые, если эти не удадутся.
rm -f "$APP_ZIP" "$SOURCE_ZIP"

# --- Исходники: в архив идёт последний коммит, поэтому правок вне его быть не должно.
# --- Неотслеживаемые файлы в него не попадают и не мешают.

changes="$(git status --porcelain --untracked-files=no)" || fail "это не репозиторий git"
[[ -z "$changes" ]] || fail "есть незакоммиченные правки, в архив исходников они не попадут:
$changes"

# --- Приложение: подписано сертификатом и той же версии.

[[ -d "$APP" ]] || fail "нет dist/MSwitcher.app. Сначала соберите его: install/macos/build.sh"
codesign --verify --deep --strict "$APP" || fail "приложение не подписано или подпись нарушена"
signature="$(codesign --display --verbose=4 "$APP" 2>&1)" || fail "не удалось прочитать подпись"
if grep -qx "Signature=adhoc" <<<"$signature"; then
    fail "подпись временная (build.sh --adhoc): после обновления разрешения слетят.
Соберите приложение с сертификатом: install/macos/build.sh"
fi
app_version="$(plutil -extract CFBundleShortVersionString raw "$APP/Contents/Info.plist")" \
    || fail "не удалось прочитать версию приложения"
[[ "$app_version" == "$version" ]] \
    || fail "приложение версии $app_version, а исходники — $version. Соберите его заново"

# --- Архивы: на своё место встают вместе, когда готовы оба.

tmp="$(mktemp -d "$ROOT/dist/package.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
# ditto, а не zip: сохраняет ссылки и права внутри .app, без них подпись не сойдётся
ditto -c -k --sequesterRsrc --keepParent "$APP" "$tmp/app.zip" || fail "не создан архив программы"
git archive --format=zip --prefix="MSwitcher-$version/" --output="$tmp/source.zip" HEAD \
    || fail "не создан архив исходников"
mv "$tmp/app.zip" "$APP_ZIP"
mv "$tmp/source.zip" "$SOURCE_ZIP"

echo "Готово, отдавайте оба файла вместе:"
echo "  $APP_ZIP"
echo "  $SOURCE_ZIP"
