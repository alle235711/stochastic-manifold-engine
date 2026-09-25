"""
automation.reporter — read-only pre-registered experiment report.

Computes per-branch N, median forward returns, bounce rates, and benchmark
comparison. Emits a BIG "INSUFFICIENT N — NO CONCLUSION" banner when a
branch has fewer than 40 logged survivors (the stopping-rule threshold from
protocol.json).

This module NEVER writes to the database. It is pure reporting.

Usage:
    cd backend && ../venv/bin/python -m automation.reporter
    cd backend && ../venv/bin/python -m automation.reporter --json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

PAPER_DIR = Path.home() / "dislocation_paper"
DB_PATH = PAPER_DIR / "paper_trading.db"
PROTOCOL_PATH = PAPER_DIR / "protocol.json"

MIN_N_FOR_CONCLUSION = 40

HORIZONS = [
    ("10d",  "forward_return_10d"),
    ("21d",  "forward_return_21d"),
]

BRANCHES = [
    ("RELAXED", "branch_relaxed"),
    ("STRICT",  "branch_strict"),
]


# ── Stats helpers ────────────────────────────────────────────────────────────

def _stats(values: List[float]) -> Dict[str, Any]:
    if not values:
        return {"n": 0, "median": None, "mean": None, "bounce_rate": None,
                "q25": None, "q75": None}
    arr = np.array(values, dtype=float)
    return {
        "n": len(arr),
        "median": float(np.median(arr)),
        "mean":   float(np.mean(arr)),
        "bounce_rate": float(np.mean(arr > 0)),
        "q25": float(np.percentile(arr, 25)),
        "q75": float(np.percentile(arr, 75)),
    }


def _survivor_percentile(value: Optional[float], distribution: List[float]) -> Optional[float]:
    if value is None or not distribution:
        return None
    return float(np.mean(np.array(distribution) <= value)) * 100.0


# ── Per-branch report ────────────────────────────────────────────────────────

def _branch_report(
    conn: sqlite3.Connection,
    branch_name: str,
    branch_col: str,
) -> Dict[str, Any]:
    survivors = conn.execute(
        f"SELECT * FROM survivors WHERE {branch_col} = 1"
    ).fetchall()
    n_total = len(survivors)

    report: Dict[str, Any] = {
        "branch": branch_name,
        "n_total": n_total,
        "sufficient_n": n_total >= MIN_N_FOR_CONCLUSION,
    }

    survivor_dates = {r["log_date"] for r in survivors}

    bench_rows = []
    for d in survivor_dates:
        bench_rows += conn.execute(
            "SELECT * FROM benchmark WHERE survivor_date = ?", (d,)
        ).fetchall()

    for label, col in HORIZONS:
        surv_vals = [r[col] for r in survivors if r[col] is not None]
        bench_vals = [r[col] for r in bench_rows if r[col] is not None]

        s = _stats(surv_vals)
        b = _stats(bench_vals)

        report[label] = {
            "survivors": s,
            "benchmark": b,
            "survivor_median_percentile_vs_benchmark": (
                _survivor_percentile(s["median"], bench_vals)
            ),
            "median_beats_benchmark": (
                (s["median"] or 0) > (b["median"] or 0)
                if s["median"] is not None and b["median"] is not None
                else None
            ),
            "bounce_rate_beats_benchmark": (
                (s["bounce_rate"] or 0) > (b["bounce_rate"] or 0)
                if s["bounce_rate"] is not None and b["bounce_rate"] is not None
                else None
            ),
        }

    # Protocol success check — requires ALL four comparisons to pass.
    protocol_passed = None
    required_keys = [
        (label, "median_beats_benchmark")    for label, _ in HORIZONS
    ] + [
        (label, "bounce_rate_beats_benchmark") for label, _ in HORIZONS
    ]
    checks = [report[lbl][key] for lbl, key in required_keys]
    if all(c is not None for c in checks):
        protocol_passed = all(checks)
    report["protocol_success_criterion_met"] = protocol_passed

    return report


# ── Human-readable printer ───────────────────────────────────────────────────

def _fmt_pct(v: Optional[float], digits: int = 2) -> str:
    if v is None:
        return "(no data)"
    return f"{v:+.{digits}%}"


def _fmt_n(v: Optional[float]) -> str:
    if v is None:
        return "(no data)"
    return f"{int(v)}"


def print_report(data: Dict[str, Any]) -> None:
    W = 80
    print()
    print("=" * W)
    print("  DISLOCATION HUNTER — PRE-REGISTERED PAPER TRADING EXPERIMENT")
    print("=" * W)

    for br in data["branches"]:
        name  = br["branch"]
        n     = br["n_total"]
        print()
        print(f"{'─' * W}")
        print(f"  BRANCH: {name}   │   N = {n} / {MIN_N_FOR_CONCLUSION} required")
        print(f"{'─' * W}")

        if n < MIN_N_FOR_CONCLUSION:
            print()
            print("  " + "!" * 68)
            print(f"  !!! INSUFFICIENT N — NO CONCLUSION (have {n}, need {MIN_N_FOR_CONCLUSION})")
            print("  !!! Do NOT use these numbers to make trading decisions.")
            print("  !!! This is a MONITORING VIEW only — no inference about alpha.")
            print("  " + "!" * 68)
            print()

        for label, _ in HORIZONS:
            hz = br.get(label) or {}
            s  = hz.get("survivors") or {}
            b  = hz.get("benchmark") or {}
            pct = hz.get("survivor_median_percentile_vs_benchmark")
            med_beats = hz.get("median_beats_benchmark")
            br_beats  = hz.get("bounce_rate_beats_benchmark")

            s_n = s.get("n", 0)
            b_n = b.get("n", 0)

            print(f"\n  Horizon {label}  (outcomes: {s_n}/{n} survivors, {b_n} benchmark)")
            print(f"    Survivors   median = {_fmt_pct(s.get('median'))}   bounce_rate = "
                  f"{_fmt_pct(s.get('bounce_rate'), 1)}   [q25={_fmt_pct(s.get('q25'))}  q75={_fmt_pct(s.get('q75'))}]")
            print(f"    Benchmark   median = {_fmt_pct(b.get('median'))}   bounce_rate = "
                  f"{_fmt_pct(b.get('bounce_rate'), 1)}")
            if pct is not None:
                print(f"    Survivor median at {pct:.0f}th pct of benchmark distribution")
            beats_str = (
                f"median_beats={med_beats}  bounce_beats={br_beats}"
                if med_beats is not None else "(awaiting data)"
            )
            print(f"    Protocol check: {beats_str}")

        passed = br.get("protocol_success_criterion_met")
        if passed is not None:
            verdict = "PASSES" if passed else "FAILS"
            print(f"\n  Protocol success criterion: {verdict}")

    print()
    print("=" * W)
    print("  Stopping rule: N=40 per branch OR 12 months, whichever first")
    print("  Health check at N=20: TECHNICAL ONLY — non-decisional")
    frozen = (data.get("protocol") or {}).get("_meta", {}).get("frozen")
    if frozen is not None:
        print(f"  Protocol frozen: {frozen}")
    print("=" * W)
    print()


# ── Main ─────────────────────────────────────────────────────────────────────

def build_report(conn: sqlite3.Connection) -> Dict[str, Any]:
    protocol: Dict[str, Any] = {}
    if PROTOCOL_PATH.exists():
        try:
            protocol = json.loads(PROTOCOL_PATH.read_text())
        except Exception:
            pass

    return {
        "protocol": protocol,
        "branches": [
            _branch_report(conn, name, col)
            for name, col in BRANCHES
        ],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m automation.reporter")
    parser.add_argument("--json", action="store_true", help="Print raw JSON instead of human report")
    args = parser.parse_args(argv)

    if not DB_PATH.exists():
        print(
            f"No database found at {DB_PATH}.\n"
            "No survivors have been logged yet — run the auto-screener first.",
            file=sys.stderr,
        )
        return 1

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        data = build_report(conn)
    finally:
        conn.close()

    if args.json:
        print(json.dumps(data, indent=2, default=str))
    else:
        print_report(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
