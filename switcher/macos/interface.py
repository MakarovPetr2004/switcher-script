"""Значок в строке меню и окна macOS. Пока чего-то не хватает, вместо «Настроек» — окно
разрешений."""

from collections.abc import Callable
from pathlib import Path

from switcher.core.program_exceptions import ProgramExceptions
from switcher.core.store import ExceptionStore
from switcher.macos import permissions
from switcher.macos.paths import paths
from switcher.macos.rules import MACOS_RULES
from switcher.macos.service import Service
from switcher.ui.control import Control
from switcher.ui.exceptions_window import ExceptionsWindow
from switcher.ui.macos.autostart import LoginItem
from switcher.ui.macos.catalog import bundle_icon, installed_apps
from switcher.ui.macos.permissions_window import PermissionsWindow
from switcher.ui.settings_window import SettingsWindow
from switcher.ui.tray import Tray, present


class Interface:
    """Держит значок и окна: родителя у них нет. service None — движок не собрался, причину
    называет control."""

    def __init__(self, home: Path, control: Control, service: Service | None,
                 restart: Callable[[], bool]) -> None:
        self._service = service
        self._restart = restart
        apps_path, words_path, _ = paths(home)
        autostart = LoginItem()
        self.exceptions = ExceptionsWindow(
            control, ProgramExceptions(apps_path, MACOS_RULES), ExceptionStore(words_path),
            installed_apps, bundle_icon)
        self.settings = SettingsWindow(control, autostart,
                                       open_exceptions=lambda: present(self.exceptions))
        self.permissions: PermissionsWindow | None = None
        self.tray = Tray(control, self.settings, self.exceptions, autostart,
                         open_settings=self._open_settings, click_opens_settings=False)
        if service is not None:
            service.changed.connect(self._on_changed)
            service.tap_failed.connect(self._on_tap_failed)

    def show(self) -> None:
        """Показать значок, а если работать нельзя — сразу и окно разрешений."""
        self.tray.show()
        if self._service is not None and self._service.needs_setup:
            self._open_permissions(self._service)

    def _open_settings(self) -> None:
        if self._service is not None and self._service.needs_setup:
            self._open_permissions(self._service)
        else:
            present(self.settings)

    def _open_permissions(self, service: Service) -> None:
        if self.permissions is None:
            self.permissions = PermissionsWindow(
                check=permissions.check, request=permissions.request,
                open_settings=permissions.open_settings,
                missing_layouts=service.missing_layouts, location_ok=lambda: service.located,
                restart=self._restart)
            self.permissions.ready.connect(service.watch)  # не ждать таймера службы
        window = self.permissions
        present(window)
        # только после показа: отсюда через ready перехват пробуют снова, и успех удаляет окно
        if service.needs_restart and self.permissions is window:
            window.offer_restart()

    def _on_changed(self, _layout: str, problem: str) -> None:
        # заработало: окно больше не нужно, а для следующего раза годится только новое —
        # прежнее помнит неудачу перехвата и второй раз ready не пришлёт
        if not problem and self.permissions is not None:
            window, self.permissions = self.permissions, None
            window.close()
            window.deleteLater()

    def _on_tap_failed(self) -> None:
        if self.permissions is not None:
            self.permissions.offer_restart()
