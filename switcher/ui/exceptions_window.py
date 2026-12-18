"""Окно «Исключения»: слова, которые не исправляются, и программы без автоисправления."""

from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from switcher import APP_NAME
from switcher.core.program_exceptions import ProgramExceptions
from switcher.core.store import ExceptionStore
from switcher.ui.app_picker import AppPicker, app_icon
from switcher.ui.control import Control
from switcher.ui.linux.catalog import AppEntry, entry_for_class, installed_apps

TITLE = APP_NAME
_CLASS = Qt.ItemDataRole.UserRole  # класс окна (или "<префикс>*") у строки программы


def _tab(caption: str) -> tuple[QWidget, QLabel, QListWidget, QPushButton, QPushButton]:
    page = QWidget()
    label = QLabel(caption)
    items = QListWidget()
    plus, minus = QPushButton("+"), QPushButton("−")
    buttons = QHBoxLayout()
    buttons.addWidget(plus)
    buttons.addWidget(minus)
    buttons.addStretch()
    layout = QVBoxLayout(page)
    layout.addWidget(label)
    layout.addWidget(items)
    layout.addLayout(buttons)
    return page, label, items, plus, minus


class ExceptionsWindow(QWidget):
    """Правки сразу пишутся в файлы; ошибка записи — сообщение, окно не падает (R7)."""

    def __init__(self, control: Control, programs: ProgramExceptions, words: ExceptionStore,
                 apps: Callable[[], list[AppEntry]] = installed_apps,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._control = control
        self._programs = programs
        self._words = words
        self._load_apps = apps
        self._apps: list[AppEntry] = []
        self.setWindowTitle(TITLE)
        self.resize(420, 480)

        self.tabs = QTabWidget()
        page, self.words_caption, self.words_list, self.words_plus, self.words_minus = _tab(
            "Эти слова не исправляются")
        self.tabs.addTab(page, "Для слов")
        page, self.programs_caption, self.programs_list, self.programs_plus, \
            self.programs_minus = _tab("Здесь автоисправление выключено")
        self.tabs.addTab(page, "В программах")
        # файл, который не прочитать, — надпись в окне, а не исключение из showEvent:
        # необработанное исключение в виртуальном методе PyQt6 роняет весь процесс трея
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #da4453;")
        self.error_label.hide()
        layout = QVBoxLayout(self)
        layout.addWidget(self.error_label)
        layout.addWidget(self.tabs)

        self.words_plus.clicked.connect(self._add_word)
        self.words_minus.clicked.connect(self._remove_word)
        self.programs_plus.clicked.connect(self._add_program)
        self.programs_minus.clicked.connect(self._remove_program)

    def refresh(self) -> None:
        """Перечитать файлы и каталог программ: их меняют самообучение и ручные правки."""
        errors = []
        self._apps = self._load_apps()
        self.words_list.clear()
        try:
            self.words_list.addItems(self._words.words())
        except (ValueError, OSError) as exc:  # UnicodeDecodeError — тоже ValueError
            errors.append(f"Не удалось прочитать слова: {exc}")
        self.programs_list.clear()
        try:
            programs = self._programs.list()
        except (ValueError, OSError) as exc:
            errors.append(f"Не удалось прочитать программы: {exc}")
            programs = []
        for program in programs:
            entry = entry_for_class(program.app_class, self._apps)
            name = entry.name if entry else program.app_class
            if program.builtin:
                name += " (по умолчанию)"
            item = QListWidgetItem(app_icon(entry.icon if entry else ""), name)
            item.setToolTip(program.app_class)
            item.setData(_CLASS, program.app_class)
            self.programs_list.addItem(item)
        self.error_label.setText("\n".join(errors))
        self.error_label.setHidden(not errors)

    def showEvent(self, event) -> None:
        self.refresh()
        super().showEvent(event)

    # --- слова ---

    def _add_word(self) -> None:
        word, ok = QInputDialog.getText(self, TITLE, "Слово, которое не исправлять:",
                                        QLineEdit.EchoMode.Normal, "")
        if ok and word.strip():
            self._edit(lambda: self._words.add(word))

    def _remove_word(self) -> None:
        item = self.words_list.currentItem()
        if item is not None:
            self._edit(lambda: self._words.remove(item.text()))

    # --- программы ---

    def _pick_program(self) -> tuple[str, bool] | None:
        try:
            excluded = [program.app_class for program in self._programs.list()]
        except (ValueError, OSError):  # ошибку уже показывает error_label
            excluded = []
        picker = AppPicker(self._control, self._apps, excluded, self)
        if picker.exec() != AppPicker.DialogCode.Accepted:
            return None
        return picker.selected()

    def _add_program(self) -> None:
        picked = self._pick_program()
        if picked is not None:
            app_class, terminal = picked
            self._edit(lambda: self._programs.add(app_class, terminal), reload=True)

    def _remove_program(self) -> None:
        item = self.programs_list.currentItem()
        if item is not None:
            app_class = item.data(_CLASS)
            self._edit(lambda: self._programs.remove(app_class), reload=True)

    # ---

    def _edit(self, change: Callable[[], None], reload: bool = False) -> None:
        """Правка файла; после правки программ демон перечитывает правила."""
        try:
            change()
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, TITLE, f"Не удалось сохранить изменение:\n{exc}")
            return
        if reload:
            self._control.reload_rules()
        self.refresh()
