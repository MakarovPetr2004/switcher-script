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
