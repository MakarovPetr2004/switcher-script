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
        self.copied_at = None
        self.typed = []
        self.combos = []
        self.pasted = []
        self.restored = 0
        self.reads = 0  # сколько раз читали буфер
        self.fail_on = None
        self.on_paste = lambda: None
        self.secure = lambda: False

    def put(self, contents):
        self.clipboard = contents
        self.count += 1

    # ax
    def selected_text(self):
        return self.ax_text

    # layouts
    def table(self):
        return self.symbols

    # emitter
    def type_text(self, text):
        self.typed.append(text)

    def combo(self, *codes):
        if codes == self.fail_on:
            raise OSError("тайна")
        self.combos.append(codes)
        if codes == COPY and self.selected is not None:
            self.copied_at = self.now + self.copy_after
            self._tick()
        if codes == PASTE:
            self.pasted.append(self.clipboard)
            self.on_paste()

    # pasteboard
    def save(self):
        self.reads += 1
        return self.clipboard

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
        if self.copied_at is not None and self.now >= self.copied_at - 1e-9:
            self.copied_at = None
            self.put(self.selected)

    def convert(self):
        return MacSelection(self, self, self, self, sleep=self.sleep,
                            secure_input=self.secure).convert_if_selected()


# --- через «Универсальный доступ»

def test_ax_text_is_typed_without_clipboard():
    desktop = Desktop(ax="ghbdtn")
    assert desktop.convert() == "ru"
    assert desktop.typed == ["привет"]
    assert (desktop.combos, desktop.reads, desktop.count) == ([], 0, 7)


def test_russian_becomes_english():
    desktop = Desktop(ax="руддщ")
    assert desktop.convert() == "us"
    assert desktop.typed == ["hello"]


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
    board.items = None  # так система отвечает при ошибке
    pasteboard = Pasteboard()
    saved = pasteboard.save()
    pasteboard.write("привет")
    pasteboard.restore(saved)
    assert board.items == []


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
