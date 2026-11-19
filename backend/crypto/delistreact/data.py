"""I/O of the Binance side: archive file existence (HEAD) for the event table, and 1-second bars of each event window.

GET / HEAD only on data.binance.vision; `.CHECKSUM` verified (crypto.annreact.data.get_zip); window cut at read by the
LABEL of the second to [t0 - 180 s, t0 + 3700 s); no file of 2026-08-01 or later is ever requested.
"""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from crypto import bulk, holdout
from crypto.annreact import data as adata
from crypto.annreact.capture import bars_from_trades
from crypto.annreact.parsers import parse_aggtrades_zip
from crypto.delistreact import rules
from crypto.delistreact.events import day_str

VISION = adata.VISION
ROOT = Path(__file__).resolve().parents[2] / "data" / "crypto" / "delistreact"


def event_days(t0: int) -> list:
    days = sorted({day_str(t0 - rules.WINDOW_BEFORE_MS), day_str(t0 + rules.WINDOW_AFTER_MS)})
    for d in days:
        if d >= rules.HOLDOUT_DAY:
            raise holdout.HoldoutViolation(f"a file of {d} would be requested (holdout starts {rules.HOLDOUT_DAY})")
    return days


def pair_availability(client: httpx.Client, ticker: str, t0: int) -> dict:
    """HEAD on the spot 1m kline file of the UTC day before t0, per quote (file names only, no content)."""
    d = day_str(t0 - rules.DAY_MS)
    if d >= rules.HOLDOUT_DAY:
        raise holdout.HoldoutViolation(d)
    out = {}
    for q in rules.QUOTES:
        s = f"{ticker}{q}"
        out[q] = adata._get(client, f"{VISION}/spot/daily/klines/{s}/1m/{s}-1m-{d}.zip", head=True).status_code == 200
    return out


def one_s_exists(client: httpx.Client, symbol: str, t0: int) -> bool:
    return all(adata._get(client, f"{VISION}/spot/daily/klines/{symbol}/1s/{symbol}-1s-{d}.zip", head=True).status_code
               == 200 for d in event_days(t0))


def cut_window(t_label: np.ndarray, t0: int) -> np.ndarray:
    """Mask of the bars whose LABEL (open, ms) lies in [t0 - 180 s, t0 + 3700 s)."""
    return (t_label >= t0 - rules.WINDOW_BEFORE_MS) & (t_label < t0 + rules.WINDOW_AFTER_MS)


def bars_1s_klines(client: httpx.Client, symbol: str, t0: int):
    parts, ver, days = [], True, []
    for d in event_days(t0):
        content, ok = adata.get_zip(client, f"spot/daily/klines/{symbol}/1s/{symbol}-1s-{d}.zip")
        if content is None:
            return None, {"days": days, "missing_day": d}
        df = bulk.parse_klines_zip(content, check_holdout=True, what=f"{symbol} 1s {d}")
        df = df[cut_window(df["open_time"].to_numpy(dtype=np.int64), t0)]
        parts.append(df[["open_time", "high", "low", "close", "volume"]])
        ver, days = ver and ok, days + [d]
    return pd.concat(parts), {"days": days, "checksum_verified": bool(ver and days), "source": "1s_klines"}


def bars_spot_aggtrades(client: httpx.Client, symbol: str, t0: int):
    parts, ver, days = [], True, []
    limit = holdout.holdout_start_ms()
    for d in event_days(t0):
        content, ok = adata.get_zip(client, f"spot/daily/aggTrades/{symbol}/{symbol}-aggTrades-{d}.zip")
        if content is None:
            return None, {"days": days, "missing_day": d}
        ts, px = parse_aggtrades_zip(content, what=f"{symbol} aggTrades {d}")
        if ts.size and int(ts.max()) >= limit:
            raise holdout.HoldoutViolation(f"{symbol} aggTrades {d}: row at {int(ts.max())} ms is inside the holdout")
        m = cut_window(ts // 1000 * 1000, t0)
        t, hi, lo, cl = bars_from_trades(ts[m], px[m])
        cnt = np.bincount(np.searchsorted(t, ts[m] // 1000 * 1000), minlength=t.size) if t.size else np.zeros(0)
        parts.append(pd.DataFrame({"open_time": t, "high": hi, "low": lo, "close": cl, "volume": cnt.astype(float)}))
        ver, days = ver and ok, days + [d]
    return pd.concat(parts), {"days": days, "checksum_verified": bool(ver and days), "source": "spot_aggTrades"}


def fetch_event(key: str, symbol: str, t0: int, root: Path) -> dict:
    """Bars of one event -> root/<key>.parquet + root/<key>.json. 1s klines first, spot aggTrades if a file is missing."""
    meta_p, bars_p = root / f"{key}.json", root / f"{key}.parquet"
    if meta_p.exists():
        return json.loads(meta_p.read_text())
    root.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=180, follow_redirects=True) as client:
        df, info = bars_1s_klines(client, symbol, t0)
        if df is None:
            df, info = bars_spot_aggtrades(client, symbol, t0)
    if df is None:
        meta = {"key": key, "status": "no_file", "symbol": symbol, **info}
    else:
        df = df.drop_duplicates("open_time").sort_values("open_time")
        holdout.assert_times_clean(df["open_time"].to_numpy(dtype=np.int64), what=f"{key} bars")
        df.to_parquet(bars_p, index=False)
        meta = {"key": key, "status": "ok", "symbol": symbol, "rows": int(len(df)), **info}
    meta_p.write_text(json.dumps(meta))
    return meta


def load_bars(key: str, root: Path):
    """(open_time, high, low, close) of the bars with volume > 0, or None (same contract as annreact.data.load_bars)."""
    return adata.load_bars(key, root)
