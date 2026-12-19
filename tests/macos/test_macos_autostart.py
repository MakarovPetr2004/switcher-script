import logging

import pytest
from ServiceManagement import (
    SMAppServiceStatusEnabled as ENABLED,
    SMAppServiceStatusNotFound as NOT_FOUND,
    SMAppServiceStatusNotRegistered as NOT_REGISTERED,
    SMAppServiceStatusRequiresApproval as REQUIRES_APPROVAL,
)

from switcher.ui.macos.autostart import LoginItem

SECRET = "чужое сообщение"


class FakeError:
    def code(self):
        return 125

    def localizedDescription(self):
        return SECRET


class FakeService:
    """SMAppService в памяти. after — состояние после регистрации, None — служба отказывает."""

    def __init__(self, status, after=ENABLED):
        self.current = status
        self.after = after
        self.calls = []

    def status(self):
        return self.current

    def _change(self, name, status):
        self.calls.append(name)
        if self.after is None:
            return False, FakeError()
        self.current = status
        return True, None

    def registerAndReturnError_(self, error):
        return self._change("register", self.after)

    def unregisterAndReturnError_(self, error):
        return self._change("unregister", NOT_REGISTERED)


@pytest.mark.parametrize(("status", "enabled"), [
    (ENABLED, True), (NOT_REGISTERED, False), (REQUIRES_APPROVAL, False), (NOT_FOUND, False),
])
def test_login_item_states(status, enabled):
    service = FakeService(status)
    assert LoginItem(service).is_enabled() is enabled
    assert service.calls == []


@pytest.mark.parametrize("status", [NOT_REGISTERED, NOT_FOUND])
def test_login_item_turns_on_and_off(status):
    # NOT_FOUND система отвечает и о приложении, которое ещё ни разу не регистрировали
    service = FakeService(status)
    item = LoginItem(service)
    item.set_enabled(True)
    assert item.is_enabled()
    item.set_enabled(False)
    assert not item.is_enabled()
    assert service.calls == ["register", "unregister"]


@pytest.mark.parametrize(("status", "enabled"), [
    (ENABLED, True), (NOT_REGISTERED, False), (NOT_FOUND, False),
])
def test_login_item_already_in_state(status, enabled):
    """Повторная регистрация и повторное снятие у SMAppService — ошибка."""
    service = FakeService(status, after=None)
    LoginItem(service).set_enabled(enabled)
    assert service.calls == []


@pytest.mark.parametrize("status", [REQUIRES_APPROVAL, NOT_REGISTERED])
def test_login_item_needs_approval_raises(status):
    item = LoginItem(FakeService(status, after=REQUIRES_APPROVAL))
    with pytest.raises(OSError) as error:
        item.set_enabled(True)
    # раздел называется по-разному в разных версиях macOS
    assert str(error.value) == ("разрешите MSwitcher в «Системные настройки → Основные», раздел "
                                "«Объекты входа» или «Объекты входа и расширения»")


def test_login_item_waiting_for_approval_can_be_turned_off():
    service = FakeService(REQUIRES_APPROVAL)
    LoginItem(service).set_enabled(False)
    assert service.calls == ["unregister"]


@pytest.mark.parametrize(("status", "enabled"), [(NOT_REGISTERED, True), (ENABLED, False)])
def test_login_item_refusal_is_oserror_without_foreign_text(status, enabled, caplog):
    with caplog.at_level(logging.INFO, logger="switcher"), pytest.raises(OSError) as error:
        LoginItem(FakeService(status, after=None)).set_enabled(enabled)
    assert str(error.value) == "macOS не разрешила изменить автозапуск"
    assert "125" in caplog.text
    assert SECRET not in caplog.text


def test_login_item_exception_is_oserror_without_foreign_text(caplog):
    class Broken(FakeService):
        def registerAndReturnError_(self, error):
            raise RuntimeError(SECRET)

    with caplog.at_level(logging.INFO, logger="switcher"), pytest.raises(OSError) as error:
        LoginItem(Broken(NOT_REGISTERED)).set_enabled(True)
    assert str(error.value) == "macOS не разрешила изменить автозапуск"
    assert error.value.__context__ is None and error.value.__cause__ is None
    assert "RuntimeError" in caplog.text
    assert SECRET not in caplog.text
