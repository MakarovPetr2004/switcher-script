# MSwitcher: новый вид и имя — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** окна трея в тёмной теме по утверждённым макетам (вариант A), иконка приложения 1 и видимое имя MSwitcher.

**Architecture:** нынешние окна на Qt Widgets остаются, логика и связь через `Control` не меняются. Новое: модуль темы (палитра + стили, стиль Fusion, не зависит от темы KDE), два рисованных элемента (круглая кнопка-переключатель и сегментированный переключатель вкладок) с короткими анимациями, иконка приложения одним SVG-файлом, который ставят и Makefile, и `user-setup.sh`.

**Tech Stack:** Python 3.14, PyQt6 6.12 (QtWidgets, `QVariantAnimation`/`QPropertyAnimation`, qt6-svg для SVG-иконки), pytest с offscreen Qt (фикстура `qapp`), bash, make.

**Spec:** `docs/superpowers/specs/2026-12-19-mswitcher-look-design.md` (макеты и код, которым они нарисованы, — `docs/superpowers/specs/2026-12-19-mswitcher-look/`).

## Global Constraints

- Видимое имя — `MSwitcher` (константа `APP_NAME` в `switcher/__init__.py`), в шапке — `MSWITCHER`.
- Цвета: акцент `#7c5cff`, второй цвет иконки `#2bb39b`, фон окна `#1e1f22`, поверхность `#26282c`, чередующаяся строка `#2b2e33`, линия `#34363b`, текст `#e8e8ea`, приглушённый `#8b8d93`, выключенное кольцо `#55585e`, ошибка `#da4453`.
- Внутренние имена не меняются: `net.local.Switcher`, `switcher-inputd`, `/usr/local/lib/switcher`, `~/.config/switcher`, `~/.local/share/switcher`, пакет `switcher`, `AUTOSTART_ID = "net.local.switcher-tray"`, id скрипта KWin `switcher-activewindow`.
- Поведение не меняется: те же вызовы `Control`, та же логика правок файлов и ошибок. Атрибуты окон, к которым обращаются тесты (`auto_box`, `single_shift_box`, `autostart_box`, `down_label`, `hint_label`, `version_label`, `exceptions_button`, `tabs`, `words_list`, `programs_list`, `words_plus`, `words_minus`, `programs_plus`, `programs_minus`, `words_caption`, `programs_caption`, `error_label`), сохраняют имена.
- Трей не импортирует `evdev` и `dbus_fast` (тест `test_tray_app_does_not_load_input_or_dbus_fast`).
- Новых функций из Caramba нет. Меню трея не оформляется.
- Анимации: переход включения круглой кнопки и переезд плашки сегментов — 200 мс, подсветка при наведении — 150 мс.
- Проверка: `poetry run pytest -q` из корня worktree, всё зелёное.

## Review Focus

1. **Служба не работает** — круглая кнопка выключена (`setEnabled(False)`): клик ничего не переключает и не зовёт `Control`, кнопка видимо серая. Тест — Task 4.
2. **Состояние пришло во время анимации** (клик, сразу сигнал `StateChanged` от демона) — после анимации нарисовано то, что в `isChecked()`, а не промежуточное. Тест — Task 4.
3. **Первое открытие окна** — отметки из `refresh()` в `showEvent` ставятся без анимации: скрытая кнопка сразу в конечном состоянии, окно не «мигает». Тест — Task 4.
4. **Диалоги без своего стиля** (ввод слова, выбор программы, сообщение об ошибке) — тоже тёмные: тема ставится на всё приложение. Тест — Task 3.
5. **Иконка не доехала до установки** (Makefile копирует только `*.py`) — `make -n install` копирует SVG, а при отсутствии файла трей всё равно стартует. Тесты — Task 2.

---

### Task 1: Видимое имя MSwitcher

**Files:**
- Modify: `switcher/__init__.py` (docstring, `APP_NAME`)
- Modify: `switcher/ui/tray.py:12`, `switcher/ui/settings_window.py:14`, `switcher/ui/exceptions_window.py:17` (`TITLE = APP_NAME`)
- Modify: `switcher/ui/app.py:58` (`setApplicationName(APP_NAME)`)
- Modify: `switcher/ui/autostart.py` (`Name=MSwitcher`), `install/net.local.switcher-tray.desktop` (`Name=MSwitcher`)
- Modify: `install/user-setup.sh:168` (`трей MSwitcher`), `install/switcher-inputd.service:2` (`Description=MSwitcher: …`), `kwin/switcher-activewindow/metadata.json` (`KPlugin.Name` = `"MSwitcher: active window"`, `KPlugin.Version` `0.3` → `0.4`, чтобы `kpackagetool6 --upgrade` в `user-setup.sh` точно обновил пакет), `install/README.md:1` (`# Установка MSwitcher — автопереключателя раскладки`)
- Test: `tests/ui/test_windows.py`, `tests/ui/test_autostart.py`, `tests/test_install.py`

**Interfaces:**
- Produces: `switcher.APP_NAME: str = "MSwitcher"`; `TITLE` в трёх модулях UI равен `APP_NAME`.

- [ ] **Step 1: Поправить и добавить тесты**

```python
# tests/ui/test_windows.py
def test_settings_texts_version_and_buttons(...):  # существующий
    assert window.windowTitle() == "MSwitcher"

def test_tray_tooltip_uses_app_name(qapp, tmp_path):
    tray, _, _ = _tray(FakeControl(), tmp_path)
    assert tray.toolTip() == "MSwitcher: Автопереключение включено"

# tests/ui/test_autostart.py
def test_desktop_file_name(tmp_path):
    set_enabled(True, tmp_path, EXEC)
    assert "Name=MSwitcher\n" in _file(tmp_path).read_text(encoding="utf-8")

# tests/test_install.py — test_tray_desktop_matches_app
    assert "Name=MSwitcher" in lines

def test_visible_names():
    assert "Description=MSwitcher:" in (INSTALL / "switcher-inputd.service").read_text()
    meta = json.loads((INSTALL.parent / "kwin/switcher-activewindow/metadata.json").read_text())
    assert meta["KPlugin"]["Name"] == "MSwitcher: active window"
    assert meta["KPlugin"]["Id"] == "switcher-activewindow"
    assert meta["KPlugin"]["Version"] == "0.4"
```

- [ ] **Step 2: Запустить — падают**

Run: `poetry run pytest -q tests/ui/test_windows.py tests/ui/test_autostart.py tests/test_install.py`
Expected: FAIL на «MSwitcher».

- [ ] **Step 3: Переименовать по списку Files**

- [ ] **Step 4: Запустить весь набор — зелёный**

Run: `poetry run pytest -q`
Expected: PASS.

- [ ] **Step 5: Commit** — `feat(ui): visible name MSwitcher`

---

### Task 2: Иконка приложения

**Files:**
- Create: `switcher/ui/assets/mswitcher.svg`
- Create: `switcher/ui/app_icon.py`
- Modify: `install/Makefile` (`PKG_FILES` — ещё и `*.svg`)
- Modify: `install/user-setup.sh` (`install_icon` / `remove_icon`, вызовы в `install_all` / `uninstall_all`)
- Modify: `switcher/ui/autostart.py`, `install/net.local.switcher-tray.desktop` (`Icon=mswitcher`)
- Test: `tests/ui/test_app_icon.py`, `tests/test_install.py`, `tests/ui/test_autostart.py`

**Interfaces:**
- Produces: `switcher.ui.app_icon.ICON_PATH: Path` (`<пакет>/ui/assets/mswitcher.svg`), `app_icon() -> QIcon` (пустая `QIcon()`, если файла нет — без исключения). Имя иконки в теме — `mswitcher`.

- [ ] **Step 1: Тесты**

```python
# tests/ui/test_app_icon.py
def test_icon_colors(qapp):
    image = app_icon().pixmap(256, 256).toImage()
    assert image.pixelColor(60, 40).name() == "#7c5cff"    # верхний левый — фиолетовый
    assert image.pixelColor(200, 220).name() == "#2bb39b"  # нижний правый — бирюзовый
    assert image.pixelColor(128, 150).name() == "#ffffff"  # буква M
    assert image.pixelColor(20, 20).alpha() == 0           # скруглённый угол прозрачный

def test_missing_file_gives_null_icon(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(app_icon_module, "ICON_PATH", tmp_path / "нет.svg")
    assert app_icon_module.app_icon().isNull()

# tests/test_install.py — test_make_install_dry_run
    assert f"{LIB}/switcher/ui/assets/mswitcher.svg" in joined
# test_tray_desktop_matches_app: "Icon=mswitcher" вместо "Icon=input-keyboard"
# tests/ui/test_autostart.py: "Icon=mswitcher\n" в файле автозапуска

def test_user_setup_installs_and_removes_icon(tmp_path):
    """install_icon/remove_icon вырезаются из user-setup.sh, как edit_caps_option."""
    # после install_icon: tmp/icons/hicolor/scalable/apps/mswitcher.svg == исходнику байт в байт
    # после remove_icon: файла нет; повторный remove_icon — код 0
```

- [ ] **Step 2: Запустить — падают**

Run: `poetry run pytest -q tests/ui/test_app_icon.py tests/test_install.py tests/ui/test_autostart.py`

- [ ] **Step 3: SVG (точный рисунок из макета, без `clipPath` — qt6-svg его не поддерживает)**

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
  <rect x="16" y="16" width="224" height="224" rx="52" ry="52" fill="#7c5cff"/>
  <path fill="#2bb39b" d="M224.77,31.23 A52,52 0 0 1 240,68 L240,188 A52,52 0 0 1 188,240 L68,240 A52,52 0 0 1 31.23,224.77 Z"/>
  <polygon fill="#ffffff" points="68,180 68,76 100,76 128,126 156,76 188,76 188,180 160,180 160,124 138,162 118,162 96,124 96,180"/>
</svg>
```

- [ ] **Step 4: `app_icon.py`, Makefile, user-setup.sh**

Makefile: `find switcher -type f \( -name '*.py' -o -name '*.svg' \) -not -path '*/__pycache__/*'` (каталог `assets` попадёт в `PKG_DIRS` сам). `user-setup.sh`: `ICON_SRC="$REPO/switcher/ui/assets/mswitcher.svg"`, `ICON_DST="$DATA_HOME/icons/hicolor/scalable/apps/mswitcher.svg"`; `install_icon` — `install -D -m 644`, `remove_icon` — `rm -f`; `install_icon` до `start_tray`, `remove_icon` после `stop_tray`.

- [ ] **Step 5: Весь набор — зелёный**, Commit — `feat(ui): MSwitcher app icon`

---

### Task 3: Тёмная тема на всё приложение

**Files:**
- Create: `switcher/ui/theme.py`
- Modify: `switcher/ui/app.py` (вызов `setup_app`), `switcher/ui/icon.py` (`_ACTIVE` = акцент)
- Test: `tests/ui/test_theme.py`, `tests/ui/test_icon.py`, `tests/ui/test_windows.py`

**Interfaces:**
- Produces (`theme.py`): константы `ACCENT, ICON_SECOND, BG, SURFACE, ROW_ALT, LINE, TEXT, MUTED, OFF, DANGER` (строки `#rrggbb` из Global Constraints); `STYLESHEET: str`; `apply_theme(app: QApplication) -> None` — стиль Fusion, тёмная `QPalette` (Window/Base = `BG`, AlternateBase = `ROW_ALT`, Text/WindowText = `TEXT`, Highlight = `ACCENT`), `app.setStyleSheet(STYLESHEET)`.
- Produces (`app.py`): `setup_app(app: QApplication) -> None` — имя (`APP_NAME`), `setDesktopFileName(AUTOSTART_ID)`, `setQuitOnLastWindowClosed(False)`, `apply_theme`, `setWindowIcon(app_icon())`; `main()` вызывает её вместо нынешних строк.
- Селекторы `STYLESHEET`, на которые опираются Task 5 и 6 (по `objectName`): `#header` (шапка: фон `ACCENT`, белый, Noto Sans 900, 34pt), `#link` (плоская кнопка-ссылка, заглавные, жирная), `#muted` (цвет `MUTED`), `#danger` (цвет `DANGER`, жирный), `#title` (заголовок окна «Исключений»), `#plusMinus` (рамка сдвоенной кнопки, фон `#4a4d53`, радиус 6), `QListWidget` (фон `BG`, чередование `ROW_ALT`, рамка `#3a3d42`, радиус 6, строка 34 px).

- [ ] **Step 1: Тесты**

```python
# tests/ui/test_theme.py
def test_apply_theme_is_dark_and_independent_of_system_style(qapp):
    apply_theme(qapp)
    assert qapp.style().name().lower() == "fusion"
    assert qapp.palette().color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert qapp.palette().color(QPalette.ColorRole.Highlight).name() == "#7c5cff"

def test_dialogs_inherit_theme(qapp):            # Review Focus 4
    apply_theme(qapp)
    for dialog in (QInputDialog(), QMessageBox(), AppPicker(FakeControl(), [], [])):
        assert dialog.palette().color(QPalette.ColorRole.Window).name() == "#1e1f22"

def test_setup_app(qapp):
    setup_app(qapp)
    assert qapp.applicationName() == "MSwitcher"
    assert not qapp.windowIcon().isNull()

# tests/ui/test_icon.py
def test_active_icon_uses_accent(qapp):
    assert _image(render_icon("us", True, True)).pixelColor(2, 11).name() == "#7c5cff"
```

`FakeControl` — вынести из `test_windows.py` в `tests/ui/conftest.py` или импортировать оттуда; выбрать одно.

- [ ] **Step 2: Запустить — падают**, Step 3: реализовать, Step 4: весь набор зелёный.

- [ ] **Step 5: Commit** — `feat(ui): dark theme for the whole app`

---

### Task 4: Круглая кнопка-переключатель

**Files:**
- Create: `switcher/ui/widgets.py` (класс `RoundToggle`)
- Test: `tests/ui/test_widgets.py`

**Interfaces:**
- Produces: `RoundToggle(QAbstractButton)`: `__init__(self, kind: str, text: str, parent: QWidget | None = None)`, `kind` ∈ `{"auto", "shift", "power"}` (иначе `ValueError`); `checkable` всегда; `progress() -> float` (0.0 выкл … 1.0 вкл, то, что нарисовано); `animation: QVariantAnimation` (200 мс, ведёт `progress`); `sizeHint() -> QSize` не меньше `QSize(170, 150)` и не уже подписи. Сигналы — штатные `clicked(bool)` / `toggled(bool)`.
- Рисунок — как в `docs/superpowers/specs/2026-12-19-mswitcher-look/mockups.py`, класс `RoundToggle.paintEvent`: круг r=50 с центром в (ширина/2, 58), кольцо 3 px, заливка акцента с альфой 40 при включении; значки: «auto» — «A» и «Я» с двумя дугами-стрелками, «shift» — контур стрелки Shift, «power» — дуга 300° и вертикальная черта; подпись 12pt под кругом. Цвет кольца и значка — интерполяция `OFF`→`ACCENT` и `#6c6f75`→`#ffffff` по `progress`. Наведение — кольцо светлее (отдельная анимация 150 мс). Выключенная (`not isEnabled()`) — рисуется с прозрачностью 0.4.

- [ ] **Step 1: Тесты**

```python
def finish(toggle):
    toggle.animation.setCurrentTime(toggle.animation.duration())

def test_click_toggles_and_emits(qapp):
    t = RoundToggle("auto", "Автопереключение"); t.show()
    seen = []; t.clicked.connect(seen.append)
    t.click(); finish(t)
    assert t.isChecked() and seen == [True] and t.progress() == 1.0
    assert t.text() == "Автопереключение"

def test_set_checked_does_not_emit_clicked(qapp):
    t = RoundToggle("shift", "Single Shift"); seen = []
    t.clicked.connect(seen.append); t.setChecked(True)
    assert seen == []

def test_hidden_toggle_jumps_without_animation(qapp):        # Review Focus 3
    t = RoundToggle("power", "Автозапуск")
    t.setChecked(True)
    assert t.progress() == 1.0

def test_state_flip_during_animation_ends_in_final_state(qapp):  # Review Focus 2
    t = RoundToggle("auto", "Автопереключение"); t.show()
    t.setChecked(True); t.animation.setCurrentTime(80)
    t.setChecked(False); finish(t)
    assert not t.isChecked() and t.progress() == 0.0

def test_disabled_does_not_toggle(qapp):                     # Review Focus 1
    t = RoundToggle("auto", "Автопереключение"); seen = []
    t.clicked.connect(seen.append); t.setEnabled(False)
    QTest.mouseClick(t, Qt.MouseButton.LeftButton)
    assert not t.isChecked() and seen == []

def test_on_and_off_look_different(qapp):
    on, off = RoundToggle("auto", "x"), RoundToggle("auto", "x")
    on.setChecked(True)
    assert on.grab().toImage() != off.grab().toImage()

def test_caption_fits(qapp):
    t = RoundToggle("auto", "Автопереключение")
    assert t.sizeHint().width() >= t.fontMetrics().horizontalAdvance("Автопереключение")

def test_unknown_kind(qapp):
    with pytest.raises(ValueError):
        RoundToggle("sound", "Звук")
```

- [ ] **Step 2: Запустить — падают** (`ModuleNotFoundError: switcher.ui.widgets`)
- [ ] **Step 3: Реализовать `RoundToggle`**
- [ ] **Step 4: Тесты зелёные**
- [ ] **Step 5: Commit** — `feat(ui): round animated toggle`

---

### Task 5: Окно «Настройки» по макету

**Files:**
- Modify: `switcher/ui/settings_window.py`
- Test: `tests/ui/test_windows.py`

**Interfaces:**
- Consumes: `RoundToggle` (Task 4), селекторы `#header`, `#link`, `#muted`, `#danger` (Task 3), `APP_NAME` (Task 1).
- Produces: те же атрибуты; `auto_box`, `single_shift_box`, `autostart_box` — `RoundToggle` (`"auto"`, `"shift"`, `"power"`); новый `header_label: QLabel` (`objectName "header"`, текст `"MSWITCHER"`, высота 130, по центру).

Раскладка сверху вниз: `header_label`; `down_label` (`objectName "danger"`, скрыт, когда служба доступна); ряд из трёх `RoundToggle` с растяжками между ними; `hint_label` (rich text, отступ слева ~110 px): `<b>Double Shift</b> — исправить слово или выделение<br><b>Single Shift</b> — поменять раскладку клавиатуры`; линия 1 px цвета `LINE`; подвал: `version_label` (`objectName "muted"`, текст `f"ВЕРСИЯ {switcher.__version__}"`) слева, `exceptions_button` (`objectName "link"`, текст `"ИСКЛЮЧЕНИЯ"`, плоская) справа. Ширина окна фиксированная — 720. Логика `refresh`/`_apply`/`_set_autostart` и связи `clicked` → `Control` не меняются.

- [ ] **Step 1: Поправить тесты**

```python
# test_settings_texts_version_and_buttons
    assert window.header_label.text() == "MSWITCHER"
    hints = window.hint_label.text()
    assert "<b>Double Shift</b> — исправить слово или выделение" in hints
    assert "<b>Single Shift</b> — поменять раскладку клавиатуры" in hints
    assert window.version_label.text() == f"ВЕРСИЯ {switcher.__version__}"
    assert window.exceptions_button.text() == "ИСКЛЮЧЕНИЯ"

def test_settings_toggles_are_round(qapp, tmp_path):
    window = SettingsWindow(FakeControl(), tmp_path, EXEC, open_exceptions=lambda: None)
    assert [type(b).__name__ for b in (window.auto_box, window.single_shift_box, window.autostart_box)] \
        == ["RoundToggle"] * 3
    assert window.autostart_box.text() == "Автозапуск"

def test_settings_unavailable_click_does_not_call_control(qapp, tmp_path):  # Review Focus 1
    control = FakeControl(State(available=False, auto=False, single_shift=False, layout=""))
    window = SettingsWindow(control, tmp_path, EXEC, open_exceptions=lambda: None)
    window.refresh()
    QTest.mouseClick(window.auto_box, Qt.MouseButton.LeftButton)
    assert control.calls == []
```

Остальные тесты настроек (`click()`, `isChecked()`, `isEnabled()`, `down_label`) остаются как есть и должны пройти.

- [ ] **Step 2: Запустить — падают**, Step 3: переверстать окно, Step 4: весь набор зелёный.
- [ ] **Step 5: Commit** — `feat(ui): settings window in the new look`

---

### Task 6: Сегменты и окно «Исключения» по макету

**Files:**
- Modify: `switcher/ui/widgets.py` (класс `SegmentedControl`)
- Modify: `switcher/ui/exceptions_window.py`
- Test: `tests/ui/test_widgets.py`, `tests/ui/test_windows.py`

**Interfaces:**
- Produces: `SegmentedControl(QWidget)`: `__init__(self, labels: list[str], parent: QWidget | None = None)`; `buttons: list[QPushButton]` (по одной на подпись, `checkable`, взаимоисключающие); `currentIndex() -> int` (по умолчанию 0); `setCurrentIndex(index: int) -> None` (сигнал только при смене); `currentChanged = pyqtSignal(int)`; плашка — дочерний `highlight: QWidget` цвета `ACCENT` с радиусом 6 под кнопками; `animation: QPropertyAnimation` двигает её `geometry` за 200 мс. Контейнер — фон `#33363b`, радиус 8, отступ 3.
- Окно: новые `title_label` (`objectName "title"`, `"Правила автопереключения"`, по центру) и `segments: SegmentedControl(["Для слов", "В программах"])`; `tabs` остаётся `QTabWidget` со скрытой полосой вкладок (`tabBar().hide()`), `segments.currentChanged` → `tabs.setCurrentIndex`. В каждой вкладке: список (`setAlternatingRowColors(True)`) и снизу строка: рамка `#plusMinus` с кнопками `+` и `−` без зазора, затем подпись (`objectName "muted"`): `words_caption` = `"MSwitcher не будет исправлять эти слова"`, `programs_caption` = `"Здесь автоисправление выключено"`. `error_label` — `objectName "danger"`, над переключателем. Размер окна 480×520.

- [ ] **Step 1: Тесты**

```python
# tests/ui/test_widgets.py
def test_segments_switch_and_signal(qapp):
    s = SegmentedControl(["Для слов", "В программах"]); s.show(); seen = []
    s.currentChanged.connect(seen.append)
    s.buttons[1].click()
    assert s.currentIndex() == 1 and seen == [1]
    s.setCurrentIndex(1)
    assert seen == [1]                      # без смены — без сигнала
    s.animation.setCurrentTime(s.animation.duration())
    assert s.highlight.geometry().center().x() == s.buttons[1].geometry().center().x()

# tests/ui/test_windows.py
def test_exceptions_tabs_and_captions(...):  # существующий, обновить
    assert [b.text() for b in window.segments.buttons] == ["Для слов", "В программах"]
    assert window.tabs.tabBar().isHidden()
    assert window.title_label.text() == "Правила автопереключения"
    assert window.words_caption.text() == "MSwitcher не будет исправлять эти слова"
    assert window.programs_caption.text() == "Здесь автоисправление выключено"

def test_segments_switch_tabs(qapp, tmp_path):
    window, _, _ = _exceptions_window(tmp_path)
    window.segments.buttons[1].click()
    assert window.tabs.currentIndex() == 1
```

`tabs.tabText` в старом тесте сохраняется (вкладки по-прежнему называются «Для слов»/«В программах»).

- [ ] **Step 2: Запустить — падают**, Step 3: реализовать, Step 4: весь набор зелёный.
- [ ] **Step 5: Commit** — `feat(ui): segmented tabs and exceptions window in the new look`

---

### Task 7: Сверка с макетами

**Files:** без изменений кода, кроме правок по итогам сверки.

- [ ] **Step 1: Снимки окон из кода ветки**

Скрипт в scratchpad (не в репо): `QApplication(["x", "-platform", "offscreen"])`, `setup_app(app)`, окна с `FakeControl`-подобной заглушкой и временным HOME, `grab().save(...)` для «Настроек» (служба работает; служба не работает) и «Исключений» (обе вкладки, с парой слов), плюс `QInputDialog` и `AppPicker`.

- [ ] **Step 2: Сравнить глазами с `docs/superpowers/specs/2026-12-19-mswitcher-look/settings_A.png` и `exceptions.png`**

Расхождения в цветах, порядке элементов, подписях — исправить в коде, тесты зелёные, commit `fix(ui): match mockups`. Снимки показать человеку.

- [ ] **Step 3: Полный прогон**

Run: `poetry run pytest -q`
Expected: всё зелёное.

## После вливания (`/deliver`)

Новый вид в системе появится только после переустановки: `sudo -A make -C install install USER_NAME=n1`, затем `sudo -k` и `bash install/user-setup.sh` (ставит иконку в `~/.local/share/icons/hicolor/scalable/apps/`, обновляет скрипт KWin, перезапускает трей). Приёмка руками: иконка `EN`/`RU` фиолетовая; клик по трею — «Настройки» в новом виде, круглые кнопки плавно переключаются; «Исключения» — плашка переезжает; в «Системных настройках → Скрипты KWin» имя «MSwitcher: active window».
