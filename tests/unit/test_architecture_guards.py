"""AST architecture enforcement: verifier isolation, kernel-only write repo, and zero blind except Exception."""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_PKG = Path(__file__).resolve().parents[2] / "backend" / "pravex"


def _imports_in_file(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_verifier_is_strictly_independent() -> None:
    forbidden = ("pravex.planning", "pravex.kernel", "pravex.state")
    for py_file in (BACKEND_PKG / "verify").rglob("*.py"):
        for mod in _imports_in_file(py_file):
            assert not mod.startswith(forbidden), f"Verifier violation in {py_file.name}: imports {mod}"


def test_only_kernel_imports_state_write() -> None:
    for py_file in BACKEND_PKG.rglob("*.py"):
        rel = py_file.relative_to(BACKEND_PKG).as_posix()
        if rel.startswith("kernel/") or rel.startswith("state/"):
            continue
        for mod in _imports_in_file(py_file):
            assert not mod.startswith("pravex.state.write"), f"Write-repo boundary broken in {rel}: imports {mod}"


def test_zero_blind_except_exception_in_business_code() -> None:
    for py_file in BACKEND_PKG.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    raise AssertionError(f"Bare except in {py_file}")
                if isinstance(node.type, ast.Name) and node.type.id == "Exception":
                    raise AssertionError(f"Blind `except Exception` in {py_file}")
