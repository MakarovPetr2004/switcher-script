"""Разбор очереди перехвата: события по порядку кормят движок в главном потоке.

Главное правило: лучше пропустить исправление, чем испортить текст. Правка начинается, только
если после пробела или тапа больше ничего не произошло; нажатие, пришедшее во время правки,
лишает движок места курсора.
"""

import threading
import time
from collections import deque
from collections.abc import Callable

from switcher.core.engine import Engine
from switcher.core.events import Act, Click, FocusChanged, Key, LayoutChanged
from switcher.core.guard import Event, guarded, log_failure
from switcher.core.keymap import PRINTABLE_CODES
from switcher.core.ports import Layouts
from switcher.macos.tap import MODIFIERS, Press, TapLost

MAX_AGE = 0.3  # секунды: правку по более старому событию не начинаем
_NOT_A_TAP = 1.0  # секунды: заведомо дольше тапа Shift
_COMBO_MODIFIERS = MODIFIERS - {"ShiftLeft", "ShiftRight"}  # нажатие с ними — сочетание
# При удержании macOS показывает одну букву или меню акцентов, а повторы всё равно присылает.
# Пробел повторяется и на экране.
_REPEAT_UNSEEN = PRINTABLE_CODES - {"Space"}

Item = Key | Press | Click | LayoutChanged | FocusChanged | TapLost


def _is_press(item: Item) -> bool:
    """Нажатие, которое может изменить текст или место курсора."""
    if isinstance(item, Press):
        return True
    if isinstance(item, Key):
        return item.act is not Act.UP and item.code not in MODIFIERS
    return isinstance(item, Click)


def _blocks_edit(item: Item) -> bool:
    """Ждёт в очереди — правку не начинать. Кроме нажатий это смена окна и раскладки и сбой
    перехвата: печать попала бы не туда или не в той раскладке."""
    return _is_press(item) or not isinstance(item, Key)


class Pump:
    """put — из любого потока, остальное — только из главного."""

    def __init__(self, engine: Engine, layouts: Layouts, secure_input: Callable[[], bool],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._engine = engine
        self._layouts = layouts
        self._secure_input = secure_input
        self._clock = clock
        self._handle = guarded(self._feed)
        self._held: set[str] = set()  # модификаторы, зажатые по мнению движка

        self._lock = threading.Lock()  # очередь и счётчик меняются вместе
        self._queue: deque[Item] = deque()
        self._blocking = 0  # сколько событий в очереди не дают начать правку
        self._activity = 0  # сколько таких событий пришло за всё время

        self._draining = False
        self._current: Item | None = None  # событие, которое разбирается
        self._edited_until = float("-inf")
        self._focus = FocusChanged("")
        # Сон: уведомления о нём, о смене окна и о пробуждении приходят в любом порядке, а смена
        # окна снимает метку движка. Поэтому помним сами до первого нажатия в программе; сочетания
        # (Cmd+S) не в счёт: по ним движок тоже забывает и слово, и метку. Так же помним сбой
        # перехвата.
        self._word_cut = False  # слово не закончили, а движок о нём забыл
        self._skip_first = False  # первое слово не исправлять
        self._doubt = False  # тоже, но пропуск снимут, если нажатий мимо перехвата не было
        self._letter_held = False  # в слове удерживали букву: сколько их на экране, неизвестно
        # до первой проверки раскладка неизвестна: программа могла стартовать на третьей
        self._suspended = True
        # в очереди прошла смена на третью раскладку, обратной ещё не было
        self._third_layout = False
        self._check_failed = False

    def put(self, event: Item) -> None:
        blocks = _blocks_edit(event)
        with self._lock:
            self._queue.append(event)
            self._blocking += blocks
            self._activity += blocks

    def activity(self) -> int:
        """Счётчик действий человека: растёт сразу, до разбора очереди. Модификаторы и
        отпускания не в счёт, а смена окна и сбой перехвата — в счёт."""
        with self._lock:
            return self._activity

    def focus(self, event: FocusChanged) -> None:
        """Сменилось активное окно: встаёт в очередь за уже пришедшими нажатиями."""
        self.put(event)

    def app_class(self) -> str:
        """Программа, в которой сейчас работает движок."""
        return self._focus.app_class

    def wake_up(self) -> None:
        """Mac проснулся: слово, начатое до сна, могут продолжить, за целое его не принимать."""
        self.drain()
        self._skip_first |= self._word_cut or self._engine.mid_word()

    def doubt_first_word(self) -> None:
        """Неизвестно, не прошло ли нажатие мимо: первое слово в программе не исправлять,
        сколько бы раз до него ни сменилось окно, пока resolve_doubt не снимет пропуск."""
        self._doubt = True

    def resolve_doubt(self, missed: bool) -> None:
        """Стало известно, прошло ли нажатие мимо. Первое слово уже начали — поздно."""
        self._skip_first |= self._doubt and missed
        self._doubt = False

    def edited(self, start: float, end: float) -> None:
        """Отправитель печатал с start до end (часы Pump). Может прийти несколько раз за событие.

        Помним только конец: may_edit пустил правку при пустой очереди, значит любое нажатие
        не позже конца, разобранное потом, движок до правки не видел. Так отрезки одной правки
        сливаются в одно окно, а нажатие, чуть опоздавшее в очередь, тоже не теряется.
        """
        self._edited_until = max(self._edited_until, end)

    def may_edit(self) -> bool:
        """Можно ли начать правку по событию, которое сейчас разбирается."""
        current = self._current
        if not isinstance(current, Key):
            return False
        if current.t <= self._edited_until or self._clock() - current.t > MAX_AGE:
            return False
        if not self._usable_layout():
            return False
        with self._lock:  # последним: нажатие могло прийти и во время проверок выше
            return self._blocking == 0

    def drain(self) -> None:
        """Разобрать накопленное. Звать и по таймеру: в защищённом поле событий может не быть,
        а вход в него и выход надо заметить."""
        if self._draining:  # печать прокрутила цикл Qt: очередь доберёт внешний вызов
            return
        self._draining = True
        try:
            while True:
                item = self._take()
                self._update_suspension(item)
                if item is None:
                    return
                self._current = item.key if isinstance(item, Press) else item
                self._dispatch(item)
        finally:
            self._current = None
            self._draining = False

    def _take(self) -> Item | None:
        with self._lock:
            if not self._queue:
                return None
            item = self._queue.popleft()
            self._blocking -= _blocks_edit(item)
            return item

    def _dispatch(self, item: Item) -> None:
        if isinstance(item, FocusChanged):
            self._focus = item
        lost = isinstance(item, TapLost) and not item.stopped  # нажатия могли пройти мимо
        self._skip_first |= lost
        if self._suspended:
            return
        if isinstance(item, TapLost):
            cut = self._engine.mid_word()
            self._handle(self._focus)
            if lost or cut:  # начало слова на экране: хвост за целое слово не принимать
                self._engine.lose_position()
            return
        if isinstance(item, Press):
            if self._focus.app_class:  # иначе это экран блокировки: в слово клавиша не попала
                if item.held & _COMBO_MODIFIERS:
                    self._word_cut |= self._engine.mid_word()
                else:
                    if self._skip_first or self._doubt:
                        self._engine.lose_position()
                    self._word_cut = self._skip_first = self._doubt = False
            self._sync_modifiers(item)
            item = item.key
        # до разбора: правка, которую начнёт само это нажатие, места курсора не лишает
        during_edit = _is_press(item) and item.t <= self._edited_until
        self._handle(item)
        if during_edit:
            self._engine.lose_position()

    def _feed(self, event: Event) -> None:
        if isinstance(event, FocusChanged):
            self._word_cut |= self._engine.mid_word()
            self._held.clear()  # движок тоже забывает зажатые клавиши
        elif isinstance(event, Key) and event.code in MODIFIERS:
            if event.act is Act.UP:
                self._held.discard(event.code)
            else:
                self._held.add(event.code)
        try:
            self._engine.handle(event)
        except Exception:
            # ошибка могла случиться посреди правки: что осталось на экране, неизвестно
            self._engine.lose_position()
            raise
        if isinstance(event, Key) and event.act is Act.REPEAT and event.code in _REPEAT_UNSEEN:
            self._letter_held = True
        if self._letter_held:  # до конца слова: иначе его хвост сошёл бы за целое
            self._letter_held = self._engine.mid_word()
            if self._letter_held:
                self._engine.lose_position()

    def _sync_modifiers(self, press: Press) -> None:
        """Дослать движку нажатия и отпускания модификаторов, которых он не видел.

        Смена окна и сбой перехвата забывают зажатые клавиши, а Cmd может быть ещё зажат:
        без него V из Cmd+V стала бы буквой слова, и правка стёрла бы лишний символ.
        Время отодвинуто от нажатия, чтобы досланный Shift не сошёл за тап.
        """
        for code in sorted(self._held - press.held):
            self._handle(Key(code, Act.UP, press.key.t + _NOT_A_TAP))
        for code in sorted(press.held - self._held):
            self._handle(Key(code, Act.DOWN, press.key.t - _NOT_A_TAP))

    # --- приостановка: защищённый ввод или третья раскладка

    def _usable_layout(self) -> str:
        """Раскладка, в которой движку можно работать; "" — нельзя или узнать не удалось."""
        try:
            layout = "" if self._secure_input() else self._layouts.current()
        except Exception as exc:
            if not self._check_failed:  # таймер спрашивает постоянно: одна запись на сбой
                log_failure("не удалось проверить защищённый ввод и раскладку", exc)
            self._check_failed = True
            return ""
        self._check_failed = False
        return layout

    def _update_suspension(self, item: Item | None) -> None:
        """Заметить вход и выход перед разбором item (None — очередь пуста)."""
        if isinstance(item, LayoutChanged):
            self._third_layout = not item.layout
        elif item is None:
            self._third_layout = False  # очередь догнала систему: верим текущей раскладке
        layout = "" if self._third_layout else self._usable_layout()
        suspended = not layout
        if suspended == self._suspended:
            return
        self._suspended = suspended
        # повтор окна сбрасывает слово, тапы и зажатые клавиши: отпускания могли пройти мимо
        self._handle(self._focus)
        if not suspended:
            self._handle(LayoutChanged(layout))
