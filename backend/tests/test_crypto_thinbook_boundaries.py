# flake8: noqa: E501
"""
Boundaries of the thin-book study (AST, not text), in the style of test_ceiling_boundaries.py / test_crypto_no_orders.py.

The eight maths/accounting modules of crypto/thinbook are PURE: standard-library maths, numpy, the market-making
maths and each other only; no I/O, no environment, no network. No module of the package reaches into the Elfo /
Reader / execution side or into `models` beyond `models.market_making`.
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PKG = BACKEND / "crypto" / "thinbook"
PURE_NAMES = ["rules", "panel", "fills", "replay", "carry", "stats", "analysis", "universe"]
PURE = [PKG / f"{n}.py" for n in PURE_NAMES]
ALL = sorted(PKG.glob("*.py"))

PURE_ALLOWED_TOP = {"__future__", "dataclasses", "typing", "math", "numpy"}
ALLOWED_MODELS = "models.market_making"
FORBIDDEN_TOP = {"agent", "services", "execution", "reader", "integrations", "ib_insync", "routes", "alerts",
                 "journal", "automation"}
IO_CALLS = {"open", "print", "input", "exec", "eval", "__import__", "compile"}
IO_NAMES = {"os", "pathlib", "httpx", "json", "requests", "urllib", "socket", "sys", "subprocess", "shutil",
            "websockets", "aiohttp", "sqlite3", "Path"}
IO_ATTRS = {"read_text", "write_text", "read_bytes", "write_bytes", "mkdir", "unlink", "system", "popen", "environ",
            "getenv", "savetxt", "loadtxt", "save", "load", "to_csv", "tofile", "fromfile", "urlopen", "post", "put", "patch"}


def _imports(tree):
    """(level, module, names) of every import statement, function-level ones included."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield 0, a.name, [None]
        elif isinstance(node, ast.ImportFrom):
            yield node.level, node.module or "", [a.name for a in node.names]


def _models_ok(module: str, names) -> bool:
    if module == "models":
        return all(n == "market_making" for n in names)
    return module == ALLOWED_MODELS or module.startswith(ALLOWED_MODELS + ".")


def test_there_are_files_to_scan():
    assert all(p.exists() for p in PURE), [p.name for p in PURE if not p.exists()]
    assert len(ALL) >= len(PURE) + 5


def test_pure_modules_import_only_the_allowed_world():
    bad = []
    for f in PURE:
        for level, module, names in _imports(ast.parse(f.read_text())):
            if level:  # relative: a sibling, which must itself be pure
                sibs = names if not module else [module.split(".")[0]]
                for s in sibs:
                    if s not in PURE_NAMES:
                        bad.append(f"{f.name}: relative import of non-pure sibling {s!r}")
                continue
            top = module.split(".")[0]
            if top in PURE_ALLOWED_TOP:
                continue
            if top == "models" and _models_ok(module, names):
                continue
            bad.append(f"{f.name}: import {module} {names}")
    assert not bad, bad


def test_pure_modules_do_no_io():
    bad = []
    for f in PURE:
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in IO_CALLS:
                bad.append(f"{f.name}:{node.lineno}: call {node.func.id}()")
            if isinstance(node, ast.Name) and node.id in IO_NAMES:
                bad.append(f"{f.name}:{node.lineno}: name {node.id}")
            if isinstance(node, ast.Attribute) and node.attr in IO_ATTRS:
                bad.append(f"{f.name}:{node.lineno}: attribute .{node.attr}")
    assert not bad, bad


def test_no_thinbook_module_reaches_the_forbidden_side():
    bad = []
    for f in ALL:
        for level, module, names in _imports(ast.parse(f.read_text())):
            if level:
                continue
            top = module.split(".")[0]
            if top in FORBIDDEN_TOP:
                bad.append(f"{f.name}: import {module}")
            if top == "models" and not _models_ok(module, names):
                bad.append(f"{f.name}: import {module} {names} (only models.market_making is allowed)")
    assert not bad, bad


def test_pure_modules_have_no_module_level_state_that_reads_the_world():
    """No call at module level other than dataclass/field/numpy-free constructors: a pure module does not do work on import."""
    bad = []
    for f in PURE:
        tree = ast.parse(f.read_text())
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                bad.append(f"{f.name}:{node.lineno}: module-level call")
    assert not bad, bad
