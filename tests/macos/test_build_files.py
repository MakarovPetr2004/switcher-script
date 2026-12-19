"""Файлы сборки: проверяются чтением и на подставных командах, без сборки и связок ключей."""

import os
import plistlib
import re
import runpy
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "install" / "macos"


@pytest.mark.parametrize("name", ["build.sh", "make-cert.sh"])
def test_scripts_parse(name):
    script = INSTALL / name
    assert os.access(script, os.X_OK)
    subprocess.run(["/bin/bash", "-n", str(script)], check=True)


@pytest.mark.parametrize("name", ["build.sh", "make-cert.sh"])
def test_variables_are_separated_from_russian_text(name):
    """bash 3.2 из macOS считает байты кириллицы и кавычек продолжением имени: $NAME»."""
    text = (INSTALL / name).read_text()
    assert re.findall(r"\$[A-Za-z_][A-Za-z0-9_]*[^\x00-\x7f]", text) == []


def test_entry_calls_main(monkeypatch):
    from switcher.macos import app
    monkeypatch.setattr(app, "main", lambda: 7)
    with pytest.raises(SystemExit) as info:
        runpy.run_path(str(INSTALL / "mswitcher_main.py"), run_name="__main__")
    assert info.value.code == 7


def test_entitlements_have_single_key():
    with (INSTALL / "entitlements.plist").open("rb") as file:
        assert plistlib.load(file) == {"com.apple.security.cs.disable-library-validation": True}


def test_spec():
    from switcher.macos.focus import OWN_BUNDLE_ID
    text = (INSTALL / "MSwitcher.spec").read_text()
    assert f'"{OWN_BUNDLE_ID}"' in text
    assert '"LSUIElement": True' in text
    assert 'target_arch="arm64"' in text
    assert "__version__" in text


def test_results_are_ignored_by_git():
    lines = (ROOT / ".gitignore").read_text().splitlines()
    assert {"build/", "dist/", "*.p12"} <= set(lines)


# --- build.sh до начала сборки


@pytest.fixture
def build(tmp_path):
    """Копия build.sh в пустом каталоге; poetry и security подставные."""
    script = tmp_path / "install/macos/build.sh"
    script.parent.mkdir(parents=True)
    shutil.copy(INSTALL / "build.sh", script)
    old = tmp_path / "dist/MSwitcher.app"
    old.mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    def run(*args, python="3.13 arm64 - /Users/me/python", identities=""):
        for name, output in (("poetry", python), ("security", identities)):
            stub = bin_dir / name
            stub.write_text(f"#!/bin/bash\ncat <<'END'\n{output}\nEND\n")
            stub.chmod(0o755)
        result = subprocess.run(
            ["/bin/bash", str(script), *args], capture_output=True, text=True,
            env={**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"}, timeout=30)
        assert result.returncode != 0
        return result.stderr

    run.old = old
    return run


@pytest.mark.parametrize("python", [
    "3.13 arm64 Python /opt/homebrew/opt/python@3.13/Frameworks/Python.framework/Versions/3.13",
    "3.13 arm64 - /opt/homebrew/Cellar/python@3.13/3.13.1",
    "3.13 arm64 - /usr/local/Cellar/python@3.13/3.13.1",
    "3.12 arm64 - /Users/me/python",
    "3.13 x86_64 - /Users/me/python",
])
def test_build_rejects_wrong_python(build, python):
    assert "poetry python install 3.13" in build("--adhoc", python=python)


def test_build_needs_certificate(build):
    assert "make-cert.sh" in build()


def test_build_rejects_two_certificates(build):
    line = '  {}) ' + "A" * 40 + ' "MSwitcher Signing" (CSSMERR_TP_NOT_TRUSTED)'
    error = build(identities=line.format(1) + "\n" + line.format(2).replace("A" * 40, "B" * 40))
    assert "несколько" in error


def test_failed_build_leaves_no_old_app(build):
    build()
    assert not build.old.exists()


def test_build_rejects_unknown_argument(build):
    assert "--adhoc" in build("--ad-hoc")


# --- make-cert.sh: только чтение, запускать его нельзя


def test_make_cert_keeps_secrets_out_of_arguments():
    text = (INSTALL / "make-cert.sh").read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "read -r -s" in code
    assert "umask 077" in code and "trap " in code
    assert " -P " not in code and " -k \"$password" not in code and "pass:" not in code
    assert "-nodes" not in code
    assert "find-identity -v" not in code
