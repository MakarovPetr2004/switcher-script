import os

import pytest

from switcher.macos import bundle

SECRET = "тайна"


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    """Приложение как из сборки; возвращает путь к .app в указанном каталоге."""
    def run_from(folder):
        app = tmp_path / folder / "MSwitcher.app"
        (app / "Contents/MacOS").mkdir(parents=True)
        monkeypatch.setattr("sys.frozen", True, raising=False)
        monkeypatch.setattr("sys.executable", str(app / "Contents/MacOS/MSwitcher"))
        return app

    return run_from


@pytest.fixture
def started(monkeypatch):
    """Запущенные процессы: настоящих в тестах нет."""
    calls = []
    monkeypatch.setattr(bundle.subprocess, "Popen",
                        lambda args, **options: calls.append((args, options)))
    return calls


def test_development_run_is_not_a_bundle():
    assert bundle.bundle_path() is None
    assert bundle.location_ok()


def test_build_folder_without_bundle_is_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.executable", str(tmp_path / "dist/MSwitcher/MSwitcher"))
    assert bundle.bundle_path() is None


@pytest.mark.parametrize(("folder", "ok"), [
    ("Applications", True), ("Applications/Утилиты", True), ("Downloads", False),
    ("private/var/folders/x/AppTranslocation/1/d", False), ("Applications2", False),
])
def test_location(frozen, tmp_path, folder, ok):
    (tmp_path / "Applications").mkdir()
    app = frozen(folder)
    assert bundle.bundle_path() == app
    assert bundle.location_ok([tmp_path / "missing", tmp_path / "Applications"]) is ok


def test_default_folders(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert [str(path) for path in bundle.applications_dirs()] == [
        "/Applications", str(tmp_path / "Applications")]


def test_reopen_waits_for_this_process(frozen, started, monkeypatch):
    """Путь и PID — отдельные аргументы: в строку для оболочки они не попадают."""
    app = frozen("Программы; $(мои)")
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "x")
    monkeypatch.setenv("QT_PLUGIN_PATH", "x")
    assert bundle.reopen_after_exit()
    [(args, options)] = started
    assert args[:2] == ["/bin/sh", "-c"] and str(app) not in args[2]
    assert args[-2:] == [str(os.getpid()), str(app)]
    assert options["start_new_session"] and not options.get("shell")
    # open передаёт окружение новому экземпляру: переменным загрузчика там не место
    assert not {"_PYI_APPLICATION_HOME_DIR", "QT_PLUGIN_PATH"} & set(options["env"])


def test_reopen_outside_bundle_starts_nothing(started):
    assert not bundle.reopen_after_exit()
    assert started == []


def test_failed_reopen_is_reported(frozen, monkeypatch, caplog):
    def fail(*args, **options):
        raise OSError(SECRET)

    frozen("Applications")
    monkeypatch.setattr(bundle.subprocess, "Popen", fail)
    assert not bundle.reopen_after_exit()
    assert "OSError" in caplog.text and SECRET not in caplog.text
