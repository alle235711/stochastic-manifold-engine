"""
agent/data/market_cache.py — local market cache of the Elfo DSS v2 (ADR-09).
================================================================================
SQLite (WAL, busy_timeout) at backend/data/market_cache.db (env
AGENT_MARKET_CACHE_DB). Tables:
  daily   (ticker, date, open, high, low, close, volume)   auto-adjusted bars
  h60     (ticker, bar_start, bar_end, open, high, low, close, volume)
          times are UTC "YYYY-MM-DD HH:MM:SS"; bar_end = min(start + 60 min,
          session close) (early closes from agent.nyse)
  status  (ticker, interval, data_missing, reason, n_rows, last_attempt_utc,
           last_ok_utc)
  fetch_log (one row per refresh: interval, tickers, missing, seconds)

Refresh (network, injectable fetcher with the yf.download signature):
batches of 50 tickers, three attempts with exponential backoff (1, 2, 4 s).
Daily bars are fetched incrementally from the last cached date minus an
overlap of 10 calendar days; if the overlap disagrees with the cache (Yahoo
re-adjusted the history after a dividend or split) the ticker's whole
history is fetched again and replaced. A ticker the source does not return
keeps its cached rows and is flagged data_missing.

Closed-bar rule: a daily bar of day d is stored only when now >= close(d) +
grace; a 60m bar only when bar_end <= now - grace (yfinance also returns the
bar in progress, which is dropped). Observed delays (now - bar_end of the
newest closed bar) are recorded in the fetch log.

Providers: CacheProvider serves the cycle (FrameProvider interface: bars,
eurusd, sessions) plus intraday(); HistoricalCacheProvider is the replay
provider over a frozen copy with an explicit data horizon: any request past
it, or any bar after the requested time, raises LookAheadError (anti
look-ahead, an AssertionError subclass that survives python -O). Worker
processes read OHLCV by ticker through read_daily() on a read-only
connection (ADR-01).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from agent.config import BACKEND_DIR
from agent.ledger import paper_broker_paths
from agent.nyse import NY, is_session, session_close
from agent.providers import COLUMNS, FrameProvider, LookAheadError

CACHE_ENV = "AGENT_MARKET_CACHE_DB"
DEFAULT_CACHE = BACKEND_DIR / "data" / "market_cache.db"
BATCH = 50
ATTEMPTS = 3
OVERLAP_DAYS = 10
DRIFT_RTOL = 1e-6
DEFAULT_START = "2019-01-02"
FX_SYMBOL = "EURUSD=X"
TS_FMT = "%Y-%m-%d %H:%M:%S"
ERROR_CHARS = 300               # fetch_log: message of a failed attempt

log = logging.getLogger("agent.data.market_cache")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily (
    ticker TEXT NOT NULL, date TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL NOT NULL, volume REAL,
    PRIMARY KEY (ticker, date));
CREATE TABLE IF NOT EXISTS h60 (
    ticker TEXT NOT NULL, bar_start TEXT NOT NULL, bar_end TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL NOT NULL, volume REAL,
    PRIMARY KEY (ticker, bar_start));
CREATE TABLE IF NOT EXISTS status (
    ticker TEXT NOT NULL, interval TEXT NOT NULL,
    data_missing INTEGER NOT NULL, reason TEXT, n_rows INTEGER,
    last_attempt_utc TEXT, last_ok_utc TEXT,
    PRIMARY KEY (ticker, interval));
CREATE TABLE IF NOT EXISTS fetch_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, interval TEXT NOT NULL,
    started_utc TEXT NOT NULL, seconds REAL NOT NULL,
    n_tickers INTEGER NOT NULL, n_missing INTEGER NOT NULL,
    detail TEXT);
"""


def resolve_cache_path(path: Optional[os.PathLike] = None) -> Path:
    raw = path or os.environ.get(CACHE_ENV) or DEFAULT_CACHE
    return Path(raw).expanduser().resolve()


def yahoo_symbol(ticker: str) -> str:
    """Class shares use a dash on Yahoo (BRK.B -> BRK-B)."""
    return ticker.replace(".", "-")


def _utc(ts) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _fmt(ts) -> str:
    return _utc(ts).strftime(TS_FMT)


def day_close(day) -> datetime:
    """Close of a day: the session close, 16:00 New York otherwise (FX)."""
    d = pd.Timestamp(day).date()
    if is_session(d):
        return session_close(d)
    return datetime(d.year, d.month, d.day, 16, 0, tzinfo=NY)


def h60_bar_end(start) -> pd.Timestamp:
    """End of a 60m bar: start + 60 min, capped at the session close."""
    s = _utc(start)
    close = pd.Timestamp(day_close(s.tz_convert(NY).date())).tz_convert(
        "UTC")
    return min(s + pd.Timedelta(hours=1), close)


def closed_daily(df: pd.DataFrame, now: datetime,
                 grace: timedelta) -> pd.DataFrame:
    keep = [pd.Timestamp(day_close(d)) + grace <= pd.Timestamp(now)
            for d in df.index]
    return df.loc[keep]


def closed_h60(df: pd.DataFrame, now: datetime,
               grace: timedelta) -> pd.DataFrame:
    """Rows (indexed by UTC bar start) whose bar_end <= now - grace."""
    if df.empty:
        return df.assign(bar_end=pd.Series(dtype="datetime64[ns, UTC]"))
    ends = [h60_bar_end(s) for s in df.index]
    out = df.assign(bar_end=ends)
    return out.loc[out["bar_end"] <= _utc(now) - grace]


def _split(raw: pd.DataFrame, symbols: Sequence[str]
           ) -> Dict[str, pd.DataFrame]:
    """yf.download(group_by='ticker') output -> {yahoo symbol: frame}."""
    out: Dict[str, pd.DataFrame] = {}
    if raw is None or raw.empty:
        return out
    for s in symbols:
        if isinstance(raw.columns, pd.MultiIndex):
            if s not in raw.columns.get_level_values(0):
                continue
            df = raw[s]
        elif len(symbols) == 1:
            df = raw
        else:
            continue
        if "Close" not in df.columns:
            continue
        df = df[[c for c in COLUMNS if c in df.columns]].dropna(
            subset=["Close"])
        if not df.empty:
            out[s] = df.loc[~df.index.duplicated(keep="last")].sort_index()
    return out


def yf_fetcher(symbols: Sequence[str], **kw) -> pd.DataFrame:
    """The default fetcher: one yf.download call (network)."""
    import yfinance as yf
    return yf.download(list(symbols), progress=False, threads=True,
                       group_by="ticker", auto_adjust=True, **kw)


def fetch_with_retry(fetcher: Callable[..., pd.DataFrame],
                     symbols: Sequence[str], attempts: int = ATTEMPTS,
                     sleep: Callable[[float], None] = time.sleep,
                     errors: Optional[List[str]] = None, **kw
                     ) -> Tuple[Dict[str, pd.DataFrame], List[str]]:
    """{yahoo symbol: frame} with exponential backoff; retries only the
    symbols still missing; returns the frames and the symbols never served.
    A failed attempt appends "attempt k: Type: message" to `errors` (the
    refresh writes them to fetch_log), so a systematic source failure is
    distinguishable from "no rows".
    """
    todo = list(symbols)
    got: Dict[str, pd.DataFrame] = {}
    for k in range(attempts):
        try:
            raw = fetcher(todo, **kw)
            got.update(_split(raw, todo))
        except Exception as exc:                  # network, parsing
            msg = f"attempt {k + 1}: {type(exc).__name__}: {exc}"
            log.warning("fetch of %d symbols failed, %s", len(todo), msg)
            if errors is not None:
                errors.append(msg[:ERROR_CHARS])
        todo = [s for s in todo if s not in got]
        if not todo:
            break
        if k + 1 < attempts:
            sleep(2.0 ** k)
    return got, todo


class MarketCache:
    """The local cache (thread-safe; many readers, one writer at a time)."""

    def __init__(self, path: Optional[os.PathLike] = None,
                 busy_timeout_ms: int = 5000, readonly: bool = False):
        self.path = resolve_cache_path(path)
        if self.path in paper_broker_paths():
            raise ValueError("refusing to open PaperBroker's database")
        self.readonly = readonly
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
        self._conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        if not readonly:
            self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ── writes ───────────────────────────────────────────────────────────
    def put_daily(self, ticker: str, df: pd.DataFrame,
                  replace: bool = False) -> int:
        rows = [(ticker, str(pd.Timestamp(d).date()),
                 *(None if pd.isna(r[c]) else float(r[c]) for c in COLUMNS))
                for d, r in df.iterrows()]
        with self._lock, self._conn:
            if replace:
                self._conn.execute("DELETE FROM daily WHERE ticker = ?",
                                   (ticker,))
            self._conn.executemany(
                "INSERT OR REPLACE INTO daily (ticker, date, open, high, "
                "low, close, volume) VALUES (?,?,?,?,?,?,?)", rows)
        return len(rows)

    def put_h60(self, ticker: str, df: pd.DataFrame) -> int:
        """df indexed by UTC bar start with a bar_end column."""
        rows = [(ticker, _fmt(s), _fmt(r["bar_end"]),
                 *(None if pd.isna(r[c]) else float(r[c]) for c in COLUMNS))
                for s, r in df.iterrows()]
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT OR REPLACE INTO h60 (ticker, bar_start, bar_end, "
                "open, high, low, close, volume) VALUES (?,?,?,?,?,?,?,?)",
                rows)
        return len(rows)

    def set_status(self, ticker: str, interval: str, missing: bool,
                   reason: Optional[str], now: datetime) -> None:
        table = "daily" if interval == "1d" else "h60"
        n = self._conn.execute(f"SELECT COUNT(*) FROM {table} WHERE "
                               "ticker = ?", (ticker,)).fetchone()[0]
        ts = _fmt(now)
        with self._lock, self._conn:
            prev = self._conn.execute(
                "SELECT last_ok_utc FROM status WHERE ticker = ? AND "
                "interval = ?", (ticker, interval)).fetchone()
            ok = prev[0] if (prev and missing) else (None if missing else ts)
            self._conn.execute(
                "INSERT OR REPLACE INTO status (ticker, interval, "
                "data_missing, reason, n_rows, last_attempt_utc, "
                "last_ok_utc) VALUES (?,?,?,?,?,?,?)",
                (ticker, interval, int(missing), reason, int(n), ts, ok))

    def log_fetch(self, interval: str, started: datetime, seconds: float,
                  n_tickers: int, missing: Sequence[str],
                  detail: Dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO fetch_log (interval, started_utc, seconds, "
                "n_tickers, n_missing, detail) VALUES (?,?,?,?,?,?)",
                (interval, _fmt(started), float(seconds), int(n_tickers),
                 len(missing), json.dumps({"missing": list(missing),
                                           **detail}, sort_keys=True)))

    # ── reads ────────────────────────────────────────────────────────────
    def daily(self, ticker: str, as_of: Optional[str] = None
              ) -> pd.DataFrame:
        return read_daily_conn(self._conn, ticker, as_of)

    def last_daily(self, ticker: str) -> Optional[str]:
        row = self._conn.execute("SELECT MAX(date) FROM daily WHERE "
                                 "ticker = ?", (ticker,)).fetchone()
        return row[0] if row else None

    def tickers(self, interval: str = "1d") -> List[str]:
        table = "daily" if interval == "1d" else "h60"
        return [r[0] for r in self._conn.execute(
            f"SELECT DISTINCT ticker FROM {table} ORDER BY ticker")]

    def h60(self, ticker: str, start_utc: Optional[str] = None,
            end_utc: Optional[str] = None) -> pd.DataFrame:
        """Bars with bar_end in (start_utc, end_utc] (UTC strings)."""
        sql = ("SELECT bar_start, bar_end, open, high, low, close, volume "
               "FROM h60 WHERE ticker = ?")
        args: List[Any] = [ticker]
        if start_utc is not None:
            sql += " AND bar_end > ?"
            args.append(start_utc)
        if end_utc is not None:
            sql += " AND bar_end <= ?"
            args.append(end_utc)
        rows = self._conn.execute(sql + " ORDER BY bar_start",
                                  args).fetchall()
        df = pd.DataFrame(rows, columns=["bar_start", "bar_end"] + COLUMNS)
        idx = pd.to_datetime(df.pop("bar_start")).dt.tz_localize("UTC")
        df.index = pd.DatetimeIndex(idx, name="bar_start")
        df["bar_end"] = pd.to_datetime(df["bar_end"]).dt.tz_localize("UTC")
        return df

    def status(self) -> List[Dict[str, Any]]:
        cur = self._conn.execute("SELECT * FROM status ORDER BY interval, "
                                 "ticker")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def fetch_log(self, limit: int = 20) -> List[Dict[str, Any]]:
        cur = self._conn.execute("SELECT * FROM fetch_log ORDER BY id DESC "
                                 "LIMIT ?", (int(limit),))
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def content_hash(self, tables: Sequence[str] = ("daily", "h60")) -> str:
        h = hashlib.sha256()
        order = {"daily": "ticker, date", "h60": "ticker, bar_start"}
        for t in tables:
            for row in self._conn.execute(f"SELECT * FROM {t} ORDER BY "
                                          f"{order[t]}"):
                h.update(repr(tuple(row)).encode())
        return h.hexdigest()

    def summary(self) -> Dict[str, Any]:
        out = {}
        for t in ("daily", "h60"):
            r = self._conn.execute(
                f"SELECT COUNT(*), COUNT(DISTINCT ticker), MIN("
                f"{'date' if t == 'daily' else 'bar_start'}), MAX("
                f"{'date' if t == 'daily' else 'bar_end'}) FROM {t}"
            ).fetchone()
            out[t] = {"rows": r[0], "tickers": r[1], "first": r[2],
                      "last": r[3]}
        out["data_missing"] = [
            f"{s['ticker']}:{s['interval']}" for s in self.status()
            if s["data_missing"]]
        return out


def read_daily_conn(conn: sqlite3.Connection, ticker: str,
                    as_of: Optional[str] = None) -> pd.DataFrame:
    sql = ("SELECT date, open, high, low, close, volume FROM daily WHERE "
           "ticker = ?")
    args: List[Any] = [ticker]
    if as_of is not None:
        sql += " AND date <= ?"
        args.append(str(pd.Timestamp(as_of).date()))
    rows = conn.execute(sql + " ORDER BY date", args).fetchall()
    df = pd.DataFrame(rows, columns=["date"] + COLUMNS)
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("date")))
    df.index.name = None
    return df


def read_daily(path: os.PathLike, ticker: str,
               as_of: Optional[str] = None) -> pd.DataFrame:
    """One ticker's daily bars up to as_of (read-only; worker processes)."""
    conn = sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        df = read_daily_conn(conn, ticker, as_of)
    finally:
        conn.close()
    if as_of is not None and not (df.empty or
                                  df.index.max() <= pd.Timestamp(as_of)):
        raise LookAheadError("look-ahead bar")
    return df


# ── refresh (network through the injected fetcher) ───────────────────────
def _normalise_daily(df: pd.DataFrame) -> pd.DataFrame:
    idx = pd.to_datetime(df.index)
    if idx.tz is not None:
        idx = idx.tz_convert(NY).tz_localize(None)
    df = df.copy()
    df.index = idx.normalize()
    return df.loc[~df.index.duplicated(keep="last")].sort_index()


def _normalise_h60(df: pd.DataFrame) -> pd.DataFrame:
    idx = pd.to_datetime(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert(
        "UTC")
    df = df.copy()
    df.index = idx
    return df.loc[~df.index.duplicated(keep="last")].sort_index()


def _drifted(cache: MarketCache, ticker: str, new: pd.DataFrame) -> bool:
    """The overlap of a fresh download disagrees with the cached closes."""
    if new.empty:
        return False
    old = cache.daily(ticker)
    common = old.index.intersection(new.index)
    if common.empty:
        return cache.last_daily(ticker) is not None
    a = old.loc[common, "Close"].to_numpy(dtype=float)
    b = new.loc[common, "Close"].to_numpy(dtype=float)
    return bool((abs(a - b) > DRIFT_RTOL * abs(a)).any())


def refresh_daily(cache: MarketCache, tickers: Sequence[str],
                  now: Optional[datetime] = None,
                  fetcher: Callable[..., pd.DataFrame] = yf_fetcher,
                  start: str = DEFAULT_START, batch: int = BATCH,
                  grace: timedelta = timedelta(minutes=3),
                  sleep: Callable[[float], None] = time.sleep
                  ) -> Dict[str, Any]:
    """Incremental daily refresh of `tickers` (see the module docstring)."""
    now = now or datetime.now(timezone.utc)
    t0 = time.monotonic()
    end = str((pd.Timestamp(now).tz_convert(NY).date()
               + timedelta(days=1)))
    groups: Dict[str, List[str]] = {}
    for t in tickers:
        last = cache.last_daily(t)
        s = start if last is None else str(
            (pd.Timestamp(last) - pd.Timedelta(days=OVERLAP_DAYS)).date())
        groups.setdefault(s, []).append(t)
    missing, drifted, stored, errors = [], [], 0, []
    for s, ts in sorted(groups.items()):
        for i in range(0, len(ts), batch):
            chunk = ts[i:i + batch]
            ymap = {yahoo_symbol(t): t for t in chunk}
            got, lost = fetch_with_retry(fetcher, list(ymap), sleep=sleep,
                                         errors=errors, start=s, end=end,
                                         interval="1d")
            for y in lost:
                missing.append(ymap[y])
                cache.set_status(ymap[y], "1d", True, "no_rows", now)
            for y, df in got.items():
                t = ymap[y]
                df = closed_daily(_normalise_daily(df), now, grace)
                if s != start and _drifted(cache, t, df):
                    drifted.append(t)
                    continue
                stored += cache.put_daily(t, df)
                cache.set_status(t, "1d", False, None, now)
    for i in range(0, len(drifted), batch):
        chunk = drifted[i:i + batch]
        ymap = {yahoo_symbol(t): t for t in chunk}
        got, lost = fetch_with_retry(fetcher, list(ymap), sleep=sleep,
                                     errors=errors, start=start, end=end,
                                     interval="1d")
        for y in lost:
            missing.append(ymap[y])
            cache.set_status(ymap[y], "1d", True, "refetch_failed", now)
        for y, df in got.items():
            stored += cache.put_daily(
                ymap[y], closed_daily(_normalise_daily(df), now, grace),
                replace=True)
            cache.set_status(ymap[y], "1d", False, "readjusted", now)
    secs = time.monotonic() - t0
    cache.log_fetch("1d", now, secs, len(tickers), missing,
                    {"drifted": drifted, "rows": stored,
                     **({"errors": errors} if errors else {})})
    return {"interval": "1d", "tickers": len(tickers), "missing": missing,
            "drifted": drifted, "rows": stored, "seconds": secs}


def refresh_h60(cache: MarketCache, tickers: Sequence[str],
                now: Optional[datetime] = None,
                fetcher: Callable[..., pd.DataFrame] = yf_fetcher,
                period: str = "5d", batch: int = BATCH,
                grace: timedelta = timedelta(minutes=3),
                sleep: Callable[[float], None] = time.sleep
                ) -> Dict[str, Any]:
    """60m refresh: closed bars only, observed availability delay."""
    now = now or datetime.now(timezone.utc)
    t0 = time.monotonic()
    missing, stored, newest, errors = [], 0, None, []
    for i in range(0, len(tickers), batch):
        chunk = list(tickers[i:i + batch])
        ymap = {yahoo_symbol(t): t for t in chunk}
        got, lost = fetch_with_retry(fetcher, list(ymap), sleep=sleep,
                                     errors=errors, period=period,
                                     interval="60m")
        for y in lost:
            missing.append(ymap[y])
            cache.set_status(ymap[y], "60m", True, "no_rows", now)
        for y, df in got.items():
            df = closed_h60(_normalise_h60(df), now, grace)
            stored += cache.put_h60(ymap[y], df)
            cache.set_status(ymap[y], "60m", False, None, now)
            if not df.empty:
                e = df["bar_end"].max()
                newest = e if newest is None else max(newest, e)
    secs = time.monotonic() - t0
    delay = None if newest is None else float(
        (_utc(now) - newest).total_seconds())
    cache.log_fetch("60m", now, secs, len(tickers), missing,
                    {"rows": stored, "newest_bar_end": None if newest is None
                     else _fmt(newest), "delay_s": delay,
                     **({"errors": errors} if errors else {})})
    return {"interval": "60m", "tickers": len(tickers), "missing": missing,
            "rows": stored, "seconds": secs,
            "newest_bar_end": None if newest is None else _fmt(newest),
            "delay_s": delay}


# ── providers ────────────────────────────────────────────────────────────
class CacheProvider(FrameProvider):
    """FrameProvider over the market cache (loaded at construction)."""

    def __init__(self, cache: MarketCache, symbols: Sequence[str],
                 fx_symbol: str = FX_SYMBOL,
                 grace: timedelta = timedelta(minutes=3)):
        frames = {s: cache.daily(s) for s in symbols}
        frames = {s: f for s, f in frames.items() if not f.empty}
        fx = cache.daily(fx_symbol)
        super().__init__(frames, fx["Close"] if not fx.empty else None)
        self.cache = cache
        self.grace = grace

    def intraday(self, symbols: Sequence[str], now: datetime,
                 since_utc: Optional[str] = None
                 ) -> Dict[str, pd.DataFrame]:
        """Closed 60m bars (bar_end <= now - grace) per symbol."""
        until = _fmt(_utc(now) - self.grace)
        out = {}
        for s in symbols:
            df = self.cache.h60(s, since_utc, until)
            if not (df.empty or
                    df["bar_end"].max() <= _utc(now) - self.grace):
                raise LookAheadError("look-ahead intraday bar")
            if not df.empty:
                out[s] = df
        return out


class HistoricalCacheProvider(CacheProvider):
    """Replay provider over a frozen cache: nothing after `horizon`."""

    def __init__(self, cache: MarketCache, symbols: Sequence[str],
                 horizon: str, fx_symbol: str = FX_SYMBOL,
                 grace: timedelta = timedelta(minutes=3)):
        super().__init__(cache, symbols, fx_symbol, grace)
        self.horizon = pd.Timestamp(horizon)

    def bars(self, symbols, as_of):
        if pd.Timestamp(as_of).normalize() > self.horizon:
            raise LookAheadError("request past the replay horizon")
        out = super().bars(symbols, as_of)
        for f in out.values():
            if not (f.empty or f.index.max() <= pd.Timestamp(as_of)):
                raise LookAheadError("look-ahead bar")
        return out

    def intraday(self, symbols, now, since_utc=None):
        if _utc(now).tz_convert(NY).normalize().tz_localize(None) > \
                self.horizon:
            raise LookAheadError("request past the replay horizon")
        return super().intraday(symbols, now, since_utc)


def frozen_copy(cache: MarketCache, root: Path) -> Tuple[str, Path]:
    """Content-addressed copy of the cache for a replay: <root>/<sha>.db."""
    sha = cache.content_hash()[:16]
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    out = root / f"{sha}.db"
    if not out.exists():
        dst = sqlite3.connect(str(out))
        with dst:
            cache._conn.backup(dst)
        dst.close()
    return sha, out


def as_of_date(x) -> date:
    return pd.Timestamp(x).date()


# ── CLI ──────────────────────────────────────────────────────────────────
def main(argv: Optional[List[str]] = None) -> int:
    """python -m agent.data.market_cache refresh [--h60] | status"""
    import argparse
    from agent.config import load_config_v2, resolve_storage_path
    ap = argparse.ArgumentParser(description="Elfo v2 market cache")
    ap.add_argument("cmd", choices=("refresh", "status"))
    ap.add_argument("--h60", action="store_true",
                    help="also the 60m bars (history_period on first load)")
    args = ap.parse_args(argv)
    cfg = load_config_v2()
    cache = MarketCache(resolve_storage_path(
        cfg.storage.market_cache_db, cfg.storage.market_cache_db_env),
        cfg.storage.busy_timeout_ms)
    try:
        if args.cmd == "refresh":
            syms = list(cfg.symbols)
            grace = timedelta(minutes=cfg.pulse.grace_minutes)
            out = [refresh_daily(cache, syms + [cfg.costs.fx_symbol],
                                 grace=grace)]
            if args.h60:
                period = cfg.pulse.history_period if not cache.tickers(
                    "60m") else cfg.pulse.download_period
                out.append(refresh_h60(cache, syms, period=period,
                                       grace=grace))
            print(json.dumps(out, indent=2, default=str))
        print(json.dumps(cache.summary(), indent=2))
    finally:
        cache.close()
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
