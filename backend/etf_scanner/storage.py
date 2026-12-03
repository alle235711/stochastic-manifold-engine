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
                         trigger (entry price, target = entry * (1 + delta)) and its fate
  signal_events          append-only log of every state change (UPDATE / DELETE abort)

State machine of scanner_signals (`transition` refuses anything else):
  PRE_CLOSE_TRIGGERED --(first passage of the target, etf_scanner.hitting)--> TP_FILLED
  PRE_CLOSE_TRIGGERED --(h_max sessions without a fill)--------------------> EXPIRED
  PRE_CLOSE_TRIGGERED --(path not evaluable h_max + CENSOR_GRACE sessions on)--> CENSORED
TP_FILLED, EXPIRED and CENSORED are final. The tracker re-reads the whole path from
t0 + 1 at every run, so a bar Yahoo fills in later is used; a degenerate bar (data-
quality guard) keeps the signal open with `data_issue` set and, if the path is still
not evaluable after h_max + CENSOR_GRACE sessions, ends it as CENSORED (never guessed).
CENSORED is an addition to the three states of the brief: without it a data hole would
leave a signal open for ever.

Fill convention (= the study): the resting limit counts from session t0 + 1; a touch in
the last minutes of t0 after the pre-close entry is ignored (conservative); gap up ->
fill at the open; MAE as in hitting.py.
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
from etf_scanner import signals as S
from etf_scanner import venues as V

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_DB = BACKEND / "data" / "etf_scanner.db"
DB_ENV = "ETF_SCANNER_DB"

TRIGGERED, TP_FILLED, EXPIRED, CENSORED = "PRE_CLOSE_TRIGGERED", "TP_FILLED", "EXPIRED", "CENSORED"
STATES = (TRIGGERED, TP_FILLED, EXPIRED, CENSORED)
FINAL = (TP_FILLED, EXPIRED, CENSORED)
ALLOWED = {TRIGGERED: (TP_FILLED, EXPIRED, CENSORED)}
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
    k INTEGER, delta REAL NOT NULL, h_max INTEGER NOT NULL,
    triggered_utc TEXT NOT NULL, minutes_to_close REAL, drawdown REAL, range_pos REAL,
    entry_price REAL NOT NULL, target_price_05pct REAL NOT NULL,
    state TEXT NOT NULL CHECK (state IN ({", ".join(repr(s) for s in STATES)})),
    fill_date TEXT, fill_price REAL, days_to_fill INTEGER, gap_fill INTEGER, mae REAL, mae_prior REAL,
    expired_date TEXT, mtm_return REAL, ret_fill REAL, bars_seen INTEGER, data_issue TEXT,
    updated_utc TEXT NOT NULL, payload TEXT,
    PRIMARY KEY (isin, trigger_date));
CREATE TABLE IF NOT EXISTS signal_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, isin TEXT NOT NULL, trigger_date TEXT NOT NULL,
    ts_utc TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL, detail TEXT);
CREATE TRIGGER IF NOT EXISTS signal_events_no_update BEFORE UPDATE ON signal_events
    BEGIN SELECT RAISE(ABORT, 'signal_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS signal_events_no_delete BEFORE DELETE ON signal_events
    BEGIN SELECT RAISE(ABORT, 'signal_events is append-only'); END;
"""


class TransitionError(ValueError):
    pass


def db_path(path: Optional[os.PathLike] = None) -> Path:
    return Path(path or os.environ.get(DB_ENV) or DEFAULT_DB)


def connect(path: Optional[os.PathLike] = None) -> sqlite3.Connection:
    p = db_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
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
    """Store a pre-close trigger (a PreCloseEvaluation or its as_dict()) as PRE_CLOSE_TRIGGERED. Idempotent on
    (isin, trigger_date): the first trigger of the day wins and later scans of the same window return False."""
    d = ev.as_dict() if hasattr(ev, "as_dict") else dict(ev)
    if d.get("triggered") is False or d.get("reasons"):
        raise ValueError("not a trigger: " + ", ".join(d.get("reasons") or []))
    entry, target = _num(d.get("price")), _num(d.get("target_price"))
    if entry is None or target is None or not entry > 0:
        raise ValueError("a trigger needs a positive entry price and a target")
    ts = _now_iso(now if now is not None else d.get("now_utc"))
    row = (d["isin"], d["session"], d["ticker"], d["venue"], d.get("sector"), d.get("name"), d.get("currency"),
           d.get("k"), float(d["delta"]), int(h_max), ts, _num(d.get("minutes_to_close")), _num(d.get("drawdown")),
           _num(d.get("range_pos")), entry, target, TRIGGERED, ts, json.dumps(d, sort_keys=True, default=str))
    cur = conn.execute(
        "INSERT OR IGNORE INTO scanner_signals (isin, trigger_date, ticker, venue, sector, name, currency, k, delta, "
        "h_max, triggered_utc, minutes_to_close, drawdown, range_pos, entry_price, target_price_05pct, state, "
        "updated_utc, payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row)
    if cur.rowcount == 1:
        detail = {"ticker": d["ticker"], "entry_price": entry, "target_price": target}
        _log(conn, d["isin"], d["session"], None, TRIGGERED, detail, ts)
        return True
    return False


def get_signal(conn: sqlite3.Connection, isin: str, trigger_date: str) -> Optional[Dict]:
    r = conn.execute("SELECT * FROM scanner_signals WHERE isin = ? AND trigger_date = ?",
                     (isin, trigger_date)).fetchone()
    return dict(r) if r else None


def list_signals(conn: sqlite3.Connection, states: Optional[Sequence[str]] = None) -> List[Dict]:
    q = "SELECT * FROM scanner_signals"
    args: List = []
    if states:
        q += f" WHERE state IN ({', '.join('?' for _ in states)})"
        args = list(states)
    return [dict(r) for r in conn.execute(q + " ORDER BY trigger_date, isin", args)]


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
    {"state": new state or TRIGGERED, "fields": {...}, "passage": Passage.as_dict()}."""
    h = int(signal["h_max"])
    td = pd.Timestamp(signal["trigger_date"])
    b = bars.loc[bars.index > td].sort_index()
    p = HT.first_passage_path(float(signal["entry_price"]), float(signal["delta"]), b, h_max=h)
    base = {"bars_seen": p.bars_seen, "mae": p.mae, "mae_prior": p.mae_prior}
    if p.status == HT.STATUS_FILLED:
        day = b.index[p.days - 1]
        return {"state": TP_FILLED, "passage": p.as_dict(),
                "fields": {**base, "fill_date": str(day.date()), "fill_price": p.fill_price, "days_to_fill": p.days,
                           "gap_fill": int(p.gap), "ret_fill": p.ret_fill, "data_issue": None}}
    if p.status == HT.STATUS_OPEN:
        day = b.index[h - 1]
        return {"state": EXPIRED, "passage": p.as_dict(),
                "fields": {**base, "expired_date": str(day.date()), "mtm_return": p.mtm_h, "data_issue": None}}
    if p.status == HT.STATUS_CENSORED:
        bad = b.index[p.censor_at - 1]
        issue = f"bar not evaluable on {bad.date()} (session {p.censor_at} after the trigger)"
        if len(b) >= h + CENSOR_GRACE:
            return {"state": CENSORED, "passage": p.as_dict(), "fields": {**base, "data_issue": issue}}
        return {"state": TRIGGERED, "passage": p.as_dict(), "fields": {**base, "data_issue": issue}}
    return {"state": TRIGGERED, "passage": p.as_dict(), "fields": {**base, "data_issue": None}}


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
