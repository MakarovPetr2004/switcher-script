"""Точка входа MSwitcher.app: её собирает PyInstaller (MSwitcher.spec)."""

import sys

from switcher.macos.app import main

if __name__ == "__main__":
    sys.exit(main())
