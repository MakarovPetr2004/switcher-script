"""Окно «Настройки»: автопереключение, Single Shift, автозапуск, версия."""

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtWidgets import (
    QCheckBox, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

import switcher
from switcher import APP_NAME
from switcher.ui import autostart
from switcher.ui.control import Control, State

TITLE = APP_NAME


class SettingsWindow(QWidget):
    """Переключатели шлют команды демону; отметки ставит только состояние из Control."""

    def __init__(self, control: Control, home: Path, exec_line: str,
                 open_exceptions: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._control = control
        self._home = home
        self._exec_line = exec_line
        self.setWindowTitle(TITLE)

        self.down_label = QLabel("Служба не работает")
        self.down_label.setStyleSheet("color: #da4453; font-weight: bold;")
        self.down_label.hide()
        self.auto_box = QCheckBox("Автопереключение")
        self.single_shift_box = QCheckBox("Single Shift")
        self.hint_label = QLabel("Double Shift — исправить слово или выделение\n"
                                 "Single Shift — поменять раскладку")
        self.exceptions_button = QPushButton("Исключения")
        self.autostart_box = QCheckBox("Автозапуск")
        self.version_label = QLabel(f"версия {switcher.__version__}")

        toggles = QGridLayout()
        toggles.addWidget(self.auto_box, 0, 0)
        toggles.addWidget(self.single_shift_box, 0, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.exceptions_button)
        bottom.addStretch()
        bottom.addWidget(self.autostart_box)
        bottom.addStretch()
        bottom.addWidget(self.version_label)
        layout = QVBoxLayout(self)
        layout.addWidget(self.down_label)
        layout.addLayout(toggles)
        layout.addWidget(self.hint_label)
        layout.addLayout(bottom)

        # clicked, а не toggled: программная отметка из состояния не шлёт команду обратно
        self.auto_box.clicked.connect(control.set_auto)
        self.single_shift_box.clicked.connect(control.set_single_shift)
        self.exceptions_button.clicked.connect(open_exceptions)
        self.autostart_box.clicked.connect(self._set_autostart)
        control.subscribe(self._apply)

    def refresh(self) -> None:
        """Перечитать состояние демона и автозапуск (R11: при показе окна)."""
        self._apply(self._control.state())
        self.autostart_box.setChecked(autostart.is_enabled(self._home))

    def showEvent(self, event) -> None:
        self.refresh()
        super().showEvent(event)

    def _apply(self, state: State) -> None:
        self.down_label.setHidden(state.available)
        for box, checked in ((self.auto_box, state.auto),
                             (self.single_shift_box, state.single_shift)):
            box.setEnabled(state.available)
            box.setChecked(state.available and checked)

    def _set_autostart(self, enabled: bool) -> None:
        try:
            autostart.set_enabled(enabled, self._home, self._exec_line)
        except OSError as exc:
            QMessageBox.warning(self, TITLE, f"Не удалось изменить автозапуск: {exc}")
        self.autostart_box.setChecked(autostart.is_enabled(self._home))
