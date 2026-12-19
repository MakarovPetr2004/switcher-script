"""Файлы сборки: проверяются чтением и на подставных командах, без сборки и связок ключей."""

import os
import plistlib
import re
import runpy
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "install" / "macos"
SECRET = "тайна"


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


# --- точка входа


@pytest.fixture
def entry(tmp_path, monkeypatch, restore_logging, capfd):
    """Запускает mswitcher_main.py с подставным модулем приложения."""
    monkeypatch.setenv("HOME", str(tmp_path))

    def run(**attributes):
        module = types.ModuleType("switcher.macos.app")
        vars(module).update(attributes)
        monkeypatch.setitem(sys.modules, "switcher.macos.app", module)
        monkeypatch.setattr("switcher.macos.app", module, raising=False)
        with pytest.raises(SystemExit) as info:
            runpy.run_path(str(INSTALL / "mswitcher_main.py"), run_name="__main__")
        journal = tmp_path / "Library/Logs/MSwitcher/mswitcher.log"
        text = journal.read_text() if journal.exists() else ""
        return info.value.code, text, "".join(capfd.readouterr())

    return run


def broken(*args):
    raise RuntimeError(SECRET)


def test_entry_returns_code_of_main(entry):
    assert entry(main=lambda: 7) == (7, "", "")


def test_entry_keeps_system_exit(entry):
    assert entry(main=lambda: sys.exit(3))[0] == 3


@pytest.mark.parametrize("attributes", [{"main": broken}, {"__getattr__": broken}],
                         ids=["main", "import"])
def test_entry_hides_message(entry, attributes):
    """Вышедшее исключение загрузчик PyInstaller записал бы в системный журнал с сообщением."""
    code, journal, output = entry(**attributes)
    assert code == 1
    assert "RuntimeError" in journal and "in broken" in journal
    assert SECRET not in journal + output


def test_entry_survives_broken_log(entry, tmp_path):
    (tmp_path / "Library").touch()  # каталог журнала не создать
    code, journal, output = entry(main=broken)
    assert (code, journal) == (1, "")
    assert SECRET not in output


def test_entry_drops_qt_variables(entry, monkeypatch):
    """Проверка подписи библиотек отключена: чужой плагин загрузился бы под нашими правами."""
    dropped = ("QT_QPA_PLATFORM_PLUGIN_PATH", "QT_QPA_GENERIC_PLUGINS", "QT_QPA_PLATFORMTHEME",
               "QT_LOGGING_CONF", "QT_LOGGING_RULES", "QML_IMPORT_PATH")
    kept = ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM")  # первые две ставит PyInstaller
    for name in dropped + kept:
        monkeypatch.setenv(name, "offscreen")
    seen = {}
    entry(main=lambda: seen.update(os.environ) or 0)
    assert not set(dropped) & set(seen)
    assert set(kept) <= set(seen)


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


def test_spec_includes_icon_where_code_looks_for_it():
    from switcher.ui.app_icon import ICON_PATH
    relative = ICON_PATH.relative_to(ROOT)
    assert relative.is_relative_to("switcher/ui") and ICON_PATH.is_file()
    text = (INSTALL / "MSwitcher.spec").read_text()
    assert f'(str(ROOT / "{relative}"), "{relative.parent}")' in text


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
    assert code.count("read -r -s") == code.count("IFS= read -r -s") == 2  # пробелы по краям
    assert "umask 077" in code and "trap " in code
    assert " -P " not in code and " -k \"$password" not in code and "pass:" not in code
    assert "-nodes" not in code
    assert "find-identity -v" not in code


def test_default_copy_is_not_in_icloud_folder():
    """«Документы» и «Рабочий стол» iCloud Drive может синхронизировать."""
    text = (INSTALL / "make-cert.sh").read_text()
    assert 'default_copy="$HOME/MSwitcher-Signing.p12"' in text
    assert "iCloud" in text
