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
        if self._needs_setup():
            self._open_permissions(self._service)

    def _open_settings(self) -> None:
        if self._needs_setup():
            self._open_permissions(self._service)
        else:
            present(self.settings)

    def _needs_setup(self) -> bool:
        """Нужна ли помощь человека. Перехват, который не запустился, сначала пробуем ещё раз:
        открытое окно само уже не закроется."""
        if self._service is None:
            return False
        if self._service.needs_restart:
            self._service.watch()
        return self._service.needs_setup

    def _open_permissions(self, service: Service) -> None:
        if self.permissions is None:
            self.permissions = PermissionsWindow(
                check=permissions.check, request=permissions.request,
                open_settings=permissions.open_settings,
                missing_layouts=service.missing_layouts, location_ok=lambda: service.located,
                restart=self._restart, working=lambda: service.listening)
            self.permissions.ready.connect(service.watch)  # не ждать таймера службы
        present(self.permissions)
        if service.needs_restart:
            self.permissions.offer_restart()

    def _on_changed(self, _layout: str, problem: str) -> None:
        # заработало: «Всё готово» показать сразу, а закрытому окну — забыть неудачу перехвата
        if not problem and self.permissions is not None:
            self.permissions.refresh()

    def _on_tap_failed(self) -> None:
        # закрытое окно узнает о неудаче, когда его откроют
        if self.permissions is not None and self.permissions.isVisible():
            self.permissions.offer_restart()
