"""Добавляет корень репозитория в sys.path, чтобы тесты видели convert_layout и switcher."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def pytest_report_header(config):
    """Печатает, какой набор платформенных тестов собирается и почему."""
    if sys.platform == "linux":
        return "платформа: Linux; tests/macos пропущен на сборе"
    if sys.platform == "darwin":
        return "платформа: macOS; tests/linux, установка и D-Bus пропущены"
    return f"платформа: {sys.platform}; tests/linux и tests/macos пропущены на сборе"
