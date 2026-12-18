"""Control через QtDBus: демон net.local.Switcher и раскладка KDE (org.kde.keyboard).

Вызовы синхронные, с таймаутом 2000 мс: зависшая шина держит трей не дольше этого.
Демона нет на шине или он не ответил — State(available=False, ...); ошибка, которую вернул
живой демон (например, не записался state.json), доступность не меняет. Исключения наружу
не выходят.
"""

from collections.abc import Callable

from PyQt6.QtCore import QObject, pyqtSlot
from PyQt6.QtDBus import QDBus, QDBusConnection, QDBusError, QDBusMessage, QDBusServiceWatcher

from switcher.ui.control import State

TIMEOUT_MS = 2000

SERVICE = "net.local.Switcher"
PATH = "/net/local/Switcher"
IFACE = "net.local.Switcher"

KEYBOARD = "org.kde.keyboard"
KEYBOARD_PATH = "/Layouts"
KEYBOARD_IFACE = "org.kde.KeyboardLayouts"

# ошибки «демона нет или он не отвечает»; остальные вернул живой демон
_GONE = frozenset(QDBusError.errorString(error) for error in (
    QDBusError.ErrorType.NoReply, QDBusError.ErrorType.ServiceUnknown,
    QDBusError.ErrorType.Disconnected, QDBusError.ErrorType.Timeout,
    QDBusError.ErrorType.TimedOut, QDBusError.ErrorType.NoServer,
))


def _gone(reply: QDBusMessage) -> bool:
    """Ответ значит, что демона нет: ошибка из _GONE или вообще не ответ и не ошибка."""
    if reply.type() == QDBusMessage.MessageType.ErrorMessage:
        return reply.errorName() in _GONE
    return reply.type() != QDBusMessage.MessageType.ReplyMessage


class DbusControl(QObject):
    """Реализация Control. Колбэки подписчиков зовутся из цикла событий Qt."""

    def __init__(self, bus: QDBusConnection | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._bus = bus if bus is not None else QDBusConnection.sessionBus()
        self._callbacks: list[Callable[[State], None]] = []
        self._daemon_known = False  # состояние демона ещё ни разу не читали
        self._available = False
        self._auto = False
        self._single_shift = False
        self._codes: list[str] | None = None  # None — список раскладок надо перечитать
        self._index: int | None = None

        # NameOwnerChanged для имени демона: появился — перечитать состояние, пропал — недоступен
        self._watcher = QDBusServiceWatcher(
            SERVICE, self._bus, QDBusServiceWatcher.WatchModeFlag.WatchForOwnerChange, self)
        self._watcher.serviceOwnerChanged.connect(self._on_owner_changed)
        # подписка по имени, а не по владельцу: переживает перезапуск демона
        self._bus.connect(SERVICE, PATH, IFACE, "StateChanged", self._on_state_changed)
        self._bus.connect(KEYBOARD, KEYBOARD_PATH, KEYBOARD_IFACE, "layoutChanged",
                          self._on_layout_changed)
        self._bus.connect(KEYBOARD, KEYBOARD_PATH, KEYBOARD_IFACE, "layoutListChanged",
                          self._on_layout_list_changed)

    # --- Control ---

    def state(self) -> State:
        self._read_daemon_state()
        self._read_layout_index()
        return self._current()

    def set_auto(self, enabled: bool) -> None:
        self._daemon_call("SetAuto", bool(enabled))

    def set_single_shift(self, enabled: bool) -> None:
        self._daemon_call("SetSingleShift", bool(enabled))

    def reload_rules(self) -> None:
        self._daemon_call("ReloadRules")

    def recent_windows(self) -> list[str]:
        reply = self._daemon_call("GetRecentWindows")
        return [str(c) for c in reply[0]] if reply else []

    def subscribe(self, callback: Callable[[State], None]) -> None:
        self._callbacks.append(callback)

    # --- шина ---

    def _send(self, service: str, path: str, iface: str, method: str, *args) -> QDBusMessage:
        message = QDBusMessage.createMethodCall(service, path, iface, method)
        if args:
            message.setArguments(list(args))
        return self._bus.call(message, QDBus.CallMode.Block, TIMEOUT_MS)

    def _call(self, service: str, path: str, iface: str, method: str, *args) -> list | None:
        """Аргументы ответа или None при ошибке/таймауте."""
        reply = self._send(service, path, iface, method, *args)
        if reply.type() != QDBusMessage.MessageType.ReplyMessage:
            return None
        return reply.arguments()

    def _daemon_call(self, method: str, *args) -> list | None:
        """Аргументы ответа или None; недоступным демон становится, только если его нет."""
        reply = self._send(SERVICE, PATH, IFACE, method, *args)
        if reply.type() == QDBusMessage.MessageType.ReplyMessage:
            return reply.arguments()
        if _gone(reply) and self._available:
            self._available = False
            self._notify()
        return None

    def _read_daemon_state(self) -> None:
        self._daemon_known = True
        reply = self._send(SERVICE, PATH, IFACE, "GetState")
        if reply.type() == QDBusMessage.MessageType.ReplyMessage and len(reply.arguments()) == 2:
            args = reply.arguments()
            self._available = True
            self._auto, self._single_shift = bool(args[0]), bool(args[1])
        elif _gone(reply) or reply.type() == QDBusMessage.MessageType.ReplyMessage:
            self._available = False  # демона нет или ответ не того вида

    def _read_layout_index(self) -> None:
        reply = self._call(KEYBOARD, KEYBOARD_PATH, KEYBOARD_IFACE, "getLayout")
        self._index = int(reply[0]) if reply else None

    def _layout_code(self) -> str:
        if self._codes is None:
            reply = self._call(KEYBOARD, KEYBOARD_PATH, KEYBOARD_IFACE, "getLayoutsList")
            if not reply:
                return ""
            # a(sss): (короткий код, вариант, полное имя)
            self._codes = [str(layout[0]) for layout in reply[0]]
        if self._index is None or not 0 <= self._index < len(self._codes):
            return ""
        return self._codes[self._index]

    def _current(self) -> State:
        """Состояние из кэша; чего ещё не знаем (подписались без state()) — дочитать."""
        if not self._daemon_known:
            self._read_daemon_state()
        if self._index is None:
            self._read_layout_index()
        if not self._available:
            return State(available=False, auto=False, single_shift=False, layout=self._layout_code())
        return State(available=True, auto=self._auto, single_shift=self._single_shift,
                     layout=self._layout_code())

    def _notify(self) -> None:
        state = self._current()
        for callback in list(self._callbacks):
            callback(state)

    # --- сигналы ---

    def _on_owner_changed(self, name: str, old_owner: str, new_owner: str) -> None:
        if new_owner:
            self._read_daemon_state()
        else:
            self._daemon_known = True
            self._available = False
        self._notify()

    @pyqtSlot(QDBusMessage)
    def _on_state_changed(self, message: QDBusMessage) -> None:
        args = message.arguments()
        if len(args) != 2:
            return
        self._daemon_known = True
        self._available = True
        self._auto, self._single_shift = bool(args[0]), bool(args[1])
        self._notify()

    @pyqtSlot(QDBusMessage)
    def _on_layout_changed(self, message: QDBusMessage) -> None:
        args = message.arguments()
        if not args:
            return
        self._index = int(args[0])
        self._notify()

    @pyqtSlot(QDBusMessage)
    def _on_layout_list_changed(self, message: QDBusMessage) -> None:
        self._codes = None
