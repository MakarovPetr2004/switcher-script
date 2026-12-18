import logging

import pytest

from switcher.core.events import Act, Key
from switcher.core.guard import guarded


def test_error_is_logged_without_message(caplog):
    def boom(event):
        raise KeyError(event.code)

    with caplog.at_level(logging.DEBUG, logger="switcher"):
        guarded(boom)(Key("KeyQ", Act.DOWN, 1.0))
    assert [r.name for r in caplog.records] == ["switcher"]
    assert "KeyError" in caplog.text
    assert "KeyQ" not in caplog.text


def test_exit_is_not_swallowed():
    def leave(event):
        raise SystemExit(3)

    with pytest.raises(SystemExit):
        guarded(leave)(Key("KeyQ", Act.DOWN, 1.0))
