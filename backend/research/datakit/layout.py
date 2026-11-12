"""
research/datakit/layout.py — constants and on-disk layout of the frozen exploratory dataset `explore_v1`.

Shared by `export.py` (writer) and `loader.py` (the ONLY reader). Nothing here performs I/O.

    explore_v1/
      MANIFEST.json            sha256 / rows / first+last timestamp / source keys of every file, discards, gaps
      universe.csv             one row per exported USDⓈ-M USDT perpetual (delisted included)
      README.md                layout + how to read it (generated)
      klines_perp/<SYMBOL>/<YYYY>.parquet     1h klines of the perpetual (all 12 archive columns)
      klines_spot/<SYMBOL>/<YYYY>.parquet     1h klines of the spot twin (when one exists; SYMBOL = the perp symbol)
      funding/<SYMBOL>/<YYYY>.parquet         settlements with the effective funding interval
      metrics/<SYMBOL>/<YYYY>.parquet         phase B: open interest / long-short ratios aggregated to 1 h

Windows (half-open, UTC, ms since epoch). The cut-off is `crypto/holdout_freeze.json` (2026-08-01): no file, month or
day dated on or after it is ever downloaded or read. DISCOVERY is free to use; VALIDATION needs a frozen trial.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, Tuple

DATASET = "explore_v1"
SCHEMA = 1

BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_OUT_ROOT = BACKEND / "data" / "datakit" / "out"
DEFAULT_OUT = DEFAULT_OUT_ROOT / DATASET
DEFAULT_CACHE = BACKEND / "data" / "datakit" / "cache"
STATE_DIRNAME = "_state"  # resume sidecars, next to (never inside) the dataset folder

PERIOD_START = date(2020, 1, 1)
DISCOVERY_END = date(2025, 1, 1)  # exclusive; also the start of the validation window
CUTOFF = date(2026, 8, 1)  # exclusive; == holdout start (crypto/holdout_freeze.json)
LAST_MONTH = "2026-07"  # last monthly archive file that may be downloaded

HOUR_MS = 3_600_000
MIN_HOURLY_ROWS = 6 * 30 * 24  # "at least 6 months of data in the period" = 4320 hourly klines
MAX_FILE_BYTES = 90 * 1000 * 1000  # no file above 90 MB
DELISTED_BEFORE = date(2026, 7, 31)  # delisted <=> last 1h perp bar opens before this day (period data only)


def day_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


PERIODS: Dict[str, Tuple[int, int]] = {
    "discovery": (day_ms(PERIOD_START), day_ms(DISCOVERY_END)),
    "validation": (day_ms(DISCOVERY_END), day_ms(CUTOFF)),
}

KLINE_PERP, KLINE_SPOT, FUNDING, METRICS = "klines_perp", "klines_spot", "funding", "metrics"
KINDS = (KLINE_PERP, KLINE_SPOT, FUNDING, METRICS)
# the column that carries the (ms, UTC) time of a row, per kind
TIME_COLUMN: Dict[str, str] = {
    KLINE_PERP: "open_time",
    KLINE_SPOT: "open_time",
    FUNDING: "calc_time",
    METRICS: "open_time",  # start of the 1 h bucket
}
UNIVERSE = "universe"  # pseudo-kind of `load` (metadata table; not time-gated)

BASE_URL = "https://data.binance.vision"


def rel_path(kind: str, symbol: str, year: int) -> str:
    return f"{kind}/{symbol}/{year}.parquet"


def year_of_ms(t_ms: int) -> int:
    return datetime.fromtimestamp(t_ms / 1000, timezone.utc).year


def years_of_window(start_ms: int, end_ms: int) -> range:
    """Calendar years whose files can hold rows of the half-open window [start_ms, end_ms)."""
    return range(year_of_ms(start_ms), year_of_ms(end_ms - 1) + 1)
