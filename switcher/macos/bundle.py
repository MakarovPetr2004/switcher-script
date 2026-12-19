"""Само приложение MSwitcher.app: где лежит и как открыть его заново."""

import os
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from switcher.core.guard import log_failure

# Ждёт завершения процесса $1 и открывает приложение $2. Не дождался за 30 с — не открывает:
# прежний экземпляр ещё работает, и новый всё равно сразу бы вышел.
_REOPEN = """
tries=0
while /bin/kill -0 "$1" 2>/dev/null; do
    tries=$((tries + 1))
    [ "$tries" -lt 150 ] || exit 1
    /bin/sleep 0.2
done
exec /usr/bin/open -n "$2"
"""
# open передаёт своё окружение новому экземпляру, а в нашем — переменные загрузчика и Qt
_KEPT_VARIABLES = ("HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "__CF_USER_TEXT_ENCODING")


def bundle_path() -> Path | None:
    """Путь к запущенному .app; None — запуск не из приложения (разработка, тесты)."""
    if not getattr(sys, "frozen", False):
        return None
    path = Path(sys.executable).parents[2]  # MSwitcher.app/Contents/MacOS/MSwitcher
    return path if path.suffix == ".app" else None


def applications_dirs() -> list[Path]:
    return [Path("/Applications"), Path.home() / "Applications"]


def _same(first: Path, second: Path) -> bool:
    """Один и тот же каталог, как бы ни был записан путь; каталога нет — нет."""
    try:
        return first.samefile(second)
    except OSError:
        return False


def location_ok(folders: Iterable[Path] | None = None) -> bool:
    """Лежит ли приложение в «Программах» или их подпапке. Скачанное приложение macOS может
    запустить из временной копии (App Translocation) — это место не подходит."""
    app = bundle_path()
    if app is None:
        return True
    folders = applications_dirs() if folders is None else list(folders)
    return any(_same(parent, folder) for parent in app.parents for folder in folders)


def reopen_after_exit() -> bool:
    """Открыть приложение заново, когда этот процесс завершится; False — не выйдет."""
    app = bundle_path()
    if app is None:
        return False
    env = {name: os.environ[name] for name in _KEPT_VARIABLES if name in os.environ}
    try:
        subprocess.Popen(
            ["/bin/sh", "-c", _REOPEN, "mswitcher-reopen", str(os.getpid()), str(app)],
            env=env, start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        log_failure("не удалось перезапустить", exc)
        return False
    return True
