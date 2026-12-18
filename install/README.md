# Установка автопереключателя раскладки

Две части, ставить по порядку.

## 1. Root-часть — `Makefile`

```
sudo -A make -C install install
sudo -k
```

Что делает:

- ставит из pacman `python-evdev`, `python-dbus-fast`, `hunspell-ru`, `hunspell-en_us`;
- копирует пакет `switcher/`, `convert_layout.py` и точки входа `switcher_inputd.py`,
  `switcher_daemon.py` в `/usr/local/lib/switcher` (владелец root, каталоги 755, файлы 644,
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

Без `sudo`. Ставит (или обновляет) скрипт KWin `switcher-activewindow`, включает его,
кладёт `net.local.switcher-toggle.desktop` в `~/.local/share/applications/` и
привязывает к нему **Ctrl+Pause** — включить/выключить автопереключение. Если сочетание
не срабатывает сразу — перезайти в сессию. Запускать повторно можно.

## Настройки и данные

### `~/.config/switcher/apps.toml` — режимы по программам

Дополняет и переопределяет встроенные умолчания (`switcher/core/rules.py`). Ключ —
класс окна KWin (`resourceClass`), регистр не важен:

```toml
[apps]                         # точный класс окна
"org.telegram.desktop" = "auto"
"kitty" = "terminal"           # новый терминал
"my.game" = "off"              # игра, которая не уходит на весь экран

[prefixes]                     # начало класса окна
"steam_app_" = "off"           # все игры Steam
```

Режимы: `auto` — автоисправление и тапы Shift; `manual` — только тапы Shift;
`terminal` — тапы Shift, двойной тап меняет только слово из трекера (без Ctrl+C);
`off` — ничего. Программа без правила — `manual`, а если её окно на весь экран —
`off` (считается игрой; явное правило важнее). Класс окна: `qdbus6 org.kde.KWin /KWin
org.kde.KWin.queryWindowInfo` и щелчок по окну — поле `resourceClass`. Файл читается при
запуске демона: после правки `pkill -f switcher_daemon.py` — inputd поднимет демон заново
через 2 с. Ошибка в файле — сообщение в журнале и умолчания.

### `~/.local/share/switcher/exceptions.txt` — слова, которые не исправлять

Одно слово в строке, как оно набрано (`ghbdtn`), в нижнем регистре. Пополняется само:
двойной тап сразу после автоисправления или перенабор стёртого исправленного слова.
Чтобы слово снова исправлялось — удалить строку. Читается на каждом слове, перезапуск
не нужен.

### `~/.local/share/switcher/state.json` — автоисправление вкл/выкл

`{"auto": true}` или `{"auto": false}`, переключается **Ctrl+Pause**. Нет файла или он
битый — автоисправление включено.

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
