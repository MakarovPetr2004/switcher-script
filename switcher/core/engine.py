"""Движок: события ввода -> действия через порты. Без ввода-вывода и платформенного кода."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from switcher.core.detector import TypedKey, as_typed_core, decide, other
from switcher.core.dictionary import Dictionary
from switcher.core.events import Act, Click, FocusChanged, Key, LayoutChanged
from switcher.core.guard import log_failure
from switcher.core.keymap import PC_TABLE, PRINTABLE_CODES, KeyTable, Stroke
from switcher.core.ports import Emitter, Layouts, Selection
from switcher.core.rules import AppRules, Mode
from switcher.core.store import ExceptionStore, StateStore
from switcher.core.taps import TapDetector
from switcher.core.tracker import WordTracker

_SHIFTS = frozenset({"ShiftLeft", "ShiftRight"})
# Зажатая клавиша из этого набора делает любое нажатие комбинацией, а не набором текста.
_COMBO_MODIFIERS = frozenset({
    "ControlLeft", "ControlRight", "AltLeft", "AltRight", "MetaLeft", "MetaRight",
})
# Слово, завершённое пробелом, переписываем, не трогая пробел: исправление идёт на нажатии
# пробела, физическая клавиша ещё зажата, и тот же KEY_SPACE от виртуальной клавиатуры
# композитор игнорирует (состояние клавиш на seat общее) — пробел бы пропал.
# Поэтому курсор шагает влево за пробел до стирания и вправо — после печати.
_LEFT = (Stroke("ArrowLeft", False),)
_RIGHT = [Stroke("ArrowRight", False)]


@dataclass(frozen=True)
class _AutoFix:
    """Автоисправление: исходное слово (клавиши и раскладки до правки) и переписанная часть."""

    word: tuple[TypedKey, ...]
    start: int

    @property
    def rewritten(self) -> int:
        return len(self.word) - self.start


class Engine:
    def __init__(
        self,
        emitter: Emitter,
        layouts: Layouts,
        selection: Selection,
        dicts: Mapping[str, Dictionary],
        rules: AppRules,
        exceptions: ExceptionStore,
        state: StateStore,
        table: KeyTable = PC_TABLE,
        may_edit: Callable[[], bool] = lambda: True,
        skip_after_unseen_erase: bool = True,
    ) -> None:
        self._emitter = emitter
        self._layouts = layouts
        self._selection = selection
        self._dicts = dicts
        self._rules = rules
        self._exceptions = exceptions
        self._state = state
        self._table = table
        # можно ли начать правку сейчас: спрашиваем один раз на правку, до смены раскладки
        self._may_edit = may_edit

        # False — исправлять и слово, перед которым стёрли текст, набранный не при нас. Цена:
        # если старое слово стёрли не целиком, его допечатанный конец сойдёт за целое слово
        self._tracker = WordTracker(skip_after_unseen_erase)
        self._taps = TapDetector()
        self._focus = FocusChanged("")  # окно ещё не известно — пустой класс
        self._mode = rules.mode_for("")
        self._layout = layouts.current()
        self._layout_before_tap = self._layout
        # первый тап двойного переключил раскладку (Single Shift мог быть выключен)
        self._tap_switched = False
        self._shift_held: set[str] = set()
        self._combo_held: set[str] = set()
        # свежее автоисправление: после него не было других клавиш (для отката двойным тапом)
        self._last_auto: _AutoFix | None = None
        # автоисправление, которое человек может стереть и набрать заново (самообучение)
        self._learn: _AutoFix | None = None

    def toggle_auto(self) -> bool:
        enabled = not self._state.auto_enabled
        self._state.set_auto(enabled)
        return enabled

    def set_auto(self, enabled: bool) -> None:
        self._state.set_auto(enabled)

    def set_single_shift(self, enabled: bool) -> None:
        self._state.set_single_shift(enabled)

    def state(self) -> tuple[bool, bool]:
        """(автоисправление, переключение одиночным Shift)."""
        return self._state.auto_enabled, self._state.single_shift

    def reload_rules(self, rules: AppRules) -> None:
        """Новые правила программ; режим сразу пересчитывается для текущего окна."""
        self._rules = rules
        self._mode = rules.mode_for(self._focus.app_class, self._focus.fullscreen)

    def set_table(self, table: KeyTable) -> None:
        """Символы клавиш изменились (другой набор раскладок в системе)."""
        self._table = table

    def lose_position(self) -> None:
        """Место курсора неизвестно: текущее слово не исправлять, свежее автоисправление
        не откатывать (стёрли бы чужой текст). Следующее слово после пробела — как обычно."""
        self._reset_word()
        self._tracker.mark_unknown()

    def mid_word(self) -> bool:
        """Набирается ли сейчас слово: начало его уже на экране."""
        return self._tracker.mid_word()

    def handle(self, ev: Key | Click | LayoutChanged | FocusChanged) -> None:
        if isinstance(ev, LayoutChanged):
            self._layout = ev.layout
        elif isinstance(ev, FocusChanged):
            self._focus = ev
            self._mode = self._rules.mode_for(ev.app_class, ev.fullscreen)
            self._taps.reset()
            # отпускание могло уйти мимо (экран блокировки, захват ввода): не держать залипшими
            self._shift_held.clear()
            self._combo_held.clear()
            self._reset_word()
        elif isinstance(ev, Click):
            self._taps.feed(ev)
            self._reset_word()
        else:
            self._handle_key(ev)

    # --- ввод ---

    def _reset_word(self) -> None:
        self._tracker.reset()
        self._last_auto = None
        self._learn = None

    def _handle_key(self, ev: Key) -> None:
        tap = self._taps.feed(ev)
        if ev.code in _SHIFTS:
            if ev.act is Act.DOWN:
                self._shift_held.add(ev.code)
            elif ev.act is Act.UP:
                self._shift_held.discard(ev.code)
            if tap == "single":
                self._single_tap()
            elif tap == "double":
                self._double_tap()
            return
        if ev.act is Act.UP:
            self._combo_held.discard(ev.code)
            return
        # DOWN или REPEAT не-Shift: откат автоисправления больше не к месту
        self._last_auto = None
        if self._combo_held and ev.code not in _COMBO_MODIFIERS:
            self._reset_word()
            return
        if ev.code in _COMBO_MODIFIERS:
            self._combo_held.add(ev.code)
            return
        self._feed_tracker(ev.code)

    def _feed_tracker(self, code: str) -> None:
        if code not in PRINTABLE_CODES and code != "Backspace" and code != "CapsLock":
            # Enter, Tab, Esc, стрелки и т.п.: позиция курсора больше не известна
            self._reset_word()
            return
        erased = self._tracker.erased_since_end
        end = self._tracker.feed_key(code, bool(self._shift_held), self._layout)
        if end is None:
            return
        learn, self._learn = self._learn, None
        if self._mode is not Mode.AUTO or not self._state.auto_enabled:
            return
        word = end.word
        if learn is not None and erased >= learn.rewritten + 1 and tuple(word) == learn.word:
            # исправленное слово стёрли и набрали заново как было — человек хотел именно его
            self._exceptions.add(as_typed_core(word, self._table))
            return
        if end.skip:
            return
        fix = decide(word, self._dicts, self._exceptions, self._table)
        if fix is None or not self._may_edit():
            return
        # сначала раскладка: если переключить не удалось, слово на экране не тронуто
        self._set_layout(fix.target_layout)
        self._emitter.replace(len(word) - fix.start,
                              [k.stroke for k in word[fix.start:]] + _RIGHT, before=_LEFT)
        self._tracker.relayout(
            [k.layout for k in word[: fix.start]] + [fix.target_layout] * (len(word) - fix.start)
        )
        self._last_auto = self._learn = _AutoFix(tuple(word), fix.start)

    # --- тапы ---

    def _set_layout(self, code: str) -> None:
        self._layouts.set(code)
        self._layout = code

    def _single_tap(self) -> None:
        self._tap_switched = False
        if self._mode is Mode.OFF or not self._state.single_shift:
            return
        self._layout_before_tap = self._layout
        self._set_layout(other(self._layout))
        self._tap_switched = True

    def _double_tap(self) -> None:
        if self._mode is Mode.OFF:
            return
        if self._tap_switched:
            self._set_layout(self._layout_before_tap)  # отменить первый тап
        # порядок: откат свежего автоисправления; слово из трекера — без буфера обмена
        # (Ctrl+C без выделения в редакторах копирует строку, в терминалах — прерывание);
        # выделение — только когда слова под курсором трекер не знает
        if self._last_auto is not None:
            if self._may_edit():
                self._undo_auto(self._last_auto)
            return
        if self._tracker.word():
            if self._may_edit():
                self._convert_last_word()
            return
        if (self._mode in (Mode.AUTO, Mode.MANUAL)
                and self._rules.selection_allowed(self._focus.app_class) and self._may_edit()):
            language = self._selection.convert_if_selected()
            if language is not None:
                self._set_layout(language)
                self._reset_word()  # текст вокруг курсора заменён

    def _undo_auto(self, fix: _AutoFix) -> None:
        """Вернуть слово как было набрано и запомнить его в исключениях."""
        # переписанная часть — до двух смен раскладки: печатаем отрезками, каждый в своей;
        # стирание и шаг влево за пробел идут в одной пачке с первым отрезком, уже после его
        # раскладки; шаг вправо — в последней пачке
        segments: list[tuple[str, list[Stroke]]] = []
        for key in fix.word[fix.start:]:
            if not segments or segments[-1][0] != key.layout:
                segments.append((key.layout, []))
            segments[-1][1].append(key.stroke)
        segments[-1][1].extend(_RIGHT)
        erase, before = fix.rewritten, _LEFT
        for layout, strokes in segments:
            self._set_layout(layout)
            self._emitter.replace(erase, strokes, before=before)
            erase, before = 0, ()
        self._tracker.relayout([k.layout for k in fix.word])
        # сначала забыть исправление: если запись исключения упадёт, повторный двойной тап
        # не должен напечатать слово ещё раз
        self._last_auto = None
        self._learn = None
        self._exceptions.add(as_typed_core(fix.word, self._table))

    def _convert_last_word(self) -> None:
        """Переписать слово под курсором: однородное — целиком в другую раскладку,
        смешанное — хвост (с первой клавиши в другой раскладке) в раскладку первой клавиши.
        Слово из исключений человек перевёл сам — значит, исправлять его снова можно."""
        completed = not self._tracker.current
        word = self._tracker.word()
        as_typed = as_typed_core(word, self._table)  # до relayout: он меняет слово на месте
        first = word[0].layout
        start = next((i for i, k in enumerate(word) if k.layout != first), None)
        if start is None:
            start, target = 0, other(first)
        else:
            target = first
        strokes = [k.stroke for k in word[start:]]
        self._set_layout(target)
        if completed:  # слово уже завершено пробелом: шагаем за него, сам пробел не трогаем
            self._emitter.replace(len(word) - start, strokes + _RIGHT, before=_LEFT)
        else:
            self._emitter.replace(len(word) - start, strokes)
        self._tracker.relayout([k.layout for k in word[:start]] + [target] * (len(word) - start))
        self._tracker.mark_manual()
        try:
            self._exceptions.remove(as_typed)
        except (OSError, ValueError) as exc:  # слово на экране уже переведено
            log_failure("слово не убрано из исключений", exc)
