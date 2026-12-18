"""KDE Plasma: раскладки (org.kde.keyboard) и сервис демона net.local.Switcher на шине сессии.

Порт Layouts синхронный — через busctl. dbus-fast (asyncio) нужен только для подписки на
сигналы раскладки и для экспорта сервиса, который вызывает KWin-скрипт.
"""

import subprocess
import time
from collections import deque
from collections.abc import Callable
from typing import Protocol

from dbus_fast import RequestNameReply
from dbus_fast.aio import MessageBus
from dbus_fast.annotations import DBusBool, DBusStr
from dbus_fast.constants import NameFlag
from dbus_fast.service import ServiceInterface, dbus_method, dbus_signal

from switcher.core.events import LayoutChanged
from switcher.linux import kde_layout_cli as cli

SERVICE_NAME = "net.local.Switcher"
SERVICE_PATH = "/net/local/Switcher"

_KEYBOARD_NAME = "org.kde.keyboard"
_KEYBOARD_PATH = "/Layouts"
_KEYBOARD_IFACE = "org.kde.KeyboardLayouts"
# Только сигналы: методы зовём через busctl синхронно.
_KEYBOARD_XML = f"""<node>
  <interface name="{_KEYBOARD_IFACE}">
    <signal name="layoutChanged"><arg name="index" type="u"/></signal>
    <signal name="layoutListChanged"/>
  </interface>
</node>"""

KWIN_SCRIPT = "switcher-activewindow"
_KWIN_ARGS = ["org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting"]
_KWIN_TIMEOUT = 2


def reload_kwin_script(run=subprocess.run) -> None:
    """Просит KWin перезагрузить скрипт активного окна: при загрузке он сразу присылает окно.

    Скрипт может быть не загружен — unloadScript тогда вернёт false, это не ошибка.
    Исключения (KWin недоступен, таймаут) — на вызывающем.
    """
    for call in (["unloadScript", "s", KWIN_SCRIPT], ["start"]):
        run(["busctl", "--user", "call", *_KWIN_ARGS, *call],
            capture_output=True, text=True, check=True, timeout=_KWIN_TIMEOUT)


# Эхо своего setLayout приходит за миллисекунды; не пришедшее за это время уже не ждём,
# иначе оно проглотило бы следующую смену раскладки человеком.
ECHO_TIMEOUT = 0.3


class KdeLayouts:
    """Порт Layouts. Свои переключения не возвращаются движку событием LayoutChanged."""

    def __init__(self, run=subprocess.run, clock: Callable[[], float] = time.monotonic) -> None:
        self._run = run
        self._clock = clock
        self._codes = cli.layout_codes(run=run)
        self._index = cli.current_index(run=run)
        # индексы, на которые переключали сами, и момент переключения: каждое ждёт одно эхо
        self._pending: deque[tuple[int, float]] = deque()

    def current(self) -> str:
        self._index = cli.current_index(run=self._run)
        return self._codes[self._index]

    def set(self, code: str) -> None:
        try:
            index = self._codes.index(code)
        except ValueError:
            raise LookupError(f"раскладка {code!r} не найдена среди {self._codes}") from None
        if index == self._index:
            return  # KDE не шлёт layoutChanged, если раскладка не меняется
        cli.set_layout_index(index, run=self._run)
        self._index = index
        self._pending.append((index, self._clock()))

    def on_layout_changed(self, index: int) -> LayoutChanged | None:
        """Сигнал layoutChanged: событие для движка или None, если это эхо своего set."""
        now = self._clock()
        while self._pending and now - self._pending[0][1] > ECHO_TIMEOUT:
            self._pending.popleft()
        self._index = index
        for i, (expected, _) in enumerate(self._pending):
            if expected == index:
                # эхо найдено; более ранние ожидания KDE уже не пришлёт по отдельности
                for _ in range(i + 1):
                    self._pending.popleft()
                return None
        if not 0 <= index < len(self._codes):
            return None
        return LayoutChanged(self._codes[index])

    def on_layout_list_changed(self) -> None:
        self._codes = cli.layout_codes(run=self._run)
        # индексы сдвинулись: кэш текущего индекса устарел, иначе set() ошибочно пропустит
        self._index = cli.current_index(run=self._run)
        self._pending.clear()


async def watch_layouts(
    bus: MessageBus, layouts: KdeLayouts, handle: Callable[[LayoutChanged], None]
) -> None:
    """Подписка на сигналы org.kde.keyboard; чужие смены раскладки — в handle."""
    proxy = bus.get_proxy_object(_KEYBOARD_NAME, _KEYBOARD_PATH, _KEYBOARD_XML)
    iface = proxy.get_interface(_KEYBOARD_IFACE)

    def changed(index: int) -> None:
        event = layouts.on_layout_changed(index)
        if event is not None:
            handle(event)

    iface.on_layout_changed(changed)
    iface.on_layout_list_changed(layouts.on_layout_list_changed)


class Control(Protocol):
    """Состояние движка, которым управляет трей (Engine подходит как есть)."""

    def state(self) -> tuple[bool, bool]: ...

    def set_auto(self, enabled: bool) -> None: ...

    def set_single_shift(self, enabled: bool) -> None: ...

    def toggle_auto(self) -> bool: ...


RECENT_LIMIT = 50


class SwitcherService(ServiceInterface):
    """net.local.Switcher: класс активного окна от KWin-скрипта и управление из трея.

    О нажатиях клавиш сервис ничего не знает и не отдаёт: только состояние и классы окон.
    """

    def __init__(self, on_focus: Callable[[str, bool], None], control: Control,
                 on_reload: Callable[[], None]) -> None:
        super().__init__(SERVICE_NAME)
        self._on_focus = on_focus
        self._control = control
        self._on_reload = on_reload
        self._recent: list[str] = []  # классы окон с запуска демона, последние первыми

    def _remember(self, resource_class: str) -> None:
        if not resource_class:
            return
        if resource_class in self._recent:
            self._recent.remove(resource_class)
        self._recent.insert(0, resource_class)
        del self._recent[RECENT_LIMIT:]

    def _state_changed(self) -> None:
        self.StateChanged(*self._control.state())

    @dbus_method()
    def ActiveWindow(self, resource_class: DBusStr, fullscreen: DBusBool) -> None:
        """Класс активного окна ("" — окна нет) и признак полноэкранности."""
        self._remember(resource_class)
        self._on_focus(resource_class, fullscreen)

    @dbus_method()
    def ToggleAuto(self) -> DBusBool:
        enabled = self._control.toggle_auto()
        self._state_changed()
        return enabled

    @dbus_method()
    def GetState(self) -> "bb":
        """(автоисправление, переключение одиночным Shift)."""
        return self._control.state()

    @dbus_method()
    def SetAuto(self, enabled: DBusBool) -> None:
        self._control.set_auto(enabled)
        self._state_changed()

    @dbus_method()
    def SetSingleShift(self, enabled: DBusBool) -> None:
        self._control.set_single_shift(enabled)
        self._state_changed()

    @dbus_method()
    def ReloadRules(self) -> None:
        """Перечитать apps.toml."""
        self._on_reload()

    @dbus_method()
    def GetRecentWindows(self) -> "as":
        """Классы окон, присланные KWin с запуска демона: без пустых и повторов, последние первыми."""
        return list(self._recent)

    @dbus_signal()
    def StateChanged(self, auto: bool, single_shift: bool) -> "bb":
        return auto, single_shift


async def export_service(bus: MessageBus, service: SwitcherService) -> None:
    """Экспорт сервиса и захват имени; имя занято (второй демон) — RuntimeError."""
    bus.export(SERVICE_PATH, service)
    reply = await bus.request_name(SERVICE_NAME, NameFlag.DO_NOT_QUEUE)
    if reply is not RequestNameReply.PRIMARY_OWNER:
        bus.unexport(SERVICE_PATH, service)
        raise RuntimeError(f"имя {SERVICE_NAME} уже занято: {reply.name}")
