# Установка MSwitcher — автопереключателя раскладки

Здесь — установка на Linux (Arch, KDE Plasma). Для Mac — отдельная инструкция:
[macos/README.md](macos/README.md).

Две части, ставить по порядку.

## 1. Root-часть — `Makefile`

```
sudo -A make -C install install
sudo -k
```

Что делает:

- ставит из pacman `python-evdev`, `python-dbus-fast`, `python-pyqt6` (для трея),
  `hunspell-ru`, `hunspell-en_us`;
- копирует пакет `switcher/` (вместе с `switcher/ui`), `convert_layout.py` и точки входа
  `switcher_inputd.py`, `switcher_daemon.py`, `switcher_tray.py` в `/usr/local/lib/switcher` (владелец root, каталоги 755, файлы 644,
  без `__pycache__` и тестов). Нажатия получает только этот код — код из репозитория и
  poetry-venv в цепочку не попадают;
- пишет `/etc/switcher/inputd.conf` с `user=` — тем, кто вызвал `sudo`
  (другой пользователь: `USER_NAME=имя`; `root` и пустое имя не принимаются);
- ставит `/etc/systemd/system/switcher-inputd.service` и включает службу.

Служба `switcher-inputd` работает от root, читает клавиатуры и сама запускает демон
сессии от имени пользователя. После правок в репозитории — повторить `make install`:
в систему попадает только установленная копия.

## 2. Пользовательская часть — `user-setup.sh`

```
./install/user-setup.sh
```

Без `sudo`. Запускать повторно можно. Что делает:

- ставит (или обновляет) скрипт KWin `switcher-activewindow` и включает его;
- убирает старые сочетания **Pause** (`switcher-convert`) и **Ctrl+Pause**
  (вкл/выкл): файлы `~/.local/share/applications/net.local.switcher-convert.desktop`,
  `switcher-convert.desktop`, `net.local.switcher-toggle.desktop`,
  `~/.local/bin/switcher-convert` и их привязки в `kglobalshortcutsrc`. Перед этим
  кладёт копии в `~/.local/share/switcher/backup/` (каталог 700): сами файлы и
  `shortcuts.txt` со строками `имя.desktop=сочетание`. Повторный запуск бэкап не
  затирает — уже сохранённые файлы и строки не меняются;
- делает Caps Lock обычным: убирает `grp:caps_toggle` из `Options` в `~/.config/kxkbrc`
  (остальные опции и их порядок сохраняются, `install/kxkb_options.py`) и просит KDE
  перечитать настройки: KWin применяет раскладку по уведомлению `kwriteconfig6 --notify`.
  Что KWin выдаёт программам на самом деле, видно по `xkbcli dump-keymap-wayland`
  (строка `key <CAPS>`). Если Caps Lock всё ещё переключает раскладку — перезайдите в
  сессию;
- кладёт `net.local.switcher-tray.desktop` в `~/.config/autostart/` (или
  `$XDG_CONFIG_HOME/autostart/`) и запускает трей. Уже запущенный трей
  перезапускается: иначе после `make install` он до перезахода работал бы на старом
  коде. Поэтому после каждого `make install` запускайте и `user-setup.sh`.

## Трей

Значок раскладки в системном лотке: `RU`/`EN`, серый — автоисправление выключено.
Трей — отдельный процесс пользователя (`/usr/local/lib/switcher/switcher_tray.py`):
клавиатуру он не читает, с демоном говорит только по DBus (`net.local.Switcher`). Демон
недоступен — трей не падает и ждёт его. Запущен может быть только один экземпляр.

Щелчок по значку открывает окно **Настройки**: «Автопереключение» (вкл/выкл — то, что
раньше делал Ctrl+Pause), «Single Shift», кнопка «Исключения», «Автозапуск» (файл
`~/.config/autostart/net.local.switcher-tray.desktop` — тот же, что кладёт
`user-setup.sh`). Меню по правой кнопке: «Настройки», «Исключения», «Автозапуск»,
«Выйти» (закрывает только трей, демон продолжает работать).

### Окно «Исключения» — чёрный список

- **Слова** — слова, которые не исправлять (`exceptions.txt`, см. ниже): добавить,
  удалить.
- **Программы** — где автоисправление выключено или ограничено (`apps.toml`, см. ниже).
  Добавить — из списка установленных и недавно открытых программ: терминал (в `.desktop`
  есть `TerminalEmulator`) получает режим `terminal`, остальные — `manual`. Встроенные
  исключения видны в списке; удалить встроенное — значит записать для него `auto`,
  удалить своё — убрать запись. Правка из окна сразу применяется демоном (`ReloadRules`),
  но переписывает `apps.toml` заново: комментарии в нём теряются. Если `apps.toml` окно
  прочитать не может (не TOML, лишние ключи верхнего уровня, нестроковые значения), оно
  показывает ошибку и файл не меняет.

## Настройки и данные

### `~/.config/switcher/apps.toml` — режимы по программам

Дополняет и переопределяет встроенные умолчания (`switcher/core/rules.py`). Ключ —
класс окна KWin (`resourceClass`), регистр не важен:

```toml
[apps]                         # точный класс окна
"foot" = "terminal"            # терминал, которого нет во встроенных
"firefox" = "auto"             # исправлять и в полноэкранном браузере
"my.game" = "off"              # игра, которая не уходит на весь экран

[prefixes]                     # начало класса окна
"steam_app_" = "off"           # все игры Steam
```

Режимы: `auto` — автоисправление и тапы Shift; `manual` — только тапы Shift;
`terminal` — тапы Shift, двойной тап меняет только слово из трекера (без Ctrl+C);
`off` — ничего. Программа без правила — `auto`, а если её окно на весь экран —
`off` (считается игрой; явное правило важнее). Класс окна: `qdbus6 org.kde.KWin /KWin
org.kde.KWin.queryWindowInfo` и щелчок по окну — поле `resourceClass`. Демон читает
файл при запуске и по `ReloadRules` — его зовёт окно «Исключения» после каждой правки,
так что изменения из окна применяются сразу. После ручной правки файла —
`pkill -f switcher_daemon.py`: inputd поднимет демон заново через 2 с. Ошибка в файле —
сообщение в журнале и умолчания.

### `~/.local/share/switcher/exceptions.txt` — слова, которые не исправлять

Одно слово в строке, как оно набрано (`ghbdtn`), в нижнем регистре. Пополняется само:
двойной тап сразу после автоисправления или перенабор стёртого исправленного слова.
Чтобы слово снова исправлялось — удалить строку. Читается на каждом слове, перезапуск
не нужен.

### `~/.local/share/switcher/state.json` — автоисправление вкл/выкл

`{"auto": true, "single_shift": true}`: «Автопереключение» и «Single Shift»,
переключаются из трея. Нет файла, он битый или ключа нет — соответствующая настройка
включена.

### `~/.local/share/switcher/backup/` — старые сочетания Pause

Копии файлов и привязок Pause/Ctrl+Pause, снятых `user-setup.sh` (см. выше). Вернуть
вручную: скопировать файлы обратно и задать сочетания в «Параметры системы → Комбинации
клавиш».

Каталог `~/.local/share/switcher` — права 700, файлы в нём — 600.

## Проверка

```
systemctl status switcher-inputd
journalctl -u switcher-inputd
```

Служба `active (running)`; в журнале — только служебные события, нажатий там нет.

## Удаление

```
./install/user-setup.sh --uninstall
sudo -A make -C install uninstall
sudo -k
```

`make uninstall` останавливает службу и удаляет unit, `/usr/local/lib/switcher` и
`/etc/switcher`. Данные пользователя в `~/.local/share/switcher` остаются.

`user-setup.sh --uninstall` убирает трей из автозапуска и останавливает его, возвращает
`grp:caps_toggle` в `Options` (если его там нет) и удаляет скрипт KWin. Pause и
Ctrl+Pause **не** восстанавливаются — бэкап остаётся в `~/.local/share/switcher/backup/`.
