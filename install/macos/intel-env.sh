#!/bin/bash
# Готовит окружение для сборки MSwitcher под Intel на Mac с процессором Apple.
#
#   install/macos/intel-env.sh    один раз и после каждого изменения зависимостей
#
# Python и библиотеки для Intel лежат отдельно, обычное окружение poetry не меняется:
#   ~/Library/Caches/mswitcher-build/intel/python   переносимый Python
#   ~/Library/Caches/mswitcher-build/intel/venvs    окружение poetry, его берёт build.sh --intel
set -euo pipefail

readonly PY_VERSION="3.13.18"
readonly PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-apple-darwin-install_only.tar.gz"
readonly PY_SHA256="7acd7e68e2acfc14a3ef90b9b542083a098cd2a34372827cc3169482b7516391"

ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
cd "$ROOT"
readonly ROOT
readonly HOME_DIR="$HOME/Library/Caches/mswitcher-build/intel"
readonly PYTHON="$HOME_DIR/python/bin/python3.13"

fail() {
    printf 'intel-env.sh: %s\n' "$*" >&2
    exit 1
}

[[ $# -eq 0 ]] || fail "аргументов нет"
arch -x86_64 /usr/bin/true 2>/dev/null || fail "программы для Intel здесь не запускаются. Установите Rosetta:
  softwareupdate --install-rosetta"
command -v poetry >/dev/null || fail "не найден poetry"

# --- Python: версия и контрольная сумма закреплены.

describe() { "$1" -c 'import platform; print(platform.python_version(), platform.machine())'; }

if [[ "$(describe "$PYTHON" 2>/dev/null || true)" != "$PY_VERSION x86_64" ]]; then
    mkdir -p "$HOME_DIR"
    tmp="$(mktemp -d "$HOME_DIR/download.XXXXXX")"
    trap 'rm -rf "$tmp"' EXIT
    echo "Скачиваю Python $PY_VERSION для Intel."
    curl -fL -o "$tmp/python.tar.gz" "$PY_URL" || fail "не удалось скачать Python"
    [[ "$(shasum -a 256 "$tmp/python.tar.gz" | awk '{ print $1 }')" == "$PY_SHA256" ]] \
        || fail "у скачанного Python не та контрольная сумма. Запустите ещё раз"
    tar -xzf "$tmp/python.tar.gz" -C "$tmp" || fail "не распакован Python"
    rm -rf "$HOME_DIR/python"
    mv "$tmp/python" "$HOME_DIR/python"
fi

# --- Зависимости те же, что у обычной сборки: из poetry.lock.

export POETRY_VIRTUALENVS_PATH="$HOME_DIR/venvs"
export POETRY_VIRTUALENVS_IN_PROJECT=false
processor() { poetry run python -c 'import platform; print(platform.machine())'; }

# env use оставит окружение с обычным Python, если версия совпала: такое убираем сами
if [[ -n "$(poetry env list 2>/dev/null)" && "$(processor 2>/dev/null || true)" != x86_64 ]]; then
    poetry env remove --all || fail "не удалено окружение не для Intel"
fi
poetry env use "$PYTHON" || fail "poetry не принял Python для Intel"
poetry install --no-interaction || fail "не установлены зависимости"
ready="$(processor)" || fail "не запускается Python из окружения"
[[ "$ready" == x86_64 ]] || fail "окружение не для Intel: $ready"

echo "Готово. Сборка: install/macos/build.sh --intel"
