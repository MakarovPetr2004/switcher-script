#!/bin/bash
# Один раз создаёт сертификат «MSwitcher Signing», которым build.sh подписывает приложение.
#
# macOS помнит выданные разрешения по подписи. Пока сертификат один и тот же, после обновления
# MSwitcher их не надо выдавать заново. Потеряете ключ — придётся. Поэтому скрипт делает две
# вещи: кладёт сертификат в связку «Вход» и сохраняет его копию .p12 под вашим паролем.
#
# Вернуть сертификат из копии (новый Mac): откройте .p12 двойным щелчком, связка «Вход».
set -euo pipefail
umask 077

readonly NAME="MSwitcher Signing"
readonly DAYS=3650
# Системный LibreSSL, а не openssl из Homebrew: новый OpenSSL шифрует .p12 способом (AES и
# SHA-256), который связка ключей может не принять. Ниже явно задан старый: 3DES и SHA-1.
# Он слабее, поэтому пароль копии нужен длинный, а саму копию не стоит выкладывать в сеть.
readonly OPENSSL=/usr/bin/openssl

fail() {
    printf 'make-cert.sh: %s\n' "$*" >&2
    exit 1
}

[[ $# -eq 0 ]] || fail "аргументов нет: скрипт всё спросит сам"
[[ -t 0 ]] || fail "запустите скрипт в Терминале: он спрашивает пароль"
ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
readonly ROOT

# без -v: система не доверяет своему сертификату, и среди «valid» его нет
existing="$(security find-identity -p codesigning)" || fail "не удалось прочитать связку ключей"
if grep -qF "\"$NAME\"" <<<"$existing" \
    || security find-certificate -c "$NAME" >/dev/null 2>&1; then
    fail "сертификат «${NAME}» уже есть, новый не нужен.
С новым сертификатом все разрешения пришлось бы выдать заново."
fi

# --- Куда положить копию

default_copy="$HOME/MSwitcher-Signing.p12"
echo "«Документы» и «Рабочий стол» могут синхронизироваться с iCloud: ключ подписи туда лучше"
echo "не класть. Домашняя папка с iCloud не синхронизируется."
echo "Куда сохранить резервную копию сертификата? Enter — $default_copy"
read -r -p "Файл: " copy
copy="${copy:-$default_copy}"
case "$copy" in
    "~/"*) copy="$HOME/${copy#\~/}" ;;
esac
[[ "$copy" == *.p12 ]] || fail "имя файла должно заканчиваться на .p12"
folder="$(cd "$(dirname "$copy")" 2>/dev/null && pwd -P)" || fail "нет каталога $(dirname "$copy")"
copy="$folder/$(basename "$copy")"
case "$folder/" in
    "$ROOT"/*) fail "это каталог репозитория: ключ в нём хранить нельзя" ;;
esac
if git -C "$folder" rev-parse --git-dir >/dev/null 2>&1; then
    fail "$folder — внутри git-репозитория: ключ в нём хранить нельзя"
fi
[[ ! -e "$copy" ]] || fail "файл $copy уже есть"

# --- Пароль копии

echo "Придумайте пароль для копии: не короче 12 знаков, латинские буквы, цифры и знаки."
echo "Это не пароль от Mac. Запишите его: без него копия бесполезна."
IFS= read -r -s -p "Пароль: " password
echo
IFS= read -r -s -p "Ещё раз: " again
echo
[[ "$password" == "$again" ]] || fail "пароли не совпали"
[[ ${#password} -ge 12 ]] || fail "пароль короче 12 знаков"
if LC_ALL=C grep -q '[^ -~]' < <(printf '%s' "$password"); then
    # openssl и связка ключей записывают такие символы по-разному
    fail "в пароле есть не латинские символы: проверьте раскладку"
fi

# --- Ключ и сертификат. Пароль идёт через канал: в списке процессов его не видно, а ключ
# --- ложится на диск сразу зашифрованным.

tmp="$(mktemp -d "${TMPDIR:-/tmp}/mswitcher-cert.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
trap 'exit 130' INT TERM HUP
chmod 700 "$tmp"

cat > "$tmp/cert.conf" <<CONF
[req]
prompt = no
distinguished_name = name
x509_extensions = extensions
[name]
CN = $NAME
[extensions]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
CONF

"$OPENSSL" req -new -x509 -newkey rsa:2048 -sha256 -days "$DAYS" -config "$tmp/cert.conf" \
    -keyout "$tmp/key.pem" -out "$tmp/cert.pem" -passout fd:3 \
    3< <(printf '%s\n' "$password") 2>/dev/null || fail "не удалось создать сертификат"
"$OPENSSL" pkcs12 -export -name "$NAME" -inkey "$tmp/key.pem" -in "$tmp/cert.pem" \
    -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1 \
    -out "$tmp/copy.p12" -passin fd:3 -passout fd:4 \
    3< <(printf '%s\n' "$password") 4< <(printf '%s\n' "$password") \
    || fail "не удалось создать файл .p12"
password="" again=""
cp -n "$tmp/copy.p12" "$copy" || fail "не удалось записать $copy"

# --- Связка «Вход». codesign получает доступ к ключу сразу (-T), остальные программы — нет.

keychain="$(security login-keychain | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//')"
echo
echo "Сейчас macOS откроет окно и спросит пароль файла .p12 — тот, что вы только что придумали."
if ! security import "$copy" -k "$keychain" -f pkcs12 -T /usr/bin/codesign; then
    rm -f "$copy"
    fail "сертификат не добавлен в связку, копия удалена. Запустите скрипт ещё раз."
fi
security find-identity -p codesigning "$keychain" | grep -qF "\"$NAME\"" \
    || fail "сертификат добавлен, но система не видит его среди сертификатов подписи.
Копия: $copy"

echo
echo "Последний шаг: разрешить codesign пользоваться ключом без вопросов."
echo "Теперь нужен пароль от Mac (связки «Вход»). При вводе он не показывается."
if ! security set-key-partition-list -S apple-tool:,apple: -s -t private -l "$NAME" \
    "$keychain" >/dev/null; then
    echo "Не получилось, но это не страшно: при первой сборке macOS покажет окно"
    echo "«codesign хочет подписать с помощью ключа…». Введите пароль от Mac и нажмите"
    echo "«Разрешать всегда» — больше оно не появится."
fi

echo
echo "Готово: сертификат «${NAME}» в связке «Вход», действует 10 лет."
echo "Копия: $copy"
echo "Сохраните её и пароль там, где они переживут потерю этого Mac."
echo "Дальше: install/macos/build.sh"
