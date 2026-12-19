"""Файлы сборки: проверяются чтением и на подставных командах, без сборки и связок ключей."""

import os
import plistlib
import re
import runpy
import shutil
import subprocess
import sys
import tomllib
import types
import zipfile
from pathlib import Path

import pytest

from switcher import __version__

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "install" / "macos"
SECRET = "тайна"


SCRIPTS = ["build.sh", "intel-env.sh", "make-cert.sh", "package.sh"]


@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_parse(name):
    script = INSTALL / name
    assert os.access(script, os.X_OK)
    subprocess.run(["/bin/bash", "-n", str(script)], check=True)


@pytest.mark.parametrize("name", SCRIPTS)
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
    assert "target_arch=ARCH" in text
    assert 'ARCH = os.environ["MSWITCHER_ARCH"]' in text  # без умолчания: не тот процессор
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
    old_intel = tmp_path / "dist/intel/MSwitcher.app"
    for app in (old, old_intel):
        app.mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls"
    venvs = tmp_path / "Library/Caches/mswitcher-build/intel/venvs"

    def run(*args, python="3.13 arm64 - /Users/me/python", identities="", intel_env=True):
        if intel_env:
            venvs.mkdir(parents=True, exist_ok=True)
        for name, output in (("poetry", python), ("security", identities)):
            stub = bin_dir / name
            stub.write_text(f"#!/bin/bash\necho {name} \"${{POETRY_VIRTUALENVS_PATH:-}}\" $1 $2 $3 >> "
                            f"'{calls}'\ncat <<'END'\n{output}\nEND\n")
            stub.chmod(0o755)
        env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)}
        env.pop("POETRY_VIRTUALENVS_PATH", None)  # задан, когда сами тесты идут под Intel
        result = subprocess.run(["/bin/bash", str(script), *args], capture_output=True, text=True,
                                env=env, timeout=30)
        assert result.returncode != 0
        return result.stderr

    run.old, run.old_intel, run.venvs = old, old_intel, venvs
    run.calls = lambda: calls.read_text().splitlines() if calls.exists() else []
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


INTEL_PYTHON = "3.13 x86_64 - /Users/me/python"


@pytest.mark.parametrize("args", [("--intel", "--adhoc"), ("--adhoc", "--intel")])
def test_intel_build_rejects_arm_python(build, args):
    assert "intel-env.sh" in build(*args)
    assert build.calls()[-1].startswith(f"poetry {build.venvs} run python")


def test_intel_build_needs_environment(build):
    """Иначе poetry молча создал бы пустое окружение не для того процессора."""
    assert "intel-env.sh" in build("--intel", "--adhoc", python=INTEL_PYTHON, intel_env=False)
    assert build.calls() == []


def test_intel_build_needs_environment_of_this_checkout(build):
    """Каталог есть, но окружение в нём — для репозитория в другом месте (worktree)."""
    assert "нет окружения для Intel" in build("--intel", "--adhoc", python="")
    assert build.calls() == [f"poetry {build.venvs} env list"]


def test_intel_build_needs_certificate(build):
    assert "make-cert.sh" in build("--intel", python=INTEL_PYTHON)


def test_failed_build_keeps_app_for_other_processor(build):
    build()
    assert build.old_intel.exists()
    build.old.mkdir()
    build("--intel")
    assert build.old.exists() and not build.old_intel.exists()


def test_build_rejects_unknown_argument(build):
    assert "--adhoc" in build("--ad-hoc")


# --- intel-env.sh: ничего не скачивает и не ставит, команды подставные


@pytest.fixture
def intel_env(tmp_path):
    """Запускает intel-env.sh в пустом доме; каждая подставная команда пишет, что её звали."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls"

    def run(**commands):
        for name in ("arch", "curl", "poetry"):
            stub = bin_dir / name
            stub.write_text(f"#!/bin/bash\necho {name} >> '{calls}'\n{commands.get(name, '')}\n")
            stub.chmod(0o755)
        result = subprocess.run(
            ["/bin/bash", str(INSTALL / "intel-env.sh")], capture_output=True, text=True,
            env={**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)},
            timeout=30)
        assert result.returncode != 0
        return result.stderr

    run.calls = lambda: calls.read_text().split()
    run.files = lambda: [path for path in (tmp_path / "Library").rglob("*") if path.is_file()]
    run.python = tmp_path / "Library/Caches/mswitcher-build/intel/python"
    return run


def test_intel_env_needs_rosetta(intel_env):
    assert "softwareupdate --install-rosetta" in intel_env(arch="exit 1")
    assert intel_env.calls() == ["arch"]


def test_intel_env_rejects_wrong_download(intel_env):
    """Загрузка оборвалась или файл подменён: ничего не распаковано и не запущено."""
    download = 'while [ $# -gt 1 ]; do [ "$1" = -o ] && echo чужое > "$2"; shift; done'
    assert "контрольная сумма" in intel_env(curl=download)
    assert intel_env.calls() == ["arch", "curl"]
    assert not intel_env.python.exists()
    assert intel_env.files() == []


def test_intel_env_replaces_environment_for_other_processor(intel_env, tmp_path):
    """poetry env use оставил бы прежнее окружение: версия Python в нём та же."""
    python = intel_env.python / "bin/python3.13"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/bash\necho 3.13.18 x86_64\n")
    python.chmod(0o755)
    log = tmp_path / "poetry-calls"
    poetry = f"""echo "$1 $2" >> '{log}'
case "$1 $2" in "env list") echo old ;; "run python") echo arm64 ;; esac"""
    assert "не для Intel" in intel_env(poetry=poetry)
    calls = log.read_text().splitlines()
    assert "env remove" in calls and calls.index("env remove") < calls.index("env use")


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


# --- package.sh: настоящие git и ditto во временном репозитории, codesign подставной


SIGNED = "Identifier=net.local.mswitcher\nAuthority=MSwitcher Signing"
ADHOC = "Identifier=net.local.mswitcher\nSignature=adhoc"


@pytest.fixture
def package(tmp_path):
    """Репозиторий с копией package.sh, версией 1.2.3 и «собранным» приложением."""
    root = tmp_path / "repo"
    files = {
        "install/macos/package.sh": (INSTALL / "package.sh").read_text(),
        "switcher/__init__.py": '"""Пакет."""\n\n__version__ = "1.2.3"\nAPP_NAME = "MSwitcher"\n',
        ".gitignore": "dist/\n",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # настоящий git, а не обёртка /usr/bin/git: из Python для Intel она не запускается
    tools = subprocess.check_output(["/usr/bin/xcode-select", "-p"], text=True).strip()
    env = {**os.environ, "PATH": f"{bin_dir}:{tools}/usr/bin:/usr/bin:/bin", "HOME": str(tmp_path),
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}

    def git(*args):
        subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                        *args], check=True, capture_output=True, env=env)

    def make_app(version="1.2.3", folder="dist"):
        contents = root / folder / "MSwitcher.app/Contents"
        (contents / "MacOS").mkdir(parents=True, exist_ok=True)
        (contents / "MacOS/MSwitcher").write_text("программа")
        (contents / "MacOS/MSwitcher").chmod(0o755)
        with (contents / "Info.plist").open("wb") as file:
            plistlib.dump({"CFBundleShortVersionString": version}, file)

    def run(*args, signature=SIGNED, valid=True, processor="arm64"):
        lipo = bin_dir / "lipo"
        lipo.write_text(f"#!/bin/bash\necho {processor}\n")
        lipo.chmod(0o755)
        stub = bin_dir / "codesign"
        # как настоящий: сведения о подписи идут в stderr
        stub.write_text("#!/bin/bash\ncase \"$*\" in\n"
                        f"    *--verify*) exit {0 if valid else 1} ;;\n"
                        f"    *) cat >&2 <<'END'\n{signature}\nEND\n    ;;\nesac\n")
        stub.chmod(0o755)
        return subprocess.run(["/bin/bash", str(root / "install/macos/package.sh"), *args],
                              capture_output=True, text=True, env=env, timeout=30)

    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "начало")
    make_app()
    run.root, run.git, run.make_app = root, git, make_app
    run.archives = lambda: sorted(path.name for path in (root / "dist").iterdir()
                                  if path.name not in ("MSwitcher.app", "intel"))
    return run


def rejected(package, reason, **options):
    result = package(**options)
    assert result.returncode != 0
    assert reason in result.stderr
    assert package.archives() == []


def test_package_makes_two_archives(package):
    result = package()
    assert result.returncode == 0, result.stderr
    assert package.archives() == ["MSwitcher-1.2.3-apple-silicon.zip", "MSwitcher-1.2.3-src.zip"]
    with zipfile.ZipFile(package.root / "dist/MSwitcher-1.2.3-apple-silicon.zip") as archive:
        program = archive.getinfo("MSwitcher.app/Contents/MacOS/MSwitcher")
        assert program.external_attr >> 16 & 0o111  # право на запуск уцелело
    with zipfile.ZipFile(package.root / "dist/MSwitcher-1.2.3-src.zip") as archive:
        names = archive.namelist()
    assert "MSwitcher-1.2.3/switcher/__init__.py" in names
    assert not [name for name in names if "dist/" in name]


def test_package_reads_real_version(package):
    """Та же строка, что в настоящем switcher/__init__.py, а не только в подставном."""
    shutil.copy(ROOT / "switcher/__init__.py", package.root / "switcher/__init__.py")
    package.git("commit", "-q", "--allow-empty", "-am", "версия")
    package.make_app(__version__)
    assert package().returncode == 0
    assert f"MSwitcher-{__version__}-apple-silicon.zip" in package.archives()


def test_package_makes_intel_archive(package):
    package.make_app(folder="dist/intel")
    shutil.rmtree(package.root / "dist/MSwitcher.app")  # берёт именно сборку для Intel
    result = package("--intel", processor="x86_64")
    assert result.returncode == 0, result.stderr
    assert package.archives() == ["MSwitcher-1.2.3-intel.zip", "MSwitcher-1.2.3-src.zip"]
    with zipfile.ZipFile(package.root / "dist/MSwitcher-1.2.3-intel.zip") as archive:
        assert "MSwitcher.app/Contents/MacOS/MSwitcher" in archive.namelist()


@pytest.mark.parametrize("args, processor", [((), "x86_64"), (("--intel",), "arm64")])
def test_package_rejects_app_for_other_processor(package, args, processor):
    """Имя архива обещает процессор: с чужой сборкой программа у человека не запустится."""
    package.make_app(folder="dist/intel")
    result = package(*args, processor=processor)
    assert result.returncode != 0 and "процессор" in result.stderr
    assert package.archives() == []


def test_package_keeps_archive_for_other_processor(package):
    package.make_app(folder="dist/intel")
    assert package().returncode == 0
    assert package("--intel", processor="x86_64").returncode == 0
    assert package.archives() == ["MSwitcher-1.2.3-apple-silicon.zip", "MSwitcher-1.2.3-intel.zip",
                                  "MSwitcher-1.2.3-src.zip"]


@pytest.mark.parametrize("staged", [False, True])
def test_package_rejects_uncommitted_changes(package, staged):
    with (package.root / "switcher/__init__.py").open("a") as file:
        file.write("# правка\n")
    if staged:
        package.git("add", "switcher/__init__.py")
    rejected(package, "незакоммиченные")


def test_package_ignores_untracked_files(package):
    (package.root / "план.md").write_text("черновик")
    assert package().returncode == 0
    with zipfile.ZipFile(package.root / "dist/MSwitcher-1.2.3-src.zip") as archive:
        assert not [name for name in archive.namelist() if name.endswith(".md")]


def test_package_leaves_out_internal_documents(package):
    """Спеки, планы и PRD друзьям не отдаём, а лицензию, инструкции и сборку — обязательно."""
    kept = ["LICENSE", "install/README.md", "install/macos/README.md", "switcher/docs/a.py"]
    dropped = ["docs/superpowers/specs/a.md", "plans/b.md", "PRD.md"]
    for name in kept + dropped:
        (package.root / name).parent.mkdir(parents=True, exist_ok=True)
        (package.root / name).write_text("текст")
    if (ROOT / ".gitattributes").exists():
        shutil.copy(ROOT / ".gitattributes", package.root)
    package.git("add", ".")
    package.git("commit", "-q", "-m", "документы")
    result = package()
    assert result.returncode == 0, result.stderr
    with zipfile.ZipFile(package.root / "dist/MSwitcher-1.2.3-src.zip") as archive:
        names = {name.removeprefix("MSwitcher-1.2.3/") for name in archive.namelist()}
    assert {*kept, "install/macos/package.sh"} <= names
    assert not [name for name in names if name.startswith(("docs", "plans", "PRD"))]


def test_package_needs_repository(package):
    """Из распакованного архива исходников второй такой архив не сделать."""
    shutil.rmtree(package.root / ".git")
    rejected(package, "git")


def test_package_needs_app(package):
    shutil.rmtree(package.root / "dist/MSwitcher.app")
    rejected(package, "build.sh")


def test_package_rejects_broken_signature(package):
    rejected(package, "подпис", valid=False)


def test_package_rejects_adhoc_signature(package):
    rejected(package, "временная", signature=ADHOC)


def test_package_rejects_app_of_other_version(package):
    package.make_app("1.2.2")
    rejected(package, "1.2.2")


def test_failed_package_leaves_no_old_archives(package):
    assert package().returncode == 0
    rejected(package, "временная", signature=ADHOC)


def test_package_rejects_arguments(package):
    result = package("--force")
    assert result.returncode != 0 and "аргумент" in result.stderr


# --- инструкция и лицензия


def test_readme_names_permissions_and_rivals():
    text = (INSTALL / "README.md").read_text()
    for name in ("Универсальный доступ", "Мониторинг ввода", "Caramba", "Punto Switcher"):
        assert name in text


def test_readme_tells_which_archive():
    text = (INSTALL / "README.md").read_text()
    before_install = text.split("## Установка")[0]
    for name in ("-apple-silicon", "-intel", "Об этом Mac"):
        assert name in before_install
    assert "build.sh --intel" in text and "intel-env.sh" in text
    assert "с процессором Intel программа не запустится" not in text


def test_readme_agrees_with_build():
    text = (INSTALL / "README.md").read_text()
    lowest = re.search(r'LOWEST_MACOS="(\d+)', (INSTALL / "build.sh").read_text())[1]
    assert f"macOS {lowest} " in text
    with (INSTALL / "entitlements.plist").open("rb") as file:
        for key in plistlib.load(file):
            assert key in text


def test_license_is_gpl3():
    lines = (ROOT / "LICENSE").read_text().splitlines()
    assert len(lines) == 674
    assert lines[0].strip() == "GNU GENERAL PUBLIC LICENSE"
    assert lines[1].strip() == "Version 3, 29 June 2007"
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["license"] == "GPL-3.0-only"
