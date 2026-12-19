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


def _atomic_write(path: Path, text: str) -> None:
    """Атомарная запись: временный файл (mkstemp — 0600) в том же каталоге + os.replace."""
    _private_dir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class ExceptionStore:
    """Слова, которые не исправляем. Одно слово в строке, в нижнем регистре, без контекста.
    Файл перечитывается при каждой проверке: правки из окна и самообучения видны сразу."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _read_for_write(self) -> set[str]:
        """Слова для перезаписи файла. Пустое множество — только если файла нет: при ошибке
        чтения исключение пробрасывается, иначе перезапись стёрла бы все слова."""
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return set()
        return {line.strip().lower() for line in text.splitlines() if line.strip()}

    def _words(self) -> set[str]:
        """Для проверки и показа: нечитаемый файл — как пустой."""
        try:
            return self._read_for_write()
        except OSError:
            return set()

    def _save(self, words: set[str]) -> None:
        _atomic_write(self._path, "".join(word + "\n" for word in sorted(words)))

    def __contains__(self, word: str) -> bool:
        return word.strip().lower() in self._words()

    def words(self) -> list[str]:
        return sorted(self._words())

    def add(self, word: str) -> None:
        """Пустое и уже известное слово — без записи; пробельный символ внутри — ValueError;
        файл есть, но не читается — OSError, файл не тронут."""
        word = word.strip().lower()
        if not word:
            return
        if any(char.isspace() for char in word):
            raise ValueError(f"исключение — одно слово без пробелов: {word!r}")
        words = self._read_for_write()
        if word in words:
            return
        self._save(words | {word})

    def remove(self, *removed: str) -> None:
        """Все слова разом; ни одного нет в файле — без записи."""
        words = self._read_for_write()
        rest = words - {word.strip().lower() for word in removed}
        if rest != words:
            self._save(rest)


class StateStore:
    """Состояние в JSON {"auto": bool, "single_shift": bool}. Битый или нечитаемый файл,
    отсутствующий или нелогический ключ — умолчание (True). Запись сохраняет другой ключ."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _read(self) -> tuple[bool, bool]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True, True
        if not isinstance(data, dict):
            return True, True
        auto, single = data.get("auto"), data.get("single_shift")
        return (
            auto if isinstance(auto, bool) else True,
            single if isinstance(single, bool) else True,
        )

    def _write(self, auto: bool, single_shift: bool) -> None:
        _atomic_write(self._path, json.dumps({"auto": auto, "single_shift": single_shift}))

    @property
    def auto_enabled(self) -> bool:
        return self._read()[0]

    @property
    def single_shift(self) -> bool:
        return self._read()[1]

    def set_auto(self, enabled: bool) -> None:
        self._write(enabled, self.single_shift)

    def set_single_shift(self, enabled: bool) -> None:
        self._write(self.auto_enabled, enabled)
