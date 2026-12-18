"""Добавляет корень репозитория в sys.path, чтобы тесты видели convert_layout и switcher."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))



def pytest_terminal_summary(terminalreporter):
    """Печатает (в том числе под -q), какие платформенные тесты не собираются и почему."""
    if sys.platform == "linux":
        text = "платформа: Linux; tests/macos пропущен на сборе"
    elif sys.platform == "darwin":
        text = ("платформа: macOS; tests/linux пропущен на сборе, "
                "тесты установки и D-Bus пропущены: они есть только на Linux")
    else:
        text = f"платформа: {sys.platform}; tests/linux и tests/macos пропущены на сборе"
    terminalreporter.write_line(text)
