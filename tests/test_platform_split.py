"""Общие модули не тянут платформенный код на уровне модуля."""

import ast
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


@pytest.mark.xfail(strict=True, reason="ui/app.py, app_picker.py, exceptions_window.py; метку снимает Task 10")
def test_shared_modules_do_not_import_platform_code():
    assert platform_imports() == []
