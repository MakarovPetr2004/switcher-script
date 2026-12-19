import pytest
from AppKit import NSPasteboardItem, NSPasteboardTypeString
from ApplicationServices import (
    kAXErrorAttributeUnsupported,
    kAXErrorCannotComplete,
    kAXErrorNoValue,
    kAXErrorSuccess,
    kAXFocusedUIElementAttribute,
    kAXSelectedTextAttribute,
)

from switcher.core.keymap import PC_TABLE, KeyTable
from switcher.macos import selection as module
from switcher.macos.selection import TRANSIENT, AxFocus, MacSelection, Pasteboard

PNG = {"public.png": b"PNG-data", "public.tiff": b"II*"}
COPY, PASTE = ("MetaLeft", "KeyC"), ("MetaLeft", "KeyV")


@pytest.fixture(autouse=True)
def system(monkeypatch):
    """Настоящий буфер и чужие программы в тестах недоступны."""
    def forbidden(*args):
        raise AssertionError("обращение к живой системе")

    monkeypatch.setattr(module, "_general_pasteboard", forbidden)
    for name in ("AXUIElementCreateSystemWide", "AXUIElementCopyAttributeValue",
                 "AXUIElementSetMessagingTimeout"):
        monkeypatch.setattr(module, name, forbidden)


class Desktop:
    """Активная программа и буфер: и отправитель, и ax, и pasteboard сразу.

    selected — что кладёт в буфер Cmd+C (None — ничего), через copy_after секунд.
    """

    symbols = PC_TABLE

    def __init__(self, ax=None, selected=None, clipboard=PNG, copy_after=0.0):
        self.ax_text = ax
        self.selected = selected
        self.clipboard = clipboard
        self.copy_after = copy_after
        self.count = 7
        self.now = 0.0
        self.answers = []  # когда программа ответит на каждый Cmd+C
        self.typed = []
        self.typed_layouts = []
        self.keyless = ""  # символы, для которых в раскладке нет клавиши
        self.combos = []
        self.pasted = []
        self.restored = 0
        self.reads = 0  # сколько раз читали буфер
        self.fail_on = None
        self.on_paste = lambda: None
        self.on_save = lambda: None
        self.secure = lambda: False
        self.may_copy = True
        self.on_ax = lambda: None
        self.activity = 0  # сколько раз человек что-то нажал
        self.timers = []
        self.port = MacSelection(
            self, self, self, self, sleep=lambda seconds: self.sleep(seconds),
            secure_input=lambda: self.secure(), activity=lambda: self.activity,
            may_copy=lambda: self.may_copy,
            later=lambda seconds, callback: self.timers.append((self.now + seconds, callback)))

    def put(self, contents):
        self.clipboard = contents
        self.count += 1

    # ax
    def selected_text(self):
        self.on_ax()
        return self.ax_text

    # layouts
    def table(self):
        return self.symbols

    # emitter
    def type_text(self, text, layout):
        if not set(self.keyless).isdisjoint(text):
            return False
        self.typed.append(text)
        self.typed_layouts.append(layout)
        return True

    def combo(self, *codes):
        if codes == self.fail_on:
            raise OSError("тайна")
        self.combos.append(codes)
        if codes == COPY and self.selected is not None:
            self.answers.append(self.now + self.copy_after)
            self._tick()
        if codes == PASTE:
            self.pasted.append(self.clipboard)
            self.on_paste()

    # pasteboard
    def save(self):
        self.reads += 1
        saved = self.clipboard
        self.on_save()
        return saved

    def restore(self, saved):
        self.restored += 1
        self.put(saved)

    def change_count(self):
        return self.count

    def text(self):
        self.reads += 1
        return self.clipboard.get("text")

    def write(self, text):
        self.put({})
        if self.fail_on == "write":
            raise OSError("тайна")
        self.clipboard = {"text": text}

    def sleep(self, seconds):
        self.now += seconds
        self._tick()

    def _tick(self):
        while self.answers and self.now >= self.answers[0] - 1e-9:
            self.answers.pop(0)
            self.put(self.selected)

    def convert(self):
        return self.port.convert_if_selected()

    def wait(self, seconds):
        """Цикл событий: сработают таймеры, чьё время пришло."""
        end = self.now + seconds
        while due := [timer for timer in self.timers if timer[0] <= end + 1e-9]:
            timer = min(due, key=lambda timer: timer[0])
            self.timers.remove(timer)
            self.now = max(self.now, timer[0])
            self._tick()
            timer[1]()
        self.now = end
        self._tick()


# --- через «Универсальный доступ»

def test_ax_text_is_typed_without_clipboard():
    desktop = Desktop(ax="ghbdtn")
    assert desktop.convert() == "ru"
    assert desktop.typed == ["привет"]
    assert (desktop.combos, desktop.reads, desktop.count) == ([], 0, 7)


def test_russian_becomes_english():
    desktop = Desktop(ax="руддщ")
    assert desktop.convert() == "us"
    assert (desktop.typed, desktop.typed_layouts) == (["hello"], ["us"])


def test_ax_empty_means_no_selection():
    desktop = Desktop(ax="", selected={"text": "строка целиком"})
    assert desktop.convert() is None
    assert (desktop.combos, desktop.typed, desktop.reads) == ([], [], 0)


def test_symbols_come_from_system_table():
    desktop = Desktop(ax="]krf")
    desktop.symbols = KeyTable(us=PC_TABLE.us, ru={**PC_TABLE.ru, "BracketRight": ("ё", "Ё")})
    assert desktop.convert() == "ru"
    assert desktop.typed == ["ёлка"]


@pytest.mark.parametrize("separator", ["\n", "\r", "\t", "\N{LINE SEPARATOR}"])
def test_multiline_goes_through_clipboard(separator):
    desktop = Desktop(ax=f"ghbdtn{separator}vbh")
    assert desktop.convert() == "ru"
    assert desktop.typed == []
    assert desktop.combos == [PASTE]  # текст уже известен, копировать незачем
    assert desktop.pasted == [{"text": f"привет{separator}мир"}]
    assert desktop.clipboard == PNG


def test_text_without_keys_goes_through_clipboard():
    """Хоть один символ не набрать — весь перевод вставляется, а не половина."""
    desktop = Desktop(ax="ghbdtn — vbh")
    desktop.keyless = "—"
    assert desktop.convert() == "ru"
    assert desktop.typed == [] and desktop.combos == [PASTE]
    assert desktop.pasted == [{"text": "привет — мир"}]
    assert desktop.clipboard == PNG


@pytest.mark.parametrize(("length", "typed"), [(200, True), (201, False)])
def test_long_text_goes_through_clipboard(length, typed):
    desktop = Desktop(ax="a" * length)
    assert desktop.convert() == "ru"
    assert desktop.typed == (["ф" * length] if typed else [])
    assert desktop.pasted == ([] if typed else [{"text": "ф" * length}])


# --- через Cmd+C

def test_unsupported_ax_uses_copy():
    desktop = Desktop(selected={"text": "ghbdtn"})
    assert desktop.convert() == "ru"
    assert desktop.combos == [COPY, PASTE]
    assert desktop.pasted == [{"text": "привет"}]
    assert desktop.typed == []
    assert desktop.clipboard == PNG


def test_copy_is_not_pressed_where_it_takes_whole_line():
    """Редактор кода по Cmd+C без выделения копирует строку: её перевод вставился бы у курсора."""
    desktop = Desktop(selected={"text": "строка целиком"})
    desktop.may_copy = False
    assert desktop.convert() is None
    assert (desktop.combos, desktop.typed, desktop.reads, desktop.count) == ([], [], 0, 7)


def test_known_selection_is_converted_where_copy_is_not_allowed():
    desktop = Desktop(ax="ghbdtn")
    desktop.may_copy = False
    assert desktop.convert() == "ru"
    assert desktop.typed == ["привет"]
    desktop.ax_text = "ghbdtn\nvbh"
    assert desktop.convert() == "ru"
    assert desktop.combos == [PASTE] and desktop.pasted == [{"text": "привет\nмир"}]


def test_slow_copy_is_awaited():
    desktop = Desktop(selected={"text": "ghbdtn"}, copy_after=0.14)
    assert desktop.convert() == "ru"


def test_quick_copy_is_not_delayed():
    desktop = Desktop(selected={"text": "ghbdtn"})
    desktop.convert()
    assert desktop.now == pytest.approx(0.1)  # только пауза после вставки


def test_text_may_come_after_clearing():
    """Программа очищает буфер и только потом пишет: счётчик сменился, а текста ещё нет."""
    desktop = Desktop(selected={})
    steps = []

    def sleep(seconds):
        steps.append(seconds)
        if len(steps) == 2:
            desktop.clipboard = {"text": "ghbdtn"}

    desktop.sleep = sleep
    assert desktop.convert() == "ru"
    assert desktop.clipboard == PNG


def test_copy_without_change_returns_none_and_restores():
    desktop = Desktop()
    assert desktop.convert() is None
    assert desktop.combos == [COPY]
    assert desktop.now == pytest.approx(0.15)
    # буфер никто не менял: перезапись только добавила бы запись в историю буфера
    assert (desktop.clipboard, desktop.count) == (PNG, 7)


def test_copied_picture_is_not_converted():
    desktop = Desktop(selected={"public.png": b"other"}, clipboard={"text": "моё"})
    assert desktop.convert() is None
    assert desktop.combos == [COPY]
    assert desktop.clipboard == {"text": "моё"}


def test_image_in_clipboard_is_restored():
    desktop = Desktop(selected={"text": "ghbdtn"}, clipboard=PNG)
    desktop.convert()
    assert desktop.clipboard == PNG and desktop.restored == 1


def test_clipboard_is_kept_until_program_reads_it():
    desktop = Desktop(ax="a\tb")
    waits = []
    desktop.sleep = lambda seconds: waits.append((seconds, desktop.clipboard))
    desktop.convert()
    assert waits == [(0.1, {"text": "ф\tи"})]


# --- сбои и чужие изменения

def test_clipboard_restored_when_paste_fails():
    desktop = Desktop(selected={"text": "ghbdtn"})
    desktop.fail_on = PASTE
    with pytest.raises(OSError):
        desktop.convert()
    assert desktop.clipboard == PNG


def test_clipboard_restored_when_write_fails():
    desktop = Desktop(ax="a\tb")
    desktop.fail_on = "write"
    with pytest.raises(OSError):
        desktop.convert()
    assert desktop.clipboard == PNG and desktop.combos == []


def test_clipboard_restored_when_reading_copy_fails():
    desktop = Desktop(selected={"text": "ghbdtn"})

    def fail():
        raise OSError("тайна")

    desktop.text = fail
    with pytest.raises(OSError):
        desktop.convert()
    assert desktop.clipboard == PNG


def test_foreign_clipboard_change_is_kept():
    desktop = Desktop(selected={"text": "ghbdtn"})
    desktop.on_paste = lambda: desktop.put({"text": "чужое"})
    assert desktop.convert() == "ru"
    assert desktop.clipboard == {"text": "чужое"} and desktop.restored == 0


@pytest.mark.parametrize("ax", ["a\tb", None])
def test_unreadable_clipboard_is_left_alone(ax):
    """Сохранить нечего — значит, и вернуть будет нечего: не начинаем."""
    desktop = Desktop(ax=ax, selected={"text": "ghbdtn"})

    def fail():
        raise OSError("тайна")

    desktop.on_save = fail
    with pytest.raises(OSError):
        desktop.convert()
    assert desktop.combos == [] and desktop.timers == []
    assert (desktop.clipboard, desktop.count) == (PNG, 7)


@pytest.mark.parametrize("ax", ["a\tb", None])
def test_foreign_change_during_save_is_kept(ax):
    desktop = Desktop(ax=ax, selected={"text": "ghbdtn"})
    desktop.on_save = lambda: desktop.put({"text": "чужое"})
    assert desktop.convert() is None
    assert desktop.combos == []
    assert (desktop.clipboard, desktop.restored) == ({"text": "чужое"}, 0)


@pytest.mark.parametrize("ax", ["a\tb", None])
def test_human_action_during_save_stops_exchange(ax):
    """Это мог быть Cmd+C, на который программа ещё не ответила."""
    desktop = Desktop(ax=ax, selected={"text": "ghbdtn"})
    desktop.on_save = lambda: setattr(desktop, "activity", 1)
    assert desktop.convert() is None
    assert desktop.combos == []
    assert (desktop.clipboard, desktop.count) == (PNG, 7)


def copy_by_human(desktop, contents):
    """Человек нажал Cmd+C, пока мы ждём ответа программы, и она ответила ему."""
    def sleep(seconds):
        desktop.now += seconds
        if not desktop.activity:
            desktop.activity += 1
            desktop.put(contents)

    desktop.sleep = sleep


def test_human_copy_during_exchange_is_kept():
    desktop = Desktop()
    copy_by_human(desktop, {"public.png": b"mine"})
    assert desktop.convert() is None
    assert (desktop.clipboard, desktop.restored) == ({"public.png": b"mine"}, 0)


def test_human_copy_before_secure_input_is_kept():
    desktop = Desktop()
    copy_by_human(desktop, {"text": "моё"})
    desktop.secure = lambda: desktop.activity > 0
    assert desktop.convert() is None
    assert (desktop.clipboard, desktop.restored) == ({"text": "моё"}, 0)


@pytest.mark.parametrize("ax", ["ghbdtn", "a\tb", None])
def test_human_action_while_program_answers_stops_everything(ax):
    """Выделения, о котором программа рассказала, может уже не быть."""
    desktop = Desktop(ax=ax, selected={"text": "ghbdtn"})
    desktop.on_ax = lambda: setattr(desktop, "activity", 1)
    assert desktop.convert() is None
    assert (desktop.typed, desktop.combos) == ([], [])
    assert (desktop.clipboard, desktop.count) == (PNG, 7)


def test_human_action_during_copy_stops_paste():
    desktop = Desktop(selected={"text": "ghbdtn"}, copy_after=0.02)
    sleep = desktop.sleep

    def press(seconds):
        desktop.activity = 1
        sleep(seconds)

    desktop.sleep = press
    assert desktop.convert() is None
    assert desktop.combos == [COPY]
    # в буфере мог быть и собственный Cmd+C человека: не трогаем
    assert (desktop.clipboard, desktop.restored) == ({"text": "ghbdtn"}, 0)


@pytest.mark.parametrize("ax", ["a\tb", None])
def test_human_action_during_write_stops_paste(ax):
    """Записали мы сами, поэтому буфер возвращается."""
    desktop = Desktop(ax=ax, selected={"text": "ghbdtn"})
    write = desktop.write

    def press(text):
        write(text)
        desktop.activity = 1

    desktop.write = press
    assert desktop.convert() is None
    assert PASTE not in desktop.combos
    assert desktop.clipboard == PNG


def test_own_text_is_removed_after_human_action():
    """В буфере всё ещё наш перевод: что бы человек ни нажал, возвращать можно."""
    desktop = Desktop(selected={"text": "ghbdtn"})
    desktop.on_paste = lambda: setattr(desktop, "activity", 1)
    assert desktop.convert() == "ru"
    assert desktop.clipboard == PNG


def test_failed_write_after_human_action_restores():
    """Буфер очистили мы сами, а не человек."""
    desktop = Desktop(selected={"text": "ghbdtn"}, copy_after=0.02)
    write = desktop.write

    def press(text):
        desktop.activity = 1
        write(text)

    desktop.write = press
    desktop.fail_on = "write"
    with pytest.raises(OSError):
        desktop.convert()
    assert desktop.clipboard == PNG


# --- программа ответила на Cmd+C слишком поздно

def late_desktop(copy_after=0.5):
    desktop = Desktop(selected={"text": "ghbdtn"}, copy_after=copy_after)
    assert desktop.convert() is None
    assert desktop.now == pytest.approx(0.15)  # главный поток дольше не стоит
    return desktop


@pytest.mark.parametrize("copy_after", [0.16, 0.5, 1.1])
def test_late_copy_is_undone(copy_after):
    desktop = late_desktop(copy_after)
    desktop.wait(1.5)
    assert (desktop.clipboard, desktop.restored) == (PNG, 1)
    assert desktop.combos == [COPY] and desktop.timers == []


def test_watching_ends():
    desktop = late_desktop(copy_after=5.0)
    desktop.wait(1.1)
    assert desktop.timers == []
    desktop.wait(5.0)
    assert desktop.restored == 0


@pytest.mark.parametrize("when", [0.0, 0.3])
def test_late_change_after_human_activity_is_kept(when):
    """Это мог быть собственный Cmd+C человека."""
    desktop = late_desktop()
    desktop.wait(when)
    desktop.activity += 1
    desktop.wait(1.5)
    assert (desktop.clipboard, desktop.restored) == ({"text": "ghbdtn"}, 0)
    assert desktop.timers == []


def test_activity_while_waiting_for_copy_counts():
    desktop = Desktop(selected={"text": "ghbdtn"}, copy_after=0.5)
    sleep = desktop.sleep

    def press_once(seconds):
        desktop.activity = 1
        sleep(seconds)

    desktop.sleep = press_once
    desktop.convert()
    desktop.wait(1.5)
    assert desktop.restored == 0


def test_late_change_in_secure_input_is_kept():
    """Нажатия в защищённом вводе не видны: человек мог скопировать сам."""
    desktop = late_desktop()
    desktop.secure = lambda: True
    desktop.wait(1.5)
    assert desktop.restored == 0 and desktop.timers == []


def test_late_copy_is_undone_after_error():
    desktop = Desktop(selected={"text": "ghbdtn"}, copy_after=0.5)
    sleep = desktop.sleep

    def fail(seconds):
        raise OSError("тайна")

    desktop.sleep = fail
    with pytest.raises(OSError):
        desktop.convert()
    desktop.sleep = sleep
    desktop.wait(1.5)
    assert desktop.clipboard == PNG


def test_new_conversion_takes_over_watching():
    """Ответ на первый Cmd+C пришёл во время второго: буфер всё равно прежний."""
    desktop = late_desktop(copy_after=0.4)
    desktop.wait(0.2)
    desktop.copy_after = 0.3
    assert desktop.convert() == "ru"
    assert desktop.clipboard == PNG
    desktop.wait(2)  # и ответ на второй Cmd+C
    assert desktop.answers == [] and desktop.timers == []
    assert desktop.clipboard == PNG


def test_human_copy_after_taken_over_watching_is_kept():
    desktop = late_desktop(copy_after=0.4)
    desktop.wait(0.2)
    assert desktop.convert() == "ru"
    desktop.answers.clear()
    desktop.activity += 1
    desktop.put({"text": "скопировано человеком"})
    desktop.wait(2)
    assert desktop.clipboard == {"text": "скопировано человеком"}


def test_both_late_copies_are_undone():
    desktop = late_desktop(copy_after=0.8)
    desktop.wait(0.2)
    assert desktop.convert() is None
    desktop.wait(2)
    assert desktop.answers == [] and desktop.timers == []
    assert (desktop.clipboard, desktop.restored) == (PNG, 2)


def test_second_answer_over_converted_text_is_undone():
    """Оба ответа пришли во время второго перевода, последний — уже после нашей записи."""
    desktop = late_desktop(copy_after=0.4)
    desktop.wait(0.2)
    desktop.copy_after = 0.1
    desktop.on_paste = lambda: desktop._tick()
    assert desktop.convert() == "ru"
    desktop.wait(2)
    assert desktop.answers == [] and desktop.clipboard == PNG


def test_second_late_copy_is_undone():
    desktop = late_desktop(copy_after=5.0)
    desktop.answers.clear()  # на первый Cmd+C программа не ответит
    desktop.wait(0.5)
    desktop.copy_after = 0.9
    assert desktop.convert() is None
    desktop.wait(2)
    assert (desktop.clipboard, desktop.restored) == (PNG, 1)
    assert desktop.timers == []


def test_late_copy_is_undone_before_new_save():
    """Ответ уже пришёл, а таймер ещё нет: за буфер человека его принять нельзя."""
    desktop = late_desktop(copy_after=0.01 + 0.15)
    desktop.now += 0.02
    desktop._tick()
    assert desktop.clipboard == {"text": "ghbdtn"}
    desktop.copy_after = 0.0
    assert desktop.convert() == "ru"
    desktop.wait(2)
    assert desktop.clipboard == PNG


@pytest.mark.parametrize("ax", ["", "ghbdtn"])
def test_conversion_without_clipboard_keeps_watching(ax):
    desktop = late_desktop()
    desktop.ax_text = ax
    desktop.convert()
    desktop.wait(1.5)
    assert (desktop.clipboard, desktop.restored) == (PNG, 1)


def test_failed_save_keeps_watching():
    desktop = late_desktop()

    def fail():
        raise OSError("тайна")

    desktop.on_save = fail
    with pytest.raises(OSError):
        desktop.convert()
    desktop.wait(1.5)
    assert (desktop.clipboard, desktop.restored) == (PNG, 1)


def test_late_restore_error_is_logged_without_text(caplog):
    """Исключение из таймера Qt завершило бы программу."""
    desktop = late_desktop()

    secret = "тайна"

    def fail(saved):
        raise OSError(secret)

    desktop.restore = fail
    desktop.wait(1.5)
    assert "OSError" in caplog.text and secret not in caplog.text
    assert desktop.timers == []


# --- защищённый ввод

@pytest.mark.parametrize("ax", ["ghbdtn", "a\tb", None])
def test_secure_input_stops_everything(ax):
    """Пока программа отвечала, человек мог перейти в поле пароля."""
    desktop = Desktop(ax=ax, selected={"text": "ghbdtn"})
    desktop.secure = lambda: True
    assert desktop.convert() is None
    assert (desktop.typed, desktop.combos) == ([], [])
    assert desktop.clipboard == PNG


def test_secure_input_after_copy_stops_paste():
    desktop = Desktop(selected={"text": "ghbdtn"})
    desktop.secure = lambda: COPY in desktop.combos
    assert desktop.convert() is None
    assert desktop.combos == [COPY] and desktop.clipboard == PNG


@pytest.mark.parametrize("ax", ["a\tb", None])
def test_secure_input_during_save_stops_everything(ax):
    """Большой буфер читается долго: за это время можно перейти в поле пароля."""
    desktop = Desktop(ax=ax, selected={"text": "ghbdtn"})
    desktop.on_save = lambda: setattr(desktop, "secure", lambda: True)
    assert desktop.convert() is None
    assert desktop.combos == []
    assert (desktop.clipboard, desktop.count) == (PNG, 7)


def test_secure_input_during_write_stops_paste():
    desktop = Desktop(ax="a\tb")
    desktop.secure = lambda: desktop.count > 7
    assert desktop.convert() is None
    assert desktop.combos == [] and desktop.clipboard == PNG


# --- AxFocus

class FakeAx:
    """Функции AXUIElement*: ответы по атрибутам, время ответа и заданные пределы."""

    def __init__(self, monkeypatch, focused=(kAXErrorSuccess, "поле"), text=(kAXErrorSuccess, ""),
                 takes=0.0):
        self.answers = {("система", kAXFocusedUIElementAttribute): focused,
                        ("поле", kAXSelectedTextAttribute): text}
        self.takes = takes
        self.now = 50.0
        self.timeouts = {}
        self.asked = []
        monkeypatch.setattr(module, "AXUIElementCreateSystemWide", lambda: "система")
        monkeypatch.setattr(module, "AXUIElementSetMessagingTimeout", self._set_timeout)
        monkeypatch.setattr(module, "AXUIElementCopyAttributeValue", self._copy)

    def _set_timeout(self, element, seconds):
        assert seconds > 0  # 0 вернул бы предел системы, это секунды
        self.timeouts[element] = seconds
        return kAXErrorSuccess

    def _copy(self, element, attribute, out):
        assert out is None and element in self.timeouts
        self.asked.append(attribute)
        self.now += self.takes
        return self.answers[element, attribute]

    def read(self):
        return AxFocus(clock=lambda: self.now).selected_text()


@pytest.mark.parametrize(("answer", "expected"), [
    ((kAXErrorSuccess, "текст"), "текст"),
    ((kAXErrorSuccess, ""), ""),
    ((kAXErrorNoValue, None), ""),
    ((kAXErrorAttributeUnsupported, None), None),
    ((kAXErrorCannotComplete, None), None),
    ((kAXErrorSuccess, None), None),
    ((kAXErrorSuccess, 5), None),
])
def test_ax_answers(monkeypatch, answer, expected):
    assert FakeAx(monkeypatch, text=answer).read() == expected


@pytest.mark.parametrize("focused", [
    (kAXErrorCannotComplete, None), (kAXErrorNoValue, None), (kAXErrorSuccess, None),
])
def test_ax_without_focused_element(monkeypatch, focused):
    """Где курсор, неизвестно — это не «выделения нет»."""
    ax = FakeAx(monkeypatch, focused=focused)
    assert ax.read() is None
    assert ax.asked == [kAXFocusedUIElementAttribute]


def test_ax_limit_is_shared_by_both_requests(monkeypatch):
    ax = FakeAx(monkeypatch, takes=0.15)
    ax.read()
    assert ax.timeouts == {"система": pytest.approx(0.2), "поле": pytest.approx(0.05)}


def test_ax_gives_up_when_time_is_over(monkeypatch):
    ax = FakeAx(monkeypatch, takes=0.25)
    assert ax.read() is None
    assert ax.asked == [kAXFocusedUIElementAttribute]


# --- Pasteboard: элементы настоящие, сам буфер подменён

class FakeBoard:
    def __init__(self):
        self.items = []
        self.count = 1
        self.options = []
        self.accepts = True

    def pasteboardItems(self):
        return self.items

    def changeCount(self):
        return self.count

    def clearContents(self):
        self.items = []
        self.count += 1
        return self.count

    def prepareForNewContentsWithOptions_(self, options):
        self.options.append(options)
        return self.clearContents()

    def writeObjects_(self, items):
        if self.accepts:
            self.items = list(items)
        return self.accepts

    def stringForType_(self, kind):
        return next((item.stringForType_(kind) for item in self.items
                     if kind in item.types()), None)


def make_item(contents):
    item = NSPasteboardItem.alloc().init()
    for kind, data in contents.items():
        assert item.setData_forType_(data, kind)
    return item


def contents(board):
    return [{str(kind): bytes(item.dataForType_(kind)) for kind in item.types()}
            for item in board.items]


@pytest.fixture
def board(monkeypatch):
    board = FakeBoard()
    monkeypatch.setattr(module, "_general_pasteboard", lambda: board)
    return board


def test_all_items_and_types_are_restored(board):
    before = [PNG, {"public.utf8-plain-text": "имя".encode(), "public.file-url": b"file:///a"}]
    board.items = [make_item(one) for one in before]
    pasteboard = Pasteboard()
    saved = pasteboard.save()
    pasteboard.write("привет")
    pasteboard.restore(saved)
    assert contents(board) == before


def test_empty_pasteboard_is_restored_empty(board):
    pasteboard = Pasteboard()
    saved = pasteboard.save()
    pasteboard.write("привет")
    pasteboard.restore(saved)
    assert board.items == []


def test_read_error_is_not_empty_pasteboard(board):
    board.items = None  # так система отвечает при ошибке
    with pytest.raises(OSError):
        Pasteboard().save()


def test_item_without_readable_data_is_error(board):
    class Unreadable:
        def types(self):
            return ["public.png"]

        def dataForType_(self, kind):
            return None

    board.items = [make_item(PNG), Unreadable()]
    with pytest.raises(OSError):
        Pasteboard().save()


def test_item_without_types_is_not_written(board):
    board.items = [make_item({}), make_item(PNG)]
    pasteboard = Pasteboard()
    pasteboard.restore(pasteboard.save())
    assert contents(board) == [PNG]


def test_refused_type_is_logged(board, monkeypatch, caplog):
    """Остальное вернуть всё равно; в журнале ни типа, ни данных."""
    class Picky:
        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            self.kept = {}
            return self

        def types(self):
            return list(self.kept)

        def dataForType_(self, kind):
            return self.kept[kind]

        def setData_forType_(self, data, kind):
            if kind == "public.png":
                return False
            self.kept[kind] = data
            return True

    board.items = [make_item(PNG)]
    pasteboard = Pasteboard()
    saved = pasteboard.save()
    monkeypatch.setattr(module, "NSPasteboardItem", Picky)
    pasteboard.restore(saved)
    assert contents(board) == [{"public.tiff": b"II*"}]
    assert len(caplog.records) == 1
    assert "public.png" not in caplog.text and "PNG-data" not in caplog.text


def test_type_without_data_is_skipped(board):
    """Программа, обещавшая данные, могла уже закрыться."""
    class Promised:
        def types(self):
            return ["public.png", "public.html"]

        def dataForType_(self, kind):
            return b"<b>" if kind == "public.html" else None

    board.items = [Promised()]
    pasteboard = Pasteboard()
    pasteboard.restore(pasteboard.save())
    assert contents(board) == [{"public.html": b"<b>"}]


def test_write_is_transient_and_local(board):
    pasteboard = Pasteboard()
    pasteboard.write("привет")
    [written] = contents(board)
    assert written == {str(NSPasteboardTypeString): "привет".encode(), TRANSIENT: b""}
    assert TRANSIENT == "org.nspasteboard.TransientType"
    assert board.options == [module.NSPasteboardContentsCurrentHostOnly]
    assert pasteboard.text() == "привет"
    assert pasteboard.change_count() == board.count


def test_text_of_picture_is_none(board):
    board.items = [make_item(PNG)]
    assert Pasteboard().text() is None


def test_refused_write_is_error(board):
    """Иначе Cmd+V вставил бы пустоту вместо выделения."""
    board.accepts = False
    with pytest.raises(OSError) as info:
        Pasteboard().write("тайна")
    assert "тайна" not in str(info.value)
