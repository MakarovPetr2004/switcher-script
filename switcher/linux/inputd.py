"""switcher-inputd (root): читает клавиатуры и мыши и отдаёт события только своему демону.

Демон запускается отсюда же от имени пользователя (`/usr/bin/python3 -I` из root-каталога
установки) и получает события через унаследованный конец `socketpair` — в файловой системе
сокета нет, другой процесс к нему не подключится. Без живого демона события выбрасываются
сразу, очереди нет. Устройства не захватываются (без EVIOCGRAB).

Нажатия клавиш не пишутся ни в лог, ни на диск: в лог попадают только имена устройств,
pid демона и счётчик отброшенных событий. evdev импортируется лениво — чистые функции
тестируются без него.
"""

import asyncio
import logging
import os
import pwd
import re
import socket
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Literal

from switcher.linux.hardening import disable_core_dumps
from switcher.linux.wire import encode_click, encode_key

log = logging.getLogger("switcher-inputd")

CONFIG = Path("/etc/switcher/inputd.conf")
LIB = Path("/usr/local/lib/switcher")
PTRACE_SCOPE = Path("/proc/sys/kernel/yama/ptrace_scope")
RETRY = 2.0  # пауза перед повторной попыткой: нет сессии, демон умер, опрос /dev/input
TERM_TIMEOUT = 5.0  # после SIGTERM демону столько на выход, затем SIGKILL

# Коды linux/input-event-codes.h; сверка с evdev.ecodes — в тестах
EV_KEY = 1
KEY_SPACE = 57
LETTER_KEYS = frozenset({16, 17, 18, 19, 20, 21, 22, 23, 24, 25,  # Q..P
                         30, 31, 32, 33, 34, 35, 36, 37, 38,      # A..L
                         44, 45, 46, 47, 48, 49, 50})             # Z..M
BTN_LEFT = 0x110
BTN_GAMEPAD = 0x130  # = BTN_SOUTH
BTN_FIRST, BTN_END = 0x100, 0x160  # BTN_MISC .. перед KEY_OK: все BTN_* кнопки
YDOTOOL_DEVICE = "ydotoold virtual device"  # собственные исправления демона

Kind = Literal["keyboard", "mouse"]


# --- проверки и конфигурация ---

def check_ptrace_scope(path: Path = PTRACE_SCOPE) -> None:
    """Отказ, если Yama нет или ptrace_scope = 0: тогда любой процесс пользователя
    может подключиться к демону отладчиком и читать нажатия из его памяти."""
    try:
        value = int(path.read_text().strip())
    except (OSError, ValueError):
        sys.exit(f"switcher-inputd: не прочитать {path}; нужен Yama ptrace_scope >= 1")
    if value == 0:
        sys.exit(f"switcher-inputd: {path} = 0; нужен ptrace_scope >= 1")


def parse_config(text: str) -> dict[str, str]:
    """Строки `ключ=значение`; пустые, комментарии и строки без `=` пропускаются."""
    result = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip()] = value.strip()
    return result


def load_user(path: Path = CONFIG) -> str:
    try:
        user = parse_config(path.read_text()).get("user", "")
    except OSError as exc:
        sys.exit(f"switcher-inputd: не прочитать {path}: {exc.strerror}")
    if not user:
        sys.exit(f"switcher-inputd: в {path} не задан user=")
    return user


# --- что читать и что пересылать ---

def is_wanted(name: str, caps: dict[int, list[int]]) -> Kind | None:
    """Клавиатура: все буквы и пробел; мышь: BTN_LEFT. Геймпады и ydotoold — нет."""
    if name == YDOTOOL_DEVICE:
        return None
    keys = set(caps.get(EV_KEY, ()))
    if BTN_GAMEPAD in keys:
        return None
    if LETTER_KEYS <= keys and KEY_SPACE in keys:
        return "keyboard"
    if BTN_LEFT in keys:
        return "mouse"
    return None


def translate(kind: Kind, type_: int, code: int, value: int) -> bytes | None:
    """Строка протокола для события или None. Нажатие любой BTN_* — клик
    (в том числе с комбинированного приёмника, который виден как клавиатура);
    клавиши — только с клавиатур. Всё остальное (EV_SYN, EV_MSC, EV_REL…) не уходит."""
    if type_ != EV_KEY:
        return None
    if BTN_FIRST <= code < BTN_END:
        return encode_click() if value == 1 else None
    if kind == "keyboard" and value in (0, 1, 2):
        return encode_key(code, value)
    return None


# --- пересылка демону ---

class Forwarder:
    """Неблокирующая запись в сокет демона. Нет демона — событие выбрасывается;
    буфер ядра полон — событие выбрасывается, в лог (не чаще log_interval) идёт
    только счётчик. Очереди нет нигде."""

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 log_interval: float = 60.0) -> None:
        self._sock: socket.socket | None = None
        self._clock = clock
        self._log_interval = log_interval
        self._logged_at: float | None = None
        self.dropped = 0

    def attach(self, sock: socket.socket) -> None:
        sock.setblocking(False)
        self._sock = sock

    def detach(self) -> None:
        self._sock = None

    def send(self, data: bytes) -> None:
        if self._sock is None:
            return
        try:
            # строка протокола короче 16 байт: в unix-сокет уходит целиком или никак
            self._sock.send(data)
        except BlockingIOError:
            self.dropped += 1
            now = self._clock()
            if self._logged_at is None or now - self._logged_at >= self._log_interval:
                self._logged_at = now
                log.warning("демон не успевает читать: отброшено событий всего %d", self.dropped)
        except OSError:
            pass  # демон умер; супервизор увидит выход процесса и отключит сокет


# --- устройства ---

def open_device(path: str):
    """(InputDevice, capabilities) — evdev нужен только здесь."""
    from evdev import InputDevice

    device = InputDevice(path)
    try:
        return device, device.capabilities(absinfo=False)
    except Exception:
        device.close()
        raise


def list_event_paths(root: Path = Path("/dev/input")) -> list[str]:
    return sorted(str(path) for path in root.glob("event*"))


class Devices:
    """Открытые устройства: по задаче чтения на каждое. Ошибка чтения
    (устройство отключили) — закрыть его и убрать из списка, остальные живут."""

    def __init__(self, forwarder: Forwarder,
                 opener: Callable[[str], tuple] = open_device) -> None:
        self._forwarder = forwarder
        self._open = opener
        self._tasks: dict[str, asyncio.Task] = {}
        self._rejected: set[str] = set()  # не клавиатура и не мышь — не открывать снова

    def paths(self) -> set[str]:
        return set(self._tasks)

    def scan(self, paths: Iterable[str]) -> None:
        current = set(paths)
        self._rejected &= current  # пропавшее и вернувшееся устройство проверить заново
        for path in sorted(current - self._tasks.keys() - self._rejected):
            try:
                device, caps = self._open(path)
            except OSError:
                continue  # исчезло между листингом и open или ещё нет прав — следующий опрос
            kind = is_wanted(device.name, caps)
            if kind is None:
                device.close()
                self._rejected.add(path)
                continue
            self.add(path, device, kind)

    def add(self, path: str, device, kind: Kind) -> None:
        log.info("подключено: %s (%s)", device.name, kind)
        self._tasks[path] = asyncio.get_running_loop().create_task(self._read(path, device, kind))

    async def _read(self, path: str, device, kind: Kind) -> None:
        try:
            async for event in device.async_read_loop():
                data = translate(kind, event.type, event.code, event.value)
                if data is not None:
                    self._forwarder.send(data)
        except OSError:
            log.info("отключено: %s", device.name)
        except Exception as exc:
            # без сообщения исключения: в нём могло бы оказаться событие
            log.error("ошибка чтения %s: %s", device.name, type(exc).__name__)
        finally:
            device.close()
            if self._tasks.get(path) is asyncio.current_task():
                del self._tasks[path]

    def close_all(self) -> None:
        for task in self._tasks.values():
            task.cancel()


async def hotplug(devices: Devices, list_paths: Callable[[], list[str]] = list_event_paths,
                  sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
    """Опрос /dev/input раз в RETRY секунд."""
    while True:
        devices.scan(list_paths())
        await sleep(RETRY)


# --- сессия и демон ---

def find_session(uid: int, runtime_root: Path = Path("/run/user")) -> dict[str, str] | None:
    """Полное окружение демона, если сессия есть (`bus` и `wayland-N`), иначе None."""
    run = runtime_root / str(uid)
    if not (run / "bus").exists():
        return None
    numbers = [int(match.group(1)) for path in run.glob("wayland-*")
               if (match := re.fullmatch(r"wayland-(\d+)", path.name))]
    if not numbers:
        return None
    pw = pwd.getpwuid(uid)
    return {
        "HOME": pw.pw_dir,
        "USER": pw.pw_name,
        "LOGNAME": pw.pw_name,
        "PATH": "/usr/bin",
        "XDG_RUNTIME_DIR": str(run),
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus",
        "WAYLAND_DISPLAY": f"wayland-{min(numbers)}",
        "YDOTOOL_SOCKET": f"{run}/.ydotool_socket",
    }


def daemon_argv(lib: Path, fd: int) -> list[str]:
    return ["/usr/bin/python3", "-I", str(lib / "switcher_daemon.py"), "--fd", str(fd)]


def spawn_daemon(user: str, env: dict[str, str], lib: Path = LIB,
                 popen: Callable[..., subprocess.Popen] = subprocess.Popen,
                 ) -> tuple[subprocess.Popen, socket.socket]:
    """Демон от имени user с одним унаследованным концом socketpair; свой конец
    родитель закрывает сразу после запуска. Окружение — только переданное env."""
    pw = pwd.getpwnam(user)
    parent, child = socket.socketpair()
    try:
        child_fd = child.fileno()
        proc = popen(daemon_argv(lib, child_fd), user=user, group=pw.pw_gid, extra_groups=[],
                     pass_fds=[child_fd], env=env, cwd=env["HOME"], close_fds=True)
    except BaseException:
        parent.close()
        raise
    finally:
        child.close()
    parent.setblocking(False)
    return proc, parent


async def wait_exit(proc: subprocess.Popen) -> None:
    """Дождаться выхода процесса через pidfd, не блокируя цикл и без потоков."""
    loop = asyncio.get_running_loop()
    pidfd = os.pidfd_open(proc.pid)
    exited = loop.create_future()
    loop.add_reader(pidfd, lambda: exited.done() or exited.set_result(None))
    try:
        await exited
    finally:
        loop.remove_reader(pidfd)
        os.close(pidfd)
    proc.wait()


async def watch_session(uid: int, proc: subprocess.Popen, exited: asyncio.Future,
                        find: Callable[[int], dict[str, str] | None] = find_session,
                        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                        term_timeout: float = TERM_TIMEOUT) -> None:
    """Пока демон жив, раз в RETRY проверять сессию; сессии нет (выход, нет bus или
    wayland-сокета) — SIGTERM, не вышел за term_timeout — SIGKILL. logind не трогаем."""
    while not exited.done():
        await sleep(RETRY)
        if exited.done():
            return
        if find(uid) is not None:
            continue
        log.info("сессии больше нет: останавливаю демон, pid %d", proc.pid)
        proc.terminate()
        try:
            await asyncio.wait_for(asyncio.shield(exited), term_timeout)
        except TimeoutError:
            log.warning("демон не вышел по SIGTERM за %.0f с: SIGKILL", term_timeout)
            proc.kill()
        return


async def supervise(uid: int, user: str, forwarder: Forwarder,
                    find: Callable[[int], dict[str, str] | None] = find_session,
                    spawn: Callable[..., tuple] = spawn_daemon,
                    wait: Callable[..., Awaitable[None]] = wait_exit,
                    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                    watch: Callable[..., Awaitable[None]] = watch_session) -> None:
    """Нет сессии — ждать; есть — запустить демон; умер — перезапуск через RETRY;
    сессия закончилась — остановить демон (watch). Сокет подключён к пересылке только
    пока демон жив."""
    if uid == 0:
        # демон с нажатиями от root — нет; выход дал бы рестарт-спам systemd: просто ждём
        log.error("user= в %s — root (uid 0): демон не запускается", CONFIG)
        while True:
            await sleep(RETRY)
    while True:
        env = find(uid)
        if env is None:
            await sleep(RETRY)
            continue
        try:
            proc, sock = spawn(user, env)
        except OSError as exc:
            log.error("не удалось запустить демон: %s: %s", type(exc).__name__, exc)
            await sleep(RETRY)
            continue
        log.info("демон запущен, pid %d", proc.pid)
        forwarder.attach(sock)
        exited = asyncio.ensure_future(wait(proc))
        watcher = asyncio.ensure_future(watch(uid, proc, exited, find=find, sleep=sleep))
        try:
            await exited
        finally:
            watcher.cancel()
            exited.cancel()
            forwarder.detach()
            sock.close()
        log.info("демон завершился (код %s), перезапуск через %.0f с", proc.returncode, RETRY)
        await sleep(RETRY)


async def run(uid: int, user: str) -> None:
    forwarder = Forwarder()
    devices = Devices(forwarder)
    try:
        await asyncio.gather(hotplug(devices), supervise(uid, user, forwarder))
    finally:
        devices.close_all()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="switcher-inputd: %(levelname)s %(message)s")
    if os.geteuid() != 0:
        sys.exit("switcher-inputd: запускается только от root")
    disable_core_dumps()  # нажатия в памяти: без core dump на диск
    check_ptrace_scope()
    user = load_user()
    try:
        uid = pwd.getpwnam(user).pw_uid
    except KeyError:
        sys.exit(f"switcher-inputd: нет пользователя {user}")
    asyncio.run(run(uid, user))


if __name__ == "__main__":
    main()
