"""Постоянные хранилища: слова-исключения и состояние автоисправления."""

import json
import os
import tempfile
from pathlib import Path


def _private_dir(path: Path) -> None:
    """Каталог данных 0700: создаётся так, а оставшийся от прежней версии — правится.
    Промежуточные каталоги (~/.local/share) создаются с правами по умолчанию и не трогаются."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)


class ExceptionStore:
    """Слова, которые не исправляем. Одно слово в строке, в нижнем регистре, без контекста."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _words(self) -> set[str]:
        try:
            text = self._path.read_text(encoding="utf-8")
        except OSError:
            return set()
        return {line.strip().lower() for line in text.splitlines() if line.strip()}

    def __contains__(self, word: str) -> bool:
        return word.strip().lower() in self._words()

    def add(self, word: str) -> None:
        word = word.strip().lower()
        if not word or word in self._words():
            return
        _private_dir(self._path.parent)
        fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        os.fchmod(fd, 0o600)  # файл мог остаться от прежней версии с правами 644
        with os.fdopen(fd, "a", encoding="utf-8") as file:
            file.write(word + "\n")


class StateStore:
    """Состояние в JSON {"auto": bool}. Битый или нечитаемый файл — умолчание (True)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def auto_enabled(self) -> bool:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True
        if isinstance(data, dict) and isinstance(data.get("auto"), bool):
            return data["auto"]
        return True

    def set_auto(self, enabled: bool) -> None:
        """Атомарная запись: временный файл (mkstemp — 0600) в том же каталоге + os.replace."""
        _private_dir(self._path.parent)
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".state-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump({"auto": enabled}, file)
            os.replace(tmp, self._path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
