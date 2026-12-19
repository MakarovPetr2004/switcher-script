import os
import sys

import pytest

# вне macOS эти тесты не собираются
collect_ignore_glob = [] if sys.platform == "darwin" else ["test_*.py"]

if sys.platform == "darwin":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"  # ни окон, ни значка в живой строке меню


@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
