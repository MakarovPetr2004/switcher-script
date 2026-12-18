#!/usr/bin/env python3
"""Конвертер раскладки клавиатуры QWERTY <-> ЙЦУКЕН."""

import os
import re
import sys


def _build_mappings() -> tuple[dict[str, str], dict[str, str]]:
    en_chars = r"""`qwertyuiop[]asdfghjkl;'zxcvbnm,./"""
    ru_chars = "ёйцукенгшщзхъфывапролджэячсмитьбю."

    en_to_ru: dict[str, str] = {}
    for e, r in zip(en_chars, ru_chars):
        en_to_ru[e] = r
        if e.upper() != e:
            en_to_ru[e.upper()] = r.upper()

    shifted_pairs = [
        ('~', 'Ё'), ('@', '"'), ('#', '№'), ('$', ';'),
        ('^', ':'), ('&', '?'), ('{', 'Х'), ('}', 'Ъ'),
        (':', 'Ж'), ('"', 'Э'), ('<', 'Б'), ('>', 'Ю'),
        ('?', ','),
    ]
    for e, r in shifted_pairs:
        en_to_ru[e] = r

    ru_to_en = {v: k for k, v in en_to_ru.items()}
    return en_to_ru, ru_to_en


EN_TO_RU, RU_TO_EN = _build_mappings()
_EN_TO_RU_TABLE = str.maketrans(EN_TO_RU)
_RU_TO_EN_TABLE = str.maketrans(RU_TO_EN)

# Символы, однозначно указывающие на русскую раскладку
# (присутствуют как ключи RU_TO_EN, но не как ключи EN_TO_RU — например, кириллица и №)
_RU_ONLY_CHARS = frozenset(RU_TO_EN.keys()) - frozenset(EN_TO_RU.keys())


def _reverse(mapping: dict[str, str]) -> dict[str, str]:
    return {v: k for k, v in mapping.items()}


def convert_chars(text: str, mapping: dict[str, str]) -> str:
    return ''.join(mapping.get(ch, ch) for ch in text)


def convert_text(text: str, direction: str | None = None,
                 mapping: dict[str, str] = EN_TO_RU) -> str:
    """mapping — таблица en -> ru; обратная и «только русские» символы выводятся из неё."""
    if mapping is EN_TO_RU:
        en_to_ru, ru_to_en, ru_only = _EN_TO_RU_TABLE, _RU_TO_EN_TABLE, _RU_ONLY_CHARS
    else:
        reverse = _reverse(mapping)
        en_to_ru, ru_to_en = str.maketrans(mapping), str.maketrans(reverse)
        ru_only = frozenset(reverse) - frozenset(mapping)
    if direction == "en2ru":
        return text.translate(en_to_ru)
    if direction == "ru2en":
        return text.translate(ru_to_en)
    # Автодетекция пословно
    parts = re.split(r'(\s+)', text)
    result = []
    for part in parts:
        if any(ch in ru_only for ch in part):
            result.append(part.translate(ru_to_en))
        else:
            result.append(part.translate(en_to_ru))
    return ''.join(result)


def check_dependencies() -> None:
    import shutil
    if not os.environ.get("WAYLAND_DISPLAY"):
        print("Ошибка: WAYLAND_DISPLAY не установлен — нет Wayland-сессии", file=sys.stderr)
        sys.exit(1)
    for cmd in ("ydotool", "wl-copy", "wl-paste"):
        if not shutil.which(cmd):
            print(f"Ошибка: {cmd} не найден. Установите соответствующий пакет.", file=sys.stderr)
            sys.exit(1)


def result_language(text: str) -> str:
    """Раскладка результата: `ru`, если кириллицы больше, чем латиницы, иначе `us`."""
    cyrillic = sum('\u0400' <= ch <= '\u04ff' for ch in text)
    latin = sum(ch.isascii() and ch.isalpha() for ch in text)
    return "ru" if cyrillic > latin else "us"


TIMEOUT = 2  # секунды на любой внешний процесс; TimeoutExpired — обычная ошибка

# Ctrl+C / Ctrl+V через ydotool: 29=ctrl, 46=c, 47=v
COPY_KEYS = ["ydotool", "key", "29:1", "46:1", "46:0", "29:0"]
PASTE_KEYS = ["ydotool", "key", "29:1", "47:1", "47:0", "29:0"]


def read_clipboard(run) -> bytes:
    """Содержимое буфера байтами: там может быть не текст (PNG после скриншота)."""
    return run(["wl-paste", "--no-newline"], capture_output=True, timeout=TIMEOUT).stdout


def decode_text(raw: bytes) -> str | None:
    """Текст буфера; None, если там не текст (картинка, файл и т.п.).

    С text=True Python декодировал бы вывод как UTF-8 и падал UnicodeDecodeError
    на любом двоичном буфере — например, PNG начинается с байта 0x89.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def write_clipboard(data: bytes, run) -> None:
    run(["wl-copy"], input=data, timeout=TIMEOUT)


def press_copy(run) -> None:
    run(COPY_KEYS, timeout=TIMEOUT)


def press_paste(run) -> None:
    run(PASTE_KEYS, timeout=TIMEOUT)


def clipboard_flow(direction: str | None = None, dry_run: bool = False) -> None:
    import subprocess, time

    copy_delay = float(os.environ.get("CONVERT_LAYOUT_COPY_DELAY", "0.15"))
    paste_delay = float(os.environ.get("CONVERT_LAYOUT_PASTE_DELAY", "0.05"))
    run = subprocess.run  # берём при вызове: тесты подменяют subprocess.run

    old_clipboard = decode_text(read_clipboard(run))

    press_copy(run)
    time.sleep(copy_delay)

    new_clipboard = decode_text(read_clipboard(run))

    # Нечего конвертировать: выделен не текст либо выделения нет вовсе.
    if not new_clipboard:
        sys.exit(0)

    result = convert_text(new_clipboard, direction=direction)

    if dry_run:
        sys.stdout.write(result)
        if old_clipboard is not None:
            write_clipboard(old_clipboard.encode(), run)
        return

    write_clipboard(result.encode(), run)
    time.sleep(paste_delay)

    press_paste(run)
    time.sleep(0.1)

    # Картинку в буфер вернуть нечем — восстанавливаем только текст.
    if old_clipboard is not None:
        write_clipboard(old_clipboard.encode(), run)

    # Лениво: ядро будет импортировать таблицы отсюда и не должно тянуть Linux-код.
    from switcher.linux.kde_layout_cli import set_layout
    try:
        set_layout(result_language(result))
    except Exception as exc:  # KDE недоступен — конвертация уже выполнена
        print(f"Не удалось переключить раскладку: {exc}", file=sys.stderr)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(
        prog="convert-layout",
        description="Конвертер раскладки клавиатуры QWERTY <-> ЙЦУКЕН",
    )
    parser.add_argument("--stdin", action="store_true",
                        help="читать из stdin, выводить в stdout")
    parser.add_argument("--direction", choices=["en2ru", "ru2en"],
                        help="принудительное направление конвертации")
    parser.add_argument("--dry-run", action="store_true",
                        help="вывести результат без вставки через ydotool")
    args = parser.parse_args()

    if args.stdin:
        text = sys.stdin.read()
        sys.stdout.write(convert_text(text, direction=args.direction))
    else:
        check_dependencies()
        clipboard_flow(direction=args.direction, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
