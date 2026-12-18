"""Защита процессов, в памяти которых бывают нажатия клавиш (inputd и демон)."""

import ctypes

PR_SET_DUMPABLE = 4


def disable_core_dumps(libc=None) -> None:
    """prctl(PR_SET_DUMPABLE, 0): без core dump (systemd-coredump не запишет память
    с нажатиями на диск) и без ptrace от процессов пользователя."""
    if libc is None:
        libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_DUMPABLE, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_DUMPABLE, 0) не удался")
