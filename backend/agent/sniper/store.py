"""
agent/sniper/store.py — the sniper's own tables in agent_sniper.db.
================================================================================
SQLite WAL (busy_timeout from the config) in backend/data/agent_sniper.db
(env AGENT_SNIPER_DB). The same file also holds the agent Ledger tables of
the books S, S0, BH and their optimistic-fill followers (agent/ledger.py,
schema unchanged, design S7). Tables of this module:

  bars     (ticker, interval, bar_start, bar_end, OHLCV)   UTC strings
  fx       (date, rate)              daily EURUSD closes (closed days only)
  sessions (session, ticker, ...)    peers, spread, fx, hashes frozen at the
                                     first step of the session
  payloads (ticker, bar_end, ...)    market features of a decision bar
  steps    (ticker, bar_end, ...)    one row per processed bar (idempotence)
  events   (ticker, bar_end, book, kind, detail)
  s0_calibration                     frozen S0 thresholds + spread
  meta     (key, value)              replay manifest, data hashes

The store refuses PaperBroker's database and every Elfo v1/v2 database
(neutrality: the sniper never opens them).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import pandas as pd

from agent.config import BACKEND_DIR
from agent.ledger import paper_broker_paths

COLUMNS = ["Open", "High", "Low", "Close", "Volume"]

# Elfo v1 / v2 databases (defaults and env overrides): never opened here.
PROTECTED = {
    "AGENT_LEDGER_DB": "data/agent_ledger.db",
    "AGENT_FEATURES_DB": "data/agent_features.db",
    "AGENT_V2_LEDGER_DB": "data/agent_ledger_v2.db",
    "AGENT_V2_FEATURES_DB": "data/agent_features_v2.db",
    "AGENT_MARKET_CACHE_DB": "data/market_cache.db",
    "AGENT_V2_COMPUTE_CACHE_DB": "data/agent_compute_cache.db",
    "AGENT_V2_INTRADAY_DB": "data/agent_intraday.db",
    "AGENT_V2_REVIEW_DB": "data/agent_review.db",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (
    ticker TEXT NOT NULL, interval TEXT NOT NULL, bar_start TEXT NOT NULL,
    bar_end TEXT NOT NULL, open REAL, high REAL, low REAL,
    close REAL NOT NULL, volume REAL,
    PRIMARY KEY (ticker, interval, bar_start));
CREATE INDEX IF NOT EXISTS bars_end ON bars (ticker, interval, bar_end);
CREATE TABLE IF NOT EXISTS fx (date TEXT PRIMARY KEY, rate REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    session TEXT NOT NULL, ticker TEXT NOT NULL, mode TEXT NOT NULL,
    interval TEXT NOT NULL, peers TEXT NOT NULL, peers_hash TEXT NOT NULL,
    spread REAL, eurusd REAL, config_hash TEXT NOT NULL,
    prompt_hash TEXT, s0_version TEXT, status TEXT NOT NULL, detail TEXT,
    PRIMARY KEY (session, ticker));
CREATE TABLE IF NOT EXISTS payloads (
    ticker TEXT NOT NULL, bar_end TEXT NOT NULL, session TEXT NOT NULL,
    payload TEXT NOT NULL, payload_hash TEXT NOT NULL, diagnostics TEXT,
    compute_ms REAL, PRIMARY KEY (ticker, bar_end));
CREATE TABLE IF NOT EXISTS steps (
    ticker TEXT NOT NULL, bar_end TEXT NOT NULL, session TEXT NOT NULL,
    run_utc TEXT NOT NULL, delay_s REAL, status TEXT NOT NULL, detail TEXT,
    PRIMARY KEY (ticker, bar_end));
CREATE TABLE IF NOT EXISTS events (
    ticker TEXT NOT NULL, bar_end TEXT NOT NULL, session TEXT NOT NULL,
    book TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT,
    PRIMARY KEY (ticker, bar_end, book, kind));
CREATE TABLE IF NOT EXISTS s0_calibration (
    version TEXT PRIMARY KEY, ticker TEXT NOT NULL, interval TEXT NOT NULL,
    window_from TEXT NOT NULL, window_to TEXT NOT NULL, n_obs INTEGER,
    rule TEXT NOT NULL, thresholds TEXT NOT NULL, spread REAL NOT NULL,
    created_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def protected_paths() -> set:
    """Real paths of PaperBroker's and the Elfo v1/v2 databases."""
    out = set(paper_broker_paths())
    for env, rel in PROTECTED.items():
        out.add((BACKEND_DIR / rel).resolve())
        if os.environ.get(env):
            out.add(Path(os.environ[env]).expanduser().resolve())
    return out


def check_path(path: os.PathLike) -> Path:
    p = Path(path).expanduser().resolve()
    if p in protected_paths():
        raise ValueError(f"refusing to open a protected database: {p}")
    return p


def dumps(obj: Any) -> Optional[str]:
    if obj is None:
        return None
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      default=str)


class SniperStore:
    """Sniper tables (thread-safe; WAL)."""

    def __init__(self, path: os.PathLike, busy_timeout_ms: int = 5000,
                 readonly: bool = False):
        self.path = check_path(path)
        self._lock = threading.RLock()
        if readonly:
            self._conn = sqlite3.connect(f"file:{self.path}?mode=ro",
                                         uri=True, check_same_thread=False)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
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
        return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    # ── bars ─────────────────────────────────────────────────────────────
    def put_bars(self, ticker: str, interval: str, df: pd.DataFrame) -> int:
        """df indexed by UTC bar start with a bar_end column + OHLCV."""
        from agent.sniper.clock import fmt
        rows = [(ticker, interval, fmt(s), fmt(r["bar_end"]),
                 *(None if pd.isna(r.get(c)) else float(r[c])
                   for c in COLUMNS))
                for s, r in df.iterrows()]
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT OR REPLACE INTO bars (ticker, interval, bar_start, "
                "bar_end, open, high, low, close, volume) "
                "VALUES (?,?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    def bars(self, ticker: str, interval: str,
             start_utc: Optional[str] = None,
             end_utc: Optional[str] = None) -> pd.DataFrame:
        """Bars with bar_end in (start_utc, end_utc], time-ordered."""
        sql = ("SELECT bar_start, bar_end, open, high, low, close, volume "
               "FROM bars WHERE ticker = ? AND interval = ?")
        args: List[Any] = [ticker, interval]
        if start_utc is not None:
            sql += " AND bar_end > ?"
            args.append(start_utc)
        if end_utc is not None:
            sql += " AND bar_end <= ?"
            args.append(end_utc)
        rows = self._conn.execute(sql + " ORDER BY bar_start",
                                  args).fetchall()
        return bars_frame(rows)

    def bar_tickers(self, interval: str) -> List[str]:
        return [r[0] for r in self._conn.execute(
            "SELECT DISTINCT ticker FROM bars WHERE interval = ? ORDER BY "
            "ticker", (interval,))]

    def bar_sessions(self, ticker: str, interval: str) -> List[str]:
        """NYSE sessions (New York dates) with at least one bar."""
        from agent.sniper.clock import parse, session_of_ts
        days = {str(session_of_ts(parse(r[0]))) for r in self._conn.execute(
            "SELECT bar_start FROM bars WHERE ticker = ? AND interval = ?",
            (ticker, interval))}
        return sorted(days)

    # ── fx ───────────────────────────────────────────────────────────────
    def put_fx(self, rates: Dict[str, float]) -> int:
        with self._lock, self._conn:
            self._conn.executemany("INSERT OR REPLACE INTO fx (date, rate) "
                                   "VALUES (?, ?)", sorted(rates.items()))
        return len(rates)

    def fx_before(self, session: str) -> Optional[float]:
        """Last EURUSD close strictly before the session (causal)."""
        r = self._conn.execute("SELECT rate FROM fx WHERE date < ? ORDER BY "
                               "date DESC LIMIT 1", (session,)).fetchone()
        return float(r[0]) if r else None

    # ── sessions ─────────────────────────────────────────────────────────
    def put_session(self, row: Dict[str, Any]) -> None:
        row = dict(row)
        for k in ("peers", "detail"):
            if k in row and not isinstance(row[k], (str, type(None))):
                row[k] = dumps(row[k])
        cols = ", ".join(row)
        with self._lock, self._conn:
            self._conn.execute(f"INSERT OR REPLACE INTO sessions ({cols}) "
                               f"VALUES ({', '.join('?' for _ in row)})",
                               list(row.values()))

    def session(self, session: str, ticker: str) -> Optional[Dict[str, Any]]:
        r = self._conn.execute("SELECT * FROM sessions WHERE session = ? AND "
                               "ticker = ?", (session, ticker)).fetchone()
        if r is None:
            return None
        d = dict(r)
        d["peers"] = json.loads(d["peers"])
        d["detail"] = json.loads(d["detail"]) if d["detail"] else {}
        return d

    def sessions(self, ticker: Optional[str] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM sessions", []
        if ticker:
            sql += " WHERE ticker = ?"
            args.append(ticker)
        out = []
        for d in self._rows(sql + " ORDER BY session, ticker", args):
            d["peers"] = json.loads(d["peers"])
            d["detail"] = json.loads(d["detail"]) if d["detail"] else {}
            out.append(d)
        return out

    def set_session_status(self, session: str, ticker: str, status: str,
                           detail: Optional[Dict[str, Any]] = None) -> None:
        with self._lock, self._conn:
            if detail is None:
                self._conn.execute("UPDATE sessions SET status = ? WHERE "
                                   "session = ? AND ticker = ?",
                                   (status, session, ticker))
            else:
                self._conn.execute("UPDATE sessions SET status = ?, detail = "
                                   "? WHERE session = ? AND ticker = ?",
                                   (status, dumps(detail), session, ticker))

    # ── payloads ─────────────────────────────────────────────────────────
    def put_payload(self, ticker: str, bar_end: str, session: str,
                    payload: Dict[str, Any], payload_hash: str,
                    diagnostics: Dict[str, Any], compute_ms: float) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO payloads (ticker, bar_end, session, "
                "payload, payload_hash, diagnostics, compute_ms) "
                "VALUES (?,?,?,?,?,?,?)",
                (ticker, bar_end, session,
                 json.dumps(payload, separators=(",", ":")), payload_hash,
                 dumps(diagnostics), float(compute_ms)))

    def payload(self, ticker: str, bar_end: str) -> Optional[Dict[str, Any]]:
        r = self._conn.execute("SELECT * FROM payloads WHERE ticker = ? AND "
                               "bar_end = ?", (ticker, bar_end)).fetchone()
        return _payload_row(r) if r else None

    def payloads(self, ticker: str, session: Optional[str] = None,
                 sessions: Optional[Iterable[str]] = None
                 ) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM payloads WHERE ticker = ?", [ticker]
        if session is not None:
            sql += " AND session = ?"
            args.append(session)
        if sessions is not None:
            ss = list(sessions)
            sql += f" AND session IN ({','.join('?' for _ in ss)})"
            args += ss
        return [_payload_row(r) for r in self._conn.execute(
            sql + " ORDER BY bar_end", args).fetchall()]

    # ── steps and events ─────────────────────────────────────────────────
    def step_done(self, ticker: str, bar_end: str) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM steps WHERE ticker = ? AND bar_end = ? AND "
            "status != 'retry'", (ticker, bar_end)).fetchone() is not None

    def put_step(self, row: Dict[str, Any]) -> None:
        row = dict(row)
        row["detail"] = dumps(row.get("detail"))
        cols = ", ".join(row)
        with self._lock, self._conn:
            self._conn.execute(f"INSERT OR REPLACE INTO steps ({cols}) "
                               f"VALUES ({', '.join('?' for _ in row)})",
                               list(row.values()))

    def steps(self, ticker: str, session: Optional[str] = None
              ) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM steps WHERE ticker = ?", [ticker]
        if session is not None:
            sql += " AND session = ?"
            args.append(session)
        out = self._rows(sql + " ORDER BY bar_end", args)
        for d in out:
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        return out

    def put_event(self, ticker: str, bar_end: str, session: str, book: str,
                  kind: str, detail: Optional[Dict[str, Any]] = None
                  ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO events (ticker, bar_end, session, "
                "book, kind, detail) VALUES (?,?,?,?,?,?)",
                (ticker, bar_end, session, book, kind, dumps(detail)))

    def events(self, ticker: Optional[str] = None,
               session: Optional[str] = None, book: Optional[str] = None,
               kind: Optional[str] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM events WHERE 1 = 1", []
        for col, val in (("ticker", ticker), ("session", session),
                         ("book", book), ("kind", kind)):
            if val is not None:
                sql += f" AND {col} = ?"
                args.append(val)
        out = self._rows(sql + " ORDER BY bar_end, book, kind", args)
        for d in out:
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        return out

    # ── S0 calibration ───────────────────────────────────────────────────
    def put_calibration(self, row: Dict[str, Any]) -> None:
        row = dict(row)
        row["thresholds"] = dumps(row["thresholds"])
        cols = ", ".join(row)
        with self._lock, self._conn:
            self._conn.execute(f"INSERT OR IGNORE INTO s0_calibration "
                               f"({cols}) VALUES "
                               f"({', '.join('?' for _ in row)})",
                               list(row.values()))

    def calibration(self, ticker: str, interval: str, before_session: str
                    ) -> Optional[Dict[str, Any]]:
        """Latest frozen calibration whose window ends before the session."""
        r = self._conn.execute(
            "SELECT * FROM s0_calibration WHERE ticker = ? AND interval = ? "
            "AND window_to < ? ORDER BY window_to DESC, created_utc DESC "
            "LIMIT 1", (ticker, interval, before_session)).fetchone()
        if r is None:
            return None
        d = dict(r)
        d["thresholds"] = json.loads(d["thresholds"])
        return d

    def calibrations(self) -> List[Dict[str, Any]]:
        out = self._rows("SELECT * FROM s0_calibration ORDER BY window_to")
        for d in out:
            d["thresholds"] = json.loads(d["thresholds"])
        return out

    # ── meta ─────────────────────────────────────────────────────────────
    def put_meta(self, key: str, value: Any) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta (key, value) "
                               "VALUES (?, ?)", (key, dumps(value)))

    def meta(self, key: str) -> Any:
        r = self._conn.execute("SELECT value FROM meta WHERE key = ?",
                               (key,)).fetchone()
        return json.loads(r[0]) if r else None

    def content_hash(self, tables: Sequence[str] = ("bars", "fx")) -> str:
        order = {"bars": "ticker, interval, bar_start", "fx": "date",
                 "payloads": "ticker, bar_end", "sessions": "session, ticker",
                 "s0_calibration": "version", "events": "ticker, bar_end, "
                 "book, kind"}
        h = hashlib.sha256()
        for t in tables:
            for row in self._conn.execute(f"SELECT * FROM {t} ORDER BY "
                                          f"{order[t]}"):
                h.update(repr(tuple(row)).encode())
        return h.hexdigest()


def bars_frame(rows) -> pd.DataFrame:
    df = pd.DataFrame([tuple(r) for r in rows],
                      columns=["bar_start", "bar_end"] + COLUMNS)
    idx = pd.to_datetime(df.pop("bar_start")).dt.tz_localize("UTC")
    df.index = pd.DatetimeIndex(idx, name="bar_start")
    df["bar_end"] = pd.to_datetime(df["bar_end"]).dt.tz_localize("UTC")
    return df


def _payload_row(r) -> Dict[str, Any]:
    d = dict(r)
    d["payload"] = json.loads(d["payload"])
    d["diagnostics"] = json.loads(d["diagnostics"]) if d["diagnostics"] \
        else None
    return d
