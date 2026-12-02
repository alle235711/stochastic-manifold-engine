"""Governance of research.datakit.hyperliquid_archive: single reader, no forbidden imports, no new offender of the
single-reader rule."""

import ast
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PKG = BACKEND / "research" / "datakit" / "hyperliquid_archive"
READ = re.compile(
    r"read_parquet|read_table|ParquetFile|ParquetDataset|pyarrow\.dataset|pq\.read_pandas"
)  # the pattern of tests/test_datakit.py
# the nine offenders of the single-reader test BEFORE this package (docs/research/track_b_hl_01/AUDIT.md §1.5: 7 older +
# 2 of crypto/hlb)
BASELINE = {
    "crypto/annreact/data.py",
    "crypto/annreact/study.py",
    "crypto/delistreact/kraken_io.py",
    "crypto/forcedflow/export_ffkraken.py",
    "crypto/forcedflow/kraken.py",
    "crypto/forcedflow/study.py",
    "research/direction_next/hl_data.py",
    "crypto/hlb/loader.py",
    "crypto/hlb/__main__.py",
}
FORBIDDEN_TOP = {
    "agent",
    "services",
    "models",
    "execution",
    "reader",
    "ib_insync",
    "integrations",
    "alpaca",
    "ccxt",
    "binance",
}
ALLOWED_PROJECT_IMPORTS = {"crypto.holdout", "crypto.bulk", "research.datakit", "research.datakit.hyperliquid_archive"}


def offenders_of_the_repo():
    out = []
    thinbook = Path("crypto/thinbook")
    for p in BACKEND.rglob("*.py"):
        rel = p.relative_to(BACKEND)
        if rel.parts[0] in ("tests", "venv", ".venv") or rel == Path("research/datakit/loader.py"):
            continue
        if thinbook in rel.parents:
            continue
        if READ.search(p.read_text(encoding="utf-8", errors="ignore")):
            out.append(str(rel))
    return out


def test_no_module_of_the_package_reads_a_parquet():
    bad = [f.name for f in PKG.glob("*.py") if READ.search(f.read_text())]
    assert bad == [], "reads of derived parquet must go through research.datakit.loader"


def test_the_package_adds_no_offender_to_the_single_reader_rule_and_the_rule_itself_is_untouched():
    off = set(offenders_of_the_repo())
    assert not [o for o in off if o.startswith("research/datakit/hyperliquid_archive")]
    assert off <= BASELINE, f"new offenders: {sorted(off - BASELINE)}"
    # the canonical reader is the only file that may name parquet readers inside research/datakit
    inside = [
        str(p.relative_to(BACKEND))
        for p in (BACKEND / "research" / "datakit").rglob("*.py")
        if READ.search(p.read_text())
    ]
    assert inside == ["research/datakit/loader.py"]
    # no whitelist / exception was added to the existing single-reader test for this package
    text = (BACKEND / "tests" / "test_datakit.py").read_text()
    assert "hyperliquid_archive" not in text and "hl_mark_bracket" not in text


def test_the_canonical_loader_exposes_the_guarded_readers():
    from research.datakit import loader

    assert callable(loader.load_hl_archive) and callable(loader.load_registered_table)
    src = (BACKEND / "research" / "datakit" / "loader.py").read_text()
    assert "guard.assert_pre_validation_timestamp" in src


def test_imports_are_stdlib_numpy_pandas_httpx_and_two_project_modules():
    bad = []
    for f in PKG.glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            names = (
                [a.name for a in n.names]
                if isinstance(n, ast.Import)
                else [("." * n.level) + (n.module or "")] if isinstance(n, ast.ImportFrom) else []
            )
            for name in names:
                top = name.lstrip(".").split(".")[0]
                if top in FORBIDDEN_TOP:
                    bad.append(f"{f.name}: {name}")
                if (
                    not name.startswith(".")
                    and top in {"crypto", "research"}
                    and not any(name == a or name.startswith(a + ".") for a in ALLOWED_PROJECT_IMPORTS)
                ):
                    bad.append(f"{f.name}: {name}")
    assert bad == []


def test_environment_variables_only_move_folders():
    names = {
        n.value
        for f in PKG.glob("*.py")
        for n in ast.walk(ast.parse(f.read_text()))
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and re.fullmatch(r"[A-Z][A-Z0-9_]{6,}", n.value)
        and "_" in n.value
    }
    assert {v for v in names if v.startswith(("HL_", "HOLDOUT", "ALLOW", "GUARD"))} == {
        "HL_ARCHIVE_ROOT"
    }  # a folder, never a limit
    assert "HL_ARCHIVE_ROOT" not in (PKG / "guard.py").read_text()
