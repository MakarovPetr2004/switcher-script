"""Порт Layouts для macOS: раскладки "us" и "ru" среди источников ввода системы."""

from typing import Protocol

from switcher.core.events import LayoutChanged
from switcher.core.keymap import PC_TABLE, KeyTable

US_IDS = ("com.apple.keylayout.ABC", "com.apple.keylayout.US")
RU_IDS = ("com.apple.keylayout.Russian", "com.apple.keylayout.RussianWin")

LAYOUT_NAMES = {"us": "ABC", "ru": "Русская"}  # как они названы в настройках клавиатуры

_IDS = {"us": US_IDS, "ru": RU_IDS}
_CODES = {source_id: code for code, ids in _IDS.items() for source_id in ids}


class InputSources(Protocol):
    """Что нужно от системы; модуль switcher.macos.tis подходит как есть."""

    def current_id(self) -> str: ...

    def enabled_ids(self) -> list[str]: ...

    def select(self, source_id: str) -> None: ...

    def symbols(self, source_id: str) -> dict[str, tuple[str, str]]: ...


class MacLayouts:
    """Порт Layouts. Свои переключения не возвращаются движку событием LayoutChanged."""

    def __init__(self, tis: InputSources) -> None:
        self._tis = tis
        self._last_used: dict[str, str] = {}  # код -> раскладка, которой пользовались последней
        # Раскладка, о которой движок уже знает. Уведомление macOS не говорит, что выбрано,
        # может опоздать, повториться или потеряться — поэтому эхо узнаём не по счёту
        # уведомлений, а по тому, что раскладка не отличается от известной.
        self._known = self.current()
        self._table_key: tuple[list[str], str, str] | None = None
        self._table = PC_TABLE

    def _code(self, source_id: str) -> str:
        code = _CODES.get(source_id, "")
        if code:
            self._last_used[code] = source_id
        return code

    def _choose(self, code: str, enabled: list[str]) -> str | None:
        """Включённая раскладка языка: последняя использованная, иначе первая из списка."""
        candidates = [source_id for source_id in _IDS.get(code, ()) if source_id in enabled]
        last = self._last_used.get(code)
        if last in candidates:
            return last
        return candidates[0] if candidates else None

    def current(self) -> str:
        """Код выбранной раскладки; "" — выбрана третья."""
        return self._code(self._tis.current_id())

    def set(self, code: str) -> None:
        if not code or self.current() != code:
            source_id = self._choose(code, self._tis.enabled_ids())
            if source_id is None:
                raise LookupError(f"раскладка {code!r} не включена в системе")
            self._tis.select(source_id)
            self._last_used[code] = source_id
        self._known = code

    def missing(self) -> list[str]:
        """Языки, для которых в системе не включена ни одна раскладка."""
        enabled = self._tis.enabled_ids()
        return [code for code in _IDS if self._choose(code, enabled) is None]

    def table(self) -> KeyTable:
        """Символы раскладок, между которыми переключает set. Тот же объект, пока набор прежний."""
        enabled = self._tis.enabled_ids()
        us, ru = (self._choose(code, enabled) or ids[0] for code, ids in _IDS.items())
        key = (enabled, us, ru)
        if key != self._table_key:
            # клавиши без символа в раскладке берём из таблицы ПК: стороны обязаны быть полными
            self._table = KeyTable(
                us={**PC_TABLE.us, **self._tis.symbols(us)},
                ru={**PC_TABLE.ru, **self._tis.symbols(ru)},
            )
            self._table_key = key
        return self._table

    def on_changed(self) -> LayoutChanged | None:
        """Уведомление о смене: событие для движка или None, если это эхо своего set."""
        code = self.current()
        if code == self._known:
            return None
        self._known = code
        return LayoutChanged(code)
