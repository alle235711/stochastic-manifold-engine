"""
I/O of the map: the sources that feed the bar builder, with the holdout enforced BEFORE anything is read.

bulk   USDⓈ-M daily bookTicker + trades (crypto.mm.sources.iter_bulk_day: the whole window is checked against
       crypto.holdout before the first download, every parsed timestamp again); monthly fundingRate for the funding
       family; monthly 1 h klines (with the taker-buy volume) for the horizons >= 1 h.
rec    recorder files (crypto.mm.sources.iter_rec / iter_rec_fv): all recorded data are after the C0 holdout start, so
       a frozen split is REQUIRED (--rec-split, C1_THEORY §6.3) and checked against the registry; the split is enforced
       on every record of every stream. The external underlying (equity recorder) is read only when asked for.

Nothing here can place an order; there is no key and no private endpoint.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

import numpy as np
import pandas as pd

from crypto import holdout, paths
from crypto.bulk import KLINE_COLS, _read_csv_bytes, funding_key, kline_key, parse_funding_zip, to_ms
from crypto.mm import rec_split as rs
from crypto.mm.sources import (NS_PER_DAY, day_start_ns, days, ensure_local, iter_bulk_day, iter_rec,
                               iter_rec_fv)


class MapSourceError(RuntimeError):
    pass


def month_of(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def months_between(first: date, last: date) -> List[str]:
    out, y, m = [], first.year, first.month
    while (y, m) <= (last.year, last.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def check_window(first: date, last: date, *, what: str, today: Optional[date] = None) -> None:
    """The bulk window [first, last] must end before the holdout (the whole window is refused otherwise)."""
    if last < first:
        raise MapSourceError("--to must not precede --from")
    holdout.assert_window(
        day_start_ns(first) // 1_000_000, (day_start_ns(last) + NS_PER_DAY) // 1_000_000, what=what, today=today
    )


# ── bulk event streams ───────────────────────────────────────────────────────────────────────────────
def bulk_day_events(client, cache_dir: Path, symbol: str, day: date, *, trades_dataset: str, today: Optional[date],
                    stats: Dict[str, int]) -> Iterator:
    return iter_bulk_day(client, cache_dir, symbol, day, trades_dataset=trades_dataset, today=today, stats=stats)


# ── recorded streams ─────────────────────────────────────────────────────────────────────────────────
def load_split(path: Optional[Path], registry_path: Optional[Path]) -> rs.RecSplit:
    if path is None:
        raise MapSourceError(
            "recorded data are all after the holdout start: a frozen split is required (--rec-split FILE, "
            "C1_THEORY §6.3); none is active by default"
        )
    split = rs.load(Path(path))
    rs.check_not_peeked(split, registry_path)
    return split


def rec_events(symbol: str, first: date, last: date, *, split: rs.RecSplit, rec_dir: Optional[Path] = None,
               eq_dir: Optional[Path] = None, underlying: Optional[str] = None, feed: str = "iex",
               exchange: str = "binance", market: str = "usdm", stats: Optional[Dict[str, int]] = None) -> Iterator:
    start, end = day_start_ns(first), day_start_ns(last) + NS_PER_DAY
    stats = stats if stats is not None else {}
    root = rec_dir or paths.record_dir()
    if underlying:
        return iter_rec_fv(root, eq_dir or paths.record_equity_dir(), symbol, underlying, start, end, split=split,
                           feed=feed, with_marks=True, exchange=exchange, market=market, stats=stats)
    return iter_rec(root, symbol, start, end, split=split, exchange=exchange, market=market, stats=stats)


# ── funding and klines from the bulk archive ─────────────────────────────────────────────────────────
def funding_steps(client, cache_dir: Path, symbol: str, first: date, last: date, *, today: Optional[date] = None
                  ) -> Tuple[np.ndarray, np.ndarray, str]:
    """
    (settlement time ns, rate, note) of the fundingRate months covering [first, last]; months that are in the
    holdout raise (never read), months missing from the archive are skipped and reported in the note.
    """
    parts, missing = [], []
    for m in months_between(first, last):
        if not holdout.is_allowed_month(m, today):
            raise holdout.HoldoutViolation(f"{symbol} fundingRate {m}: month is in the holdout")
        p = ensure_local(client, funding_key(symbol, m), cache_dir)
        if p is None:
            missing.append(m)
            continue
        parts.append(parse_funding_zip(Path(p).read_bytes(), what=f"fundingRate:{symbol}:{m}"))
    if not parts:
        return np.zeros(0, dtype=np.int64), np.zeros(0), f"no fundingRate month available ({len(missing)} missing)"
    df = pd.concat(parts, ignore_index=True).sort_values("calc_time").drop_duplicates("calc_time")
    note = f"{len(df)} settlements" + (f"; missing months: {', '.join(missing)}" if missing else "")
    return df["calc_time"].to_numpy(dtype=np.int64) * 1_000_000, df["rate"].to_numpy(dtype=float), note


def parse_klines_with_flow(data: bytes, *, what: str = "klines") -> pd.DataFrame:
    """Monthly kline zip -> open_time (ms), OHLC, quote volume, trades count and the TAKER-BUY quote volume."""
    df = _read_csv_bytes(data, KLINE_COLS)
    out = pd.DataFrame({
        "open_time": to_ms(df["open_time"].to_numpy(), what=what, column="open_time"),
        "high": df["high"].astype(float), "low": df["low"].astype(float), "close": df["close"].astype(float),
        "quote_volume": df["quote_volume"].astype(float), "count": df["count"].astype("int64"),
        "taker_buy_quote": df["taker_buy_quote"].astype(float),
    }).sort_values("open_time", kind="stable").drop_duplicates("open_time").reset_index(drop=True)
    holdout.assert_times_clean(out["open_time"].to_numpy(), what=what)
    return out


def hourly_klines(client, cache_dir: Path, symbol: str, first: date, last: date, *, today: Optional[date] = None
                  ) -> Tuple[Optional[pd.DataFrame], str]:
    """Hourly USDⓈ-M klines of the months covering [first, last] (holdout months raise); trimmed to the window."""
    parts, missing = [], []
    for m in months_between(first, last):
        if not holdout.is_allowed_month(m, today):
            raise holdout.HoldoutViolation(f"{symbol} klines 1h {m}: month is in the holdout")
        p = ensure_local(client, kline_key("usdm", symbol, "1h", m), cache_dir)
        if p is None:
            missing.append(m)
            continue
        parts.append(parse_klines_with_flow(Path(p).read_bytes(), what=f"klines:{symbol}:1h:{m}"))
    if not parts:
        return None, f"no 1h kline month available ({len(missing)} missing)"
    df = pd.concat(parts, ignore_index=True)
    lo, hi = day_start_ns(first) // 1_000_000, (day_start_ns(last) + NS_PER_DAY) // 1_000_000
    df = df[(df["open_time"] >= lo) & (df["open_time"] < hi)].reset_index(drop=True)
    return df, f"{len(df)} hourly bars" + (f"; missing months: {', '.join(missing)}" if missing else "")


def klines_to_bars(df: pd.DataFrame, first: date, last: date, fr_ts_ns: np.ndarray, fr_rate: np.ndarray
                   ) -> Dict[str, np.ndarray]:
    """
    Hourly bars on the full UTC grid of [first, last] (missing hours: NaN and gap = 1) in the field layout of the bar
    builder. mid_end is the hourly CLOSE (no book: the half spread is NaN, the cost proxy comes from OHLC);
    buy_q / sell_q = taker-buy / taker-sell quote volume; fr_end = last settled funding rate at the end of the bar.
    """
    t0 = day_start_ns(first) // 1_000_000
    n = ((day_start_ns(last) + NS_PER_DAY) // 1_000_000 - t0) // 3_600_000
    idx = ((df["open_time"].to_numpy() - t0) // 3_600_000).astype(np.int64)
    ok = (idx >= 0) & (idx < n)
    idx = idx[ok]

    def col(name: str, fill: float = np.nan) -> np.ndarray:
        a = np.full(n, fill)
        a[idx] = df[name].to_numpy(dtype=float)[ok]
        return a

    quote, buy = col("quote_volume", 0.0), col("taker_buy_quote", 0.0)
    gap = np.ones(n)
    gap[idx] = 0.0
    out = {k: np.full(n, np.nan) for k in ("half_spread", "imb_tw", "imb_end", "micro_end", "prem_end", "u_end")}
    out.update(mid_end=col("close"), buy_q=buy, sell_q=np.maximum(quote - buy, 0.0), n_trd=col("count", 0.0),
               gap=gap, fr_end=np.full(n, np.nan), high=col("high"), low=col("low"))
    if fr_ts_ns.size:
        ends = (t0 + (np.arange(n, dtype=np.int64) + 1) * 3_600_000) * 1_000_000
        pos = np.searchsorted(fr_ts_ns, ends, side="right") - 1
        fr = np.full(n, np.nan)
        fr[pos >= 0] = fr_rate[pos[pos >= 0]]
        out["fr_end"] = fr
    return out


def aggregate_hourly(bars: Dict[str, np.ndarray], m: int) -> Dict[str, np.ndarray]:
    """Group `m` consecutive hourly bars (the grid starts at a UTC midnight, so 4 h and 24 h bars are aligned)."""
    n = bars["mid_end"].size - bars["mid_end"].size % m
    k = n // m

    def last(a):
        return a[:n].reshape(k, m)[:, -1]

    def tot(a):
        return a[:n].reshape(k, m).sum(axis=1)

    return {
        "mid_end": last(bars["mid_end"]), "half_spread": np.full(k, np.nan), "imb_tw": np.full(k, np.nan),
        "imb_end": np.full(k, np.nan), "micro_end": np.full(k, np.nan), "buy_q": tot(bars["buy_q"]),
        "sell_q": tot(bars["sell_q"]), "n_trd": tot(bars["n_trd"]), "fr_end": last(bars["fr_end"]),
        "prem_end": np.full(k, np.nan), "u_end": np.full(k, np.nan),
        "gap": bars["gap"][:n].reshape(k, m).max(axis=1),
    }


def bulk_files_needed(symbol: str, first: date, last: date, trades_dataset: str, slow: Optional[Tuple[date, date]]
                      ) -> List[str]:
    """Keys the bulk source will use (for the `plan` command and the disk estimate)."""
    from crypto.mm.sources import bulk_day_key

    keys = [bulk_day_key(ds, symbol, d) for d in days(first, last) for ds in ("bookTicker", trades_dataset)]
    lo, hi = (slow if slow else (first, last))
    for m in months_between(lo, hi):
        keys.append(funding_key(symbol, m))
        keys.append(kline_key("usdm", symbol, "1h", m))
    return keys
