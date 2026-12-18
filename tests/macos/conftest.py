import sys

# вне macOS эти тесты не собираются
collect_ignore_glob = [] if sys.platform == "darwin" else ["test_*.py"]
