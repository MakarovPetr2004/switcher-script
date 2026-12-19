#!/bin/bash
# Собирает и подписывает dist/MSwitcher.app.
#
#   install/macos/build.sh           подпись сертификатом «MSwitcher Signing» (make-cert.sh)
#   install/macos/build.sh --adhoc   подпись без сертификата, только проверить сборку:
#                                    разрешения macOS после каждой такой сборки слетают
#
# Приложение появляется в dist/ последним шагом, когда подпись уже проверена.
set -euo pipefail

readonly CERT_NAME="MSwitcher Signing"
readonly BUNDLE_ID="net.local.mswitcher"
readonly LOWEST_MACOS="13.0"   # раньше нет SMAppService
readonly HIGHEST_MACOS="14.0"  # выше нельзя: приложение не запустится у друзей

ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
cd "$ROOT"
readonly ROOT
readonly WORK="$ROOT/build/macos"
readonly APP="$WORK/stage/MSwitcher.app"
readonly RESULT="$ROOT/dist/MSwitcher.app"

fail() {
    printf 'build.sh: %s\n' "$*" >&2
    exit 1
}

adhoc=false
case "$#:${1:-}" in
    0:) ;;
    1:--adhoc) adhoc=true ;;
    *) fail "неизвестные аргументы. Использование: build.sh [--adhoc]" ;;
esac

# Прежняя сборка не должна сойти за новую, если эта не удастся.
rm -rf "$RESULT" "$WORK"

# --- Python: переносимая сборка. Библиотеки Homebrew требуют той macOS, на которой собраны.

command -v poetry >/dev/null || fail "не найден poetry"
python_info="$(poetry run python -c '
import platform, sys, sysconfig
print("%d.%d" % sys.version_info[:2], platform.machine(),
      sysconfig.get_config_var("PYTHONFRAMEWORK") or "-", sys.base_prefix)')" \
    || fail "не запускается Python из poetry: выполните poetry install"
read -r py_version py_arch py_framework py_prefix <<<"$python_info"
py_ok=true
[[ "$py_version" == 3.13 && "$py_arch" == arm64 && "$py_framework" == - ]] || py_ok=false
case "$py_prefix" in
    */Cellar/* | /opt/homebrew/* | /usr/local/*) py_ok=false ;;
esac
if ! $py_ok; then
    fail "для сборки нужен переносимый Python 3.13 (arm64), а сейчас $py_version $py_arch из
  $py_prefix
Выполните:
  poetry python install 3.13
  poetry env use 3.13
  poetry install"
fi

# --- Сертификат: до сборки, чтобы не ждать её зря.

identity="-"
if ! $adhoc; then
    # без -v: сертификат свой, система ему не доверяет, и среди «valid» его нет
    identities="$(security find-identity -p codesigning \
        | awk -v name="\"$CERT_NAME\"" 'index($0, name) { print $2 }' | sort -u)"
    case "$(grep -c . <<<"$identities" || true)" in
        0) fail "нет сертификата «${CERT_NAME}». Создайте его один раз: install/macos/make-cert.sh
(проверить сборку без сертификата: build.sh --adhoc)" ;;
        1) identity="$identities" ;;
        *) fail "сертификатов «${CERT_NAME}» несколько, непонятно, каким подписывать.
Оставьте один в программе «Связка ключей»." ;;
    esac
fi

# --- Значок из SVG.

mkdir -p "$WORK/MSwitcher.iconset"
QT_QPA_PLATFORM=offscreen poetry run python - \
    "$ROOT/switcher/ui/assets/mswitcher.svg" "$WORK/MSwitcher.iconset" <<'PY'
import sys

from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

source, folder = sys.argv[1:]
app = QGuiApplication(sys.argv[:1])
svg = QSvgRenderer(source)
if not svg.isValid():
    sys.exit("не читается " + source)
for points in (16, 32, 128, 256, 512):
    for scale, suffix in ((1, ""), (2, "@2x")):
        image = QImage(points * scale, points * scale, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        svg.render(painter)
        painter.end()
        if not image.save(f"{folder}/icon_{points}x{points}{suffix}.png"):
            sys.exit("не записан значок")
PY
iconutil -c icns "$WORK/MSwitcher.iconset" -o "$WORK/MSwitcher.icns"

# --- Сборка. Кэш свой: в общем лежат библиотеки других сборок.

PYINSTALLER_CONFIG_DIR="$WORK/cache" poetry run python -m PyInstaller \
    --noconfirm --clean --log-level WARN \
    --workpath "$WORK/work" --distpath "$WORK/stage" "$ROOT/install/macos/MSwitcher.spec"
[[ -d "$APP" ]] || fail "PyInstaller не создал приложение"
xattr -cr "$APP"  # посторонние атрибуты мешают подписи

find "$APP" -type f -print0 | while IFS= read -r -d '' path; do
    case "$(file -b "$path")" in Mach-O*) printf '%s\n' "$path" ;; esac
done > "$WORK/binaries.txt"
[[ -s "$WORK/binaries.txt" ]] || fail "в приложении нет исполняемых файлов"

# --- Минимальная macOS: самая новая из тех, что требуют файлы внутри.

highest() { sort -t. -k1,1n -k2,2n -k3,3n | tail -n 1; }

min_macos="$LOWEST_MACOS"
while IFS= read -r path; do
    [[ "$(lipo -archs "$path")" == arm64 ]] || fail "не только arm64: $path"
    needs="$(vtool -show-build "$path" | awk '
        $1 == "minos" { print $2 }
        $2 == "LC_VERSION_MIN_MACOSX" { old = 1 }
        old && $1 == "version" { print $2; old = 0 }')"
    [[ -n "$needs" ]] || fail "неизвестно, какой macOS требует $path"
    if [[ "$(printf '%s\n' "$needs" "$HIGHEST_MACOS" | highest)" != "$HIGHEST_MACOS" ]]; then
        fail "нужна macOS $needs, а допустима не выше $HIGHEST_MACOS: $path"
    fi
    min_macos="$(printf '%s\n' "$needs" "$min_macos" | highest)"
done < "$WORK/binaries.txt"
plutil -replace LSMinimumSystemVersion -string "$min_macos" "$APP/Contents/Info.plist"
echo "Минимальная macOS: $min_macos"

# --- Подпись: изнутри наружу, само приложение последним.

sign() {
    local output
    output="$(codesign --force --sign "$identity" --options runtime --timestamp=none "$@" 2>&1)" \
        || fail "не подписано: $output"
}

if ! $adhoc; then
    echo "Подписываю. Если появится окно «codesign хочет подписать с помощью ключа…»:"
    echo "введите пароль от Mac и нажмите «Разрешать всегда» — больше оно не появится."
fi
while IFS= read -r path; do
    case "$path" in
        *.framework/* | "$APP/Contents/MacOS/MSwitcher") ;;  # подпишутся вместе с каталогом
        *) sign "$path" ;;
    esac
done < "$WORK/binaries.txt"
find "$APP" -depth -type d -name '*.framework' -print > "$WORK/frameworks.txt"
while IFS= read -r path; do
    sign "$path"
done < "$WORK/frameworks.txt"
sign --entitlements "$ROOT/install/macos/entitlements.plist" "$APP"

# --- Проверка: подпись цела, она наша и с Hardened Runtime.

codesign --verify --deep --strict "$APP" || fail "подпись не прошла проверку"
signature="$(codesign --display --verbose=4 "$APP" 2>&1)"
grep -qx "Identifier=$BUNDLE_ID" <<<"$signature" || fail "в подписи не тот идентификатор"
grep -q "flags=.*runtime" <<<"$signature" || fail "Hardened Runtime не включён"
if ! $adhoc; then
    codesign --display --extract-certificates="$WORK/cert" "$APP" 2>/dev/null
    signed_by="$(shasum -a 1 "$WORK/cert0" | awk '{ print toupper($1) }')"
    [[ "$signed_by" == "$identity" ]] || fail "подписано другим сертификатом"
fi

mkdir -p "$ROOT/dist"
mv "$APP" "$RESULT"
version="$(plutil -extract CFBundleShortVersionString raw "$RESULT/Contents/Info.plist")"
if $adhoc; then
    echo "Готово: $RESULT, версия $version. Подпись временная: устанавливать эту сборку не стоит."
else
    echo "Готово: $RESULT, версия $version, подписано «${CERT_NAME}»."
fi
