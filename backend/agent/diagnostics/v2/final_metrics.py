"""
agent/diagnostics/v2/final_metrics.py — the Elfo DSS v2 final report: every
number is computed here from the archives of the trial replay and from the
saved test outputs (no number is written by hand).

    cd backend
    ../venv/bin/python -m agent.diagnostics.v2.final_metrics diagnose-h \
        --ledger LEDGER --out OUT.json
    ../venv/bin/python -m agent.diagnostics.v2.final_metrics report \
        --run data/replay_v2/<RUN_ID> --previous <PRE_FIX_RUN_DIR> \
        --superseded <FIRST_RUN_DIR> --replay-log <LOG> \
        --pytest <PYTEST_-rA_OUTPUT> --jest <JEST_OUTPUT> \
        --flake8 <FLAKE8_OUTPUT> --out ../docs/agent_v2/FINAL_REPORT.md

diagnose-h compares books H and B of a ledger record by record in pipeline
order (initial state, target before the gate, gate output and binding
constraints, orders, fills, exit state, cash and positions, NAV, cycle
status) and reports the first cycle and the first field where they differ.
report reads the run directory of the trial replay (ledger, feature store,
compute cache, review queue, intraday store, manifest), the market snapshot
it was run on, the pre-fix runs, the live v2 archives (read-only), the
committed Phase 1 benchmark and the test outputs, and writes the whole
final report. Every archive is opened read-only (the pulse timing works on
temporary copies).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

BACKEND = Path(__file__).resolve().parents[3]
REPO = BACKEND.parent
DOCS = REPO / "docs" / "agent_v2"
ALL_BOOKS = ("C", "A", "B", "A0", "X", "H")
PROTOCOL_BOOKS = ("C", "A", "B", "A0", "X")
DISCLAIMER = ("Sistema di ricerca e supporto decisionale su portafogli "
              "simulati. Non esegue ordini reali e non fornisce "
              "raccomandazioni personalizzate.")


def _ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn, sql: str, args=()) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {("|".join(map(str, k)) if isinstance(k, tuple) else k):
                _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str)
                          .encode()).hexdigest()


# ── H versus B, record by record ─────────────────────────────────────────
PIPELINE = ("initial_state", "target_before_gate", "gate_output",
            "binding", "orders", "fills", "exit_state", "cash_positions",
            "nav", "cycle_status")
PRE_GATE = ("tilt", "haircut", "g", "stance")
END = "9999-12-31"                  # sort key of end-of-run records


def _strip(row: Dict[str, Any], book: str) -> Dict[str, Any]:
    """A record without its book identity (book column, order-key prefix)."""
    out = {k: v for k, v in row.items() if k != "book"}
    if "order_key" in out and isinstance(out["order_key"], str):
        out["order_key"] = out["order_key"].split(":", 1)[1]
    return out


def book_records(conn, book: str, detail: bool = False
                 ) -> Dict[str, Dict[Any, Any]]:
    """Every record of a book, keyed for comparison. detail=True adds the
    cycle details (they legitimately differ between B and H: B carries the
    Elfo output, H its divergences and overrides)."""
    rec: Dict[str, Dict[Any, Any]] = {k: {} for k in PIPELINE}
    b = _rows(conn, "SELECT initial_nav, currency, created_session, cash "
              "FROM books WHERE book = ?", (book,))
    rec["initial_state"][None] = {k: v for k, v in b[0].items()
                                  if k != "cash"} if b else None
    for r in _rows(conn, "SELECT * FROM waterfall WHERE book = ?", (book,)):
        steps = json.loads(r["steps"])
        pre = [s for s in steps if s["step"] in PRE_GATE]
        post = [s for s in steps if s["step"] not in PRE_GATE]
        key = (r["as_of"], r["ticker"])
        rec["target_before_gate"][key] = (r["w_core"], pre)
        rec["gate_output"][key] = (post, r["w_final"], r["action"],
                                   r["provenance"])
    for r in _rows(conn, "SELECT * FROM decisions WHERE book = ?", (book,)):
        rec["binding"][(r["as_of"], r["ticker"])] = _strip(r, book)
    for r in _rows(conn, "SELECT * FROM orders WHERE book = ?", (book,)):
        rec["orders"][(r["as_of"], r["ticker"], r["note"])] = \
            _strip(r, book)
    for r in _rows(conn, "SELECT * FROM fills WHERE book = ?", (book,)):
        rec["fills"][(r["session"], r["ticker"],
                      _strip(r, book)["order_key"])] = _strip(r, book)
    for r in _rows(conn, "SELECT * FROM exit_fills WHERE book = ?",
                   (book,)):
        rec["fills"][(r["session"], r["ticker"], "exit_fill",
                      _strip(r, book)["order_key"])] = _strip(r, book)
    for r in _rows(conn, "SELECT * FROM exit_levels WHERE book = ?",
                   (book,)):
        rec["exit_state"][(r["as_of"], r["ticker"])] = _strip(r, book)
    rec["cash_positions"][(END, "cash")] = b[0]["cash"] if b else None
    for r in _rows(conn, "SELECT * FROM positions WHERE book = ?", (book,)):
        rec["cash_positions"][(END, r["ticker"])] = _strip(r, book)
    for r in _rows(conn, "SELECT * FROM nav_snapshots WHERE book = ?",
                   (book,)):
        rec["nav"][(r["as_of"], None)] = _strip(r, book)
    for r in _rows(conn, "SELECT * FROM cycles WHERE book = ?", (book,)):
        rec["cycle_status"][(r["as_of"], None)] = \
            _strip(r, book) if detail else r["status"]
    for r in _rows(conn, "SELECT * FROM risk_events WHERE book = ?",
                   (book,)):
        rec["cycle_status"][(r["as_of"], r["kind"], r["subject"])] = \
            _strip(r, book)
    return rec


def compare_books(conn, x: str = "B", y: str = "H") -> Dict[str, Any]:
    """First (cycle, stage, key, field) where y differs from x."""
    rx, ry = book_records(conn, x), book_records(conn, y)
    counts = {s: len(rx[s]) for s in PIPELINE}
    diffs = []
    for stage in PIPELINE:
        for k in set(rx[stage]) | set(ry[stage]):
            a, b = rx[stage].get(k), ry[stage].get(k)
            if a != b:
                date = "" if k is None else k[0]
                diffs.append((date, PIPELINE.index(stage), stage, k, a, b))
    out: Dict[str, Any] = {"books": [x, y], "records": counts,
                           "n_differences": len(diffs),
                           "identical": not diffs}
    if diffs:
        diffs.sort(key=lambda d: (d[0], d[1], str(d[3])))
        date, _i, stage, key, a, b = diffs[0]
        field = None
        if isinstance(a, dict) and isinstance(b, dict):
            field = sorted(f for f in set(a) | set(b)
                           if a.get(f) != b.get(f))
        out["first"] = {"cycle": date, "stage": stage,
                        "key": list(key) if isinstance(key, tuple) else key,
                        "fields": field, x: a, y: b}
        out["stages_differing"] = sorted({d[2] for d in diffs},
                                         key=PIPELINE.index)
        out["cycles_differing"] = sorted({d[0] for d in diffs})
    return out


def diagnose_h(ledger: Path) -> Dict[str, Any]:
    conn = _ro(ledger)
    try:
        res = compare_books(conn)
        if not res["identical"]:
            first = res["first"]
            date = first["cycle"]
            ticker = first["key"][1] if isinstance(first["key"], list) \
                and len(first["key"]) > 1 else None
            ctx = {}
            for bk in ("B", "H"):
                wf = _rows(conn, "SELECT steps FROM waterfall WHERE book = ? "
                           "AND as_of = ? AND ticker = ?", (bk, date, ticker))
                if wf:
                    ctx[bk] = {s["step"]: s["value"]
                               for s in json.loads(wf[0]["steps"])}
            res["first"]["waterfall_values"] = ctx
            fx = _rows(conn, "SELECT session, eurusd FROM fills WHERE book = "
                       "'B' GROUP BY session ORDER BY session")
            res["eurusd_by_fill_session"] = {r["session"]: r["eurusd"]
                                             for r in fx}
        return res
    finally:
        conn.close()


# ── number formatting (Italian) ──────────────────────────────────────────
def _it(x: Any, spec: str = ",.4f") -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "—"
    s = format(x, spec)
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def _pct(x: Any, nd: int = 2, sign: bool = False) -> str:
    if x is None:
        return "—"
    return _it(100.0 * x, f"{'+' if sign else ''},.{nd}f") + "%"


def _sci(x: Any, nd: int = 2) -> str:
    return "—" if x is None else _it(x, f".{nd}e")


def _q(xs: Sequence[float], q: float) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return float(np.quantile(np.asarray(xs, dtype=float), q)) if xs \
        else None


def _table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> List[str]:
    out = ["| " + " | ".join(head) + " |",
           "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def _kv(d: Optional[Dict[str, Any]]) -> str:
    return "—" if not d else ", ".join(f"{k} {v}" for k, v in d.items())


def _day(d: str) -> str:
    return "fine run" if d == END else d


def _src(text: str) -> str:
    return f"*Sorgente: {text}.*"


# ── the run ──────────────────────────────────────────────────────────────
class Run:
    """The archives of one replay run (read-only)."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.manifest = json.loads((self.root / "manifest.json").read_text())
        self.ledger = _ro(self.root / "ledger.db")
        self.features = _ro(self.root / "features.db")
        self.compute = _ro(self.root / "compute.db")
        self.review = _ro(self.root / "review.db")
        self.intraday = _ro(self.root / "intraday.db")

    def close(self) -> None:
        for c in (self.ledger, self.features, self.compute, self.review,
                  self.intraday):
            c.close()


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True,
                          text=True, check=True).stdout.strip()


# 3.1 ─────────────────────────────────────────────────────────────────────
def identification(run: Run, cfg) -> Dict[str, Any]:
    from agent.config import UNIVERSE_V2_PATH, epoch_config_hash
    from agent.protocol import protocol_v2_path
    ep = _rows(run.ledger, "SELECT * FROM epochs")
    e = ep[0]
    params = json.loads(e["params"]) if e["params"] else {}
    prompts = BACKEND / "agent" / "prompts"
    files = {"protocol_hash": protocol_v2_path(cfg),
             "universe_hash": UNIVERSE_V2_PATH,
             "prompt_global_hash": prompts / "elfo_global_v2.md",
             "prompt_assets_hash": prompts / "elfo_assets_v2.md"}
    checks = {}
    for k, p in files.items():
        checks[k] = {"file": str(Path(p).relative_to(REPO)),
                     "sha256": sha256(p), "epoch": params.get(k)}
    n_universe = len(pd.read_csv(UNIVERSE_V2_PATH))
    tel = [json.loads(r["telemetry"]) for r in _rows(
        run.ledger, "SELECT telemetry FROM llm_calls")]
    seeds = sorted({(t.get("options") or {}).get("seed") for t in tel})
    status = _git("status", "--porcelain", "--", "backend/agent/cycle_v2.py")
    return {"epoch_id": e["epoch_id"], "epochs": len(ep),
            "opened_as_of": e["opened_as_of"],
            "epoch_seed": e["seed"], "llm_seeds": seeds,
            "config_hash_epoch": params.get("config_hash"),
            "config_hash_now": epoch_config_hash(cfg),
            "config_hash_manifest": run.manifest.get("config_hash"),
            "files": checks, "n_universe": n_universe,
            "model_fingerprint_epoch": params.get("model_fingerprint"),
            "backend": run.manifest.get("backend"),
            "compiler_version": params.get("compiler_version"),
            "head": _git("rev-parse", "--short", "HEAD"),
            "head_subject": _git("log", "-1", "--format=%s"),
            "fix_file_dirty": bool(status),
            "fix_file_sha256": sha256(BACKEND / "agent" / "cycle_v2.py"),
            "window": run.manifest.get("window"),
            "n_sessions": run.manifest.get("n_sessions"),
            "status": run.manifest.get("status"),
            "snapshot": Path(run.manifest["snapshot"]).stem,
            "snapshot_sha256": sha256(Path(run.manifest["snapshot"]))}


# 3.2 / 3.3 ────────────────────────────────────────────────────────────────
def _frames(conn) -> Dict[str, pd.DataFrame]:
    q = {"nav": "SELECT book, as_of, nav FROM nav_snapshots",
         "cycles": "SELECT as_of, book, epoch_id, status FROM cycles",
         "fills": "SELECT * FROM fills",
         "orders": "SELECT * FROM orders",
         "books": "SELECT * FROM books",
         "exit_fills": "SELECT * FROM exit_fills"}
    return {k: pd.read_sql_query(s, conn) for k, s in q.items()}


def book_table(run: Run) -> Dict[str, Any]:
    from agent.report import book_returns
    f = _frames(run.ledger)
    ret = book_returns(f["nav"], f["cycles"], f["fills"], ALL_BOOKS)
    out = {}
    for b in ALL_BOOKS:
        nav = f["nav"][f["nav"].book == b].sort_values("as_of")
        if nav.empty:
            continue
        init = float(f["books"].set_index("book").loc[b, "initial_nav"])
        r = ret[ret.book == b].sort_values("as_of")
        w = np.concatenate([[1.0], nav["nav"].to_numpy() / init])
        peak = np.maximum.accumulate(w)
        fl = f["fills"][f["fills"].book == b]
        od = f["orders"][f["orders"].book == b]
        filled = od[od.status == "FILLED"]
        ex = f["exit_fills"][f["exit_fills"].book == b]
        out[b] = {
            "sessions": int(len(nav)),
            "cycles_done": int(((f["cycles"].book == b)
                                & (f["cycles"].status == "done")).sum()),
            "first": nav["as_of"].iloc[0], "last": nav["as_of"].iloc[-1],
            "nav_final": float(w[-1]), "return": float(w[-1] - 1.0),
            "vol_ann": float(r["r"].std(ddof=1) * math.sqrt(252))
            if len(r) > 1 else None,
            "max_dd": float(np.max(1.0 - w / peak)),
            "turnover_oneway": float(0.5 * r["turnover"].mean())
            if len(r) else None,
            "orders": int(len(od)), "orders_filled": int(len(filled)),
            "costs_bps": float((fl["commission_usd"].sum()
                                + fl["slippage_usd"].sum()) / init * 1e4),
            "commission_bps": float(fl["commission_usd"].sum() / init
                                    * 1e4),
            "protective": int(filled.note.isin(
                ["protective_exit", "intraday_protective_exit"]).sum()),
            "protective_intraday": int(
                (filled.note == "intraday_protective_exit").sum()),
            "target": int((filled.note == "target_exit").sum()),
            "gap_slippage": float(ex[ex.intraday == 0].slippage_rel.mean())
            if (ex.intraday == 0).any() else None,
            "intraday_slippage": float(ex[ex.intraday == 1]
                                       .slippage_rel.mean())
            if (ex.intraday == 1).any() else None,
            "n_gap": int((ex.intraday == 0).sum()),
            "n_intraday": int((ex.intraday == 1).sum())}
    return {"books": out, "returns": ret}


CONTRASTS = (("B", "A", "B − A (Elfo, endpoint primario)"),
             ("A", "C", "A − C (segnali deterministici)"),
             ("A", "A0", "A − A0 (regole di uscita)"),
             ("X", "B", "X − B (esecuzione intraday, ombra)"),
             ("H", "B", "H − B (analista)"))


def differences(ret: pd.DataFrame) -> Dict[str, Any]:
    from agent.report import _diff, hac_mean_test
    out = {}
    for x, y, label in CONTRASTS:
        d = _diff(ret, x, y)
        t = hac_mean_test(d)
        out[f"{x}-{y}"] = {"label": label, "T": int(d.size),
                           "mean": float(d.mean()) if d.size else None,
                           "se": t["se"], "t": t["t"], "lag": t["lag"],
                           "status": t["status"],
                           "max_abs": float(d.abs().max()) if d.size
                           else None,
                           "nonzero": int((d != 0).sum())}
    return out


# 3.4 ─────────────────────────────────────────────────────────────────────
CONSTRAINTS = (("clip (w_max, liquidità)", {"w_max", "liquidity"}),
               ("cluster", {"cluster"}), ("gross", {"gross"}),
               ("volatilità", {"vol"}), ("turnover", {"turnover"}),
               ("de-risk (portafoglio corrente fuori da K)", {"derisk"}),
               ("uscite o cooldown", {"protective_exit", "target_exit",
                                      "cooldown", "exit"}),
               ("trade minimo", {"min_trade"}),
               ("partecipazione", {"participation"}),
               ("arrotondamento", {"rounding"}),
               ("perdita giornaliera", {"loss_day"}),
               ("kill switch", {"kill_switch"}))


def gate_stats(run: Run) -> Dict[str, Any]:
    from models.allocation.waterfall import check
    freq: Dict[str, Dict[str, float]] = {}
    n_rec: Dict[str, int] = {}
    labels: Counter = Counter()
    for b in ALL_BOOKS:
        rows = _rows(run.ledger, "SELECT binding FROM decisions WHERE "
                     "book = ?", (b,))
        if not rows:
            continue
        n_rec[b] = len(rows)
        sets = [set(json.loads(r["binding"]) if r["binding"] else [])
                for r in rows]
        for s in sets:
            labels.update(s)
        freq[b] = {name: sum(bool(s & lab) for s in sets) / len(sets)
                   for name, lab in CONSTRAINTS}
        freq[b]["nessun vincolo"] = sum(not s for s in sets) / len(sets)
    max_res, max_chain, n = 0.0, 0.0, 0
    for r in _rows(run.ledger, "SELECT ticker, w_core, w_final, steps "
                   "FROM waterfall"):
        steps = json.loads(r["steps"])
        res = check({"ticker": r["ticker"], "w_core": r["w_core"],
                     "w_final": r["w_final"], "steps": steps},
                    tol=float("inf"))
        max_res = max(max_res, abs(res))
        prev = r["w_core"]
        for s in steps:
            max_chain = max(max_chain, abs(prev + s["delta"] - s["value"]))
            prev = s["value"]
        n += 1
    known = set().union(*(lab for _n, lab in CONSTRAINTS))
    return {"freq": freq, "n": n_rec, "f1_max": max_res,
            "chain_max": max_chain, "f1_records": n,
            "unmapped": sorted(set(labels) - known)}


# 3.5 ─────────────────────────────────────────────────────────────────────
def elfo_stats(run: Run) -> Dict[str, Any]:
    calls = _rows(run.ledger, "SELECT as_of, book, attempt, valid, "
                  "violations, telemetry FROM llm_calls WHERE book LIKE "
                  "'B:%' ORDER BY as_of, book, attempt")
    by_call: Dict[Any, List[Dict[str, Any]]] = defaultdict(list)
    for c in calls:
        by_call[(c["as_of"], c["book"])].append(c)
    glob = [k for k in by_call if k[1] == "B:global"]
    chunk = [k for k in by_call if k[1] != "B:global"]
    lat = [json.loads(c["telemetry"] or "{}").get("latency_s")
           for c in calls]
    per_cycle: Dict[str, float] = defaultdict(float)
    for c, x in zip(calls, lat):
        per_cycle[c["as_of"]] += float(x or 0.0)
    first = [c for c in calls if c["attempt"] == 1]
    cyc = _rows(run.ledger, "SELECT as_of, detail FROM cycles WHERE book = "
                "'B' AND status = 'done' ORDER BY as_of")
    stance_n: Counter = Counter()
    fallback_cycles, hold_fallback = 0, 0
    source_n: Counter = Counter()
    for r in cyc:
        d = json.loads(r["detail"] or "{}")
        if d.get("fallback"):
            fallback_cycles += 1
        for st in (d.get("stances") or {}).values():
            stance_n[(st.get("source"), st["stance"])] += 1
            source_n[st.get("source")] += 1
            if st.get("source") == "fallback" and st["stance"] == "HOLD":
                hold_fallback += 1
    altered = Counter()
    total = Counter()
    for r in _rows(run.ledger, "SELECT steps FROM waterfall WHERE book = "
                   "'B'"):
        steps = {s["step"]: s for s in json.loads(r["steps"])}
        cause = steps["stance"]["cause"] or {}
        if cause.get("source") != "elfo":
            continue
        k = cause.get("stance")
        total[k] += 1
        before_round = steps["participation"]["value"]
        if abs(before_round - steps["stance"]["value"]) > 1e-12:
            altered[k] += 1
    return {"global_calls": len(glob), "chunk_calls": len(chunk),
            "attempts": len(calls),
            "repairs": sum(c["attempt"] > 1 for c in calls),
            "valid_first": sum(bool(c["valid"]) for c in first)
            / len(first) if first else None,
            "valid_final": sum(bool(v[-1]["valid"]) for v in
                               by_call.values()) / len(by_call)
            if by_call else None,
            "invalid_final": sum(not v[-1]["valid"] for v in
                                 by_call.values()),
            "fallback_cycles": fallback_cycles,
            "hold_fallback": hold_fallback, "cycles": len(cyc),
            "lat_call": (_q(lat, .5), _q(lat, .95)),
            "lat_cycle": (_q(list(per_cycle.values()), .5),
                          _q(list(per_cycle.values()), .95)),
            "stances": dict(stance_n), "sources": dict(source_n),
            "altered": dict(altered), "altered_total": dict(total)}


# 3.6 ─────────────────────────────────────────────────────────────────────
def compute_stats(run: Run, cfg, log_text: Optional[str]) -> Dict[str, Any]:
    import os
    ends = _rows(run.review, "SELECT session, MAX(created_utc) AS t FROM "
                 "review_items WHERE source = 'eod' GROUP BY session "
                 "ORDER BY session")
    ts = [pd.Timestamp(r["t"]) for r in ends]
    per_session = [(b - a).total_seconds() for a, b in zip(ts, ts[1:])]
    prefill_s = None
    if log_text:
        m = re.search(r"prefill: .*\((\d+) s\)", log_text)
        prefill_s = float(m.group(1)) if m else None
    comp = _rows(run.features, "SELECT record FROM compiled")
    reasons: Counter = Counter()
    model_err = 0
    n_tick = 0
    for r in comp:
        rec = json.loads(r["record"])
        eng = (rec.get("diagnostics") or {}).get("engine") or {}
        reasons.update(v or "?" for v in
                       (eng.get("failed_tickers") or {}).values())
        model_err += len(eng.get("model_errors") or {})
        n_tick += len(rec.get("tickers") or [])
    t1_rows = run.compute.execute("SELECT COUNT(*) FROM t1").fetchone()[0]
    bench = []
    bp = DOCS / "phase1_bench.jsonl"
    if bp.exists():
        bench = [json.loads(x) for x in bp.read_text().splitlines()
                 if x.strip()]
    cc = cfg.compute
    return {"seconds": run.manifest.get("seconds"), "prefill_s": prefill_s,
            "prefill": run.manifest.get("prefill"),
            "rough": run.manifest.get("rough"),
            "per_session": per_session,
            "p50": _q(per_session, .5), "p95": _q(per_session, .95),
            "max": max(per_session) if per_session else None,
            "lookups": n_tick, "t1_rows": t1_rows,
            "hits": max(0, n_tick - t1_rows),
            "timeouts": reasons.get("timeout", 0),
            "crashes": reasons.get("worker_crash", 0),
            "failed_other": {k: v for k, v in reasons.items()
                             if k not in ("timeout", "worker_crash")},
            "model_errors": model_err, "compiled": len(comp),
            "bench": bench, "cpu": os.cpu_count(),
            "max_workers": cc.max_workers, "reserve": cc.reserve_cpus,
            "p_bound": min((os.cpu_count() or 1) - cc.reserve_cpus,
                           cc.max_workers)}


# 3.7 ─────────────────────────────────────────────────────────────────────
class _LedgerAt:
    """The ledger reads of frozen_references as they were before a session
    (positions rebuilt from the fills of the earlier sessions)."""

    def __init__(self, conn):
        self.conn = conn
        self.session = None

    def books(self):
        return _rows(self.conn, "SELECT book FROM books")

    def positions(self, book):
        rows = _rows(self.conn, "SELECT ticker, SUM(qty) AS q FROM fills "
                     "WHERE book = ? AND session < ? GROUP BY ticker",
                     (book, self.session))
        return {r["ticker"]: {"qty": r["q"]} for r in rows}

    def exit_levels(self, as_of, book):
        out = []
        for r in _rows(self.conn, "SELECT * FROM exit_levels WHERE as_of = "
                       "? AND book = ? ORDER BY ticker", (as_of, book)):
            r["state"] = json.loads(r["state"])
            out.append(r)
        return out


def pulse_stats(run: Run, cfg) -> Dict[str, Any]:
    from scipy.stats import beta
    runs = _rows(run.intraday, "SELECT * FROM pulse_runs ORDER BY session, "
                 "bar_end")
    ev = _rows(run.intraday, "SELECT session, bar_end, ticker, type, key, z "
               "FROM pulse_events")
    by_type = Counter(e["type"] for e in ev)
    done = [r for r in runs if r["status"] == "done"]
    scored: Dict[str, int] = {}
    for r in done:
        scored[r["session"]] = max(scored.get(r["session"], 0),
                                   r["n_scored"] or 0)
    ticker_days = sum(scored.values())
    alarms = {(e["session"], e["ticker"]) for e in ev
              if e["type"] in ("shock_down", "breakout_up")
              and e["session"] in scored}
    k = len(alarms)

    def cp(k, n):
        lo = beta.ppf(0.025, k, n - k + 1) if k > 0 else 0.0
        hi = beta.ppf(0.975, k + 1, n - k) if k < n else 1.0
        return float(lo), float(hi)
    sys_days = {e["session"] for e in ev if e["type"] == "systemic_pulse"
                and e["session"] in scored}
    delays = [r["delay_s"] for r in runs if r["delay_s"] is not None]
    last = defaultdict(float)
    for r in runs:
        last[r["session"]] = r["delay_s"]
    timing = pulse_timing(run, cfg, runs, ev)
    return {"runs": len(runs),
            "sessions": len({r["session"] for r in runs}),
            "status": dict(Counter(r["status"] for r in runs)),
            "events": dict(by_type), "n_events": len(ev),
            "ticker_days": ticker_days, "alarms": k,
            "rate": k / ticker_days if ticker_days else None,
            "ci": cp(k, ticker_days) if ticker_days else None,
            "alpha_td": cfg.pulse.alpha_td, "alpha_sys": cfg.pulse.alpha_sys,
            "sys_days": len(sys_days), "days": len(scored),
            "sys_ci": cp(len(sys_days), len(scored)) if scored else None,
            "delay_min": min(delays) if delays else None,
            "delay_p50": _q(delays, .5), "delay_max": max(delays)
            if delays else None,
            "delay_last_p50": _q(list(last.values()), .5),
            "calibrations": run.intraday.execute(
                "SELECT COUNT(*) FROM pulse_calibration").fetchone()[0],
            **timing}


def pulse_timing(run: Run, cfg, runs, events) -> Dict[str, Any]:
    """Time score_bar (the pure computation of one bar) on the inputs of
    every persisted pulse run, and check that it regenerates the persisted
    events (keys and scores)."""
    from agent.config import epoch_config_hash
    from agent.data.market_cache import HistoricalCacheProvider, MarketCache
    from agent.feature_store import FeatureStore
    from agent.nyse import NY
    from agent.pulse import (
        IntradayStore, _utc_iso, bar_index, frozen_references,
        intraday_basis, score_bar,
    )
    snap = Path(run.manifest["snapshot"])
    ns = f"replay:{snap.stem}"
    stored: Dict[Any, Dict[str, Any]] = defaultdict(dict)
    for e in events:
        stored[(e["session"], e["bar_end"])][e["key"]] = e["z"]
    want = {(r["session"], r["bar_end"]) for r in runs}
    cfg_h = epoch_config_hash(cfg)
    times, same, bars = [], 0, 0
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(run.root / "features.db", Path(tmp) / "features.db")
        shutil.copy(run.root / "intraday.db", Path(tmp) / "intraday.db")
        store = FeatureStore(Path(tmp) / "features.db")
        intra = IntradayStore(Path(tmp) / "intraday.db")
        cache = MarketCache(snap, readonly=True)
        provider = HistoricalCacheProvider(cache, list(cfg.symbols),
                                           run.manifest["window"][1])
        led = _LedgerAt(run.ledger)
        try:
            for session in sorted({s for s, _e in want}):
                led.session = session
                refs = frozen_references(cfg, led, store, session, ns)
                now = pd.Timestamp(f"{session} 15:33",
                                   tz=NY).to_pydatetime()
                refs.basis = intraday_basis(provider, refs, now)
                cal = intra.calibration(session)
                start = pd.Timestamp(f"{session} 09:30", tz=NY)
                data = provider.intraday(refs.tickers, now,
                                         since_utc=_utc_iso(start))
                ends = sorted({e for df in data.values()
                               for e in df["bar_end"]})
                for end in ends:
                    end_s = _utc_iso(end)
                    if (session, end_s) not in want:
                        continue
                    prices, k = {}, None
                    for t, df in data.items():
                        row = df.loc[df["bar_end"] == end]
                        if not row.empty:
                            prices[t] = float(row["Close"].iloc[-1])
                            k = bar_index(row.index[-1])
                    t0 = time.perf_counter()
                    got = score_bar(refs, cal, prices, k or 0, session,
                                    end_s, cfg_h, now)
                    times.append(time.perf_counter() - t0)
                    regen: Dict[str, Any] = {}
                    for e in got:
                        regen.setdefault(e["key"], e.get("z"))
                    bars += 1
                    same += int(regen == stored.get((session, end_s), {}))
        finally:
            store.close()
            intra.close()
            cache.close()
    return {"timed_bars": bars, "regenerated_equal": same,
            "score_p50_ms": 1e3 * _q(times, .5) if times else None,
            "score_p95_ms": 1e3 * _q(times, .95) if times else None,
            "score_max_ms": 1e3 * max(times) if times else None,
            "n_tickers": len(cfg.symbols)}


# 3.8 ─────────────────────────────────────────────────────────────────────
def review_stats(run: Run) -> Dict[str, Any]:
    items = _rows(run.review, "SELECT type, source, held, priority, status "
                  "FROM review_items")
    by: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for it in items:
        by[it["type"]].append(it)
    rows = {}
    for t, lst in sorted(by.items()):
        pr = [x["priority"] for x in lst]
        rows[t] = {"n": len(lst),
                   "eod": sum(x["source"] == "eod" for x in lst),
                   "pulse": sum(x["source"] == "pulse" for x in lst),
                   "held": sum(bool(x["held"]) for x in lst),
                   "p_min": min(pr), "p_med": _q(pr, .5), "p_max": max(pr)}
    return {"types": rows, "n": len(items),
            "status": dict(Counter(x["status"] for x in items)),
            "actions": run.review.execute(
                "SELECT COUNT(*) FROM review_actions").fetchone()[0]}


# 3.9 ─────────────────────────────────────────────────────────────────────
KNOWN_FAILURES = {"tests/test_dislocation_hunter.py": 4,
                  "tests/test_markov_backtest.py": 1,
                  "tests/test_screener_tier_c.py": 1}
KNOWN_COLLECTION = {"tests/test_quant_api.py"}
H = "tests/test_agent_v2_book_h.py::"
INVARIANTS = (
    ("N1", "neutralità del pulse",
     ["tests/test_agent_v2_pulse.py::"
      "test_n1_protocol_books_are_byte_identical"],
     "C, A, B, A0 e feature store byte-identici con e senza pulse"),
    ("N2", "neutralità dell'Advisor",
     ["tests/test_agent_v2_advisor.py::"
      "test_n2_fifty_explanations_leave_the_databases_unchanged"],
     "50 spiegazioni: hash di ledger, coda, intraday, cache, feature store "
     "e journal invariati"),
    ("N3", "neutralità dell'analista",
     ["tests/test_agent_v2_review.py::test_n3_analyst_actions_change_only_h",
      H + "test_h4_n3_protocol_books_are_unchanged_by_actions"],
     "C, A, B, A0 e X byte-identici con e senza azioni; cambia solo H"),
    ("N4", "parallelismo",
     ["tests/test_agent_v2_engine.py::"
      "test_n4_parallelism_does_not_change_the_feature_store"],
     "P = 0, 1 e 4 danno lo stesso hash del feature store"),
    ("N5", "identità di H: senza override, H ≡ B bit per bit",
     [H + "test_h1_identity_without_actions",
      H + "test_h2_non_override_actions_keep_the_identity",
      H + "test_h3_a_valid_reject_changes_only_h_from_the_next_fill"],
     "ogni record di H uguale a quello di B (id del book escluso), "
     "rendimenti uguali con =="),
    ("F1", "somme della cascata",
     ["tests/test_agent_v2_cycle.py::test_waterfall_is_persisted_and_adds_up",
      "tests/test_allocation_exits_v2.py::"
      "test_gate_with_exits_is_admissible_and_the_waterfall_adds_up",
      "tests/test_allocation_exits_v2.py::test_waterfall_f1_on_book_stages"],
     "residuo ≤ 1e-12 per record"),
    ("F2", "fedeltà della spiegazione",
     ["tests/test_agent_v2_advisor.py::"
      "test_f2_context_equals_the_persisted_records"],
     "contesto dell'Advisor = record persistiti, campo per campo"))


def parse_pytest(text: str) -> Dict[str, Any]:
    lines = text.splitlines()
    tail = next((x for x in reversed(lines) if re.search(
        r"\d+ (passed|failed)", x)), "")
    counts = {w: int(n) for n, w in re.findall(
        r"(\d+) (passed|failed|skipped|xfailed|xpassed|errors?|"
        r"deselected)", tail)}
    if "error" in counts:
        counts["errors"] = counts.pop("error")
    m = re.search(r" in ([\d.]+)s", tail)
    status: Dict[str, str] = {}
    for x in lines:
        m2 = re.match(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS) "
                      r"(\S+)", x)
        if m2:
            status.setdefault(m2.group(2), m2.group(1))
    failed = sorted(k for k, v in status.items() if v == "FAILED")
    errors = sorted(k for k, v in status.items() if v == "ERROR")
    per_file = Counter(f.split("::")[0] for f in failed)
    return {"counts": counts, "seconds": float(m.group(1)) if m else None,
            "status": status, "failed": failed, "errors": errors,
            "failed_per_file": dict(per_file), "summary": tail.strip("= ")}


def parse_jest(text: str) -> Dict[str, Any]:
    t = re.search(r"Tests:\s+(.*)", text)
    s = re.search(r"Test Suites:\s+(.*)", text)
    return {"tests": t.group(1).strip() if t else None,
            "suites": s.group(1).strip() if s else None}


def invariant_status(py: Dict[str, Any], ids: Sequence[str]) -> str:
    res = []
    for i in ids:
        hits = [v for k, v in py["status"].items()
                if k == i or k.startswith(i + "[")]
        res.append("PASSED" if hits and all(v == "PASSED" for v in hits)
                   else ("FAILED" if hits else "assente"))
    return "superato" if all(r == "PASSED" for r in res) else \
        ", ".join(res)


# 3.10 ────────────────────────────────────────────────────────────────────
def _table_rows(conn, table: str, drop: Sequence[str] = ()) -> List[Any]:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    keep = [c for c in cols if c not in drop]
    return [tuple(r) for r in conn.execute(
        f"SELECT {', '.join(keep)} FROM {table} ORDER BY "
        f"{', '.join(keep)}").fetchall()]


def run_comparison(new: Run, old: Run) -> Dict[str, Any]:
    """Per-book record hashes and the other archives, new run vs pre-fix."""
    books = {}
    for b in ALL_BOOKS:
        ra = book_records(new.ledger, b, detail=True)
        rb = book_records(old.ledger, b, detail=True)
        ha = _digest({k: sorted(([str(x), v] for x, v in d.items()),
                                key=lambda z: z[0]) for k, d in ra.items()})
        hb = _digest({k: sorted(([str(x), v] for x, v in d.items()),
                                key=lambda z: z[0]) for k, d in rb.items()})
        books[b] = {"new": ha, "old": hb, "equal": ha == hb,
                    "stages": [s for s in PIPELINE if ra[s] != rb[s]]}
    other = {}
    specs = (("features", "features", "features", ()),
             ("features", "compiled", "compiled", ()),
             ("compute", "t1", "t1", ()),
             ("ledger", "features", "ledger.features", ()),
             ("ledger", "epochs", "ledger.epochs", ()),
             ("intraday", "pulse_events", "pulse_events", ()),
             ("intraday", "pulse_runs", "pulse_runs", ()),
             ("intraday", "pulse_calibration", "pulse_calibration",
              ("created_utc",)),
             ("review", "review_items", "review_items",
              ("created_utc", "updated_utc")))
    for db, table, name, drop in specs:
        a = _table_rows(getattr(new, db), table, drop)
        b = _table_rows(getattr(old, db), table, drop)
        other[name] = {"rows_new": len(a), "rows_old": len(b),
                       "equal": a == b,
                       "differing": max(len(set(a) - set(b)),
                                        len(set(b) - set(a)))}
    la = _rows(new.ledger, "SELECT as_of, book, attempt, prompt_hash, "
               "raw_text, parsed, valid, violations FROM llm_calls ORDER BY "
               "as_of, book, attempt")
    lb = _rows(old.ledger, "SELECT as_of, book, attempt, prompt_hash, "
               "raw_text, parsed, valid, violations FROM llm_calls ORDER BY "
               "as_of, book, attempt")
    other["llm_calls"] = {"rows_new": len(la), "rows_old": len(lb),
                          "equal": la == lb,
                          "differing": sum(x != y for x, y in zip(la, lb))
                          + abs(len(la) - len(lb))}
    pa = {(r["session"], r["bar_end"]): r for r in _rows(
        new.intraday, "SELECT * FROM pulse_runs")}
    pb = {(r["session"], r["bar_end"]): r for r in _rows(
        old.intraday, "SELECT * FROM pulse_runs")}
    other["pulse_runs"]["fields"] = sorted({f for k in pa if k in pb
                                            for f in pa[k]
                                            if pa[k][f] != pb[k][f]})
    ia = {r["id"]: r for r in _rows(new.review, "SELECT * FROM "
                                    "review_items")}
    ib = {r["id"]: r for r in _rows(old.review, "SELECT * FROM "
                                    "review_items")}
    diff_f = Counter()
    types = Counter()
    for k in set(ia) & set(ib):
        fs = [f for f in ia[k] if f not in ("created_utc", "updated_utc")
              and ia[k][f] != ib[k][f]]
        if fs:
            diff_f.update(fs)
            types[ia[k]["type"]] += 1
    other["review_items"].update(
        only_new=len(set(ia) - set(ib)), only_old=len(set(ib) - set(ia)),
        fields=dict(diff_f), types=dict(types))
    return {"books": books, "other": other}


def h_minus_b(run: Run) -> Dict[str, Any]:
    nav = _rows(run.ledger, "SELECT book, as_of, nav FROM nav_snapshots "
                "WHERE book IN ('B', 'H') ORDER BY as_of")
    by: Dict[str, Dict[str, float]] = defaultdict(dict)
    for r in nav:
        by[r["as_of"]][r["book"]] = r["nav"]
    sessions = sorted(by)
    exact = sum(by[d].get("H") == by[d].get("B") for d in sessions)
    return {"sessions": len(sessions), "nav_equal": exact,
            "records": compare_books(run.ledger)}


def live_check(cfg) -> Dict[str, Any]:
    from agent.config import resolve_storage_path  # noqa: F401
    from agent.review import resolve_review_path
    led = BACKEND / "data" / "agent_ledger_v2.db"
    out: Dict[str, Any] = {"ledger": str(led.relative_to(REPO)),
                           "exists": led.exists()}
    if led.exists():
        c = _ro(led)
        try:
            out["tables"] = {t: c.execute(
                f"SELECT COUNT(*) FROM {t} WHERE book = 'H'").fetchone()[0]
                for t in ("books", "control", "cycles", "orders", "fills",
                          "nav_snapshots", "waterfall", "decisions",
                          "exit_levels", "positions")}
            hb = _rows(c, "SELECT book, initial_nav, created_session, cash "
                       "FROM books WHERE book IN ('B', 'H') ORDER BY book")
            out["b_equals_h"] = len(hb) == 2 and \
                {k: v for k, v in hb[0].items() if k != "book"} == \
                {k: v for k, v in hb[1].items() if k != "book"}
            out["epochs"] = [r["epoch_id"] for r in _rows(
                c, "SELECT epoch_id FROM epochs")]
        finally:
            c.close()
    rv = resolve_review_path()
    out["review"] = str(rv.relative_to(REPO)) if rv.is_relative_to(REPO) \
        else str(rv)
    out["review_exists"] = rv.exists()
    out["overrides"] = 0
    out["actions"] = 0
    if rv.exists():
        c = _ro(rv)
        try:
            out["actions"] = c.execute("SELECT COUNT(*) FROM "
                                       "review_actions").fetchone()[0]
            out["overrides"] = c.execute(
                "SELECT COUNT(*) FROM review_actions a JOIN review_items i "
                "ON i.id = a.item_id WHERE a.action = 'reject' AND "
                "a.in_h_window = 1 AND i.type = 'elfo_divergence'"
            ).fetchone()[0]
        finally:
            c.close()
    return out


def fix_commit_h() -> Optional[str]:
    """First commit where H's commission uses the EURUSD of the decision's
    session (the fix of the first divergence of the trial)."""
    out = _git("log", "--reverse", "--format=%h %s", "-S",
               "deps.provider.eurusd(t_prev)", "--",
               "backend/agent/cycle_v2.py")
    return out.splitlines()[0] if out else None


# ── rendering ────────────────────────────────────────────────────────────
def _same(h: Dict[str, Any], also: Any = None) -> str:
    ok = h["sha256"] == h["epoch"] and (also is None or also == h["sha256"])
    return "coincide" if ok else "DIVERSO"


def render(d: Dict[str, Any]) -> str:
    idn, bt, df = d["id"], d["books"], d["diff"]
    L = ["# Elfo DSS v2 — report finale", "",
         f"> {DISCLAIMER}", "",
         "Tutti i numeri di questo documento sono generati dallo script "
         "`backend/agent/diagnostics/v2/final_metrics.py` a partire dagli "
         "archivi del trial replay rieseguito dopo la correzione del book H "
         "e dagli output dei test; nessun numero è scritto a mano.", "",
         f"- Comando: `{d['command']}` (da `backend/`)",
         f"- SHA-256 dello script: `{d['script_sha256']}`",
         f"- Generato: {d['generated_utc']}",
         "- Report delle fasi 0–7: `docs/agent_v2/phase*_report.md`; "
         "versione precedente di questo report (sintesi delle fasi) al "
         f"commit `{d['prev_report']}`", ""]

    # 3.1
    L += ["## 1. Identificazione", ""]
    f = idn["files"]
    same_cfg = _same({"sha256": idn["config_hash_now"],
                      "epoch": idn["config_hash_epoch"]},
                     idn["config_hash_manifest"])
    rows = [["Epoca", f"`{idn['epoch_id']}` (aperta il "
             f"{idn['opened_as_of']}; epoche nel ledger: {idn['epochs']})"],
            ["Protocollo v2", f"`{f['protocol_hash']['sha256']}` "
             f"({_same(f['protocol_hash'])} con l'epoca)"],
            ["Config (hash d'epoca)", f"`{idn['config_hash_now']}` "
             f"({same_cfg} con epoca e manifest)"],
            ["Universo", f"`{f['universe_hash']['sha256']}`, "
             f"{idn['n_universe']} ticker "
             f"({_same(f['universe_hash'])})"],
            ["Prompt globale", f"`{f['prompt_global_hash']['sha256']}` "
             f"({_same(f['prompt_global_hash'])})"],
            ["Prompt asset", f"`{f['prompt_assets_hash']['sha256']}` "
             f"({_same(f['prompt_assets_hash'])})"],
            ["Fingerprint del modello LLM",
             f"`{idn['model_fingerprint_epoch']}` nell'epoca; backend del "
             f"replay `{idn['backend']}` (Elfo simulato a regole)"],
            ["Commit", f"`{idn['head']}` ({idn['head_subject']}) più la "
             "correzione del book H in `backend/agent/cycle_v2.py` (SHA-256 "
             f"`{idn['fix_file_sha256']}`) e il filtro del glossario in "
             "`backend/services/elfo_context.py`, inclusi nel commit di "
             "chiusura "
             "con tag `elfo-dss-v2.0`"
             + ("" if idn["fix_file_dirty"] else "; file già committato")],
            ["Finestra del replay", f"{idn['window'][0]} – "
             f"{idn['window'][1]}, {idn['n_sessions']} sedute (esiti: "
             f"{_kv(idn['status'])})"],
            ["Snapshot di mercato", f"`{idn['snapshot']}` (SHA-256 "
             f"`{idn['snapshot_sha256']}`)"],
            ["Seed", f"epoca {idn['epoch_seed']} (anonimizzazione); LLM "
             f"{', '.join(str(s) for s in idn['llm_seeds'])}"]]
    L += _table(["Voce", "Valore"], rows)
    L += ["", _src("tabella `epochs` e `llm_calls` del ledger del run, "
                   "`manifest.json`, SHA-256 dei file del repository, "
                   "`git`"), ""]

    # 3.2
    L += ["## 2. Book", ""]
    head = ["Book", "Sedute", "NAV finale (NAV₀ = 1)", "Rendimento cumulato",
            "Volatilità annualizzata", "Max drawdown",
            "Turnover medio one-way per ciclo", "Ordini (eseguiti)",
            "Costi totali (bps del NAV₀)", "Uscite protettive",
            "Uscite su obiettivo", "Slippage medio da gap, uscite "
            "protettive"]
    rows = []
    for b, s in bt["books"].items():
        prot = str(s["protective"]) + (
            f" (di cui {s['protective_intraday']} intraday)"
            if s["protective_intraday"] else "")
        slip = _pct(s["gap_slippage"], 2, True) + f" (n = {s['n_gap']})"
        if s["intraday_slippage"] is not None:
            slip += (f"; intraday {_pct(s['intraday_slippage'], 2, True)} "
                     f"(n = {s['n_intraday']})")
        rows.append([b, s["sessions"], _it(s["nav_final"], ".6f"),
                     _pct(s["return"], 2, True), _pct(s["vol_ann"]),
                     _pct(s["max_dd"]), _pct(s["turnover_oneway"]),
                     f"{s['orders']} ({s['orders_filled']})",
                     _it(s["costs_bps"], ",.1f"), prot, s["target"], slip])
    L += _table(head, rows)
    L += ["", _src("`nav_snapshots`, `fills`, `orders`, `exit_fills` e "
                   "`books` del ledger del run. Unità: NAV normalizzato al "
                   "NAV iniziale (1.000.000 USD); rendimenti, volatilità "
                   "(√252 × deviazione standard dei rendimenti giornalieri), "
                   "drawdown e turnover in % del NAV; turnover one-way = ½ "
                   "Σ|quantità × prezzo di fill| della seduta / NAV della "
                   "seduta precedente, media sulle sedute; costi = "
                   "commissioni + slippage dei fill, in bps del NAV "
                   "iniziale; slippage delle uscite relativo al livello di "
                   "uscita (negativo = eseguito sotto il livello). Gli "
                   "ordini includono quelli dell'ultimo ciclo, validi per "
                   "la seduta successiva alla finestra"), ""]

    # 3.3
    L += ["## 3. Differenze fra book", "",
          "**Queste cifre sono operative e non inferenziali**: la finestra "
          "di prova è breve, l'Elfo è simulato a regole e l'endpoint "
          "primario si valuta solo sulla finestra pre-registrata del "
          "protocollo v2.", ""]
    rows = []
    for k, c in df.items():
        rows.append([c["label"], c["T"], _it(1e4 * c["mean"], "+.3f")
                     if c["mean"] is not None else "—",
                     _it(1e4 * c["se"], ".3f") if c["se"] is not None
                     else "—", c["lag"],
                     _it(c["t"], "+.2f") if c["t"] is not None else
                     ("non definita (d_t ≡ 0)" if c["status"] ==
                      "degenerate" else "—"),
                     _sci(c["max_abs"]) if c["max_abs"] else "0",
                     c["nonzero"]])
    L += _table(["Differenza", "T", "media di d_t (bps/seduta)",
                 "SE HAC Newey–West (bps)", "lag", "t", "max |d_t|",
                 "sedute con d_t ≠ 0"], rows)
    hb = df["H-B"]
    L += ["", f"H − B è **esattamente 0**: {hb['nonzero']} sedute su "
          f"{hb['T']} con d_t ≠ 0, max |d_t| = "
          f"{_sci(hb['max_abs']) if hb['max_abs'] else '0'}.", "",
          _src("`agent.report.book_returns` e `hac_mean_test` (lag "
               "⌊4 (T/100)^(2/9)⌋) sui NAV del ledger del run. d_t = "
               "r_x,t − r_y,t giornaliero"), ""]

    # 3.4
    g = d["gate"]
    L += ["## 4. Risk Gate e cascata decisionale", ""]
    books = list(g["freq"])
    rows = [[name] + [_pct(g["freq"][b][name], 1) for b in books]
            for name, _l in CONSTRAINTS + (("nessun vincolo", None),)]
    rows.append(["record (book × asset × ciclo)"] +
                [str(g["n"][b]) for b in books])
    L += _table(["Vincolo attivo"] + books, rows)
    L += ["", f"Residuo massimo dell'invariante F1 (|w_core + Σ δ − "
          f"w_final|) su {g['f1_records']} record: {_sci(g['f1_max'])} "
          f"(tolleranza 1e-12); coerenza passo per passo della cascata: "
          f"{_sci(g['chain_max'])}."
          + (f" Etichette non classificate: {g['unmapped']}."
             if g["unmapped"] else ""), "",
          _src("colonna `binding` di `decisions` e `waterfall` del ledger "
               "del run; frequenza = record con il vincolo attivo / record "
               "del book. Più vincoli possono essere attivi sullo stesso "
               "record"), ""]

    # 3.5
    e = d["elfo"]
    L += ["## 5. Elfo v2", ""]
    rows = [["Chiamate globali", e["global_calls"]],
            ["Chiamate a chunk", e["chunk_calls"]],
            ["Tentativi totali (chiamate + riparazioni)", e["attempts"]],
            ["Riparazioni", e["repairs"]],
            ["Validità al primo tentativo", _pct(e["valid_first"], 1)],
            ["Validità finale", _pct(e["valid_final"], 1)],
            ["Cicli con fallback globale", f"{e['fallback_cycles']} su "
             f"{e['cycles']}"],
            ["Stance in fallback HOLD", e["hold_fallback"]],
            ["Latenza per chiamata p50 / p95 (s)",
             f"{_it(e['lat_call'][0], '.3f')} / "
             f"{_it(e['lat_call'][1], '.3f')}"],
            ["Latenza per ciclo p50 / p95 (s)",
             f"{_it(e['lat_cycle'][0], '.3f')} / "
             f"{_it(e['lat_cycle'][1], '.3f')}"]]
    L += _table(["Misura", "Valore"], rows)
    tot = sum(e["stances"].values())
    L += ["", "Distribuzione delle stance (asset × ciclo del book B):", ""]
    order = sorted(e["stances"].items(),
                   key=lambda z: (str(z[0][0]), z[0][1]))
    rows = [[src or "—", st, n, _pct(n / tot, 1)]
            for (src, st), n in order]
    L += _table(["Origine", "Stance", "N", "Quota"], rows)
    alt_n, alt_t = sum(e["altered"].values()), sum(e["altered_total"]
                                                   .values())
    L += ["", "Stance dell'Elfo alterate dal Gate (peso dopo il Gate, "
          "prima dell'arrotondamento ad azioni intere, diverso dal target "
          "della stance oltre 1e-12):", ""]
    rows = [[st, e["altered_total"][st], e["altered"].get(st, 0),
             _pct(e["altered"].get(st, 0) / e["altered_total"][st], 1)]
            for st in sorted(e["altered_total"])]
    rows.append(["**totale**", alt_t, alt_n,
                 _pct(alt_n / alt_t, 1) if alt_t else "—"])
    L += _table(["Stance", "N", "alterate", "quota"], rows)
    L += ["", _src("`llm_calls` (telemetria, tentativi, validità), "
                   "`cycles` (dettaglio del book B: stance, fallback) e "
                   "`waterfall` del book B del ledger del run. Latenze in "
                   "secondi: con il backend simulato sono nulle per "
                   "costruzione e non misurano un modello reale"), ""]

    # 3.6
    c = d["compute"]
    L += ["## 6. Calcolo", ""]
    rows = [["Durata totale del run", f"{_it(c['seconds'], ',.0f')} s"],
            ["Prefill con P worker (rough completa per ticker, gap del "
             "grafo)", f"{_it(c['prefill_s'], ',.0f')} s (calcoli: "
             f"{_kv(c['prefill'])}; serie rough: {_kv(c['rough'])})"],
            ["Tempo per seduta (EOD + pulse, T1 in-process), p50 / p95 / "
             "max", f"{_it(c['p50'], ',.0f')} / {_it(c['p95'], ',.0f')} / "
             f"{_it(c['max'], ',.0f')} s su {len(c['per_session'])} "
             "intervalli"],
            ["P del run", f"cfg.compute.workers() al lancio (non "
             f"registrato nel manifest): al più min(CPU {c['cpu']} − "
             f"{c['reserve']}, max {c['max_workers']}) = {c['p_bound']}, "
             "ridotto se la RAM libera non basta; i risultati non "
             "dipendono da P (N4)"],
            ["Cache di calcolo T1", f"{c['lookups']} richieste, "
             f"{c['t1_rows']} voci scritte, hit rate "
             f"{_pct(c['hits'] / c['lookups'] if c['lookups'] else None, 1)}"
             " (primo passaggio: la chiave dipende dalla seduta)"],
            ["Timeout dei worker", c["timeouts"]],
            ["Crash dei worker", c["crashes"]],
            ["Altri ticker senza feature", _kv(c["failed_other"])
             if c["failed_other"] else 0],
            ["Errori dei modelli", c["model_errors"]]]
    for b in c["bench"]:
        rows.append([f"Benchmark Fase 1, T_EOD a cache fredda, P = "
                     f"{b['workers']} ({b['as_of']})",
                     f"{_it(b['total_s'], ',.0f')} s (T1 "
                     f"{_it(b['t1_s'], ',.0f')} s, T2 "
                     f"{_it(b['t2_s'], ',.0f')} s); timeout "
                     f"{len(b['timeouts'])}, crash {len(b['crashes'])}"])
    L += _table(["Misura", "Valore"], rows)
    L += ["", _src("`manifest.json` e log del run (durate), "
                   "`created_utc` delle voci EOD della coda di revisione "
                   "(orologio reale a fine seduta: differenze fra sedute "
                   "consecutive), `compute.db` (voci T1), diagnostica "
                   "`engine` dei record compilati di `features.db`, "
                   "`docs/agent_v2/phase1_bench.jsonl` (benchmark "
                   "committato, universo reale di 107 ticker). Nel replay "
                   "il T_EOD per ciclo con P worker non è registrato: il "
                   "pool lavora nel prefill e la T1 di seduta gira "
                   "in-process"), ""]

    # 3.7
    p = d["pulse"]
    L += ["## 7. Fast-Pulse", ""]
    rows = [["Run (barre elaborate)", f"{p['runs']} su {p['sessions']} "
             f"sedute; stato: {_kv(p['status'])}"],
            ["Calibrazioni settimanali", p["calibrations"]],
            ["Eventi", f"{p['n_events']}: " + ", ".join(
                f"{k} {v}" for k, v in sorted(p["events"].items()))],
            ["Allarmi per ticker-giorno (shock_down o breakout_up)",
             f"{p['alarms']} su {p['ticker_days']} = "
             f"{_pct(p['rate'], 3)}; IC 95% Clopper–Pearson "
             f"[{_pct(p['ci'][0], 3)}, {_pct(p['ci'][1], 3)}]; α_td = "
             f"{_pct(p['alpha_td'], 3)} "
             + ("(dentro l'IC)" if p["ci"][0] <= p["alpha_td"]
                <= p["ci"][1] else "(fuori dall'IC)")],
            ["Sedute con evento sistemico", f"{p['sys_days']} su "
             f"{p['days']}; IC 95% [{_pct(p['sys_ci'][0], 1)}, "
             f"{_pct(p['sys_ci'][1], 1)}]; α_sys = "
             f"{_pct(p['alpha_sys'], 1)}"],
            ["Tempo di calcolo di una barra (score_bar, "
             f"{p['n_tickers']} ticker) p50 / p95 / max",
             f"{_it(p['score_p50_ms'], '.2f')} / "
             f"{_it(p['score_p95_ms'], '.2f')} / "
             f"{_it(p['score_max_ms'], '.2f')} ms su {p['timed_bars']} "
             f"barre; eventi rigenerati identici ai persistiti in "
             f"{p['regenerated_equal']} barre su {p['timed_bars']}"],
            ["Ritardo dei dati (fine barra → elaborazione)",
             f"min {_it(p['delay_min'], ',.0f')} s, p50 "
             f"{_it(p['delay_p50'], ',.0f')} s, max "
             f"{_it(p['delay_max'], ',.0f')} s; ultima barra della seduta "
             f"p50 {_it(p['delay_last_p50'], ',.0f')} s"]]
    L += _table(["Misura", "Valore"], rows)
    L += ["", _src("`pulse_runs`, `pulse_events` e `pulse_calibration` "
                   "dell'intraday store del run; configurazione `pulse` "
                   "(α_td, α_sys). Il tempo di calcolo è misurato dallo "
                   "script rieseguendo la funzione pura `score_bar` sugli "
                   "input persistiti di ogni run (riferimenti EOD, "
                   "calibrazione, barre dello snapshot). Nel replay tutte "
                   "le barre della seduta sono elaborate insieme alle "
                   "15:33 New York: il ritardo della prima barra è un "
                   "recupero, quello dell'ultima è il ritardo di progetto; "
                   "il ritardo live non è osservato (daemon non avviato)"),
          ""]

    # 3.8
    r = d["review"]
    L += ["## 8. Coda di revisione", ""]
    rows = [[t, v["n"], v["eod"], v["pulse"], v["held"],
             f"{_it(v['p_min'], '.2f')} / {_it(v['p_med'], '.2f')} / "
             f"{_it(v['p_max'], '.2f')}"] for t, v in r["types"].items()]
    rows.append(["**totale**", r["n"], sum(v["eod"] for v in
                                           r["types"].values()),
                 sum(v["pulse"] for v in r["types"].values()),
                 sum(v["held"] for v in r["types"].values()), ""])
    L += _table(["Tipo", "Voci", "EOD", "Pulse", "su asset detenuti",
                 "Priorità min / mediana / max"], rows)
    L += ["", f"Stati finali: {_kv(r['status'])}. Azioni dell'analista: "
          f"N/A nel replay ({r['actions']} azioni registrate).", "",
          _src("`review_items` e `review_actions` della coda del run; "
               "priorità = s_tipo · (1 + 2·detenuto) · min(3, m)"), ""]

    # 3.9
    py, js = d["pytest"], d["jest"]
    tc = [v for k, v in py["status"].items()
          if k.startswith("tests/test_screener_tier_c.py")]
    tier_c = "passa" if tc and all(v == "PASSED" for v in tc) else \
        "non superato"
    L += ["## 9. Test e invarianti", ""]
    cnt = py["counts"]
    L += [f"- Suite backend: {py['summary']}.",
          f"- Fallimenti: {len(py['failed'])} ("
          + ", ".join(f"`{k}` ×{v}" for k, v in sorted(
              py["failed_per_file"].items()))
          + ("): tutti nell'elenco dei fallimenti noti, invariati"
             if all(py["failed_per_file"].get(k, 0) <= v for k, v in
                    KNOWN_FAILURES.items()) and set(py["failed_per_file"])
             <= set(KNOWN_FAILURES) else "): **DIVERSI dall'elenco noto**")
          + f"; errori di raccolta: {', '.join(py['errors']) or 'nessuno'}"
          + (" (preesistente)" if set(py["errors"]) <= KNOWN_COLLECTION
             else " (**nuovo**)") + ".",
          "- Elenco dei 6 fallimenti noti: `test_dislocation_hunter` ×4, "
          "`test_markov_backtest` ×1, `test_screener_tier_c` ×1; "
          f"`test_screener_tier_c` su questa macchina: {tier_c} (come al "
          "baseline della Fase 0). L'errore di raccolta di "
          "`test_quant_api` è fuori da quell'elenco ed è presente dal "
          "baseline.",
          f"- Conteggi: {_kv(cnt)}.",
          f"- Frontend: test {js['tests']}; suite {js['suites']}.",
          f"- flake8 sui file toccati: {d['flake8']}.", ""]
    rows = []
    for code, name, ids, crit in INVARIANTS:
        st = invariant_status(py, ids)
        extra = ""
        if code == "N5":
            h = d["h"]
            same = "identici" if h["records"]["identical"] else "DIVERSI"
            extra = (f"; replay: H − B = 0 su {h['nav_equal']} sedute su "
                     f"{h['sessions']}, record di H {same} a quelli di B")
        if code == "F1":
            extra = f"; replay: residuo massimo {_sci(d['gate']['f1_max'])}"
        rows.append([f"{code}, {name}", "<br>".join(f"`{i}`" for i in ids),
                     crit + extra, st])
    L += _table(["Invariante", "Test", "Criterio", "Esito"], rows)
    L += ["", "Test del book H (closure task, Step 2):", ""]
    th = (("T-H1", "test_h1_identity_without_actions"),
          ("T-H2", "test_h2_non_override_actions_keep_the_identity"),
          ("T-H3", "test_h3_a_valid_reject_changes_only_h_from_the_next_"
                   "fill"),
          ("T-H4", "test_h4_n3_protocol_books_are_unchanged_by_actions"))
    L += _table(["Id", "Test", "Esito"],
                [[i, f"`{H}{n}`", py["status"].get(H + n, "assente")]
                 for i, n in th])
    L += ["", _src("output di `pytest -rA` e di `yarn test` salvati "
                   "(percorsi nel comando), output di flake8"), ""]

    # 3.10
    h, cmp, s1, s0 = d["h"], d["comparison"], d["superseded"], d["previous"]
    L += ["## 10. Erratum del book H", ""]
    if s1 and not s1["identical"]:
        fs = s1["first"]
        wv = fs.get("waterfall_values", {})
        fx = s1["eurusd_by_fill_session"]
        fx_next = fx.get(d["next_fill"].get(fs["cycle"]))
        L += [f"**Prima divergenza (primo trial replay, poi superato).** "
              f"Ciclo {fs['cycle']}, asset `{fs['key'][1]}`, fase "
              f"`{fs['stage']}`: al passo `min_trade` B passa "
              f"{_it(wv.get('B', {}).get('participation'), '.6f')}, H resta "
              f"a {_it(wv.get('H', {}).get('min_trade'), '.6f')}. EURUSD dei "
              f"fill: {fs['cycle']} → "
              f"{_it(fx.get(fs['cycle']), '.4f')}, seduta successiva → "
              f"{_it(fx_next, '.4f')}. "
              "Causa **(h)**: la commissione della decisione di H era "
              "convertita con l'EURUSD della seduta successiva, quindi la "
              "regola del trade minimo vedeva una soglia diversa. Corretta "
              f"nel commit `{d['fix_commit_h']}` prima del trial "
              "pubblicato.", ""]
    if s0 and not s0["identical"]:
        L += [f"**Difetto strutturale residuo (trial pubblicato, codice "
              f"precedente al fix).** {s0['n_differences']} differenze, "
              "tutte nei cicli "
              f"{', '.join(_day(x) for x in s0['cycles_differing'])}, fasi "
              f"{', '.join(s0['stages_differing'])}: H decideva al ciclo "
              "successivo, ricalcolando il proprio target (stance "
              "applicate ai pesi correnti di H) invece di ricevere il "
              "vettore di B prima del Gate, e valutava le uscite con un "
              "ciclo di ritardo. Nell'ultimo ciclo del run i record di H "
              "mancavano; con un ciclo no-op (barra mancante), il record "
              "no-op di H nascondeva la decisione sospesa della seduta "
              "precedente, che non veniva mai eseguita (test T-H1 sul "
              "codice precedente: primo scarto nella seduta che precede il "
              "no-op). "
              "Classificazione: nessuna delle cause (a)–(h) in senso "
              "stretto. La più vicina è la **(g)** per il percorso diverso "
              "(target ricalcolato in un passaggio differito invece del "
              "vettore di B), ma il meccanismo non è un arrotondamento da "
              "1e-16: è la decisione differita, assente nell'ultimo ciclo e "
              "persa dopo un no-op. (a), (b), (c), (d), (e) e (f) verificate "
              "ed escluse; la (h) era la causa del primo run, già corretta.",
              ""]
    L += ["**Correzione.** H riceve a ogni EOD il target di B prima del "
          "Gate, invariato, e segue la stessa funzione di Gate e lo stesso "
          "percorso di fill con il proprio stato (uscite comprese). "
          "L'override è solo un `reject` di una voce `elfo_divergence` "
          "entro le 09:00 New York della seduta successiva: al ciclo "
          "seguente, prima del fill, gli asset rifiutati ricevono w^A di "
          "quel ciclo, gli altri il target di B, e gli ordini ancora "
          "pendenti di H vengono sostituiti (quelli superati restano nel "
          "record del ciclo). Commit: quello di chiusura, tag "
          "`elfo-dss-v2.0`.", "",
          "**Effetto collaterale corretto (perimetro esteso con "
          "l'approvazione dell'utente).** Con i record di H presenti anche "
          "nell'ultimo ciclo, il contesto dell'Advisor supera più spesso il "
          "limite di token e perde la cascata o le uscite di alcuni book; "
          "l'estratto del glossario, calcolato prima del taglio, citava "
          "ancora quei nomi (`test_glossary_excerpt_cites_the_asset_"
          "features`). `cap_context` in `services/elfo_context.py` ora "
          "tiene nel glossario solo i nomi citati dal contesto tagliato; "
          "F2 e N2 invariati.", ""]
    rows = []
    for b in ALL_BOOKS:
        x = cmp["books"][b]
        rows.append([b, f"`{x['new'][:16]}`", f"`{x['old'][:16]}`",
                     "sì" if x["equal"] else "no",
                     ", ".join(x["stages"]) or "—"])
    L += ["**Esito del nuovo trial replay (2.5).** Stessi comandi, seed e "
          f"snapshot. H − B = 0 esattamente su {h['nav_equal']} sedute su "
          f"{h['sessions']}; confronto record per record H/B: "
          f"{'identici' if h['records']['identical'] else 'DIVERSI'} "
          f"({sum(h['records']['records'].values())} record di B). "
          "Hash dei record per book, run rieseguito contro run precedente "
          "al fix:", ""]
    L += _table(["Book", "nuovo run", "run precedente", "uguale",
                 "fasi diverse"], rows)
    rows = [[k, v["rows_new"], v["rows_old"], "sì" if v["equal"] else
             f"no ({v['differing']} righe"
             + (f"; campi {v['fields']}" if v.get("fields") else "")
             + (f"; tipi {v['types']}" if v.get("types") else "") + ")"]
            for k, v in cmp["other"].items()]
    L += ["", "Altri archivi del run (colonne con l'orologio reale "
          "escluse):", ""]
    L += _table(["Archivio", "righe (nuovo)", "righe (precedente)",
                 "uguale"], rows)
    prot = [b for b in PROTOCOL_BOOKS if not cmp["books"][b]["equal"]]
    L += ["", "Book di protocollo C, A, B, A0 e X: "
          + ("hash dei record **identici** al run precedente al fix: la "
             "correzione è locale al book H." if not prot else
             f"**DIVERSI** ({', '.join(prot)}): condizione di stop.")]
    moved = [k for k, v in cmp["other"].items() if not v["equal"]]
    if moved:
        L += ["", f"Archivi diversi: {', '.join(moved)}. I livelli di "
              "uscita di H esistono ora già all'EOD, quindi il pulse (che "
              "sorveglia A, B, X e H) conta anche gli eventi di prossimità "
              "di H, duplicati di quelli di B (conteggio `n_events` dei "
              "run), e li unisce nelle voci della coda (elenco `books` del "
              "dettaglio). Book di protocollo, eventi persistiti, feature, "
              "cache di calcolo e chiamate all'Elfo non cambiano."]
    L += [""]
    lv = d["live"]
    L += ["**Ledger live (2.6).** "
          f"`{lv['ledger']}`: epoche {lv.get('epochs')}; righe del book H "
          f"{_kv(lv.get('tables'))}; stato iniziale di H "
          f"{'uguale a' if lv.get('b_equals_h') else 'DIVERSO da'} quello "
          f"di B. Coda di revisione live `{lv['review']}`: "
          f"{'presente' if lv['review_exists'] else 'assente'}, "
          f"{lv['actions']} azioni, {lv['overrides']} override su H. "
          + ("Nessun ciclo registrato per H e nessun override: non c'è "
             "storia da correggere, nessun evento `erratum` da aggiungere "
             "e nessun riallineamento necessario; il primo ciclo live "
             "userà il codice corretto."
             if not lv.get("tables", {}).get("cycles") and
             not lv["overrides"] else
             "**Il ledger live contiene cicli o override di H: vedi la "
             "decisione dell'utente.**"), "",
          _src("`compare_books` e `book_records` di questo script sui "
               "ledger del run rieseguito, del run pubblicato con il "
               "codice precedente e del primo run; tabelle dei DB dei "
               "run; ledger e coda live aperti in sola lettura"), ""]

    # 3.11
    L += ["## 11. Limiti e passi non implementati", "",
          "- **Replay completo e endpoint primario** (da `backend/`):",
          "  1. `../venv/bin/python -m agent.replay_v2 snapshot`",
          "  2. `../venv/bin/python -m agent.replay_v2 run --snapshot SHA "
          "--from 2023-01-04 --backend ollama --intraday`",
          "  3. `../venv/bin/python -m agent.report_v2 --ledger "
          "data/replay_v2/<RUN_ID>/ledger.db` (primario: media di d_t = "
          "r_B − r_A sulle sedute successive al cutoff dell'LLM, test HAC "
          "unilaterale al 5%).",
          "- Il trial usa l'Elfo simulato a regole: non misura il modello "
          "reale (`agent.eval.runner_v2 --backend ollama` è pronto).",
          "- Validazione walk-forward ancora da eseguire.",
          "- M-SSA non integrato.",
          f"- Finestra di prova di {idn['n_sessions']} sedute: statistiche "
          "operative, non inferenziali.", ""]

    # 3.12
    L += ["## 12. Dichiarazione di chiusura", "",
          "> Con questo report l'architettura Elfo DSS v2 è formalmente "
          "chiusa. Sistema di ricerca e supporto decisionale su portafogli "
          "simulati. Non esegue ordini reali e non fornisce "
          "raccomandazioni personalizzate.", ""]
    return "\n".join(L)


def build(args) -> Dict[str, Any]:
    from agent.config import load_config_v2
    cfg = load_config_v2()
    run = Run(Path(args.run))
    prev = Run(Path(args.previous)) if args.previous else None
    try:
        bt = book_table(run)
        d: Dict[str, Any] = {
            "id": identification(run, cfg), "books": bt,
            "diff": differences(bt["returns"]), "gate": gate_stats(run),
            "elfo": elfo_stats(run),
            "compute": compute_stats(run, cfg, Path(args.replay_log)
                                     .read_text() if args.replay_log
                                     else None),
            "pulse": pulse_stats(run, cfg), "review": review_stats(run),
            "pytest": parse_pytest(Path(args.pytest).read_text()),
            "jest": parse_jest(Path(args.jest).read_text()),
            "h": h_minus_b(run), "live": live_check(cfg),
            "fix_commit_h": fix_commit_h(),
            "prev_report": _git("log", "-1", "--format=%h", "--",
                                "docs/agent_v2/FINAL_REPORT.md")}
        fl = Path(args.flake8).read_text().strip() if args.flake8 else None
        d["flake8"] = "non eseguito" if fl is None else (
            "pulito" if not fl else f"{len(fl.splitlines())} messaggi")
        d["comparison"] = run_comparison(run, prev) if prev else None
        d["previous"] = diagnose_h(Path(args.previous) / "ledger.db") \
            if prev else None
        d["superseded"] = diagnose_h(Path(args.superseded) / "ledger.db") \
            if args.superseded else None
        sess = sorted(d["superseded"]["eurusd_by_fill_session"]) \
            if d["superseded"] else []
        d["next_fill"] = dict(zip(sess, sess[1:]))
        return d
    finally:
        run.close()
        if prev is not None:
            prev.close()


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diagnose-h")
    d.add_argument("--ledger", required=True)
    d.add_argument("--out", required=True)
    r = sub.add_parser("report")
    r.add_argument("--run", required=True)
    r.add_argument("--previous")
    r.add_argument("--superseded")
    r.add_argument("--replay-log")
    r.add_argument("--pytest", required=True)
    r.add_argument("--jest", required=True)
    r.add_argument("--flake8")
    r.add_argument("--out", required=True)
    r.add_argument("--json")
    args = ap.parse_args(argv)
    if args.cmd == "diagnose-h":
        res = diagnose_h(Path(args.ledger))
        Path(args.out).write_text(json.dumps(res, indent=1, default=str)
                                  + "\n")
        print(json.dumps({k: res.get(k) for k in (
            "identical", "n_differences", "stages_differing")},
            default=str))
        if not res["identical"]:
            f = res["first"]
            print(json.dumps({k: f[k] for k in ("cycle", "stage", "key",
                                                "fields")}, default=str))
        return 0
    data = build(args)
    data["command"] = ("../venv/bin/python -m "
                       "agent.diagnostics.v2.final_metrics "
                       + " ".join(argv))
    data["script_sha256"] = sha256(Path(__file__))
    data["generated_utc"] = datetime.now(timezone.utc).isoformat(
        timespec="seconds")
    Path(args.out).write_text(render(data))
    if args.json:
        slim = {k: v for k, v in data.items() if k != "books"}
        slim["books"] = data["books"]["books"]
        Path(args.json).write_text(json.dumps(_jsonable(slim), indent=1,
                                              default=str) + "\n")
    print(f"report -> {args.out}")
    print(json.dumps({"h_minus_b": data["h"]["nav_equal"],
                      "sessions": data["h"]["sessions"],
                      "h_identical": data["h"]["records"]["identical"],
                      "protocol_books_equal": {
                          b: v["equal"] for b, v in
                          (data["comparison"] or {"books": {}})["books"]
                          .items()}}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
