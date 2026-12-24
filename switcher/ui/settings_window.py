"""Окно «Настройки»: автопереключение, Single Shift, автозапуск, версия."""

from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

import switcher
from switcher import APP_NAME
from switcher.ui.control import SERVICE_DOWN, Control, State
from switcher.ui.platform import Autostart
from switcher.ui.theme import LINE
from switcher.ui.widgets import RoundToggle

TITLE = APP_NAME
WIDTH = 720
HEADER_HEIGHT = 130


class SettingsWindow(QWidget):
    """Переключатели шлют команды демону; отметки ставит только состояние из Control."""

    def __init__(self, control: Control, autostart: Autostart,
                 open_exceptions: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._control = control
        self._autostart = autostart
        self.setWindowTitle(TITLE)
        self.setFixedWidth(WIDTH)

        self.header_label = QLabel(APP_NAME.upper())
        self.header_label.setObjectName("header")
        self.header_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.header_label.setFixedHeight(HEADER_HEIGHT)
        self.down_label = QLabel(SERVICE_DOWN)
        self.down_label.setObjectName("danger")
        self.down_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.down_label.setWordWrap(True)
        self.down_label.setContentsMargins(0, 18, 0, 0)
        self.down_label.setStyleSheet("font-size: 12pt;")
        self.down_label.hide()
        self.auto_box = RoundToggle("auto", "Автопереключение")
        self.single_shift_box = RoundToggle("shift", "Single Shift")
        self.autostart_box = RoundToggle("power", "Автозапуск")
        self.hint_label = QLabel('<p style="line-height: 190%; margin: 0;">'
                                 "<b>Double Shift</b> — исправить слово или выделение<br>"
                                 "<b>Single Shift</b> — поменять раскладку клавиатуры</p>")
        self.hint_label.setTextFormat(Qt.TextFormat.RichText)
        self.hint_label.setStyleSheet("font-size: 12pt;")
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {LINE};")
        self.version_label = QLabel(f"ВЕРСИЯ {switcher.__version__}")
        self.version_label.setObjectName("muted")
        self.version_label.setStyleSheet("font-weight: bold; font-size: 10pt;")
        self.exceptions_button = QPushButton("ИСКЛЮЧЕНИЯ")
        self.exceptions_button.setObjectName("link")
        self.exceptions_button.setFlat(True)
        self.exceptions_button.setCursor(Qt.CursorShape.PointingHandCursor)
        # как у круглых кнопок: фокус — только с клавиатуры, рамка — в стилях (#link:focus)
        self.exceptions_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)

        toggles = QHBoxLayout()
        toggles.setContentsMargins(40, 30, 40, 10)
        toggles.addStretch()
        for toggle in (self.auto_box, self.single_shift_box, self.autostart_box):
            toggles.addWidget(toggle)
            toggles.addStretch()
        hints = QVBoxLayout()
        hints.setContentsMargins(110, 12, 40, 24)
        hints.addWidget(self.hint_label)
        footer = QHBoxLayout()
        footer.setContentsMargins(28, 12, 22, 14)
        footer.addWidget(self.version_label)
        footer.addStretch()
        footer.addWidget(self.exceptions_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header_label)
        layout.addWidget(self.down_label)
        layout.addLayout(toggles)
        layout.addLayout(hints)
        layout.addWidget(line)
        layout.addLayout(footer)

        # clicked, а не toggled: программная отметка из состояния не шлёт команду обратно
        self.auto_box.clicked.connect(control.set_auto)
        self.single_shift_box.clicked.connect(control.set_single_shift)
        self.exceptions_button.clicked.connect(open_exceptions)
        self.autostart_box.clicked.connect(self._set_autostart)
        control.subscribe(self._apply)

    def refresh(self) -> None:
        """Перечитать состояние демона и автозапуск (R11: при показе окна)."""
        self._apply(self._control.state())
        self.autostart_box.setChecked(self._autostart.is_enabled())

    def showEvent(self, event) -> None:
        self.refresh()
        # при открытии окна кнопки сразу в конечном виде, без анимации
        for toggle in (self.auto_box, self.single_shift_box, self.autostart_box):
            toggle.settle()
        super().showEvent(event)

    def _apply(self, state: State) -> None:
        self.down_label.setText(state.reason or SERVICE_DOWN)
        self.down_label.setHidden(state.available)
        for box, checked in ((self.auto_box, state.auto),
                             (self.single_shift_box, state.single_shift)):
            box.setEnabled(state.available)
            box.setChecked(state.available and checked)

    def _set_autostart(self, enabled: bool) -> None:
        try:
            self._autostart.set_enabled(enabled)
        except OSError as exc:
            QMessageBox.warning(self, TITLE, f"Не удалось изменить автозапуск: {exc}")
        self.autostart_box.setChecked(self._autostart.is_enabled())
