# Root-часть установки. Запуск: sudo -A make -C install install, затем sudo -k.
# Код, который получает нажатия, живёт только в root-каталоге $(LIB): см. спеку, «Подходы».

SRC := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))..)
LIB := /usr/local/lib/switcher
ETC := /etc/switcher
UNIT := /etc/systemd/system/switcher-inputd.service
SERVICE := switcher-inputd
DEPS := python-evdev python-dbus-fast python-pyqt6 qt6-svg hunspell-ru hunspell-en_us

# Пользователь, от имени которого inputd запускает демон сессии: тот, кто вызвал sudo.
USER_NAME ?= $(SUDO_USER)

# Исходники пакета и его SVG (иконка): без __pycache__ и .pyc; тесты лежат вне switcher/.
PKG_FILES := $(shell cd $(SRC) && find switcher -type f \( -name '*.py' -o -name '*.svg' \) -not -path '*/__pycache__/*' | LC_ALL=C sort)
PKG_DIRS := $(sort $(patsubst %/,%,$(dir $(PKG_FILES))))
TOP_FILES := convert_layout.py install/switcher_inputd.py install/switcher_daemon.py install/switcher_tray.py

DIR := install -d -o root -g root -m 755
FILE := install -o root -g root -m 644

define NL


endef

.PHONY: install uninstall check-user

check-user:
	$(if $(filter-out root,$(USER_NAME)),,$(error USER_NAME пуст или root: запускать через sudo от обычного пользователя или передать USER_NAME=имя))
	id -u -- '$(USER_NAME)' >/dev/null

install: check-user
	pacman -S --needed --noconfirm $(DEPS)
	systemctl stop $(SERVICE) 2>/dev/null || true
	rm -rf $(LIB)
	$(DIR) $(LIB)
	$(foreach d,$(PKG_DIRS),$(DIR) $(LIB)/$(d)$(NL))
	$(foreach f,$(PKG_FILES),$(FILE) $(SRC)/$(f) $(LIB)/$(f)$(NL))
	$(foreach f,$(TOP_FILES),$(FILE) $(SRC)/$(f) $(LIB)/$(notdir $(f))$(NL))
	$(DIR) $(ETC)
	sed 's/@USER_NAME@/$(USER_NAME)/' $(SRC)/install/inputd.conf | $(FILE) /dev/stdin $(ETC)/inputd.conf
	$(FILE) $(SRC)/install/switcher-inputd.service $(UNIT)
	systemctl daemon-reload
	systemctl enable --now $(SERVICE)

# Данные пользователя (~/.local/share/switcher) не трогаем.
uninstall:
	systemctl disable --now $(SERVICE) 2>/dev/null || true
	rm -f $(UNIT)
	systemctl daemon-reload
	rm -rf $(LIB) $(ETC)
