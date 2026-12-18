"""Значок в трее: раскладка и состояние автопереключения, меню окон и автозапуска."""

from pathlib import Path

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon, QWidget

from switcher import APP_NAME
from switcher.ui import autostart
from switcher.ui.control import Control, State
from switcher.ui.icon import render_icon

TITLE = APP_NAME


def present(window: QWidget) -> None:
    """Показать окно поверх остальных (уже открытое — поднять)."""
    window.show()
    window.raise_()
    window.activateWindow()


def _tooltip(state: State) -> str:
    if not state.available:
        return "Служба не работает"
    return f"Автопереключение {'включено' if state.auto else 'выключено'}"


class Tray(QSystemTrayIcon):
    def __init__(self, control: Control, settings: QWidget, exceptions: QWidget,
                 home: Path, exec_line: str, parent=None) -> None:
        super().__init__(parent)
        self._control = control
        self._settings = settings
        self._exceptions = exceptions
        self._home = home
        self._exec_line = exec_line

        # у QSystemTrayIcon нет родителя-виджета: меню держим ссылкой, иначе его соберёт GC
        self._menu = QMenu()
        self._menu.addAction("Настройки", lambda: present(settings))
        self._menu.addAction("Исключения", lambda: present(exceptions))
        self.autostart_action = QAction("Автозапуск", self._menu)
        self.autostart_action.setCheckable(True)
        self.autostart_action.triggered.connect(self._set_autostart)
        self._menu.addAction(self.autostart_action)
        self._menu.addSeparator()
        self._menu.addAction("Выйти", QApplication.quit)
        self._menu.aboutToShow.connect(self._refresh)
        self.setContextMenu(self._menu)

        self.activated.connect(self._on_activated)
        control.subscribe(self._apply)
        self._apply(control.state())
        self.autostart_action.setChecked(autostart.is_enabled(home))

    def _apply(self, state: State) -> None:
        self.setIcon(render_icon(state.layout, state.available and state.auto, state.available))
        self.setToolTip(f"{TITLE}: {_tooltip(state)}")

    def _refresh(self) -> None:
        """R11: перечитать состояние при открытии меню — после таймаута демона
        владелец имени не меняется, и сигнала об этом не будет."""
        self._apply(self._control.state())
        self.autostart_action.setChecked(autostart.is_enabled(self._home))

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            present(self._settings)

    def _set_autostart(self, enabled: bool) -> None:
        try:
            autostart.set_enabled(enabled, self._home, self._exec_line)
        except OSError as exc:
            QMessageBox.warning(None, TITLE, f"Не удалось изменить автозапуск: {exc}")
        self.autostart_action.setChecked(autostart.is_enabled(self._home))
