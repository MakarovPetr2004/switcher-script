"""Фейковые сервисы для тестов трея: отдельный процесс на приватной шине.

Запуск: `python fake_bus_services.py switcher|keyboard <адрес шины>`.
Печатает `ready`, когда имя захвачено; команды читает со stdin построчно:
  switcher: `state <auto 0|1> <single_shift 0|1>` — сменить состояние и послать StateChanged;
            `fail <0|1>` — SetAuto отвечает ошибкой DBus (как OSError записи state.json);
  keyboard: `layout <индекс>` — сменить раскладку и послать layoutChanged;
            `list <код> <код> ...` — сменить список раскладок и послать layoutListChanged.
"""

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from dbus_fast.aio import MessageBus  # noqa: E402
from dbus_fast.annotations import DBusUInt32  # noqa: E402
from dbus_fast.service import ServiceInterface, dbus_method, dbus_signal  # noqa: E402

from switcher.linux.kde import SERVICE_NAME, SERVICE_PATH, SwitcherService  # noqa: E402


class FakeEngine:
    """Control для SwitcherService: только состояние."""

    def __init__(self) -> None:
        self.auto = True
        self.single_shift = False
        self.fail = False

    def state(self) -> tuple[bool, bool]:
        return self.auto, self.single_shift

    def set_auto(self, enabled: bool) -> None:
        if self.fail:
            raise OSError("state.json: нет места")
        self.auto = enabled

    def set_single_shift(self, enabled: bool) -> None:
        self.single_shift = enabled

    def toggle_auto(self) -> bool:
        self.auto = not self.auto
        return self.auto


class FakeKeyboard(ServiceInterface):
    """org.kde.KeyboardLayouts: getLayout, getLayoutsList (a(sss)), сигналы."""

    def __init__(self) -> None:
        super().__init__("org.kde.KeyboardLayouts")
        self.codes = ["us", "ru"]
        self.index = 0

    @dbus_method()
    def getLayout(self) -> "u":
        return self.index

    @dbus_method()
    def getLayoutsList(self) -> "a(sss)":
        return [[code, "", code.upper()] for code in self.codes]

    @dbus_signal()
    def layoutChanged(self, index) -> DBusUInt32:
        return index

    @dbus_signal()
    def layoutListChanged(self) -> None:
        return None


async def main(kind: str, address: str) -> None:
    bus = await MessageBus(bus_address=address).connect()
    if kind == "switcher":
        engine = FakeEngine()
        service = SwitcherService(lambda cls, fs: None, engine, lambda: None)
        service._remember("org.kde.dolphin")
        bus.export(SERVICE_PATH, service)
        await bus.request_name(SERVICE_NAME)
    else:
        keyboard = FakeKeyboard()
        bus.export("/Layouts", keyboard)
        await bus.request_name("org.kde.keyboard")
    print("ready", flush=True)
    loop = asyncio.get_running_loop()
    while line := await loop.run_in_executor(None, sys.stdin.readline):
        cmd, *args = line.split()
        if cmd == "state":
            engine.auto, engine.single_shift = (a == "1" for a in args)
            service.StateChanged(engine.auto, engine.single_shift)
        elif cmd == "fail":
            engine.fail = args[0] == "1"
        elif cmd == "layout":
            keyboard.index = int(args[0])
            keyboard.layoutChanged(keyboard.index)
        elif cmd == "list":
            keyboard.codes = args
            keyboard.layoutListChanged()
        print("ok", flush=True)
    bus.disconnect()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
