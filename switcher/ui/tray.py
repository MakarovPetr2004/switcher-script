"""Значок в трее: раскладка и состояние автопереключения, меню окон и автозапуска."""

from collections.abc import Callable

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon, QWidget

from switcher import APP_NAME
from switcher.ui.control import SERVICE_DOWN, Control, State
from switcher.ui.icon import render_icon
from switcher.ui.platform import Autostart

TITLE = APP_NAME


def present(window: QWidget) -> None:
    """Показать окно поверх остальных (уже открытое — поднять)."""
    window.show()
    window.raise_()
    window.activateWindow()


def _tooltip(state: State) -> str:
    if not state.available:
        return state.reason or SERVICE_DOWN
    return f"Автопереключение {'включено' if state.auto else 'выключено'}"


class Tray(QSystemTrayIcon):
    """open_settings — что делает «Настройки», по умолчанию показывает окно settings.
    click_opens_settings — щелчок по значку делает то же; False — только открывает меню."""

    def __init__(self, control: Control, settings: QWidget, exceptions: QWidget,
                 autostart: Autostart, parent=None, *,
                 open_settings: Callable[[], None] | None = None,
                 click_opens_settings: bool = True) -> None:
        super().__init__(parent)
        self._control = control
        self._settings = settings
        self._open_settings = open_settings or (lambda: present(settings))
        self._exceptions = exceptions
        self._autostart = autostart

        # у QSystemTrayIcon нет родителя-виджета: меню держим ссылкой, иначе его соберёт GC
        self._menu = QMenu()
        self._menu.addAction("Настройки", lambda: self._open_settings())
        self._menu.addAction("Исключения", lambda: present(exceptions))
        self.autostart_action = QAction("Автозапуск", self._menu)
        self.autostart_action.setCheckable(True)
        self.autostart_action.triggered.connect(self._set_autostart)
        self._menu.addAction(self.autostart_action)
        self._menu.addSeparator()
        self._menu.addAction("Выйти", QApplication.quit)
        self._menu.aboutToShow.connect(self._refresh)
        self.setContextMenu(self._menu)

        if click_opens_settings:
            self.activated.connect(self._on_activated)
        control.subscribe(self._apply)
        self._apply(control.state())
        self.autostart_action.setChecked(autostart.is_enabled())

    def _apply(self, state: State) -> None:
        self.setIcon(render_icon(state.layout, state.available and state.auto, state.available))
        self.setToolTip(f"{TITLE}: {_tooltip(state)}")

    def _refresh(self) -> None:
        """R11: перечитать состояние при открытии меню — после таймаута демона
        владелец имени не меняется, и сигнала об этом не будет."""
        self._apply(self._control.state())
        self.autostart_action.setChecked(self._autostart.is_enabled())

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._open_settings()

    def _set_autostart(self, enabled: bool) -> None:
        try:
            self._autostart.set_enabled(enabled)
        except OSError as exc:
            QMessageBox.warning(None, TITLE, f"Не удалось изменить автозапуск: {exc}")
        self.autostart_action.setChecked(self._autostart.is_enabled())
