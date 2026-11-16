"""I/O of the study: data.binance.vision daily files around each event (GET / HEAD only), .CHECKSUM verified, cut at read.

Stored per event: the 1-second bars of [t0 - 180 s, t0 + 20 min) only. No file of the holdout day or later is requested.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from crypto import bulk, holdout
from crypto.annreact import rules
from crypto.annreact.capture import bars_from_trades
from crypto.annreact.parsers import parse_aggtrades_zip

VISION = "https://data.binance.vision/data"
ROOT = Path(__file__).resolve().parents[2] / "data" / "crypto" / "annreact"


def day_str(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def event_days(t0: int, end_day: str) -> list:
    days = sorted({day_str(t0 - rules.WINDOW_BEFORE_MS), day_str(t0 + rules.WINDOW_AFTER_MS)})
    for d in days:
        if d >= rules.HOLDOUT_DAY:
            raise holdout.HoldoutViolation(f"a file of {d} would be requested (holdout starts {rules.HOLDOUT_DAY})")
        if d >= end_day:
            raise RuntimeError(f"day {d} is beyond the window of this stage (< {end_day})")
    return days


def _get(client: httpx.Client, url: str, head: bool = False):
    for attempt in range(6):
        try:
            r = client.head(url) if head else client.get(url)
        except httpx.HTTPError:
            time.sleep(1 + attempt)
            continue
        if r.status_code in (200, 404):
            return r
        time.sleep(1 + attempt)
    raise RuntimeError(f"failed: {url}")


def get_zip(client: httpx.Client, key: str):
    """(bytes | None, checksum_verified). A checksum that does not match is an error."""
    r = _get(client, f"{VISION}/{key}")
    if r.status_code != 200:
        return None, False
    c = _get(client, f"{VISION}/{key}.CHECKSUM")
    if c.status_code != 200:
        return r.content, False
    if hashlib.sha256(r.content).hexdigest() != c.text.split()[0].strip().lower():
        raise RuntimeError(f"checksum mismatch: {key}")
    return r.content, True


def resolve_perp(client: httpx.Client, ticker: str, t0: int):
    d = day_str(t0 - rules.DAY_MS)
    for pre in rules.PERP_PREFIXES:
        p = f"{pre}{ticker}USDT"
        if _get(client, f"{VISION}/futures/um/daily/klines/{p}/1m/{p}-1m-{d}.zip", head=True).status_code == 200:
            return p
    return None


def _window(df: pd.DataFrame, t0: int) -> pd.DataFrame:
    a, b = t0 - rules.WINDOW_BEFORE_MS, t0 + rules.WINDOW_AFTER_MS
    return df[(df["open_time"] >= a) & (df["open_time"] < b)]


def bars_spot_1s(client: httpx.Client, symbol: str, t0: int, end_day: str):
    parts, ver, days = [], True, []
    for d in event_days(t0, end_day):
        content, ok = get_zip(client, f"spot/daily/klines/{symbol}/1s/{symbol}-1s-{d}.zip")
        if content is None:
            continue
        df = bulk.parse_klines_zip(content, check_holdout=True, what=f"{symbol} 1s {d}")
        parts.append(_window(df, t0)[["open_time", "high", "low", "close", "volume"]])
        ver, days = ver and ok, days + [d]
    return (pd.concat(parts) if parts else None), {"days": days, "checksum_verified": bool(ver and days)}


def bars_aggtrades(client: httpx.Client, market: str, symbol: str, t0: int, end_day: str):
    """market: 'futures/um' or 'spot'. 1-second bars from the prints; `volume` holds the number of aggregate prints."""
    parts, ver, days = [], True, []
    limit = holdout.holdout_start_ms()
    for d in event_days(t0, end_day):
        content, ok = get_zip(client, f"{market}/daily/aggTrades/{symbol}/{symbol}-aggTrades-{d}.zip")
        if content is None:
            continue
        ts, px = parse_aggtrades_zip(content, what=f"{symbol} aggTrades {d}")
        if ts.size and int(ts.max()) >= limit:
            raise holdout.HoldoutViolation(f"{symbol} aggTrades {d}: row at {int(ts.max())} ms is inside the holdout")
        sec = ts // 1000 * 1000          # cut by the LABEL of the second (as the klines are), not by the print time:
        m = (sec >= t0 - rules.WINDOW_BEFORE_MS) & (sec < t0 + rules.WINDOW_AFTER_MS)   # no partial second at the edges
        t, hi, lo, cl = bars_from_trades(ts[m], px[m])
        cnt = np.bincount(np.searchsorted(t, ts[m] // 1000 * 1000), minlength=t.size) if t.size else np.zeros(0)
        parts.append(pd.DataFrame({"open_time": t, "high": hi, "low": lo, "close": cl, "volume": cnt.astype(float)}))
        ver, days = ver and ok, days + [d]
    return (pd.concat(parts) if parts else None), {"days": days, "checksum_verified": bool(ver and days)}


def fetch_event(key: str, source: str, ticker_or_symbol: str, t0: int, root: Path, end_day: str) -> dict:
    """source: 'spot' (symbol given), 'perp' (ticker given, symbol resolved), 'spot_agg' (symbol given; E0b only)."""
    meta_p, bars_p = root / f"{key}.json", root / f"{key}.parquet"
    if meta_p.exists():
        return json.loads(meta_p.read_text())
    root.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=180, follow_redirects=True)
    try:
        symbol = ticker_or_symbol
        if source == "perp":
            symbol = resolve_perp(client, ticker_or_symbol, t0)
            if symbol is None:
                meta = {"key": key, "status": "no_symbol", "symbol": None}
                meta_p.write_text(json.dumps(meta))
                return meta
        if source == "spot":
            df, info = bars_spot_1s(client, symbol, t0, end_day)
        else:
            df, info = bars_aggtrades(client, "futures/um" if source == "perp" else "spot", symbol, t0, end_day)
    finally:
        client.close()
    if df is None:
        meta = {"key": key, "status": "no_file", "symbol": symbol, **info}
    else:
        df = df.drop_duplicates("open_time").sort_values("open_time")
        df.to_parquet(bars_p, index=False)
        meta = {"key": key, "status": "ok", "symbol": symbol, "rows": int(len(df)), **info}
    meta_p.write_text(json.dumps(meta))
    return meta


def load_bars(key: str, root: Path):
    """(open_time, high, low, close) of the bars with volume > 0, or None."""
    p = root / f"{key}.parquet"
    if not p.exists():
        return None
    df = pd.read_parquet(p)
    df = df[df["volume"] > 0].drop_duplicates("open_time").sort_values("open_time")
    if df.empty:
        return None
    return (df["open_time"].to_numpy(dtype=np.int64), df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy())


def fetch_prints(key: str, source: str, symbol: str, t0: int, root: Path, end_day: str) -> dict:
    """Post-hoc side check: the prints of [t0 - 5 s, t0 + 20 min) with price, quantity and taker side."""
    from crypto.annreact.parsers import parse_aggtrades_sides_zip
    meta_p, out_p = root / f"{key}.json", root / f"{key}.parquet"
    if meta_p.exists():
        return json.loads(meta_p.read_text())
    root.mkdir(parents=True, exist_ok=True)
    market = "futures/um" if source == "perp" else "spot"
    limit = holdout.holdout_start_ms()
    parts = []
    client = httpx.Client(timeout=180, follow_redirects=True)
    try:
        for d in event_days(t0, end_day):
            content, _ = get_zip(client, f"{market}/daily/aggTrades/{symbol}/{symbol}-aggTrades-{d}.zip")
            if content is None:
                continue
            ts, px, qty, buy = parse_aggtrades_sides_zip(content, what=f"{symbol} aggTrades {d}")
            if ts.size and int(ts.max()) >= limit:
                raise holdout.HoldoutViolation(f"{symbol} aggTrades {d}: row at {int(ts.max())} ms is inside the holdout")
            m = (ts >= t0 - 5_000) & (ts < t0 + rules.WINDOW_AFTER_MS)
            parts.append(pd.DataFrame({"ts": ts[m], "price": px[m], "qty": qty[m], "taker_buy": buy[m]}))
    finally:
        client.close()
    if not parts:
        meta = {"key": key, "status": "no_file", "symbol": symbol}
    else:
        df = pd.concat(parts).sort_values("ts", kind="stable")
        df.to_parquet(out_p, index=False)
        meta = {"key": key, "status": "ok", "symbol": symbol, "rows": int(len(df))}
    meta_p.write_text(json.dumps(meta))
    return meta
