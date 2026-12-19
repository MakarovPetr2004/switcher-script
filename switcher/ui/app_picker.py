"""Выбор программы для исключения: открытые окна, затем установленные программы."""

from collections.abc import Callable, Sequence
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from switcher.ui.catalog import AppEntry, entry_for_class
from switcher.ui.control import Control

_RESULT = Qt.ItemDataRole.UserRole  # (класс окна, terminal); у заголовков — None


def app_icon(name: str) -> QIcon:
    """Иконка из .desktop: имя из темы или абсолютный путь к файлу."""
    if not name:
        return QIcon()
    if Path(name).is_absolute():
        return QIcon(name)
    return QIcon.fromTheme(name)


def is_excluded(app_class: str, excluded: Sequence[str]) -> bool:
    """Класс уже в списке исключений: точное совпадение или префикс "<префикс>*"."""
    key = app_class.casefold()
    for item in excluded:
        item = item.casefold()
        if key == item or (item.endswith("*") and key.startswith(item[:-1])):
            return True
    return False


class AppPicker(QDialog):
    """Результат — selected(): (app_class, terminal) или None."""

    def __init__(self, control: Control, apps: list[AppEntry], excluded: Sequence[str],
                 parent: QWidget | None = None,
                 icon: Callable[[str], QIcon] = app_icon) -> None:
        super().__init__(parent)
        self._icon = icon
        self.setWindowTitle("Добавить программу")
        self.resize(420, 480)
        self._selected: tuple[str, bool] | None = None

        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск")
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        layout.addWidget(buttons)

        shown: set[str] = set()  # классы открытых окон, casefold
        matched: list[AppEntry] = []  # записи каталога, уже показанные как открытые окна
        recent = []
        for app_class in control.recent_windows():
            key = app_class.casefold()
            if not key or key in shown or is_excluded(app_class, excluded):
                continue
            shown.add(key)
            entry = entry_for_class(app_class, apps)
            if entry is None:
                recent.append((app_class, False, app_class, ""))
                continue
            matched.append(entry)
            # хранится точный класс окна из KWin, имя и иконка — из каталога
            recent.append((app_class, entry.terminal, entry.name, entry.icon))
        installed = [
            (entry.app_class, entry.terminal, entry.name, entry.icon)
            for entry in apps
            if entry not in matched and entry.app_class.casefold() not in shown
            and not is_excluded(entry.app_class, excluded)
        ]
        self._add_section("Открытые окна", recent)
        self._add_section("Установленные", installed)

        self.search.textChanged.connect(self._filter)
        self.list.itemDoubleClicked.connect(lambda item: self.accept())
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

    def _add_section(self, title: str, rows: list[tuple[str, bool, str, str]]) -> None:
        if not rows:
            return
        header = QListWidgetItem(title)
        header.setFlags(Qt.ItemFlag.NoItemFlags)
        font = QFont(header.font())
        font.setBold(True)
        header.setFont(font)
        self.list.addItem(header)
        for app_class, terminal, name, icon in rows:
            item = QListWidgetItem(self._icon(icon), name)
            item.setToolTip(app_class)
            item.setData(_RESULT, (app_class, terminal))
            self.list.addItem(item)

    def _filter(self, text: str) -> None:
        """Подстрока в имени или классе; заголовок прячется вместе со своей секцией."""
        needle = text.strip().casefold()
        header = None
        header_visible = False
        for i in range(self.list.count()):
            item = self.list.item(i)
            result = item.data(_RESULT)
            if result is None:
                if header is not None:
                    header.setHidden(not header_visible)
                header, header_visible = item, False
                continue
            visible = needle in item.text().casefold() or needle in result[0].casefold()
            item.setHidden(not visible)
            header_visible = header_visible or visible
        if header is not None:
            header.setHidden(not header_visible)

    def accept(self) -> None:
        item = self.list.currentItem()
        result = item.data(_RESULT) if item is not None and not item.isHidden() else None
        self._selected = tuple(result) if result is not None else None
        super().accept()

    def selected(self) -> tuple[str, bool] | None:
        return self._selected

