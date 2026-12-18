"""switcher-daemon: события от inputd из унаследованного fd -> Engine, в одном asyncio-цикле.

Всё синхронное (Engine, hunspell, вызовы busctl, запись в сокет ydotoold) выполняется
в потоке цикла: дескрипторы hunspell не потокобезопасны. Нажатия клавиш не пишутся ни в лог, ни на диск.
"""

import argparse
import asyncio
import logging
import os
import sys
import time
import traceback
from collections.abc import Callable
from pathlib import Path

from switcher.core.engine import Engine
from switcher.core.events import Click, FocusChanged, Key, LayoutChanged
from switcher.core.rules import AppRules
from switcher.core.store import ExceptionStore, StateStore
from switcher.linux.hardening import disable_core_dumps
from switcher.linux.wire import decode

log = logging.getLogger("switcher")

_MAX_LINE = 64  # строка протокола короче; длиннее — мусор, отбрасываем


def paths(home: Path) -> tuple[Path, Path, Path]:
    """apps.toml, exceptions.txt, state.json."""
    data = home / ".local/share/switcher"
    return home / ".config/switcher/apps.toml", data / "exceptions.txt", data / "state.json"


Event = Key | Click | LayoutChanged | FocusChanged


def guarded(handle: Callable[[Event], None]) -> Callable[[Event], None]:
    """Ошибка одного события не роняет демон. В лог — тип и стек без сообщения:
    сообщение исключения может содержать код клавиши (KeyError, argv ydotool)."""

    def wrapper(event: Event) -> None:
        try:
            handle(event)
        except Exception as exc:
            log.error("ошибка обработки события: %s\n%s", type(exc).__name__,
                      "".join(traceback.format_tb(exc.__traceback__)))

    return wrapper


class FdPump:
    """Читает строки протокола из неблокирующего fd и отдаёт события по порядку."""

    def __init__(self, fd: int, handle: Callable[[Event], None], on_eof: Callable[[], None],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._fd = fd
        self._handle = handle
        self._on_eof = on_eof
        self._clock = clock
        self._buffer = b""
        self._overlong = False  # хвост слишком длинной строки — пропускать до \n
        os.set_blocking(fd, False)

    def on_readable(self) -> None:
        """Вычитать всё, что есть в fd сейчас."""
        while True:
            try:
                chunk = os.read(self._fd, 4096)
            except BlockingIOError:
                return
            if not chunk:
                self._on_eof()
                return
            self._feed(chunk)

    def _feed(self, chunk: bytes) -> None:
        *lines, self._buffer = (self._buffer + chunk).split(b"\n")
        for line in lines:
            if self._overlong:
                self._overlong = False
                continue
            event = decode(line, clock=self._clock)
            if event is not None:
                self._handle(event)
        if len(self._buffer) > _MAX_LINE:
            self._buffer = b""
            self._overlong = True


async def serve(fd: int) -> None:
    # dbus-fast и hunspell импортируем здесь: тестам FdPump/guarded они не нужны
    from dbus_fast.aio import MessageBus

    from switcher.linux.emitter import YdotooldEmitter
    from switcher.linux.hunspell import load_dictionaries
    from switcher.linux.kde import (
        KdeLayouts,
        SwitcherService,
        export_service,
        reload_kwin_script,
        watch_layouts,
    )
    from switcher.linux.selection import ClipboardSelection

    apps, exceptions, state = paths(Path.home())
    layouts = KdeLayouts()
    emitter = YdotooldEmitter()
    engine = Engine(
        emitter=emitter,
        layouts=layouts,
        selection=ClipboardSelection(emitter),
        dicts=load_dictionaries(),
        rules=AppRules.load(apps),
        exceptions=ExceptionStore(exceptions),
        state=StateStore(state),
    )
    handle = guarded(engine.handle)

    def on_focus(app_class: str, fullscreen: bool) -> None:
        log.debug("активное окно: %s%s", app_class, " (весь экран)" if fullscreen else "")
        handle(FocusChanged(app_class, fullscreen))

    bus = await MessageBus().connect()
    def on_reload() -> None:
        engine.reload_rules(AppRules.load(apps))
        log.info("правила программ перечитаны")

    await export_service(bus, SwitcherService(on_focus=on_focus, control=engine,
                                              on_reload=on_reload))
    await watch_layouts(bus, layouts, handle)
    try:
        reload_kwin_script()  # скрипт при загрузке сразу пришлёт текущее окно
    except Exception as exc:
        # без KWin режим остаётся manual до первой смены окна
        log.warning("не удалось перезагрузить KWin-скрипт: %s", type(exc).__name__)

    loop = asyncio.get_running_loop()
    done = loop.create_future()
    pump = FdPump(fd, handle, on_eof=lambda: done.done() or done.set_result(None))
    loop.add_reader(fd, pump.on_readable)
    disconnected = asyncio.ensure_future(bus.wait_for_disconnect())
    log.info("запущен")
    try:
        await asyncio.wait({done, disconnected}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        loop.remove_reader(fd)
        disconnected.cancel()
        bus.disconnect()
    log.info("остановлен: %s", "fd закрыт" if done.done() else "шина отключена")


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Командная строка от inputd: `--fd N` — унаследованный конец socketpair."""
    parser = argparse.ArgumentParser(prog="switcher-daemon")
    parser.add_argument("--fd", type=int, required=True)
    return parser.parse_args(argv)


def main(fd: int) -> None:
    os.set_inheritable(fd, False)  # busctl, wl-copy и прочие дети конец сокета не получают
    logging.basicConfig(
        level=logging.DEBUG if os.environ.get("SWITCHER_DEBUG") else logging.INFO,
        format="switcher-daemon: %(levelname)s %(message)s",
    )
    disable_core_dumps()
    asyncio.run(serve(fd))


if __name__ == "__main__":
    main(parse_args(sys.argv[1:]).fd)
