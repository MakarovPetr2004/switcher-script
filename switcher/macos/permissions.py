"""Разрешения macOS: «Универсальный доступ» (печатать) и «Мониторинг ввода» (видеть нажатия)."""

from dataclasses import dataclass
from typing import Literal

from AppKit import NSWorkspace
from ApplicationServices import (
    AXIsProcessTrusted,
    AXIsProcessTrustedWithOptions,
    kAXTrustedCheckOptionPrompt,
)
from Foundation import NSURL
from Quartz import CGPreflightListenEventAccess, CGRequestListenEventAccess

Kind = Literal["accessibility", "input_monitoring"]

_SETTINGS = "x-apple.systempreferences:com.apple.preference.security?"
_SECTIONS: dict[Kind, str] = {
    "accessibility": "Privacy_Accessibility",
    "input_monitoring": "Privacy_ListenEvent",
}


@dataclass(frozen=True)
class Permissions:
    accessibility: bool
    input_monitoring: bool

    @property
    def ok(self) -> bool:
        return self.accessibility and self.input_monitoring


def check() -> Permissions:
    """Только проверка: человеку ничего не показывает."""
    return Permissions(accessibility=bool(AXIsProcessTrusted()),
                       input_monitoring=bool(CGPreflightListenEventAccess()))


def request_accessibility() -> None:
    """Показать системное окно с просьбой о разрешении."""
    AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})


def request_input_monitoring() -> None:
    """Показать системное окно с просьбой о разрешении."""
    CGRequestListenEventAccess()


def request(kind: Kind) -> None:
    """Показать системное окно с просьбой об одном разрешении."""
    if kind == "accessibility":
        request_accessibility()
    else:
        request_input_monitoring()


def _open_url(url: str) -> None:
    NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url))


def open_settings(kind: Kind) -> None:
    """Открыть нужный раздел «Конфиденциальности и безопасности»."""
    _open_url(_SETTINGS + _SECTIONS[kind])
