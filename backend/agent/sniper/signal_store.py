"""
agent/sniper/signal_store.py — tables of the simulated intraday signals in
the sniper database (agent_sniper.db, env AGENT_SNIPER_DB).
================================================================================
Own connection and own tables; the books' tables (agent Ledger, bars, fx,
sessions, payloads, steps, events, s0_calibration, meta) are never written
here, so the books BH/S0/S are identical with the signals on or off:

  signal_bars         (ticker, interval, bar_start, ...)  bars of the signal
                      layer with their source (ibkr | yahoo): IBKR bars never
                      reach the books' `bars` table
  signal_calibration  frozen spread per (ticker, interval) and calibration
                      window (the Sniper calibration sessions)
  signals             one row per signal: score, hypotheses, provisional
                      levels on E_ref, fill and levels on E, null
                      probabilities, H0 expected net, status
                      (pending_fill | open | resolved | void)
  signal_outcomes     first-touch outcome and metrics of a resolved signal
  runner_state        state of the runner process per (ticker, interval)

Reads of the books' `fx` and `decisions` tables (EURUSD for the commission,
the S0 state for the s0_filter rule) are SELECTs only. readonly=True opens
the file with SQLite mode=ro (the API).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import pandas as pd

from agent.sniper.store import check_path, dumps

BAR_COLUMNS = ["open", "high", "low", "close", "volume"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS signal_bars (
    ticker TEXT NOT NULL, interval TEXT NOT NULL, bar_start TEXT NOT NULL,
    bar_end TEXT NOT NULL, open REAL NOT NULL, high REAL NOT NULL,
    low REAL NOT NULL, close REAL NOT NULL, volume REAL,
    source TEXT NOT NULL, fetched_utc TEXT,
    PRIMARY KEY (ticker, interval, bar_start));
CREATE INDEX IF NOT EXISTS signal_bars_end
    ON signal_bars (ticker, interval, bar_end);
CREATE TABLE IF NOT EXISTS signal_calibration (
    version TEXT PRIMARY KEY, ticker TEXT NOT NULL, interval TEXT NOT NULL,
    window_from TEXT NOT NULL, window_to TEXT NOT NULL,
    n_sessions INTEGER NOT NULL, spread REAL NOT NULL, detail TEXT,
    created_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS signals (
    signal_id TEXT PRIMARY KEY, ticker TEXT NOT NULL, interval TEXT NOT NULL,
    rule TEXT NOT NULL, session TEXT NOT NULL, bar_end TEXT NOT NULL,
    slot INTEGER NOT NULL, n_b INTEGER NOT NULL, side TEXT NOT NULL,
    z REAL, z_star REAL NOT NULL, sigma2 REAL NOT NULL, V_k REAL NOT NULL,
    S REAL NOT NULL, H INTEGER NOT NULL, k_tp REAL NOT NULL,
    k_sl REAL NOT NULL, a REAL NOT NULL, b REAL NOT NULL,
    e_ref REAL NOT NULL, tp_ref REAL NOT NULL, sl_ref REAL NOT NULL,
    fill_bar_start TEXT NOT NULL, expiry_bar_end TEXT NOT NULL,
    entry REAL, tp REAL, sl REAL, spread REAL NOT NULL,
    commission_usd REAL NOT NULL, notional REAL NOT NULL,
    p_tp_T REAL NOT NULL, p_sl_T REAL NOT NULL, p_tp_inf REAL NOT NULL,
    ev_h0 REAL NOT NULL, status TEXT NOT NULL, void_reason TEXT,
    data_source TEXT, config_hash TEXT NOT NULL,
    calibration_version TEXT NOT NULL, created_utc TEXT NOT NULL,
    filled_utc TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS signals_by_ticker
    ON signals (ticker, interval, rule, bar_end);
CREATE TABLE IF NOT EXISTS signal_outcomes (
    signal_id TEXT PRIMARY KEY, reason TEXT NOT NULL,
    exit_price REAL NOT NULL, exit_bar_start TEXT NOT NULL,
    gap INTEGER NOT NULL, ambiguous INTEGER NOT NULL,
    optimistic_reason TEXT, optimistic_price REAL,
    optimistic_ret_net_log REAL, bars_used TEXT NOT NULL,
    data_source TEXT, ret_gross_simple REAL NOT NULL,
    ret_gross_log REAL NOT NULL, ret_net_simple REAL NOT NULL,
    ret_net_log REAL NOT NULL, r_multiple REAL NOT NULL,
    tp_hit INTEGER NOT NULL, resolved_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runner_state (
    ticker TEXT NOT NULL, interval TEXT NOT NULL, state TEXT NOT NULL,
    signals_state TEXT, data_source TEXT, fallback_reason TEXT,
    last_bar_end TEXT, last_step_utc TEXT, pid INTEGER, started_utc TEXT,
    detail TEXT, updated_utc TEXT NOT NULL,
    PRIMARY KEY (ticker, interval));
"""

SIGNAL_COLUMNS = (
    "signal_id", "ticker", "interval", "rule", "session", "bar_end", "slot",
    "n_b", "side", "z", "z_star", "sigma2", "V_k", "S", "H", "k_tp", "k_sl",
    "a", "b", "e_ref", "tp_ref", "sl_ref", "fill_bar_start",
    "expiry_bar_end", "entry", "tp", "sl", "spread", "commission_usd",
    "notional", "p_tp_T", "p_sl_T", "p_tp_inf", "ev_h0", "status",
    "void_reason", "data_source", "config_hash", "calibration_version",
    "created_utc", "filled_utc", "detail")


class SignalStore:
    """Signal tables (thread-safe; WAL; readonly -> SQLite mode=ro)."""

    def __init__(self, path: os.PathLike, busy_timeout_ms: int = 5000,
                 readonly: bool = False):
        self.path = check_path(path)
        self.readonly = readonly
        self._lock = threading.RLock()
        if readonly:
            if not Path(self.path).exists():
                raise FileNotFoundError(str(self.path))
            self._conn = sqlite3.connect(f"file:{self.path}?mode=ro",
                                         uri=True, check_same_thread=False)
        else:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.path),
                                         check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        if not readonly:
            self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _rows(self, sql: str, args: Sequence[Any] = ()) -> List[Dict]:
        try:
            return [dict(r) for r in self._conn.execute(sql, args)]
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):          # read-only, empty db
                return []
            raise

    def has_table(self, name: str) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,)).fetchone() is not None

    # ── bars ─────────────────────────────────────────────────────────────
    def put_bars(self, ticker: str, interval: str, df: pd.DataFrame) -> int:
        """df in the BarSource schema (index bar_start UTC)."""
        from agent.sniper.clock import fmt
        rows = []
        for s, r in df.iterrows():
            fetched = r.get("fetched_utc")
            rows.append((ticker, interval, fmt(s), fmt(r["bar_end"]),
                         float(r["open"]), float(r["high"]), float(r["low"]),
                         float(r["close"]),
                         None if pd.isna(r.get("volume")) else
                         float(r["volume"]), str(r["source"]),
                         None if fetched is None or pd.isna(fetched)
                         else fmt(fetched)))
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT OR REPLACE INTO signal_bars (ticker, interval, "
                "bar_start, bar_end, open, high, low, close, volume, source, "
                "fetched_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    def bars(self, ticker: str, interval: str,
             start_utc: Optional[str] = None,
             end_utc: Optional[str] = None) -> pd.DataFrame:
        """Bars with bar_end in (start_utc, end_utc], time-ordered."""
        sql = ("SELECT bar_start, bar_end, open, high, low, close, volume, "
               "source FROM signal_bars WHERE ticker = ? AND interval = ?")
        args: List[Any] = [ticker, interval]
        if start_utc is not None:
            sql += " AND bar_end > ?"
            args.append(start_utc)
        if end_utc is not None:
            sql += " AND bar_end <= ?"
            args.append(end_utc)
        return signal_bars_frame(self._rows(sql + " ORDER BY bar_start",
                                            args))

    def newest_bar(self, ticker: str, interval: str) -> Optional[Dict]:
        r = self._rows("SELECT bar_start, bar_end, source FROM signal_bars "
                       "WHERE ticker = ? AND interval = ? ORDER BY bar_start "
                       "DESC LIMIT 1", (ticker, interval))
        return r[0] if r else None

    def bar_sessions(self, ticker: str, interval: str) -> List[str]:
        from agent.sniper.clock import parse, session_of_ts
        return sorted({str(session_of_ts(parse(r["bar_start"])))
                       for r in self._rows(
                           "SELECT bar_start FROM signal_bars WHERE ticker = "
                           "? AND interval = ?", (ticker, interval))})

    # ── books' tables, read only ─────────────────────────────────────────
    def fx_before(self, session: str) -> Optional[float]:
        r = self._rows("SELECT rate FROM fx WHERE date < ? ORDER BY date "
                       "DESC LIMIT 1", (session,))
        return float(r[0]["rate"]) if r else None

    def s0_stance(self, ticker: str, session_open: str, bar_end: str
                  ) -> Optional[str]:
        """Latest decision of book S0:<ticker> in [session open, bar_end]."""
        r = self._rows("SELECT stance FROM decisions WHERE book = ? AND "
                       "as_of >= ? AND as_of <= ? ORDER BY as_of DESC "
                       "LIMIT 1", (f"S0:{ticker}", session_open, bar_end))
        return r[0]["stance"] if r else None

    # ── calibration ──────────────────────────────────────────────────────
    def put_calibration(self, row: Dict[str, Any]) -> None:
        row = dict(row)
        row["detail"] = dumps(row.get("detail"))
        cols = ", ".join(row)
        with self._lock, self._conn:
            self._conn.execute(f"INSERT OR IGNORE INTO signal_calibration "
                               f"({cols}) VALUES "
                               f"({', '.join('?' for _ in row)})",
                               list(row.values()))

    def calibration(self, ticker: str, interval: str, before_session: str
                    ) -> Optional[Dict[str, Any]]:
        r = self._rows("SELECT * FROM signal_calibration WHERE ticker = ? "
                       "AND interval = ? AND window_to < ? ORDER BY "
                       "window_to DESC, created_utc DESC LIMIT 1",
                       (ticker, interval, before_session))
        if not r:
            return None
        d = r[0]
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        return d

    # ── signals ──────────────────────────────────────────────────────────
    def insert_signal(self, row: Dict[str, Any]) -> bool:
        row = {k: row.get(k) for k in SIGNAL_COLUMNS}
        row["detail"] = dumps(row["detail"])
        with self._lock, self._conn:
            cur = self._conn.execute(
                f"INSERT OR IGNORE INTO signals ({', '.join(row)}) VALUES "
                f"({', '.join('?' for _ in row)})", list(row.values()))
        return cur.rowcount == 1

    def update_signal(self, signal_id: str, **fields) -> None:
        if "detail" in fields:
            fields["detail"] = dumps(fields["detail"])
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE signals SET {sets} WHERE signal_id "
                               f"= ?", [*fields.values(), signal_id])

    def signals(self, ticker: Optional[str] = None,
                interval: Optional[str] = None, rule: Optional[str] = None,
                status: Optional[Sequence[str]] = None,
                since: Optional[str] = None, limit: Optional[int] = None
                ) -> List[Dict[str, Any]]:
        """Signals newest first, joined with their outcome (if any)."""
        sql = ("SELECT s.*, o.reason AS out_reason, o.exit_price, "
               "o.exit_bar_start, o.gap, o.ambiguous, o.optimistic_reason, "
               "o.optimistic_price, o.optimistic_ret_net_log, o.bars_used, "
               "o.data_source AS out_source, o.ret_gross_simple, "
               "o.ret_gross_log, o.ret_net_simple, o.ret_net_log, "
               "o.r_multiple, o.tp_hit, o.resolved_utc FROM signals s LEFT "
               "JOIN signal_outcomes o ON o.signal_id = s.signal_id "
               "WHERE 1 = 1")
        args: List[Any] = []
        for col, val in (("s.ticker", ticker), ("s.interval", interval),
                         ("s.rule", rule)):
            if val is not None:
                sql += f" AND {col} = ?"
                args.append(val)
        if status:
            sql += f" AND s.status IN ({','.join('?' for _ in status)})"
            args += list(status)
        if since is not None:
            sql += " AND s.bar_end >= ?"
            args.append(since)
        sql += " ORDER BY s.bar_end DESC"
        if limit is not None:
            sql += " LIMIT ?"
            args.append(int(limit))
        out = self._rows(sql, args)
        for d in out:
            d["detail"] = json.loads(d["detail"]) if d.get("detail") \
                else None
        return out

    def put_outcome(self, signal_id: str, outcome: Dict[str, Any],
                    data_source: Optional[str], resolved_utc: str) -> None:
        row = {"signal_id": signal_id, **outcome,
               "data_source": data_source, "resolved_utc": resolved_utc}
        row["gap"] = int(bool(row["gap"]))
        row["ambiguous"] = int(bool(row["ambiguous"]))
        cols = ", ".join(row)
        with self._lock, self._conn:
            self._conn.execute(f"INSERT OR REPLACE INTO signal_outcomes "
                               f"({cols}) VALUES "
                               f"({', '.join('?' for _ in row)})",
                               list(row.values()))
            self._conn.execute("UPDATE signals SET status = 'resolved' "
                               "WHERE signal_id = ?", (signal_id,))

    # ── runner state ─────────────────────────────────────────────────────
    def put_runner_state(self, ticker: str, interval: str, state: str,
                         updated_utc: str, **fields) -> None:
        cur = self.runner_state(ticker, interval) or {}
        row = {"ticker": ticker, "interval": interval, "state": state,
               "updated_utc": updated_utc}
        for k in ("signals_state", "data_source", "fallback_reason",
                  "last_bar_end", "last_step_utc", "pid", "started_utc"):
            row[k] = fields[k] if k in fields else cur.get(k)
        detail = dict(cur.get("detail") or {})
        detail.update(fields.get("detail") or {})
        row["detail"] = dumps(detail)
        cols = ", ".join(row)
        with self._lock, self._conn:
            self._conn.execute(f"INSERT OR REPLACE INTO runner_state "
                               f"({cols}) VALUES "
                               f"({', '.join('?' for _ in row)})",
                               list(row.values()))

    def runner_state(self, ticker: Optional[str] = None,
                     interval: Optional[str] = None
                     ) -> Optional[Dict[str, Any]]:
        sql, args = "SELECT * FROM runner_state WHERE 1 = 1", []
        if ticker is not None:
            sql += " AND ticker = ?"
            args.append(ticker)
        if interval is not None:
            sql += " AND interval = ?"
            args.append(interval)
        r = self._rows(sql + " ORDER BY updated_utc DESC LIMIT 1", args)
        if not r:
            return None
        d = r[0]
        d["detail"] = json.loads(d["detail"]) if d["detail"] else {}
        return d

    def content_hash(self) -> str:
        import hashlib
        h = hashlib.sha256()
        for t, order in (("signals", "signal_id"),
                         ("signal_outcomes", "signal_id")):
            for row in self._conn.execute(f"SELECT * FROM {t} ORDER BY "
                                          f"{order}"):
                h.update(repr(tuple(row)).encode())
        return h.hexdigest()


def signal_bars_frame(rows: Sequence[Dict[str, Any]]) -> pd.DataFrame:
    cols = ["bar_start", "bar_end", *BAR_COLUMNS, "source"]
    df = pd.DataFrame([[r[c] for c in cols] for r in rows], columns=cols)
    idx = pd.to_datetime(df.pop("bar_start")).dt.tz_localize("UTC")
    df.index = pd.DatetimeIndex(idx, name="bar_start")
    df["bar_end"] = pd.to_datetime(df["bar_end"]).dt.tz_localize("UTC")
    for c in BAR_COLUMNS:
        df[c] = df[c].astype(float)
    return df
