"""Окно разрешений macOS: что выдать, чтобы MSwitcher заработал."""

from collections.abc import Callable, Sequence

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QGridLayout, QLabel, QLayout, QPushButton, QVBoxLayout, QWidget,
)

from switcher import APP_NAME
from switcher.macos.layouts import LAYOUT_NAMES
from switcher.macos.permissions import Kind, Permissions

TITLE = APP_NAME
WIDTH = 720
HEADER_HEIGHT = 130
REFRESH_MS = 1000

_ROWS: dict[Kind, str] = {
    "accessibility": "Универсальный доступ — печатать исправление",
    "input_monitoring": "Мониторинг ввода — видеть нажатия",
}


def _label(text: str = "", name: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    if name != "title":  # у заголовка размер задаёт тема
        label.setStyleSheet("font-size: 12pt;")
    return label


class PermissionRow(QWidget):
    """Разрешение: отметка, название, а пока не выдано — «Открыть» и подсказка."""

    def __init__(self, text: str, on_open: Callable[[], None]) -> None:
        super().__init__()
        self.mark = QLabel()
        self.mark.setStyleSheet("font-size: 14pt; font-weight: bold;")
        self.mark.setFixedWidth(24)
        self.button = QPushButton("Открыть")
        self.button.clicked.connect(lambda: on_open())
        self.hint = _label(f"Если {APP_NAME} нет в списке, нажмите «+» "
                           "и выберите его в «Программах»", "muted")
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setColumnStretch(1, 1)
        layout.addWidget(self.mark, 0, 0)
        layout.addWidget(_label(text), 0, 1)
        layout.addWidget(self.button, 0, 2)
        layout.addWidget(self.hint, 1, 1)

    def set_granted(self, granted: bool) -> None:
        self.mark.setText("✓" if granted else "○")
        self.button.setHidden(granted)
        self.hint.setHidden(granted)


class PermissionsWindow(QWidget):
    """Пока видно, раз в секунду перечитывает состояние. Перехватом не управляет.

    ready — всё выдано, а перехват ещё не работает; один раз, пока он не заработает. Если после
    этого перехват не стартовал, владелец зовёт offer_restart(). Предложение действует, пока
    перехват не заработает или не пропадёт «Мониторинг ввода»; после новой неудачи владелец
    зовёт offer_restart() снова.

    working — работает ли перехват. Тогда окно пишет «Всё готово», но само не закрывается:
    macOS отвечает «доступ есть» раньше, чем человек закончит в системных настройках.

    restart возвращает False, если перезапустить не вышло: окно просит сделать это руками.
    """

    ready = pyqtSignal()

    def __init__(self, check: Callable[[], Permissions], request: Callable[[Kind], None],
                 open_settings: Callable[[Kind], None],
                 missing_layouts: Callable[[], Sequence[str]],
                 location_ok: Callable[[], bool], restart: Callable[[], bool],
                 working: Callable[[], bool],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._check = check
        self._request = request
        self._open_settings = open_settings
        self._restart = restart
        self._missing_layouts = missing_layouts
        self._location_ok = location_ok
        self._working = working
        self._tap_failed = False
        self._restart_failed = False
        self._ready_sent = False
        self.setWindowTitle(TITLE)
        self.setFixedWidth(WIDTH)

        header = QLabel(APP_NAME.upper())
        header.setObjectName("header")
        header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setFixedHeight(HEADER_HEIGHT)
        self.location_label = _label(
            f"Перенесите {APP_NAME} в «Программы» и откройте оттуда", "title")
        self.rows = {kind: PermissionRow(text, lambda kind=kind: self._open(kind))
                     for kind, text in _ROWS.items()}
        self.layouts_label = _label(name="danger")
        self.restart_button = QPushButton("Перезапустить")
        self.restart_button.clicked.connect(self._on_restart)
        self.restart_hint = _label(f"Закройте {APP_NAME} и откройте его снова", "danger")
        self.title_label = _label(name="title")
        self.restart_note = _label()
        self.close_button = QPushButton("Закрыть")
        self.close_button.clicked.connect(self.close)

        self.permissions_box = QWidget()
        box = QVBoxLayout(self.permissions_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(16)
        box.addWidget(self.title_label)
        for row in self.rows.values():
            box.addWidget(row)
        box.addWidget(self.layouts_label)
        box.addWidget(_label("Нажатия не сохраняются и никуда не отправляются"))
        box.addWidget(self.restart_note)
        box.addWidget(self.restart_hint)
        box.addWidget(self.restart_button, alignment=Qt.AlignmentFlag.AlignRight)
        box.addWidget(self.close_button, alignment=Qt.AlignmentFlag.AlignRight)
        body = QVBoxLayout()
        body.setContentsMargins(40, 28, 40, 28)
        body.addWidget(self.location_label)
        body.addWidget(self.permissions_box)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addLayout(body)

        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        # дочерний таймер, а не QTimer.singleShot: удалится вместе с окном
        self._shown_timer = QTimer(self)
        self._shown_timer.setSingleShot(True)
        self._shown_timer.setInterval(0)
        self._shown_timer.timeout.connect(self.refresh)

    def refresh(self) -> None:
        """Перечитать состояние; осталось запустить перехват — испустить ready."""
        if self._update_state() and not self._ready_sent:
            self._ready_sent = True
            self.ready.emit()

    def _update_state(self) -> bool:
        """Перечитать и показать состояние; True — всё на месте, но перехват не работает."""
        location_ok = self._location_ok()
        permissions = self._check()
        missing = self._missing_layouts()
        self.location_label.setHidden(location_ok)
        self.permissions_box.setVisible(location_ok)
        for kind, row in self.rows.items():
            row.set_granted(getattr(permissions, kind))
        self.layouts_label.setText("\n".join(
            f"Добавьте раскладку «{LAYOUT_NAMES[code]}» в настройках клавиатуры"
            for code in missing))
        self.layouts_label.setHidden(not missing)
        granted = location_ok and permissions.ok and not missing
        done = granted and self._working()
        self.title_label.setText(
            "Всё готово" if done else "Чтобы исправлять слова, нужны два разрешения")
        self.restart_note.setText(
            f"Если macOS предложит перезапустить {APP_NAME}, согласитесь" if done else
            f"После второго разрешения macOS попросит перезапустить {APP_NAME} — согласитесь")
        self.close_button.setVisible(done)
        if done:
            self._ready_sent = False
        if done or not permissions.input_monitoring:
            # заработало или право выдадут заново — прежние неудачи ничего не значат
            self._tap_failed = self._restart_failed = False
        self.restart_button.setVisible(self._tap_failed)
        self.restart_hint.setVisible(self._restart_failed)
        self._fit_height()
        return granted and not done

    def offer_restart(self) -> None:
        """Права есть, а перехват не стартовал: macOS отдаст нажатия только новому процессу."""
        self._tap_failed = True
        self.refresh()

    def showEvent(self, event) -> None:
        # ready здесь испускать нельзя: закрытое отсюда окно Qt всё равно покажет на экране.
        # Поэтому сейчас только вид, а refresh — сразу после показа, с заново прочитанным состоянием
        self.timer.start()
        self._shown_timer.start()
        self._update_state()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.timer.stop()
        self._shown_timer.stop()
        super().hideEvent(event)

    def _on_restart(self) -> None:
        self._restart_failed = not self._restart()
        self._update_state()

    def _open(self, kind: Kind) -> None:
        self._request(kind)
        self._open_settings(kind)

    def _fit_height(self) -> None:
        """Высота по содержимому: сам Qt не сжимает окно и не учитывает перенос строк."""
        # о скрытых строках вложенные части узнают только из очереди событий, а размер нужен сейчас
        for layout in self.findChildren(QLayout):
            layout.invalidate()
        for widget in (*self.rows.values(), self.permissions_box):
            widget.updateGeometry()
        self.setFixedHeight(self.layout().totalHeightForWidth(WIDTH))
