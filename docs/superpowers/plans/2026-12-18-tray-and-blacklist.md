# Трей, окно настроек и чёрный список — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Способ исполнения выбран человеком (исполнители-подагенты, координатор ревьюит каждую задачу). Признаков SDD из правил (деньги, локи, миграции, авторизация) в плане нет — финальное ревью на Opus.

**Goal:** Иконка в трее с меню и окнами «Настройки»/«Исключения», чёрный список программ и слов вместо белого, Single Shift вкл/выкл, Caps Lock — обычный, Pause убран.

**Architecture:** Отдельный процесс трея на PyQt6 без доступа к клавиатуре. Окна знают только платформенно-независимый интерфейс `Control`; его Linux-реализация говорит с демоном через расширенный сервис `net.local.Switcher` (QtDBus). Логика чёрного списка и хранилищ — в `switcher/core` и тестируется без GUI.

**Tech Stack:** Python 3.14, PyQt6 6.12 (QtWidgets, QtGui, QtDBus; системный пакет `python-pyqt6`), dbus-fast (демон), tomllib, pytest.

**Spec:** `docs/superpowers/specs/2026-12-18-tray-and-blacklist-design.md` (продолжение `2026-12-18-auto-switcher-design.md`).

## Global Constraints

- Трей — отдельный процесс пользователя: не импортирует evdev, не открывает `/dev/input`, не получает событий клавиатуры.
- `switcher/core` не импортирует `switcher/linux`, `switcher/ui`, Qt, dbus, evdev. Окна (`switcher/ui/*`, кроме `switcher/ui/linux/*`) не импортируют dbus/QtDBus — только `Control`.
- Нажатия клавиш никогда не пишутся на диск и в лог. Новые методы сервиса не возвращают ничего о нажатиях; `GetRecentWindows` — только классы окон.
- Каждый вызов subprocess — `timeout=2`; каждый DBus-вызов из трея — таймаут 2000 мс; демон недоступен → не падать.
- Записи `apps.toml` и `exceptions.txt`, добавленные вручную или самообучением, окна не теряют; запись файлов атомарная (temp + `os.replace`), права 0600/каталоги 0700 как у `store.py`.
- Неизвестная программа — `auto`. Пустой класс — `off`. Полноэкранное окно неизвестного класса — `off`.
- Встроенные исключения: терминалы → `terminal` (`org.kde.konsole`, `alacritty`, `kitty`, `org.wezfurlong.wezterm`, `com.mitchellh.ghostty`, `org.kde.yakuake`); IDE → `manual` (`jetbrains-pycharm`, `jetbrains-datagrip`, `code`); `off`: `steam`, `org.kde.polkit-kde-authentication-agent-1`, `org.kde.kwalletd6`, `kwalletmanager5`, `kwalletmanager6`, `org.keepassxc.keepassxc`; префиксы `off`: `steam_app_`, `pinentry`. `plasmashell` — `auto` (не в списке).
- Программа, добавленная из окна: `terminal`, если в её `.desktop` `Categories` содержит `TerminalEmulator`, иначе `manual`. Удаление встроенной — запись `"<класс>" = "auto"`; удаление пользовательской — удаление записи.
- Окна — в теме KDE, название «Switcher»; внешний вид и имя Caramba не копировать.
- Тесты: `poetry run pytest` из корня worktree. GUI-тесты — с `QT_QPA_PLATFORM=offscreen`; если PyQt6 не ставится в poetry-venv — `pytest.importorskip("PyQt6")`.
- Из чата не запускать: ydotool, wtype, sudo (кроме координатора), `make install`, `user-setup.sh`, kwriteconfig6, qdbus6/busctl к живым KWin/KDE/`net.local.Switcher`, сам трей на живой сессии.

## Review Focus

1. **Демон не запущен или перезапускается** — трей показывает «служба не работает», переключатели неактивны, и сам оживает, когда демон снова на шине (слежение за владельцем имени). → тест в Task 4.
2. **Ручные правки в `apps.toml` и `exceptions.txt`** (секция `[prefixes]`, режим `off`, слова от самообучения) переживают правки из окна. → тест в Task 1 и Task 2.
3. **Убрать встроенную программу, потом добавить обратно** — в файле не остаётся ни `auto`, ни дубля; итоговый режим снова встроенный. → тест в Task 1.
4. **Слово из окна «+»**: пробелы по краям, заглавные, пустая строка, повтор, внутренний пробел — обрезка, нижний регистр, пустое и повтор игнорируются, слово с пробелом внутри отклоняется. → тест в Task 2.
5. **Второй экземпляр трея** (автозапуск + ручной запуск) — вторая иконка не появляется. → тест в Task 5.

---

### Task 1: Чёрный список программ в ядре

**Files:**
- Modify: `switcher/core/rules.py`
- Create: `switcher/core/program_exceptions.py`
- Test: `tests/core/test_rules.py`, `tests/core/test_program_exceptions.py`

**Interfaces:**
- Produces:
  - `rules.py`: `UNKNOWN_MODE = Mode.AUTO`; `DEFAULT_APPS`/`DEFAULT_PREFIXES` — только встроенные исключения из Global Constraints (без записей `auto`); `mode_for("")` → `Mode.OFF`.
  - `program_exceptions.py`:
    - `@dataclass(frozen=True) class ExcludedProgram: app_class: str; mode: Mode; builtin: bool`
    - `class ProgramExceptions(path: Path)`: `list() -> list[ExcludedProgram]` (итог: встроенные + пользовательские с режимом ≠ auto, минус перекрытые `auto`, сортировка по классу; префиксы показываются как `"<префикс>*"`); `add(app_class: str, terminal: bool) -> None`; `remove(app_class: str) -> None`.
    - Чтение — `tomllib`; запись — собственный минимальный сериализатор `[apps]`/`[prefixes]` (`"ключ" = "режим"`, экранирование `"` и `\`), атомарно. Секция `[prefixes]` и записи с любыми режимами сохраняются.

- [ ] **Step 1: Failing tests**

```python
def test_unknown_is_auto(): assert AppRules({}, {}).mode_for("org.kde.dolphin") is Mode.AUTO   # через load(missing)
def test_empty_class_off(): assert AppRules.load(tmp/"none.toml").mode_for("") is Mode.OFF
def test_password_surfaces_off(): pinentry-qt, org.kde.polkit-kde-authentication-agent-1 → OFF
def test_plasmashell_auto(): ...
def test_terminal_builtin(): org.kde.konsole → TERMINAL
def test_list_shows_builtins(): ProgramExceptions(tmp/"apps.toml").list() содержит ExcludedProgram("org.kde.konsole", TERMINAL, True) и ("pinentry*", OFF, True)
def test_add_manual_and_terminal(): add("foo", False) → MANUAL; add("foot", True) → TERMINAL; AppRules.load видит их
def test_remove_user_entry_deletes_line(): ...
def test_remove_builtin_writes_auto(): remove("code") → файл содержит "code" = "auto"; list() без code; mode_for("code") is AUTO
def test_readd_builtin_clears_auto(): remove("code"); add("code", False) → в файле нет "code"; mode_for("code") is MANUAL   # Review Focus 3
def test_preserves_manual_entries(): файл с [prefixes] "game_" = "off" и [apps] "x" = "off" → после add/remove оба на месте   # Review Focus 2
def test_case_insensitive(): add("Foo") / remove("foo")
```

- [ ] **Step 2:** Run `poetry run pytest tests/core/test_rules.py tests/core/test_program_exceptions.py -q` — Expected: FAIL.
- [ ] **Step 3:** Implement. Старые тесты, проверявшие `UNKNOWN_MODE = MANUAL` и белый список, переписать под новое поведение (это изменение требований, а не регрессия).
- [ ] **Step 4:** Run полный набор — Expected: PASS.
- [ ] **Step 5:** Commit `feat(core): blacklist app rules and program exceptions editor`.

---

### Task 2: Состояние Single Shift, слова-исключения, движок

**Files:**
- Modify: `switcher/core/store.py`, `switcher/core/engine.py`
- Test: `tests/core/test_store.py`, `tests/core/test_engine.py`

**Interfaces:**
- Produces:
  - `StateStore`: `single_shift: bool` (по умолчанию `True`), `set_single_shift(enabled: bool)`; JSON `{"auto": bool, "single_shift": bool}`; каждая запись сохраняет второй ключ; старый файл `{"auto": false}` читается (single_shift → True).
  - `ExceptionStore`: `words() -> list[str]` (уникальные, отсортированные), `add(word)` — обрезка, нижний регистр, пустое/повтор игнорируются, слово с пробельным символом внутри → `ValueError`; `remove(word) -> None` (атомарно, остальные слова сохраняются).
  - `Engine`: `set_auto(enabled: bool) -> None`, `set_single_shift(enabled: bool) -> None`, `state() -> tuple[bool, bool]` (auto, single_shift), `reload_rules(rules: AppRules) -> None` (новый режим применяется к текущему окну: запомнить последний `FocusChanged`). `toggle_auto()` остаётся.
  - Single Shift выключен → одиночный тап ничего не делает (раскладку не трогает); двойной тап работает как раньше и не «откатывает» несуществующий первый тап.

- [ ] **Step 1: Failing tests**

```python
def test_single_shift_default_true(): ...
def test_set_single_shift_keeps_auto(): set_auto(False); set_single_shift(False) → auto False, single False
def test_old_state_file(): {"auto": false} → auto False, single True
def test_words_add_normalizes(): add("  Ghbdtn ") → words() == ["ghbdtn"]   # Review Focus 4
def test_words_ignore_empty_and_dup(): ...
def test_words_reject_inner_space(): with pytest.raises(ValueError): add("a b")
def test_remove_word_keeps_others(): ...
def test_single_tap_disabled(): set_single_shift(False); тап → нет вызовов layouts.set
def test_double_tap_with_single_disabled(): двойной тап исправляет последнее слово, layouts.set только для цели
def test_reload_rules_applies_to_current_window(): FocusChanged("x") (auto) → reload_rules(правила с x=manual) → "ghbdtn " не исправляется
def test_state(): ...
```

- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run полный набор — PASS.
- [ ] **Step 5:** Commit `feat(core): single shift setting, word exceptions editing, engine state API`.

---

### Task 3: Сервис демона для трея

**Files:**
- Modify: `switcher/linux/kde.py` (`SwitcherService`), `switcher/linux/daemon.py`
- Test: `tests/linux/test_kde.py`, `tests/linux/test_daemon.py`

**Interfaces:**
- Consumes: Task 1 (`AppRules.load`), Task 2 (`Engine.set_auto/set_single_shift/state/reload_rules`).
- Produces (`net.local.Switcher`, путь `/net/local/Switcher`, интерфейс `net.local.Switcher`):
  - `GetState() -> (bb)` — (auto, single_shift);
  - `SetAuto(b)`, `SetSingleShift(b)`, `ReloadRules()` (перечитать `~/.config/switcher/apps.toml`);
  - `GetRecentWindows() -> as` — классы окон, присланные KWin с запуска демона (без пустого, без повторов, последние первыми, не больше 50);
  - сигнал `StateChanged(bb)` — после любого изменения состояния (`SetAuto`, `SetSingleShift`, `ToggleAuto`).
  - `ActiveWindow`, `ToggleAuto` — без изменений.

- [ ] **Step 1: Failing tests** (на приватной шине, как существующие): вызов каждого метода меняет состояние движка и `state.json`; `StateChanged` приходит подписчику с новыми значениями; `ReloadRules` подхватывает правку `apps.toml`; `GetRecentWindows` после `ActiveWindow("a")`, `("b")`, `("a")`, `("")` → `["a", "b"]`.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run полный набор — PASS.
- [ ] **Step 5:** Commit `feat(linux): tray control methods on daemon service`.

---

### Task 4: Интерфейс управления, его Linux-реализация, каталог программ

**Files:**
- Create: `switcher/ui/__init__.py`, `switcher/ui/control.py`, `switcher/ui/linux/__init__.py`, `switcher/ui/linux/dbus_control.py`, `switcher/ui/linux/catalog.py`
- Test: `tests/ui/test_catalog.py`, `tests/ui/test_dbus_control.py`

**Interfaces:**
- Produces:
  - `control.py` — чистый Python, без Qt и dbus:
    - `@dataclass(frozen=True) class State: available: bool; auto: bool; single_shift: bool; layout: str` (`"us"`/`"ru"`/`""`)
    - `class Control(Protocol)`: `state() -> State`; `set_auto(enabled: bool)`; `set_single_shift(enabled: bool)`; `reload_rules()`; `recent_windows() -> list[str]`; `subscribe(callback: Callable[[State], None])`.
  - `dbus_control.py`: `class DbusControl(QObject)` реализует `Control` через `PyQt6.QtDBus` (сессионная шина, таймаут 2000 мс): вызовы методов Task 3; подписка на `StateChanged`, на `org.kde.keyboard /Layouts layoutChanged` (код раскладки — через `getLayoutsList`), на `NameOwnerChanged` для `net.local.Switcher` (появился/пропал → `available` и вызов колбэка). Ошибка/таймаут → `State(available=False, …)`, без исключений наружу.
  - `catalog.py`: `@dataclass(frozen=True) class AppEntry: name: str; icon: str; app_class: str; terminal: bool`; `installed_apps(dirs: Sequence[Path] | None = None) -> list[AppEntry]` — `.desktop` из `/usr/share/applications`, `~/.local/share/applications`, `/var/lib/flatpak/exports/share/applications`, `~/.local/share/flatpak/exports/share/applications`; пропуск `NoDisplay=true`, `Hidden=true`, не `Type=Application`; класс — `StartupWMClass`, иначе имя файла без `.desktop`; `terminal` — `TerminalEmulator` в `Categories`; имя — `Name[ru]`, иначе `Name`; дубли по классу схлопываются. `entry_for_class(app_class: str, apps: list[AppEntry]) -> AppEntry | None` (без учёта регистра, также по имени файла).
- Парсинг `.desktop` — `configparser` с `interpolation=None`, `strict=False`; битый файл пропускается.

- [ ] **Step 1: Failing tests** — catalog на `tmp_path` с набором `.desktop` (NoDisplay, StartupWMClass, TerminalEmulator, Name[ru], битый файл, дубль); `DbusControl` на приватной шине с фейковым сервисом `net.local.Switcher` и фейковым `org.kde.keyboard`: `state()`, `set_auto` доходит, `StateChanged` вызывает колбэк, остановка фейкового сервиса → колбэк с `available=False`, повторный запуск → `available=True` (Review Focus 1). Qt-тесты — `QT_QPA_PLATFORM=offscreen`, `QCoreApplication`, ожидание событий через `processEvents`.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. Если PyQt6 нет в poetry-venv — `poetry add --group dev pyqt6`; не ставится — `importorskip` и записать в отчёт.
- [ ] **Step 4:** Run полный набор — PASS.
- [ ] **Step 5:** Commit `feat(ui): control interface, dbus implementation, app catalog`.

---

### Task 5: Трей и окна

**Files:**
- Create: `switcher/ui/tray.py`, `switcher/ui/settings_window.py`, `switcher/ui/exceptions_window.py`, `switcher/ui/app_picker.py`, `switcher/ui/autostart.py`, `switcher/ui/icon.py`, `switcher/ui/app.py`
- Test: `tests/ui/test_windows.py`, `tests/ui/test_autostart.py`, `tests/ui/test_icon.py`

**Interfaces:**
- Consumes: `Control`, `State` (Task 4); `ProgramExceptions`, `ExcludedProgram` (Task 1); `ExceptionStore` (Task 2); `AppEntry`, `installed_apps`, `entry_for_class` (Task 4).
- Produces:
  - `icon.py`: `render_icon(layout: str, active: bool, available: bool) -> QIcon` — текст `RU`/`EN` (или `?` при пустой раскладке), серый при `active=False`, с пометкой при `available=False`; рисуется `QPainter` на `QPixmap` (22, 44 px), без внешних файлов.
  - `autostart.py`: `AUTOSTART_ID = "net.local.switcher-tray"`; `is_enabled(home: Path) -> bool`, `set_enabled(enabled: bool, home: Path, exec_line: str) -> None` — `~/.config/autostart/<id>.desktop`.
  - `tray.py`: `class Tray(QSystemTrayIcon)` — иконка из `render_icon`, обновляется по `subscribe`; меню «Настройки», «Исключения», «Автозапуск» (checkable), «Выйти»; щелчок по иконке открывает «Настройки».
  - `settings_window.py`: `class SettingsWindow(QWidget)` — переключатели «Автопереключение» и «Single Shift» (`set_auto`/`set_single_shift`, состояние из `subscribe`), подсказки «Double Shift — исправить слово или выделение», «Single Shift — поменять раскладку», кнопка «Исключения», галочка «Автозапуск», версия (`switcher.__version__`, добавить в `switcher/__init__.py` = версия из `pyproject.toml`); при `available=False` — надпись «Служба не работает», переключатели неактивны.
  - `exceptions_window.py`: `class ExceptionsWindow(QWidget)` — вкладки «Для слов» / «В программах», список, кнопки `+`/`−`, подпись «Эти слова не исправляются» / «Здесь автоисправление выключено». Слова: `+` → `QInputDialog`, ошибка `ValueError` → сообщение. Программы: имя и иконка из `entry_for_class`, иначе класс; встроенные помечены «(по умолчанию)»; после `add`/`remove` — `control.reload_rules()`.
  - `app_picker.py`: `class AppPicker(QDialog)` — поиск по строке, сверху «Открытые окна» (`control.recent_windows()` + `entry_for_class`), ниже «Установленные» (`installed_apps()`), уже исключённые скрыты; результат — `(app_class, terminal)`.
  - `app.py`: `main() -> int` — один экземпляр (`QLockFile` в `$XDG_RUNTIME_DIR/switcher-tray.lock`; второй экземпляр выходит с кодом 0 — Review Focus 5), `QApplication.setQuitOnLastWindowClosed(False)`, создаёт `DbusControl`, `Tray`; пути данных — как у демона.

- [ ] **Step 1: Failing tests** (`QT_QPA_PLATFORM=offscreen`, фейковый `Control`): переключатель в настройках вызывает `set_auto(False)`; `available=False` → переключатели disabled; окно исключений показывает слова из `ExceptionStore` и программы из `ProgramExceptions` (встроенные с пометкой); `−` по выбранному слову удаляет его из файла; `AppPicker` скрывает уже исключённые и возвращает `terminal=True` для `.desktop` с `TerminalEmulator`; `render_icon` даёт разные картинки для active/inactive; `autostart.set_enabled(True/False)` создаёт/удаляет файл; второй `main()` при занятом lock возвращает 0 без создания трея.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run полный набор — PASS.
- [ ] **Step 5:** Commit `feat(ui): tray icon, settings and exceptions windows`.

---

### Task 6: Установка: трей, Caps Lock, удаление Pause

**Files:**
- Create: `install/switcher_tray.py` (точка входа: свой каталог в `sys.path`, `from switcher.ui.app import main`), `install/net.local.switcher-tray.desktop`
- Modify: `install/Makefile` (копировать `switcher/ui`, `switcher_tray.py`; пакет `python-pyqt6` в `pacman -S`), `install/user-setup.sh`, `install/README.md`
- Delete: `install/net.local.switcher-toggle.desktop`
- Test: `tests/test_install.py`

**Interfaces:**
- `.desktop` трея: `Exec=/usr/bin/python3 -I /usr/local/lib/switcher/switcher_tray.py`, `Icon=input-keyboard`, `Name=Switcher`, `X-KDE-autostart-after=panel`.
- `user-setup.sh` (install):
  1. Бэкап в `~/.local/share/switcher/backup/` (каталог 0700): `~/.local/share/applications/net.local.switcher-convert.desktop`, `~/.local/share/applications/switcher-convert.desktop`, `~/.local/bin/switcher-convert` (что есть), значения `_launch` для `net.local.switcher-convert.desktop` и `net.local.switcher-toggle.desktop` из `kglobalshortcutsrc` → `shortcuts.txt`.
  2. Удалить эти файлы и привязки (`kwriteconfig6 --delete`), удалить `net.local.switcher-toggle.desktop`.
  3. `kxkbrc`: убрать `grp:caps_toggle` из `Options` (остальные опции сохранить), применить (`dbus-send --session --type=signal /Layouts org.kde.keyboard.reloadConfig` — исполнитель сверяет; если не применяется — сообщение «перезайдите в сессию»).
  4. Автозапуск трея (`~/.config/autostart/net.local.switcher-tray.desktop`) и запуск трея в фоне, если не запущен.
  5. KWin-скрипт — как сейчас.
- `--uninstall`: убрать автозапуск и остановить трей; вернуть `grp:caps_toggle` (если его нет в `Options`); KWin-скрипт — как сейчас; Pause/Ctrl+Pause **не** восстанавливать (бэкап остаётся).
- README: трей, окна, чёрный список, где лежат данные, бэкап Pause.

- [ ] **Step 1: Failing tests** — `make -n install` копирует `switcher/ui/*.py` и `switcher_tray.py`, ставит `python-pyqt6`; точка входа трея вызывает `switcher.ui.app.main`; `.desktop` трея содержит `-I` и точный путь; функция правки опций (вынести в маленький тестируемый кусок: `install/kxkb_options.py` с `remove_option(options: str, opt: str) -> str` / `add_option(...)`, вызывается из `user-setup.sh`) сохраняет остальные опции; `bash -n install/user-setup.sh`.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run полный набор — PASS.
- [ ] **Step 5:** Commit `feat(install): tray autostart, plain caps lock, remove pause flow`.

---

### После задач (координатор с человеком)

- `sudo -A make -C install install USER_NAME=n1`, `sudo -k`; `bash install/user-setup.sh`.
- Проверка человеком: иконка в трее (`RU`/`EN`, серая при выключенном авто), меню, окно настроек, оба переключателя, окно исключений (слово +/−, программа из списка +/−, встроенные видны), автозапуск, Caps Lock пишет заглавные, Pause ничего не делает, новая программа (например Dolphin) — с автоисправлением.
- Обновить заметку памяти `switcher_convert_wiring` (Pause больше нет, трей, чёрный список).
