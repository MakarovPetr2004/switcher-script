"""Общие модули не тянут платформенный код на уровне модуля."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PLATFORM = ("switcher.linux", "switcher.ui.linux", "switcher.macos", "switcher.ui.macos")


def _is_platform(name: str) -> bool:
    return any(name == p or name.startswith(p + ".") for p in PLATFORM)


def _module_level_imports(tree: ast.Module):
    """Импорты верхнего уровня, в том числе внутри if/try, но не внутри функций и классов."""
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            base = node.module or ""
            yield base
            for alias in node.names:
                yield f"{base}.{alias.name}"
        elif isinstance(node, (ast.If, ast.Try, ast.With)):
            stack.extend(ast.iter_child_nodes(node))
        elif isinstance(node, ast.ExceptHandler):
            stack.extend(node.body)


def platform_imports() -> list[str]:
    files = sorted((ROOT / "switcher" / "core").rglob("*.py"))
    files += sorted((ROOT / "switcher" / "ui").glob("*.py"))
    found = []
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for name in sorted(set(_module_level_imports(tree))):
            if _is_platform(name):
                found.append(f"{path.relative_to(ROOT)}: {name}")
    return found


def test_shared_modules_do_not_import_platform_code():
    assert platform_imports() == []


def test_shared_ui_modules_import_without_platform_packages():
    """В сборке macOS нет switcher.linux и switcher.ui.linux, а evdev и dbus_fast не ставятся."""
    pytest.importorskip("PyQt6")
    modules = [f"switcher.ui.{path.stem}" for path in sorted((ROOT / "switcher" / "ui").glob("*.py"))
               if path.stem != "__init__"]
    assert "switcher.ui.app" in modules
    absent = ["evdev", "dbus_fast", "PyQt6.QtDBus", *PLATFORM]
    code = ("import importlib, sys\n"
            f"sys.modules.update(dict.fromkeys({absent!r}))\n"  # None — импорт падает
            f"for name in {modules!r}: importlib.import_module(name)\n")
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 0, result.stderr
