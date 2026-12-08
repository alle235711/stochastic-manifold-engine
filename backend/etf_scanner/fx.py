"""
etf_scanner/fx.py — FX rates and listing-currency metadata for the sizing layer (injectable, read only, no orders).
================================================================================
Two small services, both with the network behind an injected callable so tests never touch it.

FxRates   rate(from, to) = units of `to` per 1 unit of `from`. Only EUR-based Yahoo pairs are fetched
          (EURUSD=X, EURGBP=X, EURCHF=X, ...); other crosses go through EUR. The same currency is the identity (1.0).
          Layers: in-memory value (TTL `FX_TTL_S`) -> live fetch -> persistent last valid value (JSON file).
            * fresh memory value                              -> source "memory"
            * live fetch ok                                   -> source "live" (memory + persistent updated)
            * live fetch failed / not attempted, a last valid rate exists -> source "cached_fallback" (with its
              timestamp: the caller turns it into sizing_note = "fx_cached_fallback")
            * nothing at all                                  -> None (the caller turns it into "fx_unavailable";
              1:1 is NEVER assumed between two different currencies)
          A failed fetch is remembered for `FX_NEGATIVE_TTL_S` (no new attempt: a UI that re-asks on every keystroke
          never waits on Yahoo again). `allow_fetch=False` (the API path) never blocks on the network when ANY
          cached value exists; it only blocks, once, when there is no value at all and no recent failure, and a
          stale value is refreshed in a background thread (single flight). The fetch has a timeout.

CurrencyResolver  the currency of the PRICES of a listing, never guessed from a price:
          1. explicit metadata (the `currency` column of the universe CSV, the persisted row of the database);
          2. a deterministic venue map ONLY for venues verified as single-currency
             (`params.VENUE_SINGLE_CURRENCY`: NYSE / NASDAQ -> USD, MIL / EPA / EAM -> EUR);
          3. otherwise (XETRA, LSE, ...) an explicit lookup, lazy and cached in a local file: `fetch_currency(ticker)`
             (Yahoo `fast_info["currency"]`), at most `max_fetch` per call, failures remembered. Never run over a
             whole universe: only for the listings a caller asks about.
          No answer -> None (sizing says "currency_unknown").
          The scanner's own prices are already in the ISO main unit (GBX x 0.01 -> GBP): `iso_for_scanner_prices`
          maps a pence code to GBP for them; `sizing.size_position` itself still accepts raw pence.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, Mapping, Optional, Tuple

from etf_scanner import params as PRM

DEFAULT_FX_CACHE = Path(__file__).resolve().parents[1] / "data" / "etf_scanner" / "fx_cache.json"
DEFAULT_CCY_CACHE = Path(__file__).resolve().parents[1] / "data" / "etf_scanner" / "currency_cache.json"
FX_CACHE_ENV = "ETF_SCANNER_FX_CACHE"
CCY_CACHE_ENV = "ETF_SCANNER_CURRENCY_CACHE"

SRC_IDENTITY, SRC_MEMORY, SRC_LIVE, SRC_CACHED = "identity", "memory", "live", "cached_fallback"


@dataclass(frozen=True)
class FxQuote:
    rate: float                 # units of `to` per 1 unit of `from`
    ts: Optional[str]           # ISO UTC time of the underlying observation (None for the identity)
    source: str                 # identity | memory | live | cached_fallback

    @property
    def is_fallback(self) -> bool:
        return self.source == SRC_CACHED


def _iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def _read_json(path: Optional[Path]) -> Dict:
    try:
        return json.loads(Path(path).read_text()) if path and Path(path).exists() else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Optional[Path], data: Dict) -> None:
    if not path:
        return
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, sort_keys=True))
        os.replace(tmp, p)
    except OSError:
        pass                                              # a cache that cannot be written is only a missing cache


def yahoo_last_price(symbol: str, timeout: float = PRM.FX_FETCH_TIMEOUT_S) -> float:
    """Default fetch: the last daily close of a Yahoo FX symbol (lazy import; raises on any problem)."""
    import yfinance as yf

    df = yf.download(symbol, period="5d", interval="1d", progress=False, auto_adjust=False, timeout=timeout,
                     threads=False)
    if df is None or df.empty:
        raise RuntimeError(f"no data for {symbol}")
    close = df["Close"]
    if hasattr(close, "columns"):
        close = close.iloc[:, 0]
    return float(close.dropna().iloc[-1])


class FxRates:
    """See the module docstring. `fetch(symbol) -> float` is injectable; `clock()` returns epoch seconds."""

    def __init__(self, fetch: Optional[Callable[[str], float]] = None, clock: Callable[[], float] = time.time,
                 cache_path: Optional[os.PathLike] = None, ttl_s: float = PRM.FX_TTL_S,
                 negative_ttl_s: float = PRM.FX_NEGATIVE_TTL_S, background: bool = True):
        self.fetch = fetch or yahoo_last_price
        self.clock = clock
        self.cache_path = Path(cache_path or os.environ.get(FX_CACHE_ENV) or DEFAULT_FX_CACHE)
        self.ttl_s, self.negative_ttl_s = float(ttl_s), float(negative_ttl_s)
        self.background = background
        self._mem: Dict[str, Tuple[float, float]] = {}        # symbol -> (EUR-based price, fetched epoch)
        self._neg: Dict[str, float] = {}                      # symbol -> no new attempt before this epoch
        self._lock = threading.Lock()
        self._inflight: Dict[str, threading.Thread] = {}

    # ── one EUR-based price ───────────────────────────────────────────────
    @staticmethod
    def symbol(ccy: str) -> str:
        return f"EUR{ccy.upper()}=X"                           # units of ccy per 1 EUR

    def _persisted(self, symbol: str) -> Optional[Tuple[float, float]]:
        d = _read_json(self.cache_path).get(symbol)
        try:
            px, ts = float(d["px"]), float(d["epoch"])
        except (TypeError, KeyError, ValueError):
            return None
        return (px, ts) if math.isfinite(px) and px > 0 else None

    def _store(self, symbol: str, px: float, epoch: float) -> None:
        self._mem[symbol] = (px, epoch)
        data = _read_json(self.cache_path)
        data[symbol] = {"px": px, "epoch": epoch, "ts": _iso(epoch)}
        _write_json(self.cache_path, data)

    def _try_fetch(self, symbol: str) -> Optional[Tuple[float, float]]:
        now = self.clock()
        try:
            px = float(self.fetch(symbol))
            if not (math.isfinite(px) and px > 0):
                raise ValueError("implausible rate")
        except Exception:                                       # noqa: BLE001 — a rate never stops the API
            with self._lock:
                self._neg[symbol] = now + self.negative_ttl_s
            return None
        with self._lock:
            self._store(symbol, px, now)
            self._neg.pop(symbol, None)
        return px, now

    def _refresh_in_background(self, symbol: str) -> None:
        with self._lock:
            t = self._inflight.get(symbol)
            if t is not None and t.is_alive():
                return                                          # single flight
            if self._neg.get(symbol, 0.0) > self.clock():
                return
            t = threading.Thread(target=self._try_fetch, args=(symbol,), daemon=True, name=f"fx-{symbol}")
            self._inflight[symbol] = t
        t.start()

    def _price(self, symbol: str, allow_fetch: bool) -> Optional[Tuple[float, float, str]]:
        now = self.clock()
        with self._lock:
            mem = self._mem.get(symbol)
            neg_until = self._neg.get(symbol, 0.0)
        if mem and now - mem[1] <= self.ttl_s:
            return mem[0], mem[1], SRC_MEMORY
        last = mem or self._persisted(symbol)
        can_try = now >= neg_until
        if allow_fetch and can_try:
            got = self._try_fetch(symbol)
            if got:
                return got[0], got[1], SRC_LIVE
        elif not allow_fetch and last is None and can_try:
            got = self._try_fetch(symbol)                       # nothing cached: block once, bounded by the timeout
            if got:
                return got[0], got[1], SRC_LIVE
        elif not allow_fetch and last is not None and can_try:
            if self.background:
                self._refresh_in_background(symbol)             # serve the cached value now, refresh for the next call
            else:
                got = self._try_fetch(symbol)
                if got:
                    return got[0], got[1], SRC_LIVE
        if last is None:
            return None
        return last[0], last[1], SRC_CACHED

    # ── public ────────────────────────────────────────────────────────────
    def rate(self, from_ccy: str, to_ccy: str, allow_fetch: bool = True) -> Optional[FxQuote]:
        """Units of `to_ccy` per 1 unit of `from_ccy`; None when no rate exists (never 1:1 across currencies)."""
        a, b = str(from_ccy).upper(), str(to_ccy).upper()
        if a == b:
            return FxQuote(1.0, None, SRC_IDENTITY)
        legs = []                                               # (symbol, invert)
        if b == "EUR":
            legs = [(self.symbol(a), True)]
        elif a == "EUR":
            legs = [(self.symbol(b), False)]
        else:
            legs = [(self.symbol(a), True), (self.symbol(b), False)]
        rate, oldest, source = 1.0, None, SRC_MEMORY
        for sym, inv in legs:
            got = self._price(sym, allow_fetch)
            if got is None:
                return None
            px, epoch, src = got
            rate *= (1.0 / px) if inv else px
            oldest = epoch if oldest is None else min(oldest, epoch)
            if src == SRC_CACHED:
                source = SRC_CACHED
            elif src == SRC_LIVE and source != SRC_CACHED:
                source = SRC_LIVE
        return FxQuote(float(rate), _iso(oldest) if oldest is not None else None, source)

    def warm(self, currencies: Iterable[str], capital_currency: str = PRM.CAPITAL_CURRENCY) -> None:
        """Ask for the rates of `currencies` into the capital currency (the API calls this before enriching)."""
        for c in {str(x).upper() for x in currencies if x}:
            self.rate(c, capital_currency, allow_fetch=False)


# ── listing currency ──────────────────────────────────────────────────────
def iso_for_scanner_prices(currency: Optional[str]) -> Optional[str]:
    """The scanner's stored prices are in the ISO main unit (`bars.normalize_*` already applied GBX x 0.01)."""
    if not currency:
        return None
    return "GBP" if currency in PRM.GBX_CODES else str(currency).upper()


def yahoo_currency(ticker: str, timeout: float = PRM.FX_FETCH_TIMEOUT_S) -> Optional[str]:
    """Default lookup: Yahoo `fast_info["currency"]` of one ticker (lazy import; None on any problem)."""
    try:
        import yfinance as yf

        from etf_scanner import venues as V

        cur = yf.Ticker(V.yahoo_ticker(ticker)).fast_info["currency"]
        return str(cur) if cur else None
    except Exception:                                           # noqa: BLE001
        return None


class CurrencyResolver:
    """The currency of the prices of a listing, by the hierarchy of the module docstring."""

    def __init__(self, fetch_currency: Optional[Callable[[str], Optional[str]]] = None,
                 cache_path: Optional[os.PathLike] = None, clock: Callable[[], float] = time.time,
                 negative_ttl_s: float = 3600.0, max_fetch: int = 5):
        self.fetch_currency = fetch_currency or yahoo_currency
        self.cache_path = Path(cache_path or os.environ.get(CCY_CACHE_ENV) or DEFAULT_CCY_CACHE)
        self.clock = clock
        self.negative_ttl_s = float(negative_ttl_s)
        self.max_fetch = int(max_fetch)
        self._neg: Dict[str, float] = {}
        self._lock = threading.Lock()

    def resolve(self, ticker: str, venue: Optional[str], metadata: Optional[str] = None,
                fetch_budget: Optional[list] = None) -> Tuple[Optional[str], Optional[str]]:
        """(currency, how) with how in {"metadata", "venue_map", "cache", "fetched"}; (None, None) = unknown.
        `fetch_budget` is a one-element list holding the lookups still allowed in this call (None = max_fetch)."""
        if metadata and str(metadata).strip() and str(metadata).strip().lower() not in ("nan", "none"):
            return str(metadata).strip(), "metadata"
        if venue in PRM.VENUE_SINGLE_CURRENCY:
            return PRM.VENUE_SINGLE_CURRENCY[venue], "venue_map"
        key = str(ticker).upper()
        cached = _read_json(self.cache_path).get(key)
        if isinstance(cached, dict) and cached.get("currency"):
            return str(cached["currency"]), "cache"
        budget = fetch_budget if fetch_budget is not None else [self.max_fetch]
        with self._lock:
            blocked = self._neg.get(key, 0.0) > self.clock()
        if blocked or budget[0] <= 0:
            return None, None
        budget[0] -= 1
        cur = None
        try:
            cur = self.fetch_currency(ticker)
        except Exception:                                       # noqa: BLE001
            cur = None
        if not cur:
            with self._lock:
                self._neg[key] = self.clock() + self.negative_ttl_s
            return None, None
        data = _read_json(self.cache_path)
        data[key] = {"currency": str(cur), "ts": _iso(self.clock())}
        _write_json(self.cache_path, data)
        return str(cur), "fetched"
