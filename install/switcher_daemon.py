"""Точка входа демона сессии: inputd запускает его от имени пользователя с `--fd N`.

`python3 -I` не кладёт каталог скрипта в sys.path, поэтому добавляем его сами:
каталог принадлежит root, подменить пакет `switcher` в нём пользователь не может.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from switcher.linux.daemon import main, parse_args  # noqa: E402

if __name__ == "__main__":
    main(parse_args(sys.argv[1:]).fd)
