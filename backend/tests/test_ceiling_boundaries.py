"""
Boundaries of the ceiling study (AST, not text), in the style of test_crypto_no_orders.py.

models/ceiling: pure mathematics — standard-library maths, numpy and scipy only, no I/O, no environment.
research/ceiling (the map): public data plumbing of `crypto`, pure maths of `models.ceiling` /
`models.market_making`, and the trial registry; nothing from the Elfo / Reader / execution side, no order API.
"""

import ast
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PURE = sorted((BACKEND / "models" / "ceiling").rglob("*.py"))
MAP = sorted((BACKEND / "research" / "ceiling").rglob("*.py"))

PURE_ALLOWED_TOP = {"__future__", "math", "dataclasses", "typing", "numpy", "scipy", "collections", "itertools",
                    "functools", "bisect"}
IO_CALLS = {"open", "print", "input", "exec", "eval", "__import__"}
IO_ATTRS = {"read_text", "write_text", "read_bytes", "write_bytes", "mkdir", "unlink", "system", "popen", "environ",
            "getenv", "savetxt", "loadtxt", "save", "load", "to_csv", "tofile", "fromfile"}
MAP_FORBIDDEN_TOP = {"agent", "services", "execution", "reader", "ib_insync", "integrations", "binance", "ccxt",
                     "hmac", "cryptography", "jwt", "alpaca", "routes", "alerts", "journal", "automation"}
MAP_ALLOWED_MODELS = ("models.ceiling", "models.market_making")
WRITE_VERBS = {"post", "put", "patch", "delete"}
FORBIDDEN_STRINGS = re.compile(
    r"/order|newOrder|apiKey|api_key|secret|X-MBX-APIKEY|signature|listenKey|/account|/userDataStream", re.IGNORECASE
)


def _absolute_imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module or ""


def _docstrings(tree):
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(
                first.value.value, str
            ):
                ids.add(id(first.value))
    return ids


def test_there_are_files_to_scan():
    assert len(PURE) >= 4


def test_models_ceiling_is_pure():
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


def test_the_map_imports_only_public_data_plumbing_pure_maths_and_the_registry():
    bad = []
    for f in MAP:
        for n in _absolute_imports(ast.parse(f.read_text())):
            top = n.split(".")[0]
            if top in MAP_FORBIDDEN_TOP:
                bad.append(f"{f.name}: {n}")
            if top == "models" and not any(n == a or n.startswith(a + ".") for a in MAP_ALLOWED_MODELS):
                bad.append(f"{f.name}: {n}")
            if top == "research" and not (n == "research.registry" or n.startswith("research.ceiling")):
                bad.append(f"{f.name}: {n}")
    assert not bad, bad


def test_the_map_has_no_http_write_verbs_and_no_order_account_or_key_strings():
    bad = []
    for f in MAP:
        tree = ast.parse(f.read_text())
        docs = _docstrings(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_VERBS:
                bad.append(f"{f.name}:{node.lineno} .{node.func.attr}()")
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                if FORBIDDEN_STRINGS.search(node.value):
                    bad.append(f"{f.name}:{node.lineno} {node.value[:40]!r}")
    assert not bad, bad
