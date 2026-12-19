"""Окно «Исключения»: слова, которые не исправляются, и программы без автоисправления."""

from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from switcher import APP_NAME
from switcher.core.program_exceptions import ProgramExceptions
from switcher.core.store import ExceptionStore
from switcher.ui.app_picker import AppPicker, app_icon
from switcher.ui.catalog import AppEntry, entry_for_class
from switcher.ui.control import Control
from switcher.ui.theme import SURFACE
from switcher.ui.widgets import SegmentedControl

TITLE = APP_NAME
_CLASS = Qt.ItemDataRole.UserRole  # класс окна (или "<префикс>*") у строки программы


def _tab(caption: str) -> tuple[QWidget, QLabel, QListWidget, QPushButton, QPushButton]:
    """Список и снизу сдвоенная кнопка «+ | −» с подписью."""
    page = QWidget()
    items = QListWidget()
    items.setAlternatingRowColors(True)
    # Shift — диапазон, Ctrl (на Mac — Cmd) — по одной
    items.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # длинное — «…»
    plus_minus = QFrame()
    plus_minus.setObjectName("plusMinus")
    plus, minus = QPushButton("+", plus_minus), QPushButton("−", plus_minus)
    plus.setObjectName("plus")
    pair = QHBoxLayout(plus_minus)
    pair.setContentsMargins(0, 0, 0, 0)
    pair.setSpacing(0)
    pair.addWidget(plus)
    pair.addWidget(minus)
    label = QLabel(caption)
    label.setObjectName("muted")
    label.setStyleSheet("font-size: 11pt;")
    bottom = QHBoxLayout()
    bottom.addWidget(plus_minus)
    bottom.addSpacing(16)
    bottom.addWidget(label)
    bottom.addStretch()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(14)
    layout.addWidget(items, 1)
    layout.addLayout(bottom)
    return page, label, items, plus, minus


class ExceptionsWindow(QWidget):
    """Правки сразу пишутся в файлы; ошибка записи — сообщение, окно не падает (R7)."""

    def __init__(self, control: Control, programs: ProgramExceptions, words: ExceptionStore,
                 apps: Callable[[], list[AppEntry]],
                 icon: Callable[[str], QIcon] = app_icon,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._control = control
        self._programs = programs
        self._words = words
        self._load_apps = apps
        self._icon = icon
        self._apps: list[AppEntry] = []
        self.setWindowTitle(TITLE)
        self.resize(480, 520)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(SURFACE))
        self.setPalette(palette)
        self.setAutoFillBackground(True)

        self.title_label = QLabel("Правила автопереключения")
        self.title_label.setObjectName("title")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.segments = SegmentedControl(["Для слов", "В программах"])
        # вкладки остаются QTabWidget (их API у тестов и логики), полоса — сегменты сверху
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()
        page, self.words_caption, self.words_list, self.words_plus, self.words_minus = _tab(
            f"{APP_NAME} не будет исправлять эти слова")
        self.tabs.addTab(page, "Для слов")
        page, self.programs_caption, self.programs_list, self.programs_plus, \
            self.programs_minus = _tab("Здесь автоисправление выключено")
        self.tabs.addTab(page, "В программах")
        # файл, который не прочитать, — надпись в окне, а не исключение из showEvent:
        # необработанное исключение в виртуальном методе PyQt6 роняет весь процесс трея
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setObjectName("danger")
        self.error_label.hide()
        segments = QHBoxLayout()
        segments.addStretch()
        segments.addWidget(self.segments)
        segments.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 20)
        layout.setSpacing(14)
        layout.addWidget(self.title_label)
        layout.addWidget(self.error_label)
        layout.addLayout(segments)
        layout.addWidget(self.tabs, 1)

        # в обе стороны: Ctrl+Tab у QTabWidget работает и со скрытой полосой;
        # петли нет — setCurrentIndex с тем же индексом сигнала не шлёт
        self.segments.currentChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.segments.setCurrentIndex)

        self.words_plus.clicked.connect(self._add_word)
        self.words_minus.clicked.connect(self._remove_words)
        self.programs_plus.clicked.connect(self._add_program)
        self.programs_minus.clicked.connect(self._remove_programs)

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
            item = QListWidgetItem(self._icon(entry.icon if entry else ""), name)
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

    def _remove_words(self) -> None:
        words = [item.text() for item in self.words_list.selectedItems()]
        if words:
            self._edit(lambda: self._words.remove(*words))

    # --- программы ---

    def _pick_program(self) -> tuple[str, bool] | None:
        try:
            excluded = [program.app_class for program in self._programs.list()]
        except (ValueError, OSError):  # ошибку уже показывает error_label
            excluded = []
        picker = AppPicker(self._control, self._apps, excluded, self, self._icon)
        if picker.exec() != AppPicker.DialogCode.Accepted:
            return None
        return picker.selected()

    def _add_program(self) -> None:
        picked = self._pick_program()
        if picked is not None:
            app_class, terminal = picked
            self._edit(lambda: self._programs.add(app_class, terminal), reload=True)

    def _remove_programs(self) -> None:
        classes = [item.data(_CLASS) for item in self.programs_list.selectedItems()]
        if classes:
            self._edit(lambda: self._programs.remove(*classes), reload=True)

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
