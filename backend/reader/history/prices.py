"""Daily OHLCV with Open, ONE source for the whole study (design B.2).

Two interchangeable sources behind ``PriceSource``; the database is bound to the first source
that writes to it (``meta.price_source``) and REFUSES a different one: two sources are never
mixed in one series (the choice is made once, with ``python -m reader.history prices probe``,
before any trial).

* ``yfinance``  (the house source, no delisted names): ``auto_adjust=False, actions=True``.
  Yahoo's OHLC are SPLIT-ADJUSTED as of the download date and NOT dividend-adjusted;
  its ``Dividends`` are split-adjusted too. Basis stored: ``split_adjusted``.
* ``alpaca``    (preferred by the design if the free plan gives SIP history and delisted
  names - to verify): ``/v2/stocks/bars`` with ``adjustment=raw``. Basis stored: ``raw``; the
  splits come from the corporate-actions endpoint and are applied by ``PriceStore.panel``.
  ENDPOINT AND SCHEMA ARE FROM THE DOCUMENTED API AS KNOWN WHEN THIS WAS WRITTEN and were NOT
  re-read (docs not reachable from the development environment); parsers are isolated in
  ``parse_alpaca_bars`` / ``parse_alpaca_actions``.

Storage (SQLite WAL, append-only: a later re-adjustment by the source never touches rows
already archived):
    bars(symbol, date, open, high, low, close, volume)       as the source delivered them
    actions(symbol, ex_date, kind 'split'|'dividend', value) split = new/old shares ratio;
                                                             dividend = cash per share
    loads(symbol, range_start, range_end, status, n_bars, ts) 'ok' | 'no_data' | 'error'

Return conventions used downstream (design A.5): everything is converted to the
SPLIT-ADJUSTED basis, where the split factor kappa is 1 and a cash dividend D applies on the
overnight interval of its ex-date: r_ON = (O_d + D_d) / C_{d-1} - 1.  ``raw_close`` (price as
traded, for the 5 USD filter) = split-adjusted close x product of the splits AFTER the date.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

from ..config import ReaderConfig
from ..timeutil import NY, iso_utc, parse_utc, utc_now

log = logging.getLogger("reader.history.prices")

SOURCES = ("yfinance", "alpaca")
BASIS = {"yfinance": "split_adjusted", "alpaca": "raw"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bars (
    symbol TEXT NOT NULL, date TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, volume REAL,
    PRIMARY KEY (symbol, date));
CREATE TABLE IF NOT EXISTS actions (
    symbol TEXT NOT NULL, ex_date TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('split','dividend')),
    value REAL NOT NULL, PRIMARY KEY (symbol, ex_date, kind));
CREATE TABLE IF NOT EXISTS loads (
    id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, range_start TEXT NOT NULL,
    range_end TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('ok','no_data','error')),
    n_bars INTEGER NOT NULL, ts_utc TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_loads_sym ON loads (symbol, range_start);
"""
APPEND_ONLY = ("bars", "actions", "loads")


def _triggers() -> str:
    out = []
    for t in APPEND_ONLY:
        out.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} "
                   f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
        out.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} "
                   f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
    return "\n".join(out)


class SourceMismatch(RuntimeError):
    pass


@dataclass
class SymbolData:
    """What a source returned for one symbol."""
    bars: pd.DataFrame                      # index = date (datetime64), cols open high low close volume
    splits: Dict[str, float] = field(default_factory=dict)      # 'YYYY-MM-DD' -> new/old
    dividends: Dict[str, float] = field(default_factory=dict)   # 'YYYY-MM-DD' -> cash/share


# ================================================================================ store
class PriceStore:
    def __init__(self, path: Path | str, *, readonly: bool = False):
        self.path = str(path)
        self._lock = threading.RLock()
        if readonly:
            self._con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, isolation_level=None,
                                        check_same_thread=False)
        else:
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            self._con = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
            self._con.execute("PRAGMA journal_mode=WAL")
            self._con.executescript(_SCHEMA + _triggers())
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA busy_timeout=30000")

    def close(self) -> None:
        with self._lock:
            self._con.close()

    # ---- meta / source binding ------------------------------------------------------------
    def meta(self, key: str) -> Optional[str]:
        r = self._con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None

    def bind_source(self, source: str) -> None:
        """First write fixes the source; any other later raises ``SourceMismatch``."""
        if source not in SOURCES:
            raise ValueError(source)
        with self._lock:
            cur = self.meta("price_source")
            if cur is None:
                self._con.execute("INSERT INTO meta VALUES ('price_source', ?)", (source,))
                self._con.execute("INSERT INTO meta VALUES ('basis', ?)", (BASIS[source],))
                self._con.execute("INSERT INTO meta VALUES ('bound_utc', ?)", (iso_utc(utc_now()),))
            elif cur != source:
                raise SourceMismatch(f"this price database is bound to {cur!r}; refusing to mix {source!r} "
                                     f"into it (one source for the whole study, design B.2). Use another "
                                     f"READER_PRICES_DB for another source.")

    # ---- writes ---------------------------------------------------------------------------
    def write_symbol(self, symbol: str, data: SymbolData, range_start: str, range_end: str) -> int:
        """INSERT OR IGNORE: rows already archived are never replaced. Returns the bar count written."""
        with self._lock:
            n = 0
            self._con.execute("BEGIN")
            try:
                for ts, r in data.bars.iterrows():
                    d = pd.Timestamp(ts).strftime("%Y-%m-%d")
                    cur = self._con.execute(
                        "INSERT OR IGNORE INTO bars VALUES (?,?,?,?,?,?,?)",
                        (symbol, d, *[None if pd.isna(r[c]) else float(r[c])
                                      for c in ("open", "high", "low", "close", "volume")]))
                    n += cur.rowcount
                for d, v in data.splits.items():
                    self._con.execute("INSERT OR IGNORE INTO actions VALUES (?,?,?,?)", (symbol, d, "split", float(v)))
                for d, v in data.dividends.items():
                    self._con.execute("INSERT OR IGNORE INTO actions VALUES (?,?,?,?)",
                                      (symbol, d, "dividend", float(v)))
                self._con.execute("INSERT INTO loads (symbol, range_start, range_end, status, n_bars, ts_utc, detail) "
                                  "VALUES (?,?,?,?,?,?,?)",
                                  (symbol, range_start, range_end, "ok" if len(data.bars) else "no_data",
                                   int(len(data.bars)), iso_utc(utc_now()), "{}"))
                self._con.execute("COMMIT")
            except Exception:
                self._con.execute("ROLLBACK")
                raise
            return n

    def record_load(self, symbol: str, range_start: str, range_end: str, status: str, n_bars: int,
                    detail: Optional[dict] = None) -> None:
        with self._lock:
            self._con.execute("INSERT INTO loads (symbol, range_start, range_end, status, n_bars, ts_utc, detail) "
                              "VALUES (?,?,?,?,?,?,?)",
                              (symbol, range_start, range_end, status, n_bars, iso_utc(utc_now()),
                               json.dumps(detail or {}, sort_keys=True)))

    # ---- reads ----------------------------------------------------------------------------
    def loaded_symbols(self, range_start: str, range_end: str) -> Dict[str, str]:
        """symbol -> status for the symbols with a load covering [range_start, range_end]."""
        rows = self._con.execute(
            "SELECT symbol, status FROM loads WHERE range_start<=? AND range_end>=? ORDER BY id",
            (range_start, range_end)).fetchall()
        return {r["symbol"]: r["status"] for r in rows}

    def symbols_with_bars(self) -> List[str]:
        return [r[0] for r in self._con.execute("SELECT DISTINCT symbol FROM bars ORDER BY symbol")]

    def coverage(self, symbols: Sequence[str]) -> Dict[str, int]:
        out = {s: 0 for s in symbols}
        for r in self._con.execute("SELECT symbol, COUNT(*) AS n FROM bars GROUP BY symbol"):
            if r["symbol"] in out:
                out[r["symbol"]] = r["n"]
        return out

    def _bars_df(self, symbols: Sequence[str], start: str, end: str) -> pd.DataFrame:
        marks = ",".join("?" * len(symbols))
        q = (f"SELECT symbol, date, open, high, low, close, volume FROM bars WHERE date>=? AND date<=? "
             f"AND symbol IN ({marks}) ORDER BY date")
        df = pd.read_sql_query(q, self._con, params=(start, end, *symbols))
        df["date"] = pd.to_datetime(df["date"])
        return df

    def splits(self, symbols: Sequence[str]) -> Dict[str, List[Tuple[str, float]]]:
        marks = ",".join("?" * len(symbols))
        out: Dict[str, List[Tuple[str, float]]] = {s: [] for s in symbols}
        for r in self._con.execute(f"SELECT symbol, ex_date, value FROM actions WHERE kind='split' "
                                   f"AND symbol IN ({marks}) ORDER BY ex_date", tuple(symbols)):
            out[r["symbol"]].append((r["ex_date"], r["value"]))
        return out

    def dividends(self, symbols: Sequence[str]) -> pd.DataFrame:
        marks = ",".join("?" * len(symbols))
        df = pd.read_sql_query(f"SELECT symbol, ex_date, value FROM actions WHERE kind='dividend' "
                               f"AND symbol IN ({marks}) ORDER BY ex_date", self._con, params=tuple(symbols))
        df["ex_date"] = pd.to_datetime(df["ex_date"])
        return df

    def panel(self, symbols: Sequence[str], start: str, end: str) -> "PricePanel":
        """Wide panels on the SPLIT-ADJUSTED basis (+ ``raw_close``, + dividends adjusted likewise)."""
        symbols = list(symbols)
        basis = self.meta("basis") or "split_adjusted"
        df = self._bars_df(symbols, start, end)
        splits = self.splits(symbols)
        wide = {f: df.pivot(index="date", columns="symbol", values=f).reindex(columns=symbols)
                for f in ("open", "high", "low", "close", "volume")}
        factor_after = _split_factor_after(wide["close"].index, splits, symbols)   # product of splits after date
        raw_close = wide["close"].copy()
        if basis == "raw":
            for f in ("open", "high", "low", "close"):
                wide[f] = wide[f] / factor_after
            wide["volume"] = wide["volume"] * factor_after
        else:
            raw_close = wide["close"] * factor_after
        div = self.dividends(symbols)
        if basis == "raw" and len(div):
            adj = []
            for sym, d, v in div.itertuples(index=False):
                f = 1.0
                for sd, ratio in splits.get(sym, []):
                    if pd.Timestamp(sd) > d:
                        f *= ratio
                adj.append(v / f)
            div = div.assign(value=adj)
        return PricePanel(open=wide["open"], high=wide["high"], low=wide["low"], close=wide["close"],
                          volume=wide["volume"], raw_close=raw_close, dividends=div, basis=basis,
                          source=self.meta("price_source") or "unknown")


def _split_factor_after(index: pd.DatetimeIndex, splits: Dict[str, List[Tuple[str, float]]],
                        symbols: Sequence[str]) -> pd.DataFrame:
    """factor[t, s] = product of the split ratios with ex_date > t (shares multiplier after t)."""
    out = pd.DataFrame(1.0, index=index, columns=list(symbols))
    for sym in symbols:
        for ex, ratio in splits.get(sym, []):
            out.loc[out.index < pd.Timestamp(ex), sym] *= ratio
    return out


@dataclass
class PricePanel:
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    raw_close: pd.DataFrame
    dividends: pd.DataFrame      # symbol, ex_date, value  (split-adjusted basis)
    basis: str
    source: str

    @property
    def sessions(self) -> pd.DatetimeIndex:
        return self.close.index

    def dividend_by_session(self) -> pd.DataFrame:
        """Wide ex-date dividend panel aligned to the sessions (0 where none)."""
        out = pd.DataFrame(0.0, index=self.close.index, columns=self.close.columns)
        for sym, d, v in self.dividends.itertuples(index=False):
            if d in out.index and sym in out.columns:
                out.loc[d, sym] += float(v)
        return out


# ================================================================================ yfinance
def split_yf_download(df: pd.DataFrame, symbols: Sequence[str]) -> Dict[str, SymbolData]:
    """``yf.download(..., actions=True)`` frame (either column layout) -> per symbol data."""
    out: Dict[str, SymbolData] = {}
    if df is None or len(df) == 0:
        return out
    if isinstance(df.columns, pd.MultiIndex):
        lv0 = set(map(str, df.columns.get_level_values(0)))
        ticker_first = bool(lv0 & set(symbols))
        for sym in symbols:
            try:
                sub = df[sym] if ticker_first else df.xs(sym, axis=1, level=1)
            except KeyError:
                continue
            out[sym] = _yf_one(sub)
    else:  # single ticker, flat columns
        out[symbols[0]] = _yf_one(df)
    return out


def _yf_one(sub: pd.DataFrame) -> SymbolData:
    sub = sub.copy()
    sub.columns = [str(c).lower().replace(" ", "_") for c in sub.columns]
    need = ["open", "high", "low", "close", "volume"]
    if any(c not in sub.columns for c in need):
        return SymbolData(bars=pd.DataFrame(columns=need))
    sub = sub[sub["close"].notna() & sub["open"].notna()]
    bars = sub[need].astype(float)
    bars.index = pd.DatetimeIndex(pd.to_datetime(bars.index)).tz_localize(None).normalize()
    div: Dict[str, float] = {}
    spl: Dict[str, float] = {}
    if "dividends" in sub.columns:
        for ts, v in sub["dividends"].items():
            if pd.notna(v) and float(v) > 0:
                div[pd.Timestamp(ts).strftime("%Y-%m-%d")] = float(v)
    if "stock_splits" in sub.columns:
        for ts, v in sub["stock_splits"].items():
            if pd.notna(v) and float(v) > 0 and float(v) != 1.0:
                spl[pd.Timestamp(ts).strftime("%Y-%m-%d")] = float(v)
    return SymbolData(bars=bars, splits=spl, dividends=div)


def fetch_yfinance(symbols: Sequence[str], start: str, end: str) -> Dict[str, SymbolData]:
    """Download one chunk (``end`` inclusive). ``symbols`` are CANONICAL (``BRK.B``); Yahoo is asked
    for ``BRK-B`` and the result is keyed back by the canonical symbol. Imported lazily."""
    import yfinance as yf
    ymap = {s: s.replace(".", "-") for s in symbols}
    end_excl = (datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    df = yf.download(list(ymap.values()), start=start, end=end_excl, auto_adjust=False, actions=True,
                     group_by="ticker", progress=False, threads=True)
    got = split_yf_download(df, list(ymap.values()))
    return {canon: got[y] for canon, y in ymap.items() if y in got}


# ================================================================================ alpaca
def parse_alpaca_bars(body: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """``{"bars": {SYM: [{t,o,h,l,c,v,...}]}}`` -> ``{SYM: [row]}`` with ``date`` (NY date of ``t``)."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    bars = body.get("bars") or {}
    if not isinstance(bars, dict):
        return out
    for sym, rows in bars.items():
        lst = []
        for b in rows or []:
            try:
                d = parse_utc(b["t"]).astimezone(NY).strftime("%Y-%m-%d")
                lst.append({"date": d, "open": float(b["o"]), "high": float(b["h"]), "low": float(b["l"]),
                            "close": float(b["c"]), "volume": float(b["v"])})
            except (KeyError, TypeError, ValueError):
                continue
        out[str(sym)] = lst
    return out


def parse_alpaca_actions(body: Dict[str, Any]) -> Dict[str, Dict[str, Dict[str, float]]]:
    """Corporate-actions body -> ``{SYM: {"splits": {date: ratio}, "dividends": {date: cash}}}``."""
    out: Dict[str, Dict[str, Dict[str, float]]] = {}
    ca = body.get("corporate_actions") or {}
    for key in ("forward_splits", "reverse_splits"):
        for a in ca.get(key) or []:
            try:
                ratio = float(a["new_rate"]) / float(a["old_rate"])
                out.setdefault(a["symbol"], {"splits": {}, "dividends": {}})["splits"][str(a["ex_date"])[:10]] = ratio
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue
    for a in ca.get("cash_dividends") or []:
        try:
            tgt = out.setdefault(a["symbol"], {"splits": {}, "dividends": {}})
            tgt["dividends"][str(a["ex_date"])[:10]] = float(a["rate"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


class AlpacaBarsSource:
    def __init__(self, cfg: ReaderConfig, key_id: str, secret: str, client: Any, *,
                 limiter: Optional[Callable[[], None]] = None):
        self.cfg, self._client, self._wait = cfg, client, limiter or (lambda: None)
        self._headers = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret, "Accept": "application/json"}

    def _get(self, url: str, params: Dict[str, Any]) -> Dict[str, Any]:
        self._wait()
        resp = self._client.get(url, params=params, headers=self._headers)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} from {url.split('?')[0]}")
        return resp.json()

    def fetch(self, symbols: Sequence[str], start: str, end: str) -> Dict[str, SymbolData]:
        h = self.cfg.history
        rows: Dict[str, List[Dict[str, Any]]] = {s: [] for s in symbols}
        token = None
        while True:
            params = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start, "end": end,
                      "adjustment": "raw", "feed": h.alpaca_bars_feed, "limit": 10000, "sort": "asc"}
            if token:
                params["page_token"] = token
            body = self._get(h.alpaca_bars_url, params)
            for sym, lst in parse_alpaca_bars(body).items():
                rows.setdefault(sym, []).extend(lst)
            token = body.get("next_page_token")
            if not token:
                break
        actions: Dict[str, Dict[str, Dict[str, float]]] = {}
        token = None
        while True:
            params = {"symbols": ",".join(symbols), "types": "forward_split,reverse_split,cash_dividend",
                      "start": start, "end": end, "limit": 1000}
            if token:
                params["page_token"] = token
            body = self._get(h.alpaca_actions_url, params)
            for sym, a in parse_alpaca_actions(body).items():
                tgt = actions.setdefault(sym, {"splits": {}, "dividends": {}})
                tgt["splits"].update(a["splits"])
                tgt["dividends"].update(a["dividends"])
            token = body.get("next_page_token")
            if not token:
                break
        out: Dict[str, SymbolData] = {}
        for sym in symbols:
            lst = rows.get(sym) or []
            df = pd.DataFrame(lst, columns=["date", "open", "high", "low", "close", "volume"])
            if len(df):
                df["date"] = pd.to_datetime(df["date"])
                df = df.set_index("date").sort_index()
            else:
                df = df.set_index("date")
            a = actions.get(sym, {"splits": {}, "dividends": {}})
            out[sym] = SymbolData(bars=df, splits=a["splits"], dividends=a["dividends"])
        return out


def sync_min_interval(interval_s: float) -> Callable[[], None]:
    """A blocking rate limiter: each call returns at least ``interval_s`` after the previous one."""
    import time
    last = [0.0]

    def wait() -> None:
        d = interval_s - (time.monotonic() - last[0])
        if d > 0:
            time.sleep(d)
        last[0] = time.monotonic()
    return wait


# ================================================================================ loader
@dataclass
class PriceLoadReport:
    requested: int = 0
    skipped_done: int = 0
    loaded: int = 0
    no_data: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    bars_written: int = 0


def chunked(items: Sequence[str], n: int) -> Iterable[List[str]]:
    for i in range(0, len(items), n):
        yield list(items[i:i + n])


def load_prices(store: PriceStore, source: str, fetch: Callable[[Sequence[str], str, str], Dict[str, SymbolData]],
                symbols: Sequence[str], start: str, end: str, *, chunk_symbols: int = 100,
                progress: Optional[Callable[[str], None]] = None) -> PriceLoadReport:
    """Resumable: a symbol with an ``ok``/``no_data`` load covering [start, end] is skipped."""
    say = progress or (lambda m: None)
    store.bind_source(source)
    rep = PriceLoadReport(requested=len(symbols))
    done = store.loaded_symbols(start, end)
    todo = [s for s in symbols if done.get(s) not in ("ok", "no_data")]
    rep.skipped_done = len(symbols) - len(todo)
    say(f"{len(symbols)} symbols, {rep.skipped_done} already loaded, {len(todo)} to fetch")
    for chunk in chunked(todo, chunk_symbols):
        try:
            got = fetch(chunk, start, end)
        except Exception as exc:   # whole chunk failed: record and go on, rerun resumes
            for s in chunk:
                store.record_load(s, start, end, "error", 0, {"error": f"{type(exc).__name__}: {str(exc)[:200]}"})
            rep.errors.append(f"{chunk[0]}..{chunk[-1]}: {type(exc).__name__}: {str(exc)[:200]}")
            say(f"  chunk {chunk[0]}..{chunk[-1]}: ERROR {type(exc).__name__}")
            continue
        for s in chunk:
            data = got.get(s)
            if data is None or len(data.bars) == 0:
                store.record_load(s, start, end, "no_data", 0)
                rep.no_data.append(s)
                continue
            rep.bars_written += store.write_symbol(s, data, start, end)
            rep.loaded += 1
        say(f"  {chunk[0]}..{chunk[-1]}: ok ({rep.loaded} loaded, {len(rep.no_data)} without data so far)")
    return rep
