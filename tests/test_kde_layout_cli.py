import subprocess

import pytest

from switcher.linux.kde_layout_cli import layout_index, set_layout

# Реальный вывод `busctl --user --json=short call ... getLayoutsList` на этой машине.
OUT = '{"type":"a(sss)","data":[[["us","","Английская (США)"],["ru","","Русская"]]]}'


def fake_run(stdout="", returncode=0):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr="")

    run.calls = calls
    return run


def test_layout_index_parses_busctl_json():
    run = fake_run(stdout=OUT)
    assert layout_index("ru", run=run) == 1
    assert layout_index("us", run=run) == 0


def test_layout_index_asks_getlayoutslist_over_session_bus():
    run = fake_run(stdout=OUT)
    layout_index("ru", run=run)
    argv = run.calls[0]
    assert argv[:3] == ["busctl", "--user", "--json=short"]
    assert argv[-1] == "getLayoutsList"


def test_layout_index_follows_order_not_hardcoded():
    out = '{"type":"a(sss)","data":[[["ru","","Русская"],["us","","English"]]]}'
    run = fake_run(stdout=out)
    assert layout_index("ru", run=run) == 0
    assert layout_index("us", run=run) == 1


def test_layout_index_unknown_code_raises():
    with pytest.raises(LookupError):
        layout_index("de", run=fake_run(stdout=OUT))


def test_set_layout_calls_busctl_with_index():
    run = fake_run(stdout=OUT)
    set_layout("ru", run=run)
    argv = run.calls[-1]
    assert argv[:2] == ["busctl", "--user"]
    assert argv[-3:] == ["setLayout", "u", "1"]
