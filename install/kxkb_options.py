"""Правка значения `Options` из kxkbrc: список опций XKB через запятую.

Остальные опции и их порядок сохраняются, повторный вызов ничего не меняет.
CLI для user-setup.sh: `kxkb_options.py remove|add ОПЦИЯ "ТЕКУЩИЕ_ОПЦИИ"` печатает
новое значение.
"""

import sys


def _split(options: str) -> list[str]:
    return [item.strip() for item in options.split(",") if item.strip()]


def remove_option(options: str, opt: str) -> str:
    """Убрать все вхождения opt."""
    return ",".join(item for item in _split(options) if item != opt)


def add_option(options: str, opt: str) -> str:
    """Дописать opt в конец, если его ещё нет."""
    items = _split(options)
    if opt not in items:
        items.append(opt)
    return ",".join(items)


def main(argv: list[str]) -> int:
    ops = {"remove": remove_option, "add": add_option}
    if len(argv) != 3 or argv[0] not in ops:
        print("использование: kxkb_options.py remove|add ОПЦИЯ ОПЦИИ", file=sys.stderr)
        return 2
    print(ops[argv[0]](argv[2], argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
