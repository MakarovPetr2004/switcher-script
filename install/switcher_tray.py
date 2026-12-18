"""Точка входа трея: автозапуск сессии запускает его от имени пользователя.

`python3 -I` не кладёт каталог скрипта в sys.path, поэтому добавляем его сами:
каталог принадлежит root, подменить пакет `switcher` в нём пользователь не может.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from switcher.ui.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
