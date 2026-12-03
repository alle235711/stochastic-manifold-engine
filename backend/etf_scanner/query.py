"""
etf_scanner/query.py — read-only views of the scanner database for the API (routes/etf_scanner.py).
================================================================================
The database (`storage.db_path()`, env ETF_SCANNER_DB) is opened with SQLite
`mode=ro`: nothing here writes, migrates or creates it. A missing database, an
older schema (the runner migrates it on its next write) or a locked file give
an empty payload with a `db` block that says why. Every payload goes through
`envelope`: the fixed DISCLAIMER is added and NaN / inf become null.

    status()            database, schema, counts by state, last trigger, monthly coverage, scanner defaults
    active_signals()    PRE_CLOSE_TRIGGERED rows with P_peak / P_entry / P_tp / P_sl and the expiry session
    outcomes()          TP_FILLED / SL_HIT / EXPIRED / CENSORED rows and a descriptive summary
    monthly()           monthly_history rows (JSON) or the CSV text of storage.export_monthly
    universe()          the catalogue after the hard filter and the ISIN de-duplication (no network)

The live tables hold data dated after 2026-08-01 by construction: what they
show is descriptive; any inference on them needs its own pre-registration.
"""

from __future__ import annotations

import math
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

import pandas as pd

from etf_scanner import hitting as HT
from etf_scanner import storage as ST
from etf_scanner import universe as U
from etf_scanner import venues as V

DISCLAIMER = ("Segnali simulati a scopo esclusivamente di ricerca: nessun ordine viene inviato e nulla di quanto "
              "mostrato costituisce consulenza o sollecitazione all'investimento. I livelli di uscita (TP = picco "
              "pre-crollo −0,5 %, SL = ingresso −1 %) sono stati esplorati solo in-sample (studio "
              "etf_peak_recovery, nessuna regola confermata); gli esiti mostrati qui sono dati dal vivo, "
              "descrittivi.")
SIGNAL_FIELDS = ["isin", "trigger_date", "ticker", "venue", "sector", "name", "currency", "k", "h_max",
                 "triggered_utc", "minutes_to_close", "drawdown", "range_pos", "peak_price", "entry_price",
                 "take_profit_price", "stop_loss_price", "expected_gain_pct", "tp_gap", "sl_pct", "stop_mode",
                 "state", "bars_seen", "mae", "data_issue", "updated_utc"]
OUTCOME_FIELDS = SIGNAL_FIELDS + ["exit_date", "exit_price", "days_to_exit", "gap_exit", "ret",
                                  "outcome_optimistic", "ret_optimistic", "both_touched_same_bar"]
OUTCOME_STATES = (ST.TP_FILLED, ST.SL_HIT, ST.EXPIRED, ST.CENSORED)
MAX_LIMIT = 1000


def sanitize(obj: Any) -> Any:
    """NaN / inf -> None, numpy scalars -> Python, recursively."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    if hasattr(obj, "item") and not isinstance(obj, (str, bytes)):
        try:
            return sanitize(obj.item())
        except (TypeError, ValueError):
            return obj
    return obj


def envelope(**payload) -> Dict[str, Any]:
    return sanitize({**payload, "disclaimer": DISCLAIMER})


# ── read-only connection ──────────────────────────────────────────────────
def _db_info(path: Path, state: str, **extra) -> Dict[str, Any]:
    return {"path_name": path.name, "state": state, **extra}


def open_ro(path: Optional[Path] = None):
    """(connection or None, db info). States: ok, missing, schema_old, schema_new, unreadable."""
    p = ST.db_path(path)
    if not p.exists():
        return None, _db_info(p, "missing", detail="no scanner database yet: run `python -m etf_scanner.runner`")
    try:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    except sqlite3.Error as exc:
        return None, _db_info(p, "unreadable", detail=type(exc).__name__)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(scanner_signals)")]
    if version < ST.SCHEMA_VERSION or (cols and "take_profit_price" not in cols):
        conn.close()
        return None, _db_info(p, "schema_old", schema_version=version,
                              detail="database older than the code: the runner migrates it on its next write")
    if version > ST.SCHEMA_VERSION:
        conn.close()
        return None, _db_info(p, "schema_new", schema_version=version, detail="database newer than the code")
    return conn, _db_info(p, "ok", schema_version=version)


@contextmanager
def reading(path: Optional[Path] = None) -> Iterator:
    conn, info = open_ro(path)
    try:
        yield conn, info
    finally:
        if conn is not None:
            conn.close()


def _table_exists(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


# ── helpers ───────────────────────────────────────────────────────────────
def _expiry(venue: str, trigger_date: str, h_max) -> Optional[str]:
    """The session on which an open signal expires: h_max sessions after the trigger on the venue calendar."""
    try:
        d = V.offset_session(V.VENUES[venue], pd.Timestamp(trigger_date), int(h_max))
    except (KeyError, ValueError, TypeError, ImportError, V.VenueError):   # ImportError: no exchange_calendars
        return None
    return None if d is None else d.date().isoformat()


def _pick(row: Dict, fields: Sequence[str]) -> Dict:
    return {f: row.get(f) for f in fields}


def _rows(conn, states: Sequence[str], limit: int, ticker: Optional[str] = None) -> List[Dict]:
    q = f"SELECT * FROM scanner_signals WHERE state IN ({', '.join('?' for _ in states)})"
    args: List[Any] = list(states)
    if ticker:
        q, args = q + " AND ticker = ?", args + [ticker]
    q += " ORDER BY trigger_date DESC, isin LIMIT ?"
    return [dict(r) for r in conn.execute(q, args + [int(limit)])]


def scanner_defaults() -> Dict[str, Any]:
    from etf_scanner.preclose_scanner import PreCloseConfig
    cfg = asdict(PreCloseConfig())
    keep = ("k", "threshold", "range_pos_max", "window_start_min", "window_end_min", "tp_gap", "sl_pct",
            "stop_mode", "interval", "require_trend")
    return {**{k: cfg[k] for k in keep}, "h_max": ST.DEFAULT_H_MAX, "stop_modes": list(HT.STOP_MODES),
            "levels": {"peak": "max of the k sessions before the drop (P_entry / (1 - dd_k))",
                       "take_profit": "P_peak * (1 - tp_gap)", "stop_loss": "P_entry * (1 - sl_pct)"}}


# ── views ─────────────────────────────────────────────────────────────────
def status(path: Optional[Path] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"states": list(ST.STATES), "counts": {s: 0 for s in ST.STATES},
                           "last_trigger_date": None, "last_update_utc": None,
                           "monthly": {"rows": 0, "tickers": 0, "last_month": None},
                           "scanner": scanner_defaults()}
    with reading(path) as (conn, info):
        out["db"] = info
        if conn is None:
            return out
        for r in conn.execute("SELECT state, COUNT(*) AS n FROM scanner_signals GROUP BY state"):
            out["counts"][r["state"]] = int(r["n"])
        r = conn.execute("SELECT MAX(trigger_date) AS d, MAX(updated_utc) AS u FROM scanner_signals").fetchone()
        out["last_trigger_date"], out["last_update_utc"] = r["d"], r["u"]
        r = conn.execute("SELECT COUNT(*) AS n, COUNT(DISTINCT ticker) AS t, MAX(month) AS m "
                         "FROM monthly_history").fetchone()
        out["monthly"] = {"rows": int(r["n"]), "tickers": int(r["t"]), "last_month": r["m"]}
        if _table_exists(conn, "scanner_signals_v1"):
            out["legacy_v1_rows"] = int(conn.execute("SELECT COUNT(*) FROM scanner_signals_v1").fetchone()[0])
    return out


def active_signals(limit: int = 200, ticker: Optional[str] = None, path: Optional[Path] = None) -> Dict[str, Any]:
    with reading(path) as (conn, info):
        if conn is None:
            return {"db": info, "signals": [], "n": 0}
        rows = _rows(conn, [ST.TRIGGERED], limit, ticker)
    out = []
    for r in rows:
        x = _pick(r, SIGNAL_FIELDS)
        x["expires_on"] = _expiry(r["venue"], r["trigger_date"], r["h_max"])
        x["risk_pct"] = 100.0 * (1.0 - r["stop_loss_price"] / r["entry_price"]) if r["entry_price"] else None
        x["reward_risk"] = (x["expected_gain_pct"] / x["risk_pct"]) if x["risk_pct"] else None
        out.append(x)
    return {"db": info, "signals": out, "n": len(out)}


def summarize(rows: Sequence[Dict]) -> Dict[str, Any]:
    """Counts by state and descriptive means of the closed signals (conservative and optimistic). CENSORED rows
    have no return and are counted only."""
    df = pd.DataFrame(list(rows), columns=OUTCOME_FIELDS)
    counts = {s: int((df["state"] == s).sum()) for s in OUTCOME_STATES}
    closed = df[df["state"].isin([ST.TP_FILLED, ST.SL_HIT, ST.EXPIRED])]
    ret = pd.to_numeric(closed["ret"], errors="coerce")
    opt = pd.to_numeric(closed["ret_optimistic"], errors="coerce")
    days = pd.to_numeric(df.loc[df["state"] == ST.TP_FILLED, "days_to_exit"], errors="coerce")
    wins, losses = ret[ret > 0].sum(), -ret[ret < 0].sum()
    n = int(len(closed))
    return {"counts": counts, "n_closed": n,
            "pct_tp": counts[ST.TP_FILLED] / n if n else None, "pct_sl": counts[ST.SL_HIT] / n if n else None,
            "pct_expired": counts[ST.EXPIRED] / n if n else None,
            "mean_ret": float(ret.mean()) if ret.notna().any() else None,
            "mean_ret_optimistic": float(opt.mean()) if opt.notna().any() else None,
            "median_days_to_tp": float(days.median()) if days.notna().any() else None,
            "profit_factor": float(wins / losses) if losses > 0 else None,
            "ambiguous": int(pd.to_numeric(closed["both_touched_same_bar"], errors="coerce").fillna(0).sum()),
            "note": "dati dal vivo (dopo 2026-08-01): descrittivi, nessuna inferenza senza pre-registrazione"}


def outcomes(states: Optional[Sequence[str]] = None, limit: int = 200, ticker: Optional[str] = None,
             path: Optional[Path] = None) -> Dict[str, Any]:
    states = list(states or OUTCOME_STATES)
    with reading(path) as (conn, info):
        if conn is None:
            return {"db": info, "outcomes": [], "n": 0, "summary": summarize([])}
        rows = _rows(conn, states, limit, ticker)
        every = _rows(conn, OUTCOME_STATES, 10 ** 9, ticker)
    return {"db": info, "outcomes": [_pick(r, OUTCOME_FIELDS) for r in rows], "n": len(rows),
            "summary": summarize([_pick(r, OUTCOME_FIELDS) for r in every])}


def monthly(tickers: Optional[Sequence[str]] = None, complete_only: bool = False, fmt: str = "json",
            path: Optional[Path] = None):
    """JSON: dict with rows; CSV: (text or None, db info)."""
    with reading(path) as (conn, info):
        if fmt == "csv":
            if conn is None:
                return None, info
            return ST.export_monthly(conn, "csv", tickers=tickers, complete_only=complete_only), info
        if conn is None:
            return {"db": info, "columns": ST.MONTHLY_COLUMNS, "rows": [], "n": 0, "tickers": []}
        rows = ST.read_monthly(conn, tickers, complete_only)
    return {"db": info, "columns": ST.MONTHLY_COLUMNS, "rows": rows, "n": len(rows),
            "tickers": sorted({r["ticker"] for r in rows})}


def universe() -> Dict[str, Any]:
    """Catalogue -> hard filter -> ISIN de-duplication, offline (the quote-type check of build_universe needs the
    network and is not run here)."""
    cat = U.load_catalogue()
    kept, hard = U.apply_hard_filter(cat)
    funds, dup = U.dedupe_isin(kept)
    cols = ["ticker", "isin", "venue", "currency", "ucits", "distribution", "sector", "role", "index_key", "name"]
    rows = [{c: (bool(r[c]) if c == "ucits" else r.get(c)) for c in cols} for _, r in funds.iterrows()]
    return {"funds": rows, "n_funds": len(rows), "n_listings": int(len(cat)),
            "by_sector": {str(k): int(v) for k, v in funds["sector"].value_counts().sort_index().items()},
            "dropped": [{"ticker": d.ticker, "isin": d.isin, "reason": d.reason} for d in hard + dup]}
