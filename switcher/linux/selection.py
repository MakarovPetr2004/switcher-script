"""Конвертация выделенного текста через буфер обмена (двойной тап Shift).

Буфер человека сохраняется байтами и возвращается на любом пути: выделения нет,
конвертация, ошибка. Выделение определяем по уникальному маркеру: Ctrl+C его не
заменил — выделения нет.
"""

import subprocess
import time
import uuid
from functools import partial

from convert_layout import (
    convert_text, decode_text, press_copy, press_paste, read_clipboard, result_language,
    write_clipboard,
)
from switcher.linux.emitter import ydotool_env

COPY_DELAY = 0.15
PASTE_DELAY = 0.05
PASTED_DELAY = 0.1  # программа забирает вставку из буфера асинхронно


class ClipboardSelection:
    def __init__(self, run=subprocess.run, sleep=time.sleep) -> None:
        self._run = run
        self._ydotool = partial(run, env=ydotool_env(), check=True, capture_output=True)
        self._sleep = sleep

    def _restore(self, saved: bytes) -> None:
        if saved:
            write_clipboard(saved, self._run)
        else:
            self._run(["wl-copy", "--clear"])  # буфер был пуст — маркер не оставляем

    def convert_if_selected(self) -> str | None:
        saved = read_clipboard(self._run)
        marker = f"switcher-{uuid.uuid4().hex}".encode()
        try:
            write_clipboard(marker, self._run)
            press_copy(self._ydotool)
            self._sleep(COPY_DELAY)
            copied = read_clipboard(self._run)
            text = decode_text(copied) if copied != marker else None
            if not text:
                return None
            result = convert_text(text)
            write_clipboard(result.encode(), self._run)
            self._sleep(PASTE_DELAY)
            press_paste(self._ydotool)
            self._sleep(PASTED_DELAY)
            return result_language(result)
        finally:
            self._restore(saved)
