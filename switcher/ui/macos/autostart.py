"""Автозапуск приложения на macOS: объект входа через SMAppService."""

import logging

from ServiceManagement import (
    SMAppService,
    SMAppServiceStatusEnabled,
    SMAppServiceStatusRequiresApproval,
)

from switcher.core.guard import log_failure

log = logging.getLogger("switcher")

# в новых версиях macOS раздел называется вторым именем
_NEEDS_APPROVAL = ("разрешите MSwitcher в «Системные настройки → Основные», раздел "
                   "«Объекты входа» или «Объекты входа и расширения»")
_REFUSED = "macOS не разрешила изменить автозапуск"


class LoginItem:
    """Autostart для окон. service — SMAppService; по умолчанию — само приложение."""

    def __init__(self, service=None) -> None:
        self._service = SMAppService.mainAppService() if service is None else service

    def is_enabled(self) -> bool:
        return self._service.status() == SMAppServiceStatusEnabled

    def set_enabled(self, enabled: bool) -> None:
        status = self._service.status()
        registered = status in (SMAppServiceStatusEnabled, SMAppServiceStatusRequiresApproval)
        # повторная регистрация и снятие незарегистрированного для SMAppService — ошибка
        done = registered == enabled or self._change(enabled)
        if enabled and self._service.status() == SMAppServiceStatusRequiresApproval:
            raise OSError(_NEEDS_APPROVAL)  # человек запретил; отменить это может только он
        if not done:
            raise OSError(_REFUSED)

    def _change(self, enabled: bool) -> bool:
        """Изменить регистрацию. В журнал — код или тип ошибки, без её текста."""
        try:
            if enabled:
                done, error = self._service.registerAndReturnError_(None)
            else:
                done, error = self._service.unregisterAndReturnError_(None)
        except Exception as exc:
            log_failure("ошибка автозапуска", exc)
            return False
        if not done:
            log.error("автозапуск не изменён, код ошибки %s",
                      "неизвестен" if error is None else error.code())
        return bool(done)
