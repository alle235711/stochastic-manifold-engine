"""
C0/C1 boundaries (AST, not text): public data only, no keys, no order API, independent of Elfo / Reader / execution.

C1 adds backend/models/market_making (pure maths). `crypto` may import exactly that subpackage of `models` and
nothing else from it; `models/market_making` imports only the standard library, numpy and scipy, and does no I/O.
"""

import ast
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
# research/ is shared with the Reader (trial_log, holdout_guard import agent.*): only our registry is in scope here
MM_MODELS = sorted((BACKEND / "models" / "market_making").rglob("*.py"))
FILES = sorted(
    list((BACKEND / "crypto").rglob("*.py"))
    + [BACKEND / "research" / "registry.py", BACKEND / "research" / "__init__.py"]
    + MM_MODELS
)
ALLOWED_MODELS_SUBPACKAGE = "models.market_making"
FORBIDDEN_IMPORTS = (
    "agent",
    "services",
    "models",
    "execution",
    "reader",
    "ib_insync",
    "integrations",
    "binance",
    "ccxt",
    "hmac",
    "cryptography",
    "jwt",
    "alpaca",
)
WRITE_VERBS = {"post", "put", "patch", "delete"}
FORBIDDEN_STRINGS = re.compile(
    r"/order|newOrder|apiKey|api_key|secret|X-MBX-APIKEY|signature|listenKey|/account|/userDataStream", re.IGNORECASE
)


def test_there_are_files_to_scan():
    assert len(FILES) >= 15 and len(MM_MODELS) >= 6


def _absolute_imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module or ""


def test_no_forbidden_imports():
    bad = []
    for f in FILES:
        for n in _absolute_imports(ast.parse(f.read_text())):
            top = n.split(".")[0]
            if top == "models" and (n == ALLOWED_MODELS_SUBPACKAGE or n.startswith(ALLOWED_MODELS_SUBPACKAGE + ".")):
                continue  # the one allowed dependency: crypto/mm -> pure market-making maths
            if top in FORBIDDEN_IMPORTS:
                bad.append(f"{f.name}: {n}")
    assert not bad, bad


MM_ALLOWED_TOP = {
    "__future__",
    "math",
    "dataclasses",
    "typing",
    "numpy",
    "scipy",
    "collections",
    "itertools",
    "functools",
}
IO_CALLS = {"open", "print", "input", "exec", "eval", "__import__"}
IO_ATTRS = {
    "read_text",
    "write_text",
    "read_bytes",
    "write_bytes",
    "mkdir",
    "unlink",
    "system",
    "popen",
    "environ",
    "getenv",
    "savetxt",
    "loadtxt",
    "save",
    "load",
    "to_csv",
    "tofile",
    "fromfile",
}


def test_market_making_models_are_pure():
    """models/market_making: stdlib maths + numpy/scipy only, no I/O, no environment (C1 brief)."""
    bad = []
    for f in MM_MODELS:
        tree = ast.parse(f.read_text())
        bad += [f"{f.name}: import {n}" for n in _absolute_imports(tree) if n.split(".")[0] not in MM_ALLOWED_TOP]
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


def _docstring_nodes(tree):
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                ids.add(id(first.value))
    return ids


def test_no_http_write_verbs_and_no_order_account_or_key_strings():
    bad = []
    for f in FILES:
        tree = ast.parse(f.read_text())
        docs = _docstring_nodes(tree)  # docstrings may DESCRIBE the prohibition; code strings may not mention it
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_VERBS:
                bad.append(f"{f.name}:{node.lineno} .{node.func.attr}()")
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docs
                and FORBIDDEN_STRINGS.search(node.value)
            ):
                bad.append(f"{f.name}:{node.lineno} {node.value[:40]!r}")
    assert not bad, bad


def test_adapter_interface_has_no_trading_methods():
    from crypto.adapters.base import ExchangeAdapter

    names = {n.lower() for n in dir(ExchangeAdapter) if not n.startswith("_")}
    assert not [
        n
        for n in names
        if any(w in n for w in ("order", "trade_", "place", "cancel", "withdraw", "balance", "account", "sign"))
    ]


def test_crypto_reads_no_environment_secrets():
    env_reads = []
    for f in FILES:
        for node in ast.walk(ast.parse(f.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("getenv", "get")
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                v = node.args[0].value.upper()
                if any(w in v for w in ("KEY", "SECRET", "TOKEN", "PASSWORD")):
                    env_reads.append(f"{f.name}: {v}")
    assert not env_reads, env_reads


def test_generated_data_is_gitignored():
    text = (BACKEND.parent / ".gitignore").read_text()
    assert "backend/data/crypto/" in text
