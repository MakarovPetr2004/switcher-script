import ctypes

import pytest

from switcher.core.events import LayoutChanged
from switcher.core.keymap import PC_TABLE, PRINTABLE_CODES
from switcher.macos import tis
from switcher.macos.layouts import MacLayouts

ABC = "com.apple.keylayout.ABC"
US = "com.apple.keylayout.US"
RUSSIAN = "com.apple.keylayout.Russian"
RUSSIAN_WIN = "com.apple.keylayout.RussianWin"
GERMAN = "com.apple.keylayout.German"


def full(mark):
    """Полная таблица раскладки, по которой видно, чья она."""
    return {code: (mark, mark.upper()) for code in PRINTABLE_CODES}


class FakeTis:
    def __init__(self, current=ABC, enabled=(ABC, RUSSIAN)):
        self.now = current
        self.enabled = list(enabled)
        self.tables = {ABC: full("a"), US: full("u"), RUSSIAN: full("r"), RUSSIAN_WIN: full("w")}
        self.selected = []
        self.symbol_calls = []
        self.fail = False

    def current_id(self):
        return self.now

    def enabled_ids(self):
        return list(self.enabled)

    def select(self, source_id):
        if self.fail:
            raise OSError("отказ")
        self.selected.append(source_id)
        self.now = source_id

    def symbols(self, source_id):
        self.symbol_calls.append(source_id)
        return self.tables.get(source_id, {})


@pytest.mark.parametrize("source_id, code", [
    (ABC, "us"), (US, "us"), (RUSSIAN, "ru"), (RUSSIAN_WIN, "ru"), (GERMAN, ""), ("", ""),
])
def test_current_maps_ids(source_id, code):
    assert MacLayouts(FakeTis(source_id)).current() == code


def test_set_selects_enabled_layout():
    fake = FakeTis()
    MacLayouts(fake).set("ru")
    assert fake.selected == [RUSSIAN]


def test_set_same_layout_is_noop():
    fake = FakeTis(US, enabled=(ABC, US, RUSSIAN))
    MacLayouts(fake).set("us")
    assert fake.selected == []


def test_set_sees_change_without_notification():
    fake = FakeTis()
    layouts = MacLayouts(fake)
    fake.now = RUSSIAN
    layouts.set("us")
    assert fake.selected == [ABC]


def test_set_prefers_last_used_variant():
    fake = FakeTis(RUSSIAN_WIN, enabled=(ABC, RUSSIAN, RUSSIAN_WIN))
    layouts = MacLayouts(fake)
    layouts.set("us")
    layouts.set("ru")
    assert fake.selected == [ABC, RUSSIAN_WIN]


def test_set_prefers_variant_chosen_by_user():
    fake = FakeTis(enabled=(ABC, RUSSIAN, RUSSIAN_WIN))
    layouts = MacLayouts(fake)
    fake.now = RUSSIAN_WIN
    layouts.on_changed()
    layouts.set("us")
    layouts.set("ru")
    assert fake.selected == [ABC, RUSSIAN_WIN]


def test_set_without_history_takes_first_of_list():
    fake = FakeTis(enabled=(RUSSIAN_WIN, RUSSIAN, ABC))
    MacLayouts(fake).set("ru")
    assert fake.selected == [RUSSIAN]


def test_set_skips_last_used_variant_when_disabled():
    fake = FakeTis(RUSSIAN_WIN, enabled=(ABC, RUSSIAN, RUSSIAN_WIN))
    layouts = MacLayouts(fake)
    layouts.set("us")
    fake.enabled.remove(RUSSIAN_WIN)
    layouts.set("ru")
    assert fake.selected == [ABC, RUSSIAN]


def test_set_missing_layout_raises_lookup_error():
    fake = FakeTis(enabled=(ABC,))
    with pytest.raises(LookupError):
        MacLayouts(fake).set("ru")
    with pytest.raises(LookupError):
        MacLayouts(fake).set("de")
    assert fake.selected == []


def test_own_change_is_echo():
    layouts = MacLayouts(FakeTis())
    layouts.set("ru")
    assert layouts.on_changed() is None
    assert layouts.on_changed() is None  # уведомление пришло дважды


def test_user_change_is_event():
    fake = FakeTis()
    layouts = MacLayouts(fake)
    fake.now = RUSSIAN
    assert layouts.on_changed() == LayoutChanged("ru")
    assert layouts.on_changed() is None  # повтор того же уведомления


def test_user_change_to_third_layout_and_back():
    fake = FakeTis()
    layouts = MacLayouts(fake)
    fake.now = GERMAN
    assert layouts.on_changed() == LayoutChanged("")
    fake.now = ABC
    assert layouts.on_changed() == LayoutChanged("us")


def test_lost_echo_does_not_swallow_user_change():
    fake = FakeTis()
    layouts = MacLayouts(fake)
    layouts.set("ru")  # уведомление не пришло
    fake.now = ABC
    assert layouts.on_changed() == LayoutChanged("us")
    fake.now = RUSSIAN
    assert layouts.on_changed() == LayoutChanged("ru")


def test_late_echoes_of_quick_own_changes():
    layouts = MacLayouts(FakeTis())
    layouts.set("ru")
    layouts.set("us")
    assert layouts.on_changed() is None
    assert layouts.on_changed() is None


def test_current_does_not_hide_user_change():
    fake = FakeTis()
    layouts = MacLayouts(fake)
    fake.now = RUSSIAN
    assert layouts.current() == "ru"
    assert layouts.on_changed() == LayoutChanged("ru")


def test_failed_select_is_not_echo():
    fake = FakeTis()
    layouts = MacLayouts(fake)
    fake.fail = True
    with pytest.raises(OSError):
        layouts.set("ru")
    fake.now = RUSSIAN
    assert layouts.on_changed() == LayoutChanged("ru")


def test_missing():
    assert MacLayouts(FakeTis(enabled=(ABC,))).missing() == ["ru"]
    assert MacLayouts(FakeTis(enabled=(US, RUSSIAN_WIN))).missing() == []
    assert MacLayouts(FakeTis(GERMAN, enabled=(GERMAN,))).missing() == ["us", "ru"]


def test_table_is_cached():
    fake = FakeTis()
    layouts = MacLayouts(fake)
    table = layouts.table()
    assert (table.us["KeyA"], table.ru["KeyA"]) == (("a", "A"), ("r", "R"))
    assert layouts.table() is table
    assert fake.symbol_calls == [ABC, RUSSIAN]


def test_table_follows_enabled_layouts():
    fake = FakeTis()
    layouts = MacLayouts(fake)
    layouts.table()
    fake.enabled = [US, RUSSIAN_WIN]
    table = layouts.table()
    assert (table.us["KeyA"], table.ru["KeyA"]) == (("u", "U"), ("w", "W"))


def test_table_follows_variant_in_use():
    fake = FakeTis(enabled=(ABC, RUSSIAN, RUSSIAN_WIN))
    layouts = MacLayouts(fake)
    assert layouts.table().ru["KeyA"] == ("r", "R")
    fake.now = RUSSIAN_WIN
    layouts.on_changed()
    assert layouts.table().ru["KeyA"] == ("w", "W")


def test_table_without_enabled_layout():
    fake = FakeTis(enabled=(ABC,))
    assert MacLayouts(fake).table().ru["KeyA"] == ("r", "R")  # установлена, но не включена
    del fake.tables[RUSSIAN]
    assert MacLayouts(fake).table().ru == PC_TABLE.ru


def test_table_fills_keys_without_symbols():
    fake = FakeTis()
    del fake.tables[RUSSIAN]["Backquote"]
    table = MacLayouts(fake).table()
    assert table.ru["Backquote"] == PC_TABLE.ru["Backquote"]
    assert table.us.keys() == table.ru.keys() == PRINTABLE_CODES
    table.en_to_ru()


# --- tis: настоящая система, только чтение; смена раскладки подменена


def system_symbols(source_id):
    table = tis.symbols(source_id)
    if not table:
        pytest.skip(f"в системе нет {source_id}")
    return table


def test_system_tables():
    russian = system_symbols(RUSSIAN)
    assert russian["Backslash"] == ("ё", "Ё")
    assert russian["Digit4"] == ("4", "%")
    assert system_symbols(ABC)["KeyQ"] == ("q", "Q")
    assert russian.keys() == PRINTABLE_CODES


def test_symbols_of_unknown_layout_are_empty():
    assert tis.symbols("net.local.mswitcher.no-such-layout") == {}


def test_symbols_skip_dead_keys():
    # французская: на BracketLeft мёртвый циркумфлекс, на KeyA обычная буква
    french = system_symbols("com.apple.keylayout.French")
    assert "BracketLeft" not in french
    assert french["KeyA"] == ("q", "Q")


def test_current_layout_is_readable():
    assert isinstance(tis.current_id(), str)
    assert isinstance(tis.secure_input(), bool)


class SpyCarbon:
    """Настоящий Carbon, но без смены раскладки; считает объекты, которые надо освободить."""

    def __init__(self, real, status=0):
        self._real = real
        self._status = status
        self.owned = []
        self.selected = []

    def __getattr__(self, name):
        return getattr(self._real, name)

    def TISSelectInputSource(self, source):
        self.selected.append(source)
        return self._status

    def TISCreateInputSourceList(self, *args):
        self.owned.append(self._real.TISCreateInputSourceList(*args))
        return self.owned[-1]

    def TISCopyCurrentKeyboardInputSource(self):
        self.owned.append(self._real.TISCopyCurrentKeyboardInputSource())
        return self.owned[-1]


class SpyCF:
    def __init__(self, real):
        self._real = real
        self.released = []

    def __getattr__(self, name):
        return getattr(self._real, name)

    def CFRelease(self, ref):
        self.released.append(ref)
        self._real.CFRelease(ref)


@pytest.fixture
def spy(monkeypatch):
    carbon, cf = SpyCarbon(tis._carbon), SpyCF(tis._cf)
    monkeypatch.setattr(tis, "_carbon", carbon)
    monkeypatch.setattr(tis, "_cf", cf)
    return carbon, cf


def enabled_id():
    ids = tis.enabled_ids()
    if not ids:
        pytest.skip("система не отдала список раскладок")
    return ids[0]


def test_select_enabled_source(spy):
    tis.select(enabled_id())
    assert len(spy[0].selected) == 1


def test_select_failure_is_os_error(spy):
    spy[0]._status = -50
    with pytest.raises(OSError, match="-50"):
        tis.select(enabled_id())


def test_select_not_enabled_is_os_error(spy):
    with pytest.raises(OSError):
        tis.select("net.local.mswitcher.no-such-layout")
    assert spy[0].selected == []


def test_created_objects_are_released(spy):
    carbon, cf = spy
    tis.current_id()
    tis.select(enabled_id())
    tis.symbols(ABC)
    tis.symbols("net.local.mswitcher.no-such-layout")
    assert len(carbon.owned) >= 5
    assert cf.released == [ref for ref in carbon.owned if ref]


def test_no_answer_from_system(monkeypatch):
    class Silent:
        TISCopyCurrentKeyboardInputSource = staticmethod(lambda: None)
        TISCreateInputSourceList = staticmethod(lambda properties, installed: None)

    monkeypatch.setattr(tis, "_carbon", Silent())
    assert tis.current_id() == ""
    assert tis.enabled_ids() == []
    assert tis.symbols(ABC) == {}


@pytest.mark.parametrize("status, dead, units, expected", [
    (0, 0, [0x451], "ё"),
    (0, 0, [], None),  # пустой ответ
    (0, 5, [0x5E], None),  # мёртвая клавиша
    (0, 0, [0x66, 0x69], None),  # два символа одной клавишей
    (0, 0, [0x10], None),  # управляющий символ
    (0, 0, [0xD800], None),  # половина суррогатной пары
    (-50, 0, [0x61], None),  # ошибка
])
def test_translate_filters_garbage(monkeypatch, status, dead, units, expected):
    class Translate:
        LMGetKbdType = staticmethod(lambda: 40)

        @staticmethod
        def UCKeyTranslate(data, key, action, mods, kind, options, state, size, length, out):
            state._obj.value = dead
            length._obj.value = len(units)
            for i, unit in enumerate(units):
                out[i] = unit
            return status

    monkeypatch.setattr(tis, "_carbon", Translate())
    assert tis._translate(ctypes.c_void_p(1), 0, False) == expected


class FakeCenter:
    def __init__(self):
        self.added = []
        self.removed = []

    def addObserver_selector_name_object_suspensionBehavior_(self, *args):
        self.added.append(args)

    def removeObserver_(self, observer):
        self.removed.append(observer)


def test_observe_calls_back_until_dropped(monkeypatch):
    center = FakeCenter()
    monkeypatch.setattr(tis, "_center", lambda: center)
    calls = []
    subscription = tis.observe(lambda: calls.append(1))
    (observer, selector, name, sender, behavior), = center.added
    assert name == "com.apple.Carbon.TISNotifySelectedKeyboardInputSourceChanged"
    assert sender is None
    # иначе AppKit придержит уведомления, пока программа не активна
    assert behavior == tis.NSNotificationSuspensionBehaviorDeliverImmediately
    observer.performSelector_withObject_(selector, None)
    assert calls == [1]
    assert center.removed == []
    del subscription
    assert center.removed == [observer]


def test_observe_registers_in_system():
    tis.observe(lambda: None).stop()
