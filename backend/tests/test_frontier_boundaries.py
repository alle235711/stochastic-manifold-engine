"""
Boundaries of the discovery-frontier study (AST, not text), in the style of test_ceiling_boundaries.py.

models/frontier: pure mathematics — standard-library maths, numpy and scipy only, no I/O, no environment, nothing
from the rest of the backend (no data loader: the dataset `explore_v1` is read only by whoever runs the test
specifications of docs/research/DISCOVERY_FRONTIER.md §8, through research.datakit.loader).
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PURE = sorted((BACKEND / "models" / "frontier").rglob("*.py"))

PURE_ALLOWED_TOP = {"__future__", "math", "dataclasses", "typing", "numpy", "scipy"}
IO_CALLS = {"open", "print", "input", "exec", "eval", "__import__"}
IO_ATTRS = {"read_text", "write_text", "read_bytes", "write_bytes", "mkdir", "unlink", "system", "popen", "environ",
            "getenv", "savetxt", "loadtxt", "save", "load", "to_csv", "tofile", "fromfile", "read_parquet", "read_csv"}


def _absolute_imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module or ""


def test_there_are_files_to_scan():
    assert {f.name for f in PURE} >= {"evidence.py", "needle.py", "learning.py", "transfer.py"}


def test_models_frontier_is_pure():
    bad = []
    for f in PURE:
        tree = ast.parse(f.read_text())
        bad += [f"{f.name}: import {n}" for n in _absolute_imports(tree) if n.split(".")[0] not in PURE_ALLOWED_TOP]
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name) and fn.id in IO_CALLS:
                    bad.append(f"{f.name}:{node.lineno} {fn.id}()")
                if isinstance(fn, ast.Attribute) and fn.attr in IO_ATTRS:
                    bad.append(f"{f.name}:{node.lineno} .{fn.attr}()")
            if isinstance(node, ast.Attribute) and node.attr == "environ":
                bad.append(f"{f.name}:{node.lineno} environ")
    assert not bad, bad


def test_nothing_else_in_the_backend_is_imported_and_nothing_trades():
    for f in PURE:
        src = f.read_text()
        tree = ast.parse(src)
        for n in _absolute_imports(tree):
            assert n.split(".")[0] not in {"agent", "services", "execution", "reader", "crypto", "research", "routes",
                                           "ib_insync", "integrations"}, (f.name, n)
