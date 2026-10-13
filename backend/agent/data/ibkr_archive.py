"""
agent/data/ibkr_archive.py — local archive of IBKR historical bars.
================================================================================
The free value of an IBKR account without market-data subscriptions: full
historical bars (daily and intraday), recent ones about 15 minutes late.
READ ONLY and DATA ONLY (clientId "archive", 55). NOT used by Elfo v2: the
epoch's data provenance (agent/data/market_cache.py, Yahoo) is frozen;
feeding IBKR bars to the Elfo cache is a matter for protocol v4.

SQLite WAL at backend/data/ibkr_bars.db (IBKR_ARCHIVE_DB, git-ignored):
  bars  (symbol, interval, bar_start_utc, open, high, low, close, volume,
         wap, bar_count, what_to_show, use_rth, fetched_utc)
        PK (symbol, interval, bar_start_utc, what_to_show, use_rth)
        times are UTC "YYYY-MM-DD HH:MM:SS"; a daily bar starts at its
        session date 00:00 UTC
  pulls one row per historical-data request: end, duration, status (ok |
        empty | error), bars, the bar-start range it covers
  heads cached reqHeadTimeStamp per (symbol, what_to_show, use_rth)

Commands (from backend/):
    ../venv/bin/python -m agent.data.ibkr_archive pull --tickers AAPL MSFT \
        --interval 1m|5m|15m|1h|1d --from YYYY-MM-DD --to YYYY-MM-DD [--no-rth]
    ../venv/bin/python -m agent.data.ibkr_archive status
    ../venv/bin/python -m agent.data.ibkr_archive export --ticker T \
        --interval I --csv PATH

Pagination: backwards from the end (min(--to, now)) with endDateTime in UTC
("YYYYMMDD-HH:MM:SS"), formatDate=2, one block per request
(1m: 1 D, 5m: 1 W, 15m: 2 W, 1h: 1 M, 1d: 1 Y); the next block ends at the
first bar of the previous one. The start is bounded by reqHeadTimeStamp.

Resume: every request records the bar-start range it covers, [first bar,
min(end, request time - max(30 min, bar length))): the margin keeps the bar
in progress and IBKR's ~15-minute delay outside the coverage, so recent
blocks are fetched again next time. Blocks inside the covered ranges are
skipped without a request; a block and its pull row are written in one
transaction, so an interruption (Ctrl-C) never leaves a half block.
Upserts are idempotent. Closed-bar rule: a bar is stored only if it was
closed at request time (intraday: start + length <= now; daily: session
close <= now).

Pacing (conservative, below IBKR's limits): at most 50 requests per 10
minutes, 15 s between identical requests, 5 requests per contract in 2 s,
one request open at a time. Error 162 (pacing violation, or no data) ->
backoff 60 s doubling up to 10 min, at most 5 tries; "no data" ends the
block as empty.

Forex: EURUSD=X -> Forex("EURUSD"), whatToShow MIDPOINT (volume NULL).

Adjustments: IBKR TRADES bars are adjusted for splits, NOT for dividends;
Yahoo with auto_adjust adjusts for both. Never mix the two sources in one
series: every consumer keeps `source` (the fetcher adapter marks its frame
attrs source="ibkr", adjustment="splits").

ibkr_fetcher(symbols, **kw) has the yf.download contract used by
agent.data.market_cache.fetch_with_retry and agent.sniper.replay
(period/start/end, interval, prepost; group_by="ticker" MultiIndex frame;
auto_adjust is ignored, see above): it reads the archive and pulls the
missing ranges first.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import math
import os
import re
import sqlite3
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Iterator, List, Optional, \
    Sequence, Tuple

import pandas as pd

log = logging.getLogger("agent.ibkr_archive")

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB = BACKEND_DIR / "data" / "ibkr_bars.db"
TS_FMT = "%Y-%m-%d %H:%M:%S"
COVER_MARGIN = timedelta(minutes=30)
BUSY_TIMEOUT_MS = 30000


@dataclass(frozen=True)
class IntervalSpec:
    bar_size: str           # barSizeSetting
    duration: str           # durationStr of one block
    span: timedelta         # calendar length of one block (empty answers)
    length: timedelta       # bar length


INTERVALS: Dict[str, IntervalSpec] = {
    "1m": IntervalSpec("1 min", "1 D", timedelta(days=1),
                       timedelta(minutes=1)),
    "5m": IntervalSpec("5 mins", "1 W", timedelta(days=7),
                       timedelta(minutes=5)),
    "15m": IntervalSpec("15 mins", "2 W", timedelta(days=14),
                        timedelta(minutes=15)),
    "1h": IntervalSpec("1 hour", "1 M", timedelta(days=30),
                       timedelta(hours=1)),
    "1d": IntervalSpec("1 day", "1 Y", timedelta(days=365),
                       timedelta(days=1)),
}
# yf.download interval spellings accepted by the fetcher adapter
YF_INTERVALS = {"1m": "1m", "5m": "5m", "15m": "15m", "60m": "1h",
                "1h": "1h", "1d": "1d"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (
    symbol TEXT NOT NULL, interval TEXT NOT NULL, bar_start_utc TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, volume REAL, wap REAL,
    bar_count INTEGER, what_to_show TEXT NOT NULL, use_rth INTEGER NOT NULL,
    fetched_utc TEXT NOT NULL,
    PRIMARY KEY (symbol, interval, bar_start_utc, what_to_show, use_rth));
CREATE TABLE IF NOT EXISTS pulls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL, interval TEXT NOT NULL, what_to_show TEXT NOT NULL,
    use_rth INTEGER NOT NULL, end_utc TEXT NOT NULL, duration TEXT NOT NULL,
    requested_utc TEXT NOT NULL, status TEXT NOT NULL, n_bars INTEGER,
    first_bar_utc TEXT, last_bar_utc TEXT, cover_start_utc TEXT,
    cover_end_utc TEXT, error TEXT);
CREATE INDEX IF NOT EXISTS pulls_key
    ON pulls (symbol, interval, what_to_show, use_rth);
CREATE TABLE IF NOT EXISTS heads (
    symbol TEXT NOT NULL, what_to_show TEXT NOT NULL,
    use_rth INTEGER NOT NULL, head_utc TEXT, fetched_utc TEXT NOT NULL,
    PRIMARY KEY (symbol, what_to_show, use_rth));
"""


class ArchiveError(Exception):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_utc(ts) -> datetime:
    """datetime (naive = UTC), date (00:00 UTC), pandas Timestamp or text."""
    if isinstance(ts, pd.Timestamp):
        ts = ts.to_pydatetime()
    if isinstance(ts, str):
        t = pd.Timestamp(ts)
        ts = t.to_pydatetime()
    if isinstance(ts, datetime):
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None \
            else ts.astimezone(timezone.utc)
    if isinstance(ts, date):
        return datetime(ts.year, ts.month, ts.day, tzinfo=timezone.utc)
    raise TypeError(f"not a time: {ts!r}")


def fmt(ts) -> str:
    return to_utc(ts).strftime(TS_FMT)


def ib_end(ts) -> str:
    """endDateTime in UTC, the format IBKR accepts without a time zone."""
    return to_utc(ts).strftime("%Y%m%d-%H:%M:%S")


def archive_path() -> Path:
    raw = os.environ.get("IBKR_ARCHIVE_DB", "").strip()
    return Path(raw) if raw else DEFAULT_DB


# ── storage ──────────────────────────────────────────────────────────────
class IbkrArchive:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path is not None else archive_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False,
                                    timeout=BUSY_TIMEOUT_MS / 1000)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # writes
    def record(self, pull: Dict[str, Any], rows: Sequence[Tuple]) -> None:
        """One block: its bars (upsert) and its pull row, atomically."""
        with self.conn:
            self.conn.executemany(
                "INSERT INTO bars (symbol, interval, bar_start_utc, open, "
                "high, low, close, volume, wap, bar_count, what_to_show, "
                "use_rth, fetched_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT (symbol, interval, bar_start_utc, what_to_show,"
                " use_rth) DO UPDATE SET open=excluded.open, "
                "high=excluded.high, low=excluded.low, close=excluded.close,"
                " volume=excluded.volume, wap=excluded.wap, "
                "bar_count=excluded.bar_count, "
                "fetched_utc=excluded.fetched_utc", rows)
            cols = ("symbol", "interval", "what_to_show", "use_rth",
                    "end_utc", "duration", "requested_utc", "status",
                    "n_bars", "first_bar_utc", "last_bar_utc",
                    "cover_start_utc", "cover_end_utc", "error")
            self.conn.execute(
                f"INSERT INTO pulls ({', '.join(cols)}) VALUES "
                f"({', '.join('?' * len(cols))})",
                [pull.get(c) for c in cols])

    def head(self, symbol: str, what: str, rth: bool
             ) -> Tuple[bool, Optional[str]]:
        row = self.conn.execute(
            "SELECT head_utc FROM heads WHERE symbol=? AND what_to_show=? "
            "AND use_rth=?", (symbol, what, int(rth))).fetchone()
        return (row is not None, row[0] if row else None)

    def set_head(self, symbol: str, what: str, rth: bool,
                 head: Optional[str], fetched: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO heads VALUES (?,?,?,?,?)",
                (symbol, what, int(rth), head, fetched))

    # reads
    def coverage(self, symbol: str, interval: str, what: str, rth: bool
                 ) -> List[Tuple[str, str]]:
        """Merged [start, end) bar-start ranges already fetched."""
        rows = self.conn.execute(
            "SELECT cover_start_utc, cover_end_utc FROM pulls WHERE symbol=?"
            " AND interval=? AND what_to_show=? AND use_rth=? AND status IN "
            "('ok', 'empty') AND cover_start_utc IS NOT NULL AND "
            "cover_end_utc IS NOT NULL AND cover_start_utc < cover_end_utc "
            "ORDER BY cover_start_utc", (symbol, interval, what, int(rth))
        ).fetchall()
        merged: List[List[str]] = []
        for a, b in rows:
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        return [(a, b) for a, b in merged]

    def covering(self, symbol: str, interval: str, what: str, rth: bool,
                 cursor: datetime) -> Optional[str]:
        """Start of the covered range that contains (.., cursor], if any."""
        c = fmt(cursor)
        for a, b in self.coverage(symbol, interval, what, rth):
            if a < c <= b:
                return a
        return None

    def bars(self, symbol: str, interval: str, what: str, rth: bool,
             start=None, end=None) -> pd.DataFrame:
        q = ("SELECT bar_start_utc, open, high, low, close, volume, wap, "
             "bar_count, fetched_utc FROM bars WHERE symbol=? AND interval=?"
             " AND what_to_show=? AND use_rth=?")
        args: List[Any] = [symbol, interval, what, int(rth)]
        if start is not None:
            q += " AND bar_start_utc >= ?"
            args.append(fmt(start))
        if end is not None:
            q += " AND bar_start_utc < ?"
            args.append(fmt(end))
        df = pd.read_sql_query(q + " ORDER BY bar_start_utc", self.conn,
                               params=args)
        df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("bar_start_utc")),
                                    name="bar_start_utc").tz_localize("UTC")
        return df

    def status(self) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT symbol, interval, what_to_show, use_rth, COUNT(*), "
            "MIN(bar_start_utc), MAX(bar_start_utc), MAX(fetched_utc) "
            "FROM bars GROUP BY symbol, interval, what_to_show, use_rth "
            "ORDER BY symbol, interval").fetchall()
        out = []
        for s, i, w, r, n, first, last, fetched in rows:
            p = self.conn.execute(
                "SELECT SUM(status='ok'), SUM(status='empty'), "
                "SUM(status='error') FROM pulls WHERE symbol=? AND "
                "interval=? AND what_to_show=? AND use_rth=?",
                (s, i, w, r)).fetchone()
            out.append({"symbol": s, "interval": i, "what_to_show": w,
                        "use_rth": bool(r), "bars": n, "first": first,
                        "last": last, "last_fetched": fetched,
                        "pulls_ok": p[0] or 0, "pulls_empty": p[1] or 0,
                        "pulls_error": p[2] or 0})
        return out

    def export_csv(self, symbol: str, interval: str, path: Path,
                   rth: Optional[bool] = None) -> int:
        q = ("SELECT symbol, interval, bar_start_utc, open, high, low, "
             "close, volume, wap, bar_count, what_to_show, use_rth, "
             "fetched_utc FROM bars WHERE symbol=? AND interval=?")
        args: List[Any] = [symbol, interval]
        if rth is not None:
            q += " AND use_rth=?"
            args.append(int(rth))
        df = pd.read_sql_query(q + " ORDER BY what_to_show, use_rth, "
                               "bar_start_utc", self.conn, params=args)
        df.insert(0, "source", "ibkr")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False)
        return len(df)


# ── pacing ───────────────────────────────────────────────────────────────
class Pacer:
    """Conservative historical-data pacing (below IBKR's published limits):
    max_requests per window, a gap between identical requests, a burst cap
    per contract, and one request open at a time."""

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 max_requests: int = 50, window: float = 600.0,
                 identical_gap: float = 15.0, per_contract: int = 5,
                 per_contract_window: float = 2.0):
        self.clock, self.sleep = clock, sleep
        self.max_requests, self.window = max_requests, window
        self.identical_gap = identical_gap
        self.per_contract = per_contract
        self.per_contract_window = per_contract_window
        self._all: Deque[float] = deque()
        self._identical: Dict[Any, float] = {}
        self._contract: Dict[Any, Deque[float]] = {}
        self._open = threading.Lock()
        self.history: List[Tuple[float, Any, Any]] = []
        self.slept = 0.0

    def _wait_needed(self, key, contract_key, now: float) -> float:
        while self._all and now - self._all[0] >= self.window:
            self._all.popleft()
        waits = [0.0]
        if len(self._all) >= self.max_requests:
            waits.append(self._all[0] + self.window - now)
        last = self._identical.get(key)
        if last is not None and now - last < self.identical_gap:
            waits.append(last + self.identical_gap - now)
        q = self._contract.setdefault(contract_key, deque())
        while q and now - q[0] >= self.per_contract_window:
            q.popleft()
        if len(q) >= self.per_contract:
            waits.append(q[0] + self.per_contract_window - now)
        return max(waits)

    @contextlib.contextmanager
    def request(self, key, contract_key) -> Iterator[None]:
        """Wait for a free slot, then hold the single open-request slot."""
        with self._open:
            while True:
                now = self.clock()
                wait = self._wait_needed(key, contract_key, now)
                if wait <= 0:
                    break
                self.slept += wait
                self.sleep(wait)
            now = self.clock()
            self._all.append(now)
            self._identical[key] = now
            self._contract.setdefault(contract_key, deque()).append(now)
            self.history.append((now, key, contract_key))
            yield

    @property
    def busy(self) -> bool:
        return self._open.locked()


# ── pulling ──────────────────────────────────────────────────────────────
class _ErrorLog:
    def __init__(self, ib):
        self.ib, self.items = ib, []

    def __enter__(self):
        self.ib.errorEvent += self.on_error
        return self

    def __exit__(self, *exc):
        try:
            self.ib.errorEvent -= self.on_error
        except Exception:
            pass

    def on_error(self, _req_id, code, msg, *_rest):
        code = int(code)
        if code in (2104, 2106, 2107, 2108, 2119, 2158):     # informational
            return
        self.items.append((code, str(msg)))


def _finite(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


class ArchivePuller:
    def __init__(self, archive: IbkrArchive, ib: Any,
                 pacer: Optional[Pacer] = None,
                 clock: Callable[[], datetime] = utcnow,
                 sleep: Callable[[float], None] = time.sleep,
                 max_tries: int = 5, backoff: float = 60.0,
                 backoff_cap: float = 600.0,
                 contract_factory: Optional[Callable[[str], Any]] = None,
                 max_blocks: int = 10000):
        self.archive, self.ib = archive, ib
        self.pacer = pacer or Pacer(sleep=sleep)
        self.clock, self.sleep = clock, sleep
        self.max_tries, self.backoff = max_tries, backoff
        self.backoff_cap = backoff_cap
        self.contract_factory = contract_factory
        self.max_blocks = max_blocks
        self.requests = 0
        self._contracts: Dict[str, Any] = {}

    def contract(self, symbol: str) -> Any:
        if symbol not in self._contracts:
            if self.contract_factory is not None:
                c = self.contract_factory(symbol)
            else:
                from integrations.ibkr.contracts import contract_for
                c = contract_for(symbol)
                try:
                    q = self.ib.qualifyContracts(c)
                    c = q[0] if q else c
                except Exception as exc:
                    log.debug("qualify %s failed: %s", symbol, exc)
            self._contracts[symbol] = c
        return self._contracts[symbol]

    @staticmethod
    def what_to_show(symbol: str) -> str:
        from integrations.ibkr.contracts import contract_spec
        return contract_spec(symbol).what_to_show

    def head_timestamp(self, symbol: str, what: str, rth: bool
                       ) -> Optional[datetime]:
        known, head = self.archive.head(symbol, what, rth)
        if known:
            return to_utc(head) if head else None
        contract = self.contract(symbol)
        with _ErrorLog(self.ib) as errs, \
                self.pacer.request(("head", symbol, what, rth), symbol):
            self.requests += 1
            try:
                ts = self.ib.reqHeadTimeStamp(contract, whatToShow=what,
                                              useRTH=rth, formatDate=2)
            except Exception as exc:
                log.warning("head timestamp %s: %s", symbol, exc)
                ts = None
        head_s = fmt(ts) if isinstance(ts, (datetime, date)) else None
        if head_s is None and errs.items:
            log.info("head timestamp %s: %s", symbol, errs.items[0])
        self.archive.set_head(symbol, what, rth, head_s, fmt(self.clock()))
        return to_utc(head_s) if head_s else None

    def _closed(self, bar_start: datetime, interval: str,
                now: datetime) -> bool:
        if interval == "1d":
            from agent.data.market_cache import day_close
            return to_utc(day_close(bar_start.date())) <= now
        return bar_start + INTERVALS[interval].length <= now

    def _request(self, symbol: str, interval: str, what: str, rth: bool,
                 end: datetime) -> Tuple[List[Any], Optional[str]]:
        """(bars, None) or ([], "empty"); raises ArchiveError after the
        retries of a pacing violation or on any other error."""
        spec = INTERVALS[interval]
        contract = self.contract(symbol)
        key = (symbol, interval, what, rth, ib_end(end), spec.duration)
        delay = self.backoff
        last = None
        for attempt in range(1, self.max_tries + 1):
            with _ErrorLog(self.ib) as errs, \
                    self.pacer.request(key, symbol):
                self.requests += 1
                try:
                    bars = self.ib.reqHistoricalData(
                        contract, endDateTime=ib_end(end),
                        durationStr=spec.duration,
                        barSizeSetting=spec.bar_size, whatToShow=what,
                        useRTH=rth, formatDate=2)
                except Exception as exc:
                    raise ArchiveError(f"{type(exc).__name__}: {exc}")
            bars = list(bars or [])
            if bars:
                return bars, None
            codes = [(c, m) for c, m in errs.items]
            if not codes:
                return [], "empty"
            code, msg = codes[0]
            low = msg.lower()
            if code == 162 and ("no data" in low or "returned no" in low):
                return [], "empty"
            if code in (162, 420) or "pacing" in low:
                last = f"{code}: {msg}"
                if attempt < self.max_tries:
                    log.warning("%s %s: %s; backoff %.0f s", symbol,
                                interval, last, delay)
                    self.sleep(delay)
                    delay = min(delay * 2, self.backoff_cap)
                    continue
                break
            raise ArchiveError(f"{code}: {msg}")
        raise ArchiveError(f"pacing: {last} after {self.max_tries} tries")

    def pull(self, symbol: str, interval: str, start, end,
             use_rth: bool = True) -> Dict[str, Any]:
        """Fetch the bars of [start, end) not yet covered; returns a
        summary. Raises ArchiveError on a non-pacing IBKR error (blocks
        written before it are kept)."""
        if interval not in INTERVALS:
            raise ValueError(f"interval {interval!r}: one of "
                             f"{sorted(INTERVALS)}")
        spec = INTERVALS[interval]
        what = self.what_to_show(symbol)
        start, now = to_utc(start), self.clock()
        cursor = min(to_utc(end), now)
        head = self.head_timestamp(symbol, what, use_rth)
        bound = max(start, head) if head is not None else start
        summary = {"symbol": symbol, "interval": interval,
                   "what_to_show": what, "use_rth": use_rth,
                   "start": fmt(start), "end": fmt(cursor),
                   "head": fmt(head) if head else None, "blocks": 0,
                   "skipped": 0, "bars": 0, "empty": 0}
        blocks = 0
        while cursor > bound and blocks < self.max_blocks:
            blocks += 1
            covered = self.archive.covering(symbol, interval, what,
                                            use_rth, cursor)
            if covered is not None:
                summary["skipped"] += 1
                cursor = to_utc(covered)
                continue
            requested = self.clock()
            bars, empty = self._request(symbol, interval, what, use_rth,
                                        cursor)
            margin = max(COVER_MARGIN, spec.length)
            cover_end = min(cursor, requested - margin)
            rows = []
            starts = []
            for b in bars:
                bs = to_utc(b.date)
                if bs >= cursor:                   # beyond the block end
                    continue
                starts.append(bs)
                if not self._closed(bs, interval, requested):
                    continue                       # the bar in progress
                vol = _finite(getattr(b, "volume", None))
                rows.append((symbol, interval, fmt(bs), _finite(b.open),
                             _finite(b.high), _finite(b.low),
                             _finite(b.close),
                             vol if vol is not None and vol >= 0 else None,
                             _finite(getattr(b, "average", None)),
                             getattr(b, "barCount", None), what,
                             int(use_rth), fmt(requested)))
            first = min(starts) if starts else None
            cover_start = first if first is not None else cursor - spec.span
            pull = {"symbol": symbol, "interval": interval,
                    "what_to_show": what, "use_rth": int(use_rth),
                    "end_utc": fmt(cursor), "duration": spec.duration,
                    "requested_utc": fmt(requested),
                    "status": "empty" if empty else "ok",
                    "n_bars": len(rows),
                    "first_bar_utc": fmt(first) if first else None,
                    "last_bar_utc": fmt(max(starts)) if starts else None,
                    "cover_start_utc": fmt(cover_start),
                    "cover_end_utc": fmt(cover_end)
                    if cover_end > cover_start else None,
                    "error": None}
            self.archive.record(pull, rows)
            summary["blocks"] += 1
            summary["bars"] += len(rows)
            summary["empty"] += int(bool(empty))
            nxt = first if first is not None and first < cursor \
                else cursor - spec.span
            cursor = nxt
        summary["requests"] = self.requests
        return summary


# ── yf.download-compatible fetcher ───────────────────────────────────────
_PERIOD = re.compile(r"^(\d+)(d|wk|mo|y)$")


def period_delta(period: str) -> timedelta:
    m = _PERIOD.match(str(period).strip().lower())
    if not m:
        raise ValueError(f"unsupported period {period!r} (Nd, Nwk, Nmo, Ny)")
    n, unit = int(m.group(1)), m.group(2)
    return timedelta(days=n * {"d": 1, "wk": 7, "mo": 31, "y": 366}[unit])


def _frame(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    out = pd.DataFrame({"Open": df["open"], "High": df["high"],
                        "Low": df["low"], "Close": df["close"],
                        "Volume": df["volume"].fillna(0.0)},
                       index=df.index)
    if interval == "1d":                     # yf: naive session dates
        out.index = pd.DatetimeIndex(out.index.tz_localize(None).normalize(),
                                     name="Date")
    else:
        out.index = pd.DatetimeIndex(out.index, name="Datetime")
    return out.dropna(subset=["Close"])


def make_ibkr_fetcher(archive: Optional[IbkrArchive] = None,
                      connect: Optional[Callable[..., Any]] = None,
                      pacer: Optional[Pacer] = None,
                      clock: Callable[[], datetime] = utcnow,
                      min_start=None, offline: bool = False,
                      puller_kw: Optional[Dict[str, Any]] = None
                      ) -> Callable[..., pd.DataFrame]:
    """A yf.download(group_by="ticker") look-alike over the archive.

    connect(client_id) is a context manager yielding a read-only IB (default
    integrations.ibkr.connection.connect_ibkr with the "archive" clientId);
    it is opened only when a range is missing. min_start extends every
    request back to at least that date (replay over a fixed window).
    offline=True never connects (archive only)."""
    state: Dict[str, Any] = {"archive": archive}

    def fetch(symbols: Sequence[str], **kw) -> pd.DataFrame:
        interval = YF_INTERVALS.get(str(kw.get("interval", "1d")))
        if interval is None:
            raise ValueError(f"interval {kw.get('interval')!r} not served "
                             f"by the IBKR archive ({sorted(YF_INTERVALS)})")
        now = clock()
        end = to_utc(kw["end"]) if kw.get("end") is not None else now
        if kw.get("start") is not None:
            start = to_utc(kw["start"])
        else:
            start = end - period_delta(kw.get("period") or "1mo")
        if min_start is not None:
            start = min(start, to_utc(min_start))
        rth = not bool(kw.get("prepost", False))
        if state["archive"] is None:
            state["archive"] = IbkrArchive()
        arc = state["archive"]
        symbols = list(symbols)
        wanted = []
        for s in symbols:
            try:
                wanted.append((s, ArchivePuller.what_to_show(s)))
            except ValueError as exc:
                log.warning("skip %s: %s", s, exc)
        if not offline and wanted:
            from integrations.ibkr.client_ids import client_id
            opener = connect
            if opener is None:
                from integrations.ibkr.connection import connect_ibkr
                opener = connect_ibkr
            with opener(client_id("archive")) as ib:
                puller = ArchivePuller(arc, ib, pacer=pacer, clock=clock,
                                       **(puller_kw or {}))
                for s, _what in wanted:
                    try:
                        puller.pull(s, interval, start, end, use_rth=rth)
                    except ArchiveError as exc:
                        log.warning("IBKR pull %s %s failed: %s", s,
                                    interval, exc)
        parts = {}
        for s, what in wanted:
            df = arc.bars(s, interval, what, rth, start, end)
            if not df.empty:
                parts[s] = _frame(df, interval)
        if not parts:
            return pd.DataFrame()
        out = pd.concat(parts, axis=1, names=["Ticker", "Price"])
        out.attrs.update({"source": "ibkr", "adjustment": "splits"})
        return out

    return fetch


_DEFAULT: Dict[str, Any] = {}


def ibkr_fetcher(symbols: Sequence[str], **kw) -> pd.DataFrame:
    """Default fetcher over backend/data/ibkr_bars.db (yf.download
    contract; auto_adjust ignored: IBKR TRADES are split-adjusted only)."""
    if "fetch" not in _DEFAULT:
        _DEFAULT["fetch"] = make_ibkr_fetcher()
    return _DEFAULT["fetch"](symbols, **kw)


# ── CLI ──────────────────────────────────────────────────────────────────
def _day_bounds(date_from: str, date_to: str) -> Tuple[datetime, datetime]:
    from agent.nyse import NY
    a = datetime.strptime(date_from, "%Y-%m-%d")
    b = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
    return (to_utc(a.replace(tzinfo=NY)), to_utc(b.replace(tzinfo=NY)))


def main(argv: Optional[Sequence[str]] = None,
         connect: Optional[Callable[..., Any]] = None,
         archive: Optional[IbkrArchive] = None,
         pacer: Optional[Pacer] = None) -> int:
    ap = argparse.ArgumentParser(description="IBKR historical bar archive "
                                 "(read only, data only)")
    ap.add_argument("--db", default=None, help="archive path "
                    "(default IBKR_ARCHIVE_DB or backend/data/ibkr_bars.db)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pull")
    p.add_argument("--tickers", nargs="+", required=True)
    p.add_argument("--interval", choices=sorted(INTERVALS), required=True)
    p.add_argument("--from", dest="date_from", required=True)
    p.add_argument("--to", dest="date_to", required=True)
    p.add_argument("--no-rth", action="store_true",
                   help="include bars outside regular trading hours")
    sub.add_parser("status")
    e = sub.add_parser("export")
    e.add_argument("--ticker", required=True)
    e.add_argument("--interval", choices=sorted(INTERVALS), required=True)
    e.add_argument("--csv", required=True)
    e.add_argument("--no-rth", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(message)s")
    arc = archive or IbkrArchive(Path(args.db) if args.db else None)
    if args.cmd == "status":
        print(json.dumps(arc.status(), indent=2))
        return 0
    if args.cmd == "export":
        n = arc.export_csv(args.ticker.upper(), args.interval,
                           Path(args.csv), rth=not args.no_rth)
        print(json.dumps({"rows": n, "csv": args.csv}))
        return 0
    start, end = _day_bounds(args.date_from, args.date_to)
    if connect is None:
        from integrations.ibkr.connection import connect_ibkr as connect
    from integrations.ibkr.client_ids import client_id
    results: List[Dict[str, Any]] = []
    try:
        with connect(client_id("archive"), timeout=10) as ib:
            puller = ArchivePuller(arc, ib, pacer=pacer)
            for t in args.tickers:
                sym = t.strip().upper()
                try:
                    results.append(puller.pull(sym, args.interval, start,
                                               end, use_rth=not args.no_rth))
                except (ArchiveError, ValueError) as exc:
                    results.append({"symbol": sym, "error": str(exc)})
    except KeyboardInterrupt:
        print(json.dumps({"interrupted": True, "done": results,
                          "note": "completed blocks are saved; run the "
                                  "same command again to resume"},
                         indent=2))
        return 130
    except (OSError, TimeoutError, ConnectionError) as exc:
        print(json.dumps({"error": f"TWS unreachable: "
                                   f"{type(exc).__name__}: {exc}"}),
              file=sys.stderr)
        return 2
    print(json.dumps(results, indent=2))
    return 1 if any("error" in r for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
