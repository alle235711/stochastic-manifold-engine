"""crypto.forcedflow boundaries (AST): public data only, no thinbook import, pure modules do no I/O."""

import ast
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "crypto" / "forcedflow"
PURE = ("rules.py", "events.py", "stats.py", "execution.py", "portfolio.py", "parsers_binance.py", "parsers_kraken.py")
PURE_ALLOWED_TOP = {"__future__", "dataclasses", "typing", "math", "numpy", "pandas", "scipy", "io", "zipfile", "csv",
                    "json", "datetime", "collections", "crypto"}
IO_NAMES = {"open", "urlopen"}


def _imports(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                yield a.name, 0
        elif isinstance(n, ast.ImportFrom):
            yield (n.module or ""), n.level


def test_package_files_exist():
    names = {p.name for p in PKG.glob("*.py")}
    assert set(PURE) <= names and {"study.py", "binance.py", "kraken.py", "__main__.py"} <= names


def test_no_thinbook_or_forbidden_imports_anywhere():
    bad = []
    for f in PKG.glob("*.py"):
        for mod, lvl in _imports(ast.parse(f.read_text())):
            if lvl:
                continue
            top = mod.split(".")[0]
            if mod.startswith("crypto.thinbook") or top in {"agent", "services", "execution", "reader", "models",
                                                            "ib_insync", "integrations", "ccxt", "binance"}:
                bad.append(f"{f.name}: {mod}")
    assert not bad, bad


def test_pure_modules_import_only_maths_and_do_no_io():
    bad = []
    for name in PURE:
        tree = ast.parse((PKG / name).read_text())
        for mod, lvl in _imports(tree):
            if lvl:
                continue
            top = mod.split(".")[0]
            if top not in PURE_ALLOWED_TOP:
                bad.append(f"{name}: import {mod}")
            if top == "crypto" and mod not in ("crypto", "crypto.holdout", "crypto.bulk"):  # `from crypto import holdout`
                bad.append(f"{name}: import {mod}")
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in IO_NAMES:
                bad.append(f"{name}: call {n.func.id}")
            if isinstance(n, ast.Attribute) and n.attr in {"read_text", "write_text", "read_bytes", "write_bytes", "to_parquet",
                                                           "read_parquet", "to_csv", "read_csv", "get", "post"}:
                if n.attr == "get" or (n.attr == "read_csv" and name.startswith("parsers_")):
                    continue  # dict.get; pandas.read_csv on in-memory zip bytes (io.BytesIO) in the pure parsers
                bad.append(f"{name}: .{n.attr}")
    assert not bad, bad
