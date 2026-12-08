"""
etf_scanner/storage.py — SQLite store of the ETF scanner (simulated signals only; no orders).
================================================================================
Database: `backend/data/etf_scanner.db` (env ETF_SCANNER_DB; git-ignored), WAL. It is
separate from every other database of the repo (paper_broker.db, the agent ledgers,
~/dislocation_paper/paper_trading.db are never opened here).

Tables
  monthly_history        one row per (ticker, month): last adjusted close of the month,
                         month return %, max drawdown % inside the month (from the
                         running peak that starts at the previous month-end close),
                         trend R^2 and annualised log slope of the trailing 252 sessions
                         at the month end (signals.trend_metrics), sessions, complete flag
  intraday_bars_archive  closed 5m / 15m bars (Yahoo serves only ~60 days): primary key
                         (ticker, interval, bar_start_utc), first record wins (a later
                         download of the same bar is ignored and counted)
  scanner_signals        one simulated position per (isin, trigger_date): the pre-close
                         trigger with its levels (peak_price, entry_price,
                         take_profit_price = peak * (1 - tp_gap), stop_loss_price =
                         entry * (1 - sl_pct), expected_gain_pct, stop_mode) and its fate
  scanner_signals_v1     (only in a database created before schema 2) the former table with
                         the +0.5 % target, renamed untouched by the migration
  signal_events          append-only log of every state change (UPDATE / DELETE abort)
  scan_runs              one row per Stage-1 run (per venue and target session) and per Stage-2 scan
                         (counts: universe, loaded, candidates, evaluated, signals, errors, duration)
  stage1_candidates      the listings Stage 1 (prefilter.py) passed to Stage 2: regular trend and a
                         drawdown from P_peak >= 2.5 % at the last daily close, per (run, ticker)

State machine of scanner_signals (`transition` refuses anything else):
  PRE_CLOSE_TRIGGERED --(High >= P_tp first, etf_scanner.hitting.double_barrier)--> TP_FILLED
  PRE_CLOSE_TRIGGERED --(stop P_sl first: Low <= P_sl, or Close <= P_sl)---------> SL_HIT
  PRE_CLOSE_TRIGGERED --(h_max sessions without an exit)------------------------> EXPIRED
  PRE_CLOSE_TRIGGERED --(path not evaluable h_max + CENSOR_GRACE sessions on)---> CENSORED
TP_FILLED, SL_HIT, EXPIRED and CENSORED are final. A daily bar that touches both levels
(order inside the bar unknown, intrabar stop) is resolved CONSERVATIVELY as SL_HIT; the
optimistic reading is stored next to it (`outcome_optimistic`, `ret_optimistic`,
`both_touched_same_bar` = 1). With stop_mode "close" the stop is Close <= P_sl, sold at
the close. The tracker re-reads the whole path from t0 + 1 at every run, so a bar Yahoo
fills in later is used; a degenerate bar (data-quality guard) keeps the signal open with
`data_issue` set and, if the path is still not evaluable after h_max + CENSOR_GRACE
sessions, ends it as CENSORED (never guessed): without it a data hole would leave a
signal open for ever.

Exit conventions (hitting.double_barrier): both orders rest from session t0 + 1 (a touch
in the last minutes of t0 after the pre-close entry is ignored); a gap through a level
exits at the open; returns include cash dividends going ex while the position is held;
MAE as in hitting.py.

Schema version: PRAGMA user_version = SCHEMA_VERSION (3). `connect` migrates a version-0
database whose scanner_signals has the former +0.5 % columns by renaming that table to
scanner_signals_v1 (rows untouched, never read by the tracker) and creating the new one.
Schema 3 (additive, no row rewritten except the `stop_pct` backfill): scanner_signals gains
`stop_pct` (the stop distance, = the legacy `sl_pct` it mirrors), `idiosyncratic_flag` (1 = the drop is
isolated: the benchmark of the region fell < 2 % over the same window; 0 = systemic; NULL = benchmark not
evaluable), `benchmark`, `market_drawdown` and `universe_size` (listings scanned when the signal fired),
plus the tables scan_runs and stage1_candidates. An existing version-2 database is migrated in place.
"""

from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from etf_scanner import hitting as HT
from etf_scanner import params as PRM
from etf_scanner import signals as S
from etf_scanner import venues as V

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_DB = BACKEND / "data" / "etf_scanner.db"
DB_ENV = "ETF_SCANNER_DB"

TRIGGERED, TP_FILLED, SL_HIT = "PRE_CLOSE_TRIGGERED", "TP_FILLED", "SL_HIT"
EXPIRED, CENSORED = "EXPIRED", "CENSORED"
STATES = (TRIGGERED, TP_FILLED, SL_HIT, EXPIRED, CENSORED)
FINAL = (TP_FILLED, SL_HIT, EXPIRED, CENSORED)
ALLOWED = {TRIGGERED: (TP_FILLED, SL_HIT, EXPIRED, CENSORED)}
OUTCOME = {HT.DB_TP: TP_FILLED, HT.DB_SL: SL_HIT, HT.DB_EXPIRED: EXPIRED}
SCHEMA_VERSION = 3
SIGNAL_COLUMNS = ["isin", "trigger_date", "ticker", "venue", "sector", "name", "currency", "k", "h_max",
                  "triggered_utc", "minutes_to_close", "drawdown", "range_pos", "peak_price", "entry_price",
                  "take_profit_price", "stop_loss_price", "expected_gain_pct", "tp_gap", "sl_pct", "stop_mode",
                  "state", "exit_date", "exit_price", "days_to_exit", "gap_exit", "ret", "outcome_optimistic",
                  "ret_optimistic", "both_touched_same_bar", "mae", "bars_seen", "data_issue", "updated_utc",
                  "payload", "stop_pct", "idiosyncratic_flag", "benchmark", "market_drawdown", "universe_size"]
V3_COLUMNS = {"stop_pct": "REAL", "idiosyncratic_flag": "INTEGER", "benchmark": "TEXT", "market_drawdown": "REAL",
              "universe_size": "INTEGER"}
DEFAULT_H_MAX = 20
CENSOR_GRACE = 5
MONTHLY_COLUMNS = ["ticker", "isin", "venue", "month", "close", "ret_pct", "max_dd_pct", "trend_r2",
                   "trend_slope_ann", "trend_window", "n_sessions", "complete", "source", "updated_utc"]

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS monthly_history (
    ticker TEXT NOT NULL, isin TEXT, venue TEXT, month TEXT NOT NULL,
    close REAL, ret_pct REAL, max_dd_pct REAL, trend_r2 REAL, trend_slope_ann REAL, trend_window INTEGER,
    n_sessions INTEGER, complete INTEGER NOT NULL DEFAULT 0, source TEXT, updated_utc TEXT NOT NULL,
    PRIMARY KEY (ticker, month));
CREATE TABLE IF NOT EXISTS intraday_bars_archive (
    ticker TEXT NOT NULL, interval TEXT NOT NULL, bar_start_utc TEXT NOT NULL, bar_end_utc TEXT NOT NULL,
    session TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, volume REAL,
    source TEXT, fetched_utc TEXT, recorded_utc TEXT NOT NULL,
    PRIMARY KEY (ticker, interval, bar_start_utc));
CREATE INDEX IF NOT EXISTS ix_bars_session ON intraday_bars_archive (ticker, interval, session);
CREATE TABLE IF NOT EXISTS scanner_signals (
    isin TEXT NOT NULL, trigger_date TEXT NOT NULL,
    ticker TEXT NOT NULL, venue TEXT NOT NULL, sector TEXT, name TEXT, currency TEXT,
    k INTEGER, h_max INTEGER NOT NULL,
    triggered_utc TEXT NOT NULL, minutes_to_close REAL, drawdown REAL, range_pos REAL,
    peak_price REAL NOT NULL, entry_price REAL NOT NULL, take_profit_price REAL NOT NULL,
    stop_loss_price REAL NOT NULL, expected_gain_pct REAL NOT NULL, tp_gap REAL NOT NULL, sl_pct REAL NOT NULL,
    stop_mode TEXT NOT NULL CHECK (stop_mode IN ({", ".join(repr(m) for m in HT.STOP_MODES)})),
    state TEXT NOT NULL CHECK (state IN ({", ".join(repr(s) for s in STATES)})),
    exit_date TEXT, exit_price REAL, days_to_exit INTEGER, gap_exit INTEGER, ret REAL,
    outcome_optimistic TEXT, ret_optimistic REAL, both_touched_same_bar INTEGER, mae REAL,
    bars_seen INTEGER, data_issue TEXT, updated_utc TEXT NOT NULL, payload TEXT,
    stop_pct REAL, idiosyncratic_flag INTEGER, benchmark TEXT, market_drawdown REAL, universe_size INTEGER,
    CHECK (stop_loss_price < entry_price AND entry_price < take_profit_price),
    PRIMARY KEY (isin, trigger_date));
CREATE INDEX IF NOT EXISTS ix_signals_state ON scanner_signals (state, trigger_date);
CREATE TABLE IF NOT EXISTS signal_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, isin TEXT NOT NULL, trigger_date TEXT NOT NULL,
    ts_utc TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL, detail TEXT);
CREATE TRIGGER IF NOT EXISTS signal_events_no_update BEFORE UPDATE ON signal_events
    BEGIN SELECT RAISE(ABORT, 'signal_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS signal_events_no_delete BEFORE DELETE ON signal_events
    BEGIN SELECT RAISE(ABORT, 'signal_events is append-only'); END;
CREATE TABLE IF NOT EXISTS scan_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, stage TEXT NOT NULL CHECK (stage IN ('stage1', 'stage2')),
    started_utc TEXT NOT NULL, finished_utc TEXT, venue TEXT, target_session TEXT, universe_size INTEGER,
    n_loaded INTEGER, n_candidates INTEGER, n_evaluated INTEGER, n_signals INTEGER, n_errors INTEGER,
    duration_s REAL, params TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_runs_stage ON scan_runs (stage, venue, target_session, id);
CREATE TABLE IF NOT EXISTS stage1_candidates (
    run_id INTEGER NOT NULL, ticker TEXT NOT NULL, isin TEXT, venue TEXT NOT NULL, sector TEXT, name TEXT,
    currency TEXT, target_session TEXT NOT NULL, last_session TEXT, last_close REAL, peak_price REAL,
    drawdown REAL, slope_ann REAL, r2 REAL, pct_pos_months REAL, trend_max_dd REAL, trend_basis TEXT,
    PRIMARY KEY (run_id, ticker));
"""


class TransitionError(ValueError):
    pass


def db_path(path: Optional[os.PathLike] = None) -> Path:
    return Path(path or os.environ.get(DB_ENV) or DEFAULT_DB)


def _columns(conn: sqlite3.Connection, table: str) -> List[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


# Additive columns of stage1_candidates (live bar, live_bar.py). They do NOT bump SCHEMA_VERSION: query.open_ro
# refuses a database older than 3 and a read-only reader of a database that has them keeps working, so the ALTER
# runs idempotently on every connect() (a table created by an earlier build lacks them).
STAGE1_LIVE_COLUMNS = {"live_bar_status": "TEXT", "live_price": "REAL", "live_price_ts": "TEXT",
                       "live_volume_missing": "INTEGER", "live_bar_note": "TEXT", "drawdown_closed": "REAL",
                       "candidate_basis": "TEXT"}


def ensure_stage1_live_columns(conn: sqlite3.Connection) -> None:
    have = _columns(conn, "stage1_candidates")
    for col, typ in STAGE1_LIVE_COLUMNS.items():
        if have and col not in have:
            conn.execute(f"ALTER TABLE stage1_candidates ADD COLUMN {col} {typ}")


def migrate(conn: sqlite3.Connection) -> Dict:
    """Bring the database to SCHEMA_VERSION. Version 0 with the former scanner_signals (+0.5 % target): the
    table is renamed scanner_signals_v1 (rows untouched). Returns {"from": v, "to": SCHEMA_VERSION, "legacy": n}."""
    v = int(conn.execute("PRAGMA user_version").fetchone()[0])
    out = {"from": v, "to": SCHEMA_VERSION, "legacy_rows": None}
    if v > SCHEMA_VERSION:
        raise RuntimeError(f"database schema {v} is newer than this code ({SCHEMA_VERSION})")
    if v < SCHEMA_VERSION:
        cols = _columns(conn, "scanner_signals")
        if cols and "take_profit_price" not in cols:
            if _columns(conn, "scanner_signals_v1"):
                raise RuntimeError("scanner_signals_v1 exists already: migrate by hand")
            conn.execute("ALTER TABLE scanner_signals RENAME TO scanner_signals_v1")
            out["legacy_rows"] = int(conn.execute("SELECT COUNT(*) FROM scanner_signals_v1").fetchone()[0])
        conn.executescript(SCHEMA)
        have = _columns(conn, "scanner_signals")
        for col, typ in V3_COLUMNS.items():            # schema 3: additive columns on an existing table
            if col not in have:
                conn.execute(f"ALTER TABLE scanner_signals ADD COLUMN {col} {typ}")
        conn.execute("UPDATE scanner_signals SET stop_pct = sl_pct WHERE stop_pct IS NULL")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    return out


def connect(path: Optional[os.PathLike] = None) -> sqlite3.Connection:
    p = db_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    migrate(conn)
    conn.executescript(SCHEMA)
    ensure_stage1_live_columns(conn)
    return conn


@contextmanager
def opened(path: Optional[os.PathLike] = None) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now_iso(now=None) -> str:
    t = pd.Timestamp(now) if now is not None else pd.Timestamp(datetime.now(timezone.utc))
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return t.isoformat()


def _num(x) -> Optional[float]:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


# ── signals ───────────────────────────────────────────────────────────────
def _log(conn: sqlite3.Connection, isin: str, trigger_date: str, frm: Optional[str], to: str, detail: Mapping,
         ts: str) -> None:
    payload = json.dumps(detail, sort_keys=True, default=str)
    conn.execute("INSERT INTO signal_events (isin, trigger_date, ts_utc, from_state, to_state, detail) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (isin, trigger_date, ts, frm, to, payload))


def record_trigger(conn: sqlite3.Connection, ev, h_max: int = DEFAULT_H_MAX, now=None) -> bool:
    """Store a pre-close trigger (a PreCloseEvaluation or its as_dict()) as PRE_CLOSE_TRIGGERED with its levels.
    Idempotent on (isin, trigger_date): the first trigger of the day wins and later scans of the same window
    return False."""
    d = ev.as_dict() if hasattr(ev, "as_dict") else dict(ev)
    if d.get("triggered") is False or d.get("reasons"):
        raise ValueError("not a trigger: " + ", ".join(d.get("reasons") or []))
    entry = _num(d.get("entry_price", d.get("price")))
    peak, tp, sl = _num(d.get("peak_price")), _num(d.get("take_profit_price")), _num(d.get("stop_loss_price"))
    if entry is None or peak is None or tp is None or sl is None or not 0 < sl < entry < tp:
        raise ValueError("a trigger needs 0 < stop_loss_price < entry_price < take_profit_price and a peak_price")
    gain = _num(d.get("expected_gain_pct"))
    gain = 100.0 * (tp / entry - 1.0) if gain is None else gain
    mode = d.get("stop_mode") or PRM.STOP_MODE
    if mode not in HT.STOP_MODES:          # INSERT OR IGNORE would also swallow a CHECK violation
        raise ValueError(f"stop_mode in {HT.STOP_MODES}")
    stop_pct = float(d.get("stop_pct", d.get("sl_pct", PRM.STOP_PCT)))
    flag = d.get("idiosyncratic_flag")
    ts = _now_iso(now if now is not None else d.get("now_utc"))
    row = {"isin": d["isin"], "trigger_date": d["session"], "ticker": d["ticker"], "venue": d["venue"],
           "sector": d.get("sector"), "name": d.get("name"), "currency": d.get("currency"), "k": d.get("k"),
           "h_max": int(h_max), "triggered_utc": ts, "minutes_to_close": _num(d.get("minutes_to_close")),
           "drawdown": _num(d.get("drawdown")), "range_pos": _num(d.get("range_pos")), "peak_price": peak,
           "entry_price": entry, "take_profit_price": tp, "stop_loss_price": sl, "expected_gain_pct": gain,
           "tp_gap": float(d.get("tp_gap", PRM.TP_GAP)), "sl_pct": stop_pct, "stop_mode": mode,
           "state": TRIGGERED, "updated_utc": ts, "payload": json.dumps(d, sort_keys=True, default=str),
           "stop_pct": stop_pct, "idiosyncratic_flag": None if flag is None else int(bool(flag)),
           "benchmark": d.get("benchmark"), "market_drawdown": _num(d.get("market_drawdown")),
           "universe_size": None if d.get("universe_size") is None else int(d["universe_size"])}
    cur = conn.execute(f"INSERT OR IGNORE INTO scanner_signals ({', '.join(row)}) "
                       f"VALUES ({', '.join('?' for _ in row)})", list(row.values()))
    if cur.rowcount == 1:
        detail = {"ticker": d["ticker"], "peak_price": peak, "entry_price": entry, "take_profit_price": tp,
                  "stop_loss_price": sl, "stop_mode": mode, "stop_pct": stop_pct,
                  "idiosyncratic_flag": row["idiosyncratic_flag"], "universe_size": row["universe_size"]}
        _log(conn, d["isin"], d["session"], None, TRIGGERED, detail, ts)
        return True
    return False


def get_signal(conn: sqlite3.Connection, isin: str, trigger_date: str) -> Optional[Dict]:
    r = conn.execute("SELECT * FROM scanner_signals WHERE isin = ? AND trigger_date = ?",
                     (isin, trigger_date)).fetchone()
    return dict(r) if r else None


def list_signals(conn: sqlite3.Connection, states: Optional[Sequence[str]] = None, newest_first: bool = False,
                 limit: Optional[int] = None) -> List[Dict]:
    q = "SELECT * FROM scanner_signals"
    args: List = []
    if states:
        q += f" WHERE state IN ({', '.join('?' for _ in states)})"
        args = list(states)
    q += " ORDER BY trigger_date DESC, isin" if newest_first else " ORDER BY trigger_date, isin"
    if limit is not None:
        q, args = q + " LIMIT ?", args + [int(limit)]
    return [dict(r) for r in conn.execute(q, args)]


def transition(conn: sqlite3.Connection, isin: str, trigger_date: str, to_state: str, fields: Mapping,
               now=None) -> None:
    """Move a signal to `to_state` with `fields`, logging the event; only ALLOWED moves."""
    cur = get_signal(conn, isin, trigger_date)
    if cur is None:
        raise TransitionError(f"no signal ({isin}, {trigger_date})")
    if to_state not in ALLOWED.get(cur["state"], ()):
        raise TransitionError(f"{cur['state']} -> {to_state} is not allowed")
    ts = _now_iso(now)
    cols = dict(fields)
    cols.update(state=to_state, updated_utc=ts)
    conn.execute(f"UPDATE scanner_signals SET {', '.join(f'{k} = ?' for k in cols)} "
                 "WHERE isin = ? AND trigger_date = ? AND state = ?",
                 [*cols.values(), isin, trigger_date, cur["state"]])
    _log(conn, isin, trigger_date, cur["state"], to_state, dict(fields), ts)


def _note(conn: sqlite3.Connection, isin: str, trigger_date: str, fields: Mapping, now=None) -> None:
    """Update the progress fields of an open signal (no state change, no event)."""
    cols = dict(fields)
    cols["updated_utc"] = _now_iso(now)
    conn.execute(f"UPDATE scanner_signals SET {', '.join(f'{k} = ?' for k in cols)} "
                 "WHERE isin = ? AND trigger_date = ? AND state = ?", [*cols.values(), isin, trigger_date, TRIGGERED])


def decide(signal: Mapping, bars: pd.DataFrame) -> Dict:
    """Pure step of the tracker. `bars`: daily raw bars of the listing's venue sessions AFTER trigger_date that
    are closed (columns open, high, low, close[, dividend]; NaN = degenerate / missing), in order. Returns
    {"state": new state or TRIGGERED, "fields": {...}, "exit": hitting.Exit.as_dict()}."""
    h = int(signal["h_max"])
    td = pd.Timestamp(signal["trigger_date"])
    b = bars.loc[bars.index > td].sort_index()
    x = HT.double_barrier_path(float(signal["entry_price"]), float(signal["take_profit_price"]),
                               float(signal["stop_loss_price"]), b, h_max=h,
                               stop_mode=signal.get("stop_mode") or "intrabar")  # legacy rows: the v2 default
    base = {"bars_seen": x.bars_seen, "mae": x.mae}
    if x.status in (HT.DB_TP, HT.DB_SL):
        day = b.index[x.days - 1]
        return {"state": OUTCOME[x.status], "exit": x.as_dict(),
                "fields": {**base, "exit_date": str(day.date()), "exit_price": x.exit_price, "days_to_exit": x.days,
                           "gap_exit": int(x.gap), "ret": x.ret, "outcome_optimistic": OUTCOME[x.status_opt],
                           "ret_optimistic": x.ret_opt, "both_touched_same_bar": int(x.ambiguous),
                           "data_issue": None}}
    if x.status == HT.DB_EXPIRED:
        day = b.index[h - 1]
        return {"state": EXPIRED, "exit": x.as_dict(),
                "fields": {**base, "exit_date": str(day.date()), "exit_price": _num(b["close"].iloc[h - 1]),
                           "days_to_exit": h, "gap_exit": 0, "ret": x.ret, "outcome_optimistic": EXPIRED,
                           "ret_optimistic": x.ret_opt, "both_touched_same_bar": 0, "data_issue": None}}
    if x.status == HT.DB_CENSORED:
        bad = b.index[x.censor_at - 1]
        issue = f"bar not evaluable on {bad.date()} (session {x.censor_at} after the trigger)"
        if len(b) >= h + CENSOR_GRACE:
            return {"state": CENSORED, "exit": x.as_dict(), "fields": {**base, "data_issue": issue}}
        return {"state": TRIGGERED, "exit": x.as_dict(), "fields": {**base, "data_issue": issue}}
    return {"state": TRIGGERED, "exit": x.as_dict(), "fields": {**base, "data_issue": None}}


def advance(conn: sqlite3.Connection, signal: Mapping, bars: pd.DataFrame, now=None) -> str:
    """Apply `decide` to one open signal; returns the (possibly unchanged) state."""
    out = decide(signal, bars)
    if out["state"] == TRIGGERED:
        _note(conn, signal["isin"], signal["trigger_date"], out["fields"], now)
    else:
        transition(conn, signal["isin"], signal["trigger_date"], out["state"], out["fields"], now)
    return out["state"]


def events(conn: sqlite3.Connection, isin: Optional[str] = None) -> List[Dict]:
    q, args = "SELECT * FROM signal_events", []
    if isin:
        q, args = q + " WHERE isin = ?", [isin]
    return [dict(r) for r in conn.execute(q + " ORDER BY id", args)]


# ── scan runs and Stage-1 candidates ──────────────────────────────────────
def record_scan_run(conn: sqlite3.Connection, stage: str, *, started, finished=None, venue: Optional[str] = None,
                    target_session: Optional[str] = None, universe_size: Optional[int] = None,
                    n_loaded: Optional[int] = None, n_candidates: Optional[int] = None,
                    n_evaluated: Optional[int] = None, n_signals: Optional[int] = None, n_errors: Optional[int] = None,
                    duration_s: Optional[float] = None, params: Optional[Mapping] = None,
                    detail: Optional[Mapping] = None) -> int:
    """One row of scan_runs (stage "stage1" or "stage2"); returns its id."""
    cur = conn.execute(
        "INSERT INTO scan_runs (stage, started_utc, finished_utc, venue, target_session, universe_size, n_loaded, "
        "n_candidates, n_evaluated, n_signals, n_errors, duration_s, params, detail) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (stage, _now_iso(started), None if finished is None else _now_iso(finished), venue, target_session,
         universe_size, n_loaded, n_candidates, n_evaluated, n_signals, n_errors, _num(duration_s),
         None if params is None else json.dumps(params, sort_keys=True, default=str),
         None if detail is None else json.dumps(detail, sort_keys=True, default=str)))
    return int(cur.lastrowid)


STAGE1_COLUMNS = ["ticker", "isin", "venue", "sector", "name", "currency", "target_session", "last_session",
                  "last_close", "peak_price", "drawdown", "slope_ann", "r2", "pct_pos_months", "trend_max_dd",
                  "trend_basis"]
STAGE1_ALL_COLUMNS = STAGE1_COLUMNS + list(STAGE1_LIVE_COLUMNS)     # what record_stage1_rows writes


def _stage1_value(row, col: str):
    v = getattr(row, col)
    return int(v) if col == "live_volume_missing" and v is not None else v


def record_stage1_rows(conn: sqlite3.Connection, venue: str, session: str, rows: Sequence, *, started, finished=None,
                       duration_s: Optional[float] = None, n_errors: int = 0, params: Optional[Mapping] = None,
                       detail: Optional[Mapping] = None) -> int:
    """One Stage-1 run of (venue, session): a scan_runs row (counts from `rows`) and the candidate rows
    (`prefilter.Stage1Row`s with no reason). Used by `record_stage1` and by the live refresh of the pre-close
    window (the newest run of a (venue, session) is the one `stage1_for` returns)."""
    cand = [r for r in rows if r.candidate]
    rid = record_scan_run(conn, "stage1", started=started, finished=finished, venue=venue, target_session=session,
                          universe_size=len(rows), n_loaded=sum(1 for r in rows if "no_daily_data" not in r.reasons),
                          n_candidates=len(cand), n_errors=n_errors, duration_s=duration_s, params=params,
                          detail=detail)
    conn.executemany(
        f"INSERT INTO stage1_candidates (run_id, {', '.join(STAGE1_ALL_COLUMNS)}) "
        f"VALUES (?, {', '.join('?' for _ in STAGE1_ALL_COLUMNS)})",
        [[rid] + [_stage1_value(r, c_) for c_ in STAGE1_ALL_COLUMNS] for r in cand])
    return rid


def record_stage1(conn: sqlite3.Connection, result, params: Optional[Mapping] = None, now=None) -> Dict[str, int]:
    """Store a prefilter.Stage1Result: one scan_runs row per venue (with its counts) and the candidate rows.
    Returns {venue: run_id}."""
    ids: Dict[str, int] = {}
    detail = {"reasons": {k: v for k, v in result.reason_counts().items()}}
    for venue, session in result.sessions.items():
        rows = [r for r in result.rows if r.venue == venue]
        errs = sum(1 for r in rows if r.ticker in result.errors)
        d = dict(detail)
        if any(r.live_bar_status != "disabled" for r in rows):
            d["live_bar"] = {k: sum(1 for r in rows if r.live_bar_status == k)
                             for k in sorted({r.live_bar_status for r in rows})}
        ids[venue] = record_stage1_rows(conn, venue, session, rows, started=result.now_utc, finished=now,
                                        duration_s=result.duration_s, n_errors=errs, params=params, detail=d)
    return ids


def stage1_for(conn: sqlite3.Connection, venue: str, session: str) -> Optional[Dict]:
    """The newest Stage-1 run of (venue, target session): {"run": scan_runs row, "candidates": [rows]};
    None when Stage 1 has not run for it (a run with zero candidates returns an empty list)."""
    run = conn.execute("SELECT * FROM scan_runs WHERE stage = 'stage1' AND venue = ? AND target_session = ? "
                       "ORDER BY id DESC LIMIT 1", (venue, str(session))).fetchone()
    if run is None:
        return None
    cand = [dict(r) for r in conn.execute("SELECT * FROM stage1_candidates WHERE run_id = ? ORDER BY ticker",
                                          (run["id"],))]
    return {"run": dict(run), "candidates": cand}


def latest_runs(conn: sqlite3.Connection, limit: int = 20) -> List[Dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT ?", (int(limit),))]


# ── intraday archive ──────────────────────────────────────────────────────
def archive_intraday(conn: sqlite3.Connection, ticker: str, interval: str, frame: pd.DataFrame, now=None) -> Dict:
    """Insert the closed bars of `frame` (bars.normalize_intraday schema); first record wins. Returns counts."""
    if frame is None or frame.empty:
        return {"ticker": ticker, "interval": interval, "offered": 0, "inserted": 0}
    ts = _now_iso(now)
    rows = []
    for start, r in frame.iterrows():
        vals = [_num(r.get(c)) for c in ("open", "high", "low", "close")]
        if any(v is None for v in vals):
            continue
        fetched = r.get("fetched_utc")
        rows.append((ticker, interval, pd.Timestamp(start).tz_convert("UTC").isoformat(),
                     pd.Timestamp(r["bar_end"]).tz_convert("UTC").isoformat(), str(pd.Timestamp(r["session"]).date()),
                     *vals, _num(r.get("volume")), r.get("source"),
                     None if fetched is None or pd.isna(fetched) else _now_iso(fetched), ts))
    before = conn.total_changes
    conn.executemany("INSERT OR IGNORE INTO intraday_bars_archive (ticker, interval, bar_start_utc, bar_end_utc, "
                     "session, open, high, low, close, volume, source, fetched_utc, recorded_utc) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return {"ticker": ticker, "interval": interval, "offered": len(rows), "inserted": conn.total_changes - before}


def read_intraday(conn: sqlite3.Connection, ticker: str, interval: str, start=None, end=None) -> pd.DataFrame:
    """Archived bars of [start, end) sessions (ISO dates), index bar_start (UTC)."""
    q = "SELECT * FROM intraday_bars_archive WHERE ticker = ? AND interval = ?"
    args: List = [ticker, interval]
    if start is not None:
        q, args = q + " AND session >= ?", args + [str(pd.Timestamp(start).date())]
    if end is not None:
        q, args = q + " AND session < ?", args + [str(pd.Timestamp(end).date())]
    df = pd.read_sql_query(q + " ORDER BY bar_start_utc", conn, params=args)
    if df.empty:
        return df
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("bar_start_utc"), utc=True), name="bar_start")
    df["bar_end"] = pd.to_datetime(df["bar_end_utc"], utc=True)
    df["session"] = pd.to_datetime(df["session"])
    return df.drop(columns=["bar_end_utc"])


def archive_status(conn: sqlite3.Connection) -> List[Dict]:
    return [dict(r) for r in conn.execute(
        "SELECT ticker, interval, COUNT(*) AS bars, MIN(session) AS first_session, MAX(session) AS last_session, "
        "COUNT(DISTINCT session) AS sessions FROM intraday_bars_archive GROUP BY ticker, interval "
        "ORDER BY ticker, interval")]


# ── monthly history ───────────────────────────────────────────────────────
def _month_last_session(venue: str, month: pd.Period) -> pd.Timestamp:
    """Last session of `month` on the venue's calendar (the calendar month end for an unknown venue)."""
    if venue in V.VENUES:
        sess = V.sessions(V.VENUES[venue], month.start_time, month.end_time.normalize())
        if len(sess):
            return sess[-1]
    return month.end_time.normalize()


def monthly_rows(ticker: str, adj_close: pd.Series, isin: str = "", venue: str = "",
                 last_closed: Optional[pd.Timestamp] = None, trend_window: int = S.TREND_WINDOWS["12m"],
                 source: str = "yahoo_adjusted", now=None) -> List[Dict]:
    """One row per calendar month of `adj_close` (venue sessions, NaN = missing): see the module docstring.
    A month is `complete` when a later month is in the series or `last_closed` (the last closed session) is on
    or after the month's last session on the venue's calendar."""
    s = adj_close.astype(float)
    s = s[np.isfinite(s) & (s > 0)]
    if s.empty:
        return []
    ts = _now_iso(now)
    per = s.index.to_period("M")
    out = []
    prev_close = None
    months = list(pd.unique(per))
    for i, m in enumerate(months):
        w = s[per == m]
        start_peak = prev_close if prev_close is not None else float(w.iloc[0])
        peak = np.maximum.accumulate(np.r_[start_peak, w.to_numpy()])[1:]
        mdd = float(np.max(1.0 - w.to_numpy() / peak))
        close = float(w.iloc[-1])
        tm = S.trend_metrics(s.loc[: w.index[-1]], trend_window)
        lc = pd.Timestamp(last_closed) if last_closed is not None else None
        complete = (i < len(months) - 1) or (lc is not None and lc >= _month_last_session(venue, m))
        out.append({"ticker": ticker, "isin": isin, "venue": venue, "month": str(m), "close": close,
                    "ret_pct": None if prev_close is None else 100.0 * (close / prev_close - 1.0),
                    "max_dd_pct": 100.0 * mdd, "trend_r2": None if tm is None else tm.r2,
                    "trend_slope_ann": None if tm is None else tm.slope_ann, "trend_window": trend_window,
                    "n_sessions": int(len(w)), "complete": int(bool(complete)), "source": source, "updated_utc": ts})
        prev_close = close
    return out


def upsert_monthly(conn: sqlite3.Connection, rows: Iterable[Mapping]) -> int:
    """Insert or replace monthly rows (a month is recomputed when more sessions arrive). Returns the row count."""
    rows = list(rows)
    conn.executemany(f"INSERT OR REPLACE INTO monthly_history ({', '.join(MONTHLY_COLUMNS)}) "
                     f"VALUES ({', '.join('?' for _ in MONTHLY_COLUMNS)})",
                     [[r.get(c) for c in MONTHLY_COLUMNS] for r in rows])
    return len(rows)


def read_monthly(conn: sqlite3.Connection, tickers: Optional[Sequence[str]] = None,
                 complete_only: bool = False) -> List[Dict]:
    q, args = "SELECT * FROM monthly_history", []
    cond = []
    if tickers:
        cond.append(f"ticker IN ({', '.join('?' for _ in tickers)})")
        args += list(tickers)
    if complete_only:
        cond.append("complete = 1")
    if cond:
        q += " WHERE " + " AND ".join(cond)
    return [{c: r[c] for c in MONTHLY_COLUMNS} for r in conn.execute(q + " ORDER BY ticker, month", args)]


def export_monthly(conn: sqlite3.Connection, fmt: str, path: Optional[os.PathLike] = None,
                   tickers: Optional[Sequence[str]] = None, complete_only: bool = False) -> str:
    """CSV or JSON text of monthly_history (written to `path` when given). Returns the text."""
    rows = read_monthly(conn, tickers, complete_only)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=MONTHLY_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        text = buf.getvalue()
    elif fmt == "json":
        text = json.dumps(rows, indent=1, sort_keys=False) + "\n"
    else:
        raise ValueError("fmt is csv or json")
    if path is not None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")
    return text
