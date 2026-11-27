"""
research/oddlot/prices.py — daily bars from the Yahoo Finance chart API (fetch = I/O; parsing = pure).

Every request ends before the cut-off (asserted before the request); every bar or split dated on/after the cut-off is
dropped inside the parser loop and only counted; `HoldoutViolation` is never caught. Yahoo OHLC are adjusted for
splits (not dividends): `unadjust` puts them back in the nominal units of the tender price, with the splits read
from a second request that ends on 2026-07-30 (splits after the cut-off cannot be known and are not looked for).
"""

from __future__ import annotations

import gzip
import hashlib
import json
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from crypto.holdout import HoldoutViolation

from . import rules

SPLITS_LAST_DAY = date(2026, 7, 30)
_UA = "Mozilla/5.0 (X11; Linux x86_64) research-client"


def _ts(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def _check(end: date, last_allowed: date) -> None:
    if end >= rules.CUTOFF:
        raise HoldoutViolation(f"price request ends {end}, on/after the cut-off {rules.CUTOFF}")
    if end > last_allowed:
        raise HoldoutViolation(f"price request ends {end}, after the window's last allowed day {last_allowed}")


def chart_url(ticker: str, start: date, end_inclusive: date, interval: str = "1d", splits: bool = False) -> str:
    return (f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?period1={_ts(start)}"
            f"&period2={_ts(end_inclusive + timedelta(days=1))}&interval={interval}"
            + ("&events=split" if splits else "") + "&includePrePost=false")


def parse_bars(raw: bytes, counter: Optional[Counter] = None) -> List[Dict[str, object]]:
    """[{date, open, high, low, close}] in exchange-local dates; bars on/after the cut-off dropped and counted."""
    counter = counter if counter is not None else Counter()
    d = json.loads(raw)
    res = (d.get("chart") or {}).get("result") or []
    if not res:
        return []
    r = res[0]
    tzname = (r.get("meta") or {}).get("exchangeTimezoneName") or "America/New_York"
    tz = ZoneInfo(tzname)
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    out = []
    for i, t in enumerate(ts):
        day = datetime.fromtimestamp(int(t), tz=timezone.utc).astimezone(tz).date()
        if day >= rules.CUTOFF:
            counter["bar:after_cutoff"] += 1
            continue
        vals = {k: (q.get(k) or [None] * len(ts))[i] for k in ("open", "high", "low", "close")}
        if any(v is None for v in vals.values()):
            counter["bar:null"] += 1
            continue
        out.append({"date": day, **{k: float(v) for k, v in vals.items()}})
    if any(b["date"] >= rules.CUTOFF for b in out):  # re-check (defence in depth)
        raise HoldoutViolation("bar on/after the cut-off survived the parser")
    return out


def parse_splits(raw: bytes, counter: Optional[Counter] = None) -> List[Tuple[date, float]]:
    """[(date, factor)] with factor = numerator / denominator; quotes of this response are never read."""
    counter = counter if counter is not None else Counter()
    d = json.loads(raw)
    res = (d.get("chart") or {}).get("result") or []
    if not res:
        return []
    sp = ((res[0].get("events") or {}).get("splits") or {})
    out = []
    for v in sp.values():
        day = datetime.fromtimestamp(int(v["date"]), tz=timezone.utc).date()
        if day >= rules.CUTOFF:
            counter["split:after_cutoff"] += 1
            continue
        num, den = float(v.get("numerator") or 0), float(v.get("denominator") or 0)
        if num > 0 and den > 0:
            out.append((day, num / den))
    return sorted(out)


def unadjust(bars: List[Dict[str, object]], splits: List[Tuple[date, float]]) -> List[Dict[str, object]]:
    """Nominal prices: multiply each bar by the product of the factors of the splits dated after it."""
    out = []
    for b in bars:
        f = 1.0
        for sd, fac in splits:
            if sd > b["date"]:
                f *= fac
        out.append({**b, **{k: b[k] * f for k in ("open", "high", "low", "close")}, "split_factor": f})
    return out


class YahooClient:
    """Cached GET client (raw bytes, gzip) under data_root/yahoo; spacing between requests."""

    def __init__(self, cache_dir: Path, min_interval_s: float = 0.6, offline: bool = False):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval_s = min_interval_s
        self.offline = offline
        self._last = 0.0
        self._http = None
        self.stats: Counter = Counter()

    def get(self, url: str) -> Optional[bytes]:
        h = hashlib.sha256(url.encode()).hexdigest()
        p = self.cache_dir / h[:2] / f"{h}.gz"
        if p.exists():
            self.stats["cache"] += 1
            return gzip.decompress(p.read_bytes())
        if self.offline:
            return None
        import httpx

        if self._http is None:
            self._http = httpx.Client(headers={"User-Agent": _UA}, timeout=30.0, follow_redirects=True)
        delay = 2.0
        for _ in range(5):
            wait = self._last + self.min_interval_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self._http.get(url)
            except Exception:  # noqa: BLE001 - network error: retry
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code == 200:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(gzip.compress(r.content, 6))
                self.stats["net"] += 1
                return r.content
            if r.status_code in (404, 400, 422):
                self.stats[f"http_{r.status_code}"] += 1
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(gzip.compress(r.content, 6))
                return r.content
            time.sleep(delay)
            delay *= 2
        self.stats["gave_up"] += 1
        return None

    def daily(self, ticker: str, start: date, end: date, last_allowed: date, counter: Counter) -> List[Dict[str, object]]:
        _check(end, last_allowed)
        raw = self.get(chart_url(ticker, start, end))
        bars = parse_bars(raw, counter) if raw else []
        if not bars:
            return []
        spraw = self.get(chart_url(ticker, start, SPLITS_LAST_DAY, interval="1mo", splits=True))
        sp = parse_splits(spraw, counter) if spraw else []
        return unadjust(bars, sp)
