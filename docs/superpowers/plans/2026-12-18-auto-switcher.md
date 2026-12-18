# Автопереключатель раскладки — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Автоисправление слов в чужой раскладке, Shift-тапы как у Caramba и
точная установка раскладки после любой конвертации — на KDE Plasma 6 / Wayland.

**Architecture:** Платформенно-независимое ядро `switcher/core` (трекер слова,
детектор, тапы, правила, движок) принимает абстрактные события и возвращает
действия. Linux-адаптеры `switcher/linux` дают события (root-служба `inputd`
читает evdev), исполняют действия (ydotool, DBus KDE) и сообщают активное окно
(KWin-скрипт). Root-служба сама запускает демон от имени пользователя и отдаёт
ему события через унаследованный `socketpair` — сокета в файловой системе нет.

**Tech Stack:** Python 3.14, pytest, python-evdev 2.0, dbus-fast (asyncio),
libhunspell через ctypes, tomllib, ydotool, busctl, KWin JS scripting (Plasma 6).

**Spec:** `docs/superpowers/specs/2026-12-18-auto-switcher-design.md`

## Global Constraints

- Раскладки: индексы брать из `getLayoutsList()` по коду (`us`, `ru`), не хардкодить 0/1.
- Тап Shift: нажатие→отпускание < **0,3 с**, без других клавиш и кликов между; двойной тап — второй тап в течение **0,3 с** после отпускания первого.
- Слово завершает **только пробел**. Enter, Tab, Esc, стрелки, Home/End/PgUp/PgDn, Ctrl/Alt/Super-комбинации, клик мыши, смена окна — только сброс.
- Не исправлять: < 3 букв, есть цифры, всё ЗАГЛАВНЫМИ, похоже на URL/почту, в исключениях.
- Режимы программ `auto | manual | terminal | off`; неизвестная программа — `manual`.
- Нажатия клавиш никогда не пишутся на диск и в лог (ни в inputd, ни в демоне, ни в отладочном выводе). Логировать можно только классы окон и служебные события.
- Код, который получает нажатия, запускается **только** из `/usr/local/lib/switcher` (root-owned), интерпретатором `/usr/bin/python3 -I`; системные пакеты `python-evdev`, `python-dbus-fast` из pacman. Никакого кода из `~/PycharmProjects` или poetry-venv в цепочке с нажатиями.
- `inputd` отказывается стартовать, если `/proc/sys/kernel/yama/ptrace_scope` отсутствует или равен `0`.
- Без `EVIOCGRAB`. События от устройства `ydotoold virtual device` игнорируются.
- Автоисправление не трогает буфер обмена.
- Ядро (`switcher/core`) не импортирует ничего из `switcher/linux`, evdev, dbus.
- sudo из чата только `sudo -A …`, после каждой — `sudo -k`. Эмуляцию ввода (`ydotool key/type`, режим Pause по умолчанию) из чата **не запускать**; полный флоу проверяет человек.
- Тесты: `poetry run pytest` из корня репозитория.

## Review Focus

1. **Автоповтор клавиши** (зажатая буква, зажатый Backspace) — трекер должен учитывать каждый повтор как нажатие, иначе длина слова и число Backspace разойдутся. → тест в Task 5.
2. **Капс/Shift внутри слова** («Привет» набран как `Ghbdtn`) — исправление должно повторить регистр клавиша-в-клавишу, а ЗАГЛАВНОЕ слово не трогать. → тесты в Task 2 и Task 4.
3. **Раскладка, сменённая Caps Lock посреди слова, без набора** — следующий символ должен записаться в трекер в новой раскладке (слушать `layoutChanged`, плюс сам Caps Lock). → тест в Task 5.
4. **Отключение/подключение клавиатуры** (USB, донгл геймпада) — inputd не падает и подхватывает новое устройство; геймпад не считается клавиатурой. → тест в Task 9.
5. **Демон умер или сессия закрыта** — inputd перезапускает его, а без сессии ждёт; события без живого демона выбрасываются, не копятся. → тест в Task 9.

---

### Task 0: Подготовка репозитория

- [ ] **Step 1:** В `switcher_script` есть незакоммиченная правка (бинарный буфер обмена, тесты `TestBinaryClipboard`). Спросить человека, закоммитить ли её отдельным коммитом до начала работ; без согласия не начинать.
- [ ] **Step 2:** Создать каталог-пакет: `switcher/__init__.py`, `switcher/core/__init__.py`, `switcher/linux/__init__.py`, `tests/` (+ `tests/conftest.py`, добавляющий корень репо в `sys.path`). Перенести `test_convert_layout.py` → `tests/test_convert_layout.py`.
- [ ] **Step 3:** `poetry add dbus-fast` и `poetry add --group dev evdev` (evdev нужен только для тестов адаптера кодов клавиш; если сборка не идёт — тесты, импортирующие evdev, пропускаются через `pytest.importorskip`).
- [ ] **Step 4:** Run `poetry run pytest -q` — Expected: все старые тесты PASS.
- [ ] **Step 5:** Commit `chore: package layout for auto switcher`.

---

### Task 1: Точная установка раскладки в Pause-флоу (пункт 1 человека)

**Files:**
- Create: `switcher/linux/kde_layout_cli.py`
- Modify: `convert_layout.py` (`clipboard_flow`, `main`: убрать `--fix-layout` с Caps Lock)
- Test: `tests/test_kde_layout_cli.py`, `tests/test_convert_layout.py`

**Interfaces:**
- Produces:
  - `layout_index(code: str, run=subprocess.run) -> int` — индекс раскладки `us`/`ru` из `busctl --user --json=short call org.kde.keyboard /Layouts org.kde.KeyboardLayouts getLayoutsList`.
  - `set_layout(code: str, run=subprocess.run) -> None` — `busctl --user call org.kde.keyboard /Layouts org.kde.KeyboardLayouts setLayout u <idx>`.
  - `result_language(text: str) -> str` в `convert_layout.py`: `"ru"` если в тексте больше кириллицы, чем латиницы, иначе `"us"`.
  - `clipboard_flow(...)` после вставки вызывает `set_layout(result_language(result))`.

- [ ] **Step 1: Failing tests**

```python
def test_layout_index_parses_busctl_json():
    out = '{"type":"a(sss)","data":[[["us","","English (US)"],["ru","","Russian"]]]}'
    run = fake_run(stdout=out)
    assert layout_index("ru", run=run) == 1
    assert layout_index("us", run=run) == 0

def test_layout_index_unknown_code_raises():
    with pytest.raises(LookupError): layout_index("de", run=fake_run(stdout=OUT))

def test_set_layout_calls_busctl_with_index(): ...  # argv заканчивается на ["setLayout", "u", "1"]

def test_result_language():
    assert result_language("привет мир") == "ru"
    assert result_language("hello") == "us"
    assert result_language("привет hello world") == "us"

def test_clipboard_flow_sets_layout_of_result(...):  # mock subprocess: wl-paste → "ghbdtn"; ожидаем set_layout("ru") после ydotool Ctrl+V
def test_fix_layout_flag_removed(): # argparse больше не знает --fix-layout
```

- [ ] **Step 2:** Run `poetry run pytest tests/test_kde_layout_cli.py tests/test_convert_layout.py -q` — Expected: FAIL (нет модуля/функций).
- [ ] **Step 3:** Реализовать. Ошибку `set_layout` (KDE недоступен) — в stderr, флоу не падает.
- [ ] **Step 4:** Run тесты — Expected: PASS. Проверить на живой системе (без эмуляции ввода): `poetry run python -c "from switcher.linux.kde_layout_cli import layout_index; print(layout_index('ru'))"` → `1`.
- [ ] **Step 5:** Попросить человека нажать Pause на выделенном `ghbdtn` и проверить, что раскладка стала русской.
- [ ] **Step 6:** Commit `feat: set exact keyboard layout after conversion`.

---

### Task 2: Физическая раскладка (keymap)

**Files:**
- Create: `switcher/core/keymap.py`
- Test: `tests/core/test_keymap.py`

**Interfaces:**
- Produces:
  - Коды физических клавиш — строки W3C `KeyboardEvent.code`: `"Backquote"`, `"Digit1"`…`"Digit0"`, `"Minus"`, `"Equal"`, `"KeyQ"`…`"BracketRight"`, `"KeyA"`…`"Quote"`, `"Backslash"`, `"KeyZ"`…`"Slash"`, `"Space"`.
  - `@dataclass(frozen=True) class Stroke: code: str; shift: bool`
  - `char(stroke: Stroke, layout: str) -> str | None` — символ клавиши в `"us"`/`"ru"`; `None` для не-символьных клавиш.
  - `render(strokes: Sequence[Stroke], layout: str) -> str`
  - `PRINTABLE_CODES: frozenset[str]`
- Русские символы берутся через `convert_layout.EN_TO_RU` от английского символа клавиши (одна таблица соответствий на проект).

- [ ] **Step 1: Failing tests**

```python
def S(text_us):  # helper: строка us-символов → strokes (заглавная/шифтовый символ → shift=True)
def test_render_ru(): assert render(S("ghbdtn"), "ru") == "привет"
def test_render_case(): assert render(S("Ghbdtn"), "ru") == "Привет"
def test_render_punct_keys_are_letters_in_ru(): assert render(S(",.hj"), "ru") == "бюро"
def test_shifted_digit(): assert char(Stroke("Digit2", True), "ru") == '"' and char(Stroke("Digit2", True), "us") == "@"
def test_roundtrip_all_printable(): для каждого code и shift: render us→ru совпадает с convert_text(..., "en2ru")
```

- [ ] **Step 2:** Run — Expected: FAIL.
- [ ] **Step 3:** Реализовать (таблица `code → (us, us_shift)`).
- [ ] **Step 4:** Run — Expected: PASS.
- [ ] **Step 5:** Commit `feat(core): physical keymap`.

---

### Task 3: Словари hunspell

**Files:**
- Create: `switcher/core/dictionary.py` (Protocol), `switcher/linux/hunspell.py` (ctypes)
- Test: `tests/linux/test_hunspell.py`

**Interfaces:**
- Produces:
  - `class Dictionary(Protocol): def check(self, word: str) -> bool`
  - `class Hunspell: def __init__(self, aff: Path, dic: Path)`, `check(word) -> bool` — `ctypes.CDLL("libhunspell-1.7.so.0")`, `Hunspell_create/Hunspell_spell/Hunspell_destroy`; слово кодировать в кодировку словаря (`Hunspell_get_dic_encoding`).
  - `load_dictionaries() -> dict[str, Dictionary]` — `{"us": en_US, "ru": ru_RU}` из `/usr/share/hunspell/`.

- [ ] **Step 1:** Поставить словари: `sudo -A pacman -S --needed hunspell-ru hunspell-en_us`, затем `sudo -k`.
- [ ] **Step 2: Failing tests**

```python
def test_ru_inflected(): assert d["ru"].check("исправление") and d["ru"].check("исправлениями")
def test_en(): assert d["us"].check("hello")
def test_garbage(): assert not d["us"].check("ghbdtn") and not d["ru"].check("руддщ")
def test_case_insensitive_capitalized(): assert d["ru"].check("Привет")
```
- [ ] **Step 3:** Run — FAIL. **Step 4:** Implement. **Step 5:** Run — PASS.
- [ ] **Step 6:** Commit `feat: hunspell dictionaries via ctypes`.

---

### Task 4: Детектор

**Files:**
- Create: `switcher/core/detector.py`
- Test: `tests/core/test_detector.py`

**Interfaces:**
- Consumes: `Stroke`, `render` (Task 2); `Dictionary` (Task 3).
- Produces:
  - `@dataclass(frozen=True) class TypedKey: stroke: Stroke; layout: str`
  - `@dataclass(frozen=True) class Fix: start: int; target_layout: str` — переписать ключи `word[start:]` в раскладке `target_layout` (`start=0` — всё слово).
  - `decide(word: Sequence[TypedKey], dicts: Mapping[str, Dictionary], exceptions: Container[str]) -> Fix | None`
  - `other(layout: str) -> str`

Правила (из спеки): текст для словаря — `render` без ведущих/хвостовых не-букв; не исправлять < 3 букв, цифры, все буквы заглавные, содержит `@`, `://`, `www.`; слово в своей раскладке есть в исключениях. Однородное слово в L: исправить на `other(L)`, если `text_L` нет в `dicts[L]`, а `text_other` есть в `dicts[other]`. Смешанное: `start` = индекс первой клавиши, чья раскладка отличается от раскладки первой клавиши; кандидат = `render(word[:start], Lp) + render(word[start:], Lp)`; исправить на `Lp`, если «как набрано» нет в словаре, а кандидат есть в `dicts[Lp]`. Больше двух смен раскладки внутри слова — `None`.

- [ ] **Step 1: Failing tests**

```python
def test_wrong_layout_word(): assert decide(W("ghbdtn","us"), D, set()) == Fix(0,"ru")
def test_correct_english_untouched(): assert decide(W("hello","us"), D, set()) is None
def test_mixed_word(): assert decide(W("Авто","ru")+W("bcghfdktybt","us"), D, set()) == Fix(4,"ru")
def test_short(): assert decide(W("nj","us"), D, set()) is None          # «то»
def test_all_caps(): assert decide(W("FGB","us"), D, set()) is None       # АПИ-подобное
def test_digits(): assert decide(W("ghbdtn2","us"), D, set()) is None
def test_url(): assert decide(W("https://ya.ru","us"), D, set()) is None
def test_exception(): assert decide(W("ghbdtn","us"), D, {"ghbdtn"}) is None
def test_trailing_punct(): assert decide(W("ghbdtn!","us"), D, set()) == Fix(0,"ru")
def test_capitalized(): assert decide(W("Ghbdtn","us"), D, set()) == Fix(0,"ru")
```
(`D` — фейковые словари на `set`, чтобы тесты не зависели от hunspell; плюс один интеграционный тест с `load_dictionaries()` на `ghbdtn` и `Автоbcghfdktybt`, `pytest.skip` если словарей нет.)
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run — PASS.
- [ ] **Step 5:** Commit `feat(core): wrong-layout detector`.

---

### Task 5: Трекер слова и Shift-тапы

**Files:**
- Create: `switcher/core/events.py`, `switcher/core/tracker.py`, `switcher/core/taps.py`
- Test: `tests/core/test_tracker.py`, `tests/core/test_taps.py`

**Interfaces:**
- Produces:
  - `events.py`: `class Act(Enum): DOWN, UP, REPEAT`; `@dataclass(frozen=True) class Key: code: str; act: Act; t: float`; `@dataclass(frozen=True) class Click: t: float`; `@dataclass(frozen=True) class LayoutChanged: layout: str`; `@dataclass(frozen=True) class FocusChanged: app_class: str`. Коды модификаторов: `"ShiftLeft"`, `"ShiftRight"`, `"ControlLeft"`… , `"CapsLock"`, `"Enter"`, `"Tab"`, `"Backspace"`, `"Escape"`, стрелки `"ArrowLeft"`… — W3C.
  - `class WordTracker`: `feed_key(code: str, shift: bool, layout: str) -> WordEnd | None` (вызывается на DOWN и REPEAT), `reset()`, `current: list[TypedKey]`, `last_word: list[TypedKey]` (последнее завершённое пробелом слово; очищается при сбросе), `erased_since_end: int`. `WordEnd(word: list[TypedKey])` — возвращается на пробел. Backspace удаляет последнюю клавишу текущего слова; Backspace по пустому текущему — «съедает» пробел и возвращает `last_word` в `current`.
  - `class TapDetector(threshold=0.3)`: `feed(ev: Key | Click) -> Literal["single", "double"] | None`. `"single"` отдаётся сразу на отпускание первого тапа; `"double"` — на отпускание второго, если между отпусканием первого и нажатием второго ≤ 0,3 с.

- [ ] **Step 1: Failing tests (tracker)**

```python
def test_space_ends_word(): ...  # g h b d t n Space → WordEnd(6 клавиш, layout us)
def test_backspace(): ...  # ghbdtnn Backspace Space → 6 клавиш
def test_repeat_counts(): ... # KeyN DOWN + 2×REPEAT → 3 клавиши (Review Focus 1)
def test_layout_switch_midword(): ... # 4 клавиши ru, затем 11 us → layout каждой клавиши сохранён (Review Focus 3)
def test_enter_resets_without_word_end(): ...
def test_backspace_into_previous_word(): ... # "ghbdtn " Backspace → current снова 6 клавиш
```
- [ ] **Step 2: Failing tests (taps)**

```python
def test_single_tap(): ShiftLeft DOWN t=0, UP t=0.1 → "single"
def test_shift_with_letter_not_tap(): ShiftLeft DOWN, KeyG DOWN, KeyG UP, ShiftLeft UP → None
def test_long_hold_not_tap(): DOWN 0, UP 0.35 → None
def test_click_cancels(): DOWN 0, Click 0.05, UP 0.1 → None
def test_double_tap(): single at 0.1, DOWN 0.3, UP 0.35 → "double"
def test_slow_second_tap_is_single(): first UP 0.1, second DOWN 0.45 UP 0.5 → "single" и "single"
def test_right_shift_same(): ...
```
- [ ] **Step 3:** Run — FAIL. **Step 4:** Implement (время только из событий, без `time.time()`). **Step 5:** Run — PASS.
- [ ] **Step 6:** Commit `feat(core): word tracker and shift taps`.

---

### Task 6: Правила программ, исключения, состояние

**Files:**
- Create: `switcher/core/rules.py`, `switcher/core/store.py`
- Test: `tests/core/test_rules.py`, `tests/core/test_store.py`

**Interfaces:**
- Produces:
  - `class Mode(Enum): AUTO, MANUAL, TERMINAL, OFF`
  - `class AppRules`: `@classmethod load(path: Path) -> AppRules` (нет файла → умолчания), `mode_for(app_class: str) -> Mode` — точное совпадение без учёта регистра, затем префиксы (`"steam_app_"`), иначе `MANUAL`.
  - Умолчания (классы окон уточняются в Task 8, Step 6): auto — `org.telegram.desktop`, `google-chrome`, `zen`, `obsidian`, `Claude`, `onlyoffice desktop editors`, `org.kde.kate`; manual — `jetbrains-pycharm`, `jetbrains-datagrip`, `code`; terminal — `org.kde.konsole`, `Alacritty`; off — `steam`, префикс `steam_app_`.
  - Формат `~/.config/switcher/apps.toml`: `[apps] "org.telegram.desktop" = "auto"`, `[prefixes] "steam_app_" = "off"`; файл дополняет умолчания.
  - `class ExceptionStore(path: Path)`: `__contains__(word: str)`, `add(word: str)` — дописывает строку, создаёт каталоги; регистр не важен.
  - `class StateStore(path: Path)`: `auto_enabled: bool` (по умолчанию `True`), `set_auto(enabled: bool)` — JSON `{"auto": true}`.

- [ ] **Step 1: Failing tests** — умолчания; переопределение из toml; префикс `steam_app_123` → OFF; неизвестный → MANUAL; ExceptionStore переживает пересоздание объекта; StateStore по умолчанию True и сохраняет False.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement (tomllib). **Step 4:** Run — PASS.
- [ ] **Step 5:** Commit `feat(core): app rules and persistent stores`.

---

### Task 7: Движок

**Files:**
- Create: `switcher/core/engine.py`, `switcher/core/ports.py`
- Test: `tests/core/test_engine.py`

**Interfaces:**
- Consumes: всё из Task 2–6.
- Produces:
  - `ports.py` (Protocol): `Emitter.backspace(n: int)`, `Emitter.type_strokes(strokes: Sequence[Stroke])`; `Layouts.current() -> str`, `Layouts.set(code: str)`; `Selection.convert_if_selected() -> str | None` (вернёт язык результата или `None`, если выделения нет).
  - `class Engine(emitter, layouts, selection, dicts, rules: AppRules, exceptions: ExceptionStore, state: StateStore)`: `handle(ev) -> None` для `Key | Click | LayoutChanged | FocusChanged`; `toggle_auto() -> bool`.

Поведение:
- Свои вызовы `Emitter` движок не видит как ввод (inputd их отфильтрует). `LayoutChanged` (свой или от Caps Lock) только обновляет текущую раскладку и никогда не сбрасывает трекер.
- Перед каждым одиночным тапом запоминать раскладку «до», чтобы двойной тап мог её вернуть.
- Конец слова в режиме AUTO и `state.auto_enabled`: `Fix` → `backspace(len(word) - start + 1)`, `layouts.set(target)`, `type_strokes(word[start:] + [Space])`; запомнить `last_auto = (word, исходная раскладка)`.
- `"single"` → `layouts.set(other(current))` (кроме OFF).
- `"double"` (кроме OFF): сначала вернуть раскладку, переключённую первым тапом; затем:
  1. есть `last_auto` и после него не было клавиш → `backspace(длина переписанной части + 1)`, `set(исходная)`, перепечатать ту же часть + пробел, `exceptions.add(render(word, исходная))`, `last_auto = None`;
  2. режим AUTO/MANUAL → `selection.convert_if_selected()`; если вернул язык → `layouts.set(язык)`; если `None` → п. 3;
  3. последнее слово (текущее, иначе `last_word`) → переписать целиком в `other(его раскладки)` (+ пробел, если оно было завершено).
- Самообучение: после автоисправления человек стёр слово целиком (`erased_since_end ≥ len+1`) и набрал те же `Stroke` → `exceptions.add(...)`, не исправлять.
- `Click`, `FocusChanged`, сброс трекера — `last_auto = None`.

- [ ] **Step 1: Failing tests** (фейки портов пишут вызовы в список):

```python
def test_autocorrect_on_space(): type "ghbdtn " в telegram → [backspace(7), set("ru"), type(ghbdtn+Space)]
def test_no_autocorrect_in_manual_app(): pycharm → []
def test_no_autocorrect_when_disabled(): toggle_auto() → False; → []
def test_enter_does_not_correct(): "ghbdtn" Enter → []
def test_mixed_word_tail(): "Авто"(ru)+"bcghfdktybt"(us)+Space → [backspace(12), set("ru"), type(tail+Space)]
def test_single_tap_switches_layout(): → [set("ru")]
def test_double_tap_undoes_autocorrect_and_learns(): ... → последние вызовы backspace(7), set("us"), type(...); "ghbdtn" in exceptions
def test_double_tap_selection(): selection вернул "ru" → set("ru"), без backspace
def test_double_tap_last_word_when_no_selection(): ...
def test_terminal_double_tap_skips_selection(): selection не вызван
def test_off_mode_ignores_taps(): steam_app_1 → []
def test_learning_by_retype(): autocorrect, 7×Backspace, "ghbdtn " снова → без исправления, в exceptions
def test_click_clears_last_auto(): ...
```
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run — PASS.
- [ ] **Step 5:** Commit `feat(core): engine`.

---

### Task 8: Linux-адаптеры демона

**Files:**
- Create: `switcher/linux/codes.py`, `switcher/linux/emitter.py`, `switcher/linux/kde.py`, `switcher/linux/selection.py`, `switcher/linux/wire.py`, `switcher/linux/daemon.py`, `kwin/switcher-activewindow/metadata.json`, `kwin/switcher-activewindow/contents/code/main.js`
- Test: `tests/linux/test_codes.py`, `test_emitter.py`, `test_wire.py`, `test_selection.py`

**Interfaces:**
- Produces:
  - `codes.py`: `EVDEV_TO_CODE: dict[int, str]`, `CODE_TO_EVDEV` (по `evdev.ecodes.KEY_*`, числа зашить константами — демону evdev не нужен).
  - `wire.py`: протокол строками ASCII: `K <evdev_code> <value>\n` (value 0/1/2), `C\n` (нажатие кнопки мыши). `encode_key(code:int, value:int) -> bytes`, `encode_click() -> bytes`, `decode(line: bytes) -> Key | Click | None` (время — `time.monotonic()` на стороне демона).
  - `emitter.py`: `YdotoolEmitter(run=subprocess.run)` — `ydotool key` с `42:1/42:0` вокруг шифтованных клавиш; `YDOTOOL_SOCKET=$XDG_RUNTIME_DIR/.ydotool_socket`.
  - `kde.py`: `KdeLayouts` (dbus-fast: `getLayoutsList`, `getLayout`, `setLayout`, подписка `layoutChanged` → `LayoutChanged`); `SwitcherService(ServiceInterface)` на шине сессии, имя `net.local.Switcher`, путь `/net/local/Switcher`, интерфейс `net.local.Switcher`: `ActiveWindow(s)` → `FocusChanged`, `ToggleAuto() -> b`.
  - `selection.py`: `ClipboardSelection` — сохранить буфер (байтами), положить уникальный маркер (`uuid4`), Ctrl+C через ydotool, 0,15 с, прочитать; маркер на месте → восстановить буфер, `None`; иначе `convert_text`, вставить (как `clipboard_flow`), восстановить буфер, вернуть `result_language`.
  - `daemon.py`: `main(fd: int)` — `prctl(PR_SET_DUMPABLE, 0)` через ctypes; читает строки из унаследованного fd, собирает `Engine`, asyncio-цикл; при EOF fd — выход.
  - KWin-скрипт: `workspace.windowActivated.connect(w => { if (w) callDBus("net.local.Switcher","/net/local/Switcher","net.local.Switcher","ActiveWindow", w.resourceClass); })`.

- [ ] **Step 1: Failing tests** — `decode(b"K 34 1\n")` → `Key("KeyG", DOWN)`; мусорная строка → `None`; `EVDEV_TO_CODE` покрывает все `PRINTABLE_CODES` (сверка с `evdev.ecodes`, `importorskip`); emitter строит argv `["ydotool","key","42:1","34:1","34:0","42:0"]` для `Stroke("KeyG", True)` (не запускать); selection с фейковым run: маркер не изменился → `None` и буфер восстановлен.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run — PASS.
- [ ] **Step 5:** Smoke без эмуляции: запустить `SwitcherService` + `KdeLayouts` в dev-режиме (`python -m switcher.linux.daemon --dbus-only`), переключить раскладку Caps Lock руками человека → в выводе `LayoutChanged`; `busctl --user call net.local.Switcher /net/local/Switcher net.local.Switcher ToggleAuto` → `b false`.
- [ ] **Step 6:** Установить KWin-скрипт (`kpackagetool6 --type=KWin/Script -i kwin/switcher-activewindow`, включить в `kwinrc` `[Plugins] switcher-activewindowEnabled=true`, `qdbus6 org.kde.KWin /KWin reconfigure`); попросить человека переключиться между Telegram, Chrome, Zen, Obsidian, Claude, OnlyOffice, Kate, PyCharm, DataGrip, VS Code, Konsole, Alacritty, Steam; записать фактические `resourceClass` и поправить умолчания Task 6.
- [ ] **Step 7:** Commit `feat(linux): daemon adapters and KWin script`.

---

### Task 9: Root-служба inputd

**Files:**
- Create: `switcher/linux/inputd.py`
- Test: `tests/linux/test_inputd.py`

**Interfaces:**
- Consumes: `wire.encode_key/encode_click` (Task 8).
- Produces:
  - `check_ptrace_scope(path=Path("/proc/sys/kernel/yama/ptrace_scope")) -> None` — `SystemExit` при отсутствии или `0`.
  - `is_wanted(name: str, caps: dict[int, list[int]]) -> Literal["keyboard","mouse"] | None` — клавиатура: есть `KEY_A`…`KEY_Z` и `KEY_SPACE`; мышь: есть `BTN_LEFT`; `name == "ydotoold virtual device"` → `None`; геймпады (`BTN_GAMEPAD`/`BTN_SOUTH`) → `None`.
  - `find_session(uid: int, runtime_root=Path("/run/user")) -> dict[str, str] | None` — `None`, если нет `bus` или `wayland-*`; иначе env: `HOME`, `USER`, `LOGNAME`, `PATH=/usr/bin`, `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS=unix:path=…/bus`, `WAYLAND_DISPLAY`, `YDOTOOL_SOCKET`.
  - `spawn_daemon(user: str, env, lib=Path("/usr/local/lib/switcher")) -> (Popen, socket)` — `socket.socketpair()`; `Popen(["/usr/bin/python3", "-I", str(lib/"switcher_daemon.py"), "--fd", str(child_fd)], user=, group=, extra_groups=[], pass_fds=[child_fd], env=env, cwd=HOME)`.
  - `main()` — читает `/etc/switcher/inputd.conf` (`user=n1`), проверяет ptrace, asyncio: hotplug (опрос `/dev/input` раз в 2 с), чтение устройств `async_read_loop`, пересылка только `EV_KEY` (клавиатуры) и нажатий `BTN_*` (мыши, как `C`); цикл супервизора: нет сессии → ждать 2 с; демон умер → перезапуск через 2 с; без живого демона события выбрасываются. Ошибка чтения устройства (отключили) — закрыть его и продолжить.

- [ ] **Step 1: Failing tests**

```python
def test_ptrace_zero_refuses(tmp_path): (tmp_path/"p").write_text("0\n"); with pytest.raises(SystemExit): check_ptrace_scope(tmp_path/"p")
def test_ptrace_missing_refuses(tmp_path): ...
def test_ptrace_one_ok(tmp_path): ...
def test_keyboard_detected(): ...
def test_ydotool_device_ignored(): ...
def test_gamepad_ignored(): ...                    # Review Focus 4
def test_find_session_none_without_bus(tmp_path): ...  # Review Focus 5
def test_find_session_env(tmp_path): bus + wayland-1 → WAYLAND_DISPLAY == "wayland-1", PATH == "/usr/bin"
def test_spawn_args(monkeypatch): Popen вызван с "-I", user="n1", extra_groups=[], pass_fds=[fd], env без PYTHONPATH
def test_events_dropped_without_daemon(): супервизор без демона не буферизует (очередь пустая)
def test_device_disappears(): OSError при чтении → устройство снято, цикл жив
```
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. Никаких `print`/логов с кодами клавиш. **Step 4:** Run — PASS.
- [ ] **Step 5:** Commit `feat(linux): root input service`.

---

### Task 10: Установка и проверка человеком

**Files:**
- Create: `install/Makefile`, `install/switcher-inputd.service`, `install/inputd.conf`, `install/switcher_inputd.py` и `install/switcher_daemon.py` (точки входа в корне `/usr/local/lib/switcher`, чтобы при `python3 -I` пакет `switcher` импортировался из каталога скрипта), `install/net.local.switcher-toggle.desktop`
- Modify: `~/.local/bin/switcher-convert` не трогать (Pause-флоу остаётся из репо); `~/.config/kglobalshortcutsrc` — Ctrl+Pause.

- [ ] **Step 1:** `Makefile install`: `install -d -o root -m 755 /usr/local/lib/switcher`; копировать `switcher/`, `convert_layout.py`, `switcher_inputd.py`, `switcher_daemon.py` с `root:root 644`; `/etc/switcher/inputd.conf`; unit в `/etc/systemd/system/`; `pacman -S --needed python-evdev python-dbus-fast hunspell-ru hunspell-en_us`; `systemctl daemon-reload && systemctl enable --now switcher-inputd`. `make uninstall` — обратное.
- [ ] **Step 2:** Unit: `ExecStart=/usr/bin/python3 -I /usr/local/lib/switcher/switcher_inputd.py`, `Restart=on-failure`, `StandardOutput=journal`. Без `ProtectHome`/`PrivateTmp`: демон наследует пространство имён службы, а ему нужны запись в `~/.local/share/switcher` и сокеты `/run/user/<uid>`.
- [ ] **Step 3:** `.desktop` Ctrl+Pause: `Exec=busctl --user call net.local.Switcher /net/local/Switcher net.local.Switcher ToggleAuto`; привязка `_launch=Ctrl+Pause` в `kglobalshortcutsrc` (как у Pause).
- [ ] **Step 4:** `sudo -A make -C install install`, затем `sudo -k`. Проверить: `systemctl status switcher-inputd` — active; `ps -o user,cmd -C python3 | grep switcher` — inputd от root, демон от n1; `stat -c '%U' /usr/local/lib/switcher/switcher/core/engine.py` → `root`; `ls /run/switcher` — нет (сокета в ФС нет); `journalctl -u switcher-inputd` — нет кодов клавиш.
- [ ] **Step 5:** Чек-лист для человека (из его терминала): `ghbdtn ` в Telegram → «привет », раскладка ru; `Автоbcghfdktybt ` → «Автоисправление »; Shift+буква — без переключения; тап Shift — смена раскладки; двойной тап после автоисправления — откат и больше не исправляется; двойной тап на выделенном в Chrome; `ghbdtn ` в Konsole — без изменений, двойной тап — исправляет последнее слово; Steam — ничего; Ctrl+Pause — авто выключено/включено, переживает перезапуск; выдернуть и вставить клавиатуру — работает дальше.
- [ ] **Step 6:** Обновить `switcher_convert_wiring` в памяти и `system/`-заметку в choose_distro (где живёт и как диагностировать: `journalctl -u switcher-inputd`).
- [ ] **Step 7:** Commit `feat: install root service and shortcuts`.
