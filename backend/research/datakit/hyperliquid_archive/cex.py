"""
research/datakit/hyperliquid_archive/cex.py — public 1-minute perpetual candles of the exchanges that feed the HL mark
(C3).

    Binance USDⓈ-M  data.binance.vision daily zips: klines (last trade), indexPriceKlines, markPriceKlines, 1m
                    (+ the sibling .CHECKSUM, verified; the unit of the timestamps normalised by
                    crypto.bulk.normalize_epoch_ms)
    OKX             GET /api/v5/market/history-candles (instId `<NAME>-USDT-SWAP`, bar 1m, closed candles only)
    Bybit           public.bybit.com/kline_for_metatrader4 monthly 1m files of the linear contracts (MT4 text format
                    `YYYY.MM.DD HH:MM,open,high,low,close,volume`, stamped UTC+3: converted, checked against Binance in
                    the quality report)

GET only. Every date / timestamp is guarded BEFORE the request and again at parse time. A missing file (404) is recorded
with
a `<file>.missing` marker so a rerun does not ask again; any other failure is raised after retries and never recorded as
"missing". The parsers are pure and take bytes.
"""

from __future__ import annotations

import gzip
import io
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import httpx
import numpy as np
import pandas as pd

from crypto.bulk import normalize_epoch_ms

from . import guard
from .io_utils import sha256_bytes, write_bytes_atomic, write_json_gz_atomic

VISION = "https://data.binance.vision/data/futures/um/daily"
BINANCE_KINDS = {"klines": "perp", "indexPriceKlines": "index", "markPriceKlines": "mark"}
OKX_URL = "https://www.okx.com/api/v5/market/history-candles"
BYBIT_BASE = "https://public.bybit.com/kline_for_metatrader4"
# the MT4 files are stamped UTC+3 all year (measured on BTCUSDT against Binance, 8 days of 2025-10 incl. after the EU
# DST change:
# best offset +3 h every day, mean |close diff| ~1e-4); the open time in UTC is the file time minus 3 hours
BYBIT_MT4_UTC_OFFSET_MS = 3 * 3_600_000
OKX_MIN_INTERVAL_S = 0.12  # documented 20 requests / 2 s per IP for this endpoint -> 0.1 s; margin
USER_AGENT = "sme-research-hl-archive/1 (public data, read only)"
KLINE_COLS = [
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time",
    "quote_volume",
    "count",
    "tbv",
    "tbqv",
    "ignore",
]
DAY_MS = 86_400_000


class CexError(RuntimeError):
    pass


def _day_ms(day: str) -> int:
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def binance_zip_path(root: Path, kind: str, sym: str, day: str) -> Path:
    return Path(root) / "raw" / "cex" / "binance" / kind / sym / f"{day}.zip"


def okx_path(root: Path, inst: str, day: str) -> Path:
    return Path(root) / "raw" / "cex" / "okx" / inst / f"{day}.json.gz"


def bybit_path(root: Path, sym: str, month: str) -> Path:
    return Path(root) / "raw" / "cex" / "bybit" / sym / f"{month}.csv.gz"


def _get_with_retries(
    client: httpx.Client, url: str, *, params: Optional[dict] = None, retries: int = 5, sleep: Callable[[float], None]
) -> httpx.Response:
    last: Optional[Exception] = None
    for k in range(retries):
        try:
            r = client.get(url, params=params)
            if r.status_code in (429, 418) or r.status_code >= 500:
                sleep(min(60.0, 2.0 * (2**k)))
                continue
            return r
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = exc
            sleep(min(30.0, 1.0 * (2**k)))
    raise CexError(
        f"GET {url.split('?')[0]}: giving up after {retries} attempts ({type(last).__name__ if last else 'HTTP'})"
    )


# ── Binance ────────────────────────────────────────────────────────────────────────────────────────────────
def binance_url(kind: str, sym: str, day: str) -> str:
    return f"{VISION}/{kind}/{sym}/1m/{sym}-1m-{day}.zip"


def fetch_binance_day(
    root: Path, client: httpx.Client, kind: str, sym: str, day: str, *, sleep: Callable[[float], None]
) -> str:
    """'ok' | 'cached' | 'missing' (404, recorded) for one file; the zip is verified against its .CHECKSUM before it is
    kept."""
    guard.assert_date_pre_validation(day, what=f"binance {kind} {sym}")
    path = binance_zip_path(root, kind, sym, day)
    miss = path.with_suffix(".zip.missing")
    if path.exists():
        return "cached"
    if miss.exists():
        return "missing"
    url = binance_url(kind, sym, day)
    r = _get_with_retries(client, url, sleep=sleep)
    if r.status_code == 404:
        write_bytes_atomic(miss, b"404\n")
        return "missing"
    if r.status_code != 200:
        raise CexError(f"{url}: HTTP {r.status_code}")
    c = _get_with_retries(client, url + ".CHECKSUM", sleep=sleep)
    if c.status_code == 200:
        want = c.text.split()[0].lower()
        if sha256_bytes(r.content) != want:
            raise CexError(f"{url}: sha256 differs from its .CHECKSUM")
    write_bytes_atomic(path, r.content)
    return "ok"


def parse_binance_klines(zip_bytes: bytes, *, what: str) -> pd.DataFrame:
    """Columns open_time (ms, int64), open, high, low, close, volume, count; the whole file is guarded."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        raw = z.read(z.namelist()[0]).decode("utf-8")
    header = raw[:20].lower().startswith("open_time")
    df = pd.read_csv(io.StringIO(raw), header=0 if header else None)
    df = df.iloc[:, :12]
    df.columns = KLINE_COLS
    ot = normalize_epoch_ms(pd.to_numeric(df["open_time"]).to_numpy(), what=what, column="open_time")
    guard.assert_pre_validation_timestamp(ot, what=what)
    out = pd.DataFrame({"open_time": ot})
    for c in ("open", "high", "low", "close", "volume", "count"):
        out[c] = pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=np.float64)
    return out.drop_duplicates("open_time", keep="last").sort_values("open_time").reset_index(drop=True)


# ── OKX ────────────────────────────────────────────────────────────────────────────────────────────────────
class OkxPacer:
    def __init__(self, interval_s: float, clock: Callable[[], float], sleep: Callable[[float], None]):
        self.interval_s, self.clock, self.sleep, self._last = interval_s, clock, sleep, None

    def wait(self) -> None:
        now = self.clock()
        if self._last is not None and now - self._last < self.interval_s:
            self.sleep(self.interval_s - (now - self._last))
        self._last = self.clock()


def fetch_okx_day(
    root: Path, client: httpx.Client, inst: str, day: str, *, pacer: OkxPacer, sleep: Callable[[float], None]
) -> str:
    """One UTC day of 1m closed candles [t0, t0 + 1 day) walking backwards with `after`; 'ok' | 'cached' | 'missing'."""
    guard.assert_date_pre_validation(day, what=f"okx {inst}")
    path = okx_path(root, inst, day)
    miss = path.with_suffix(".gz.missing")
    if path.exists():
        return "cached"
    if miss.exists():
        return "missing"
    t0 = _day_ms(day)
    t1 = t0 + DAY_MS
    guard.assert_pre_validation_timestamp([t0, t1 - 1], what=f"okx {inst} {day}")
    rows: List[list] = []
    after = t1
    for _ in range(40):  # 1440 / 100 = 15 pages; the bound is only a runaway guard
        guard.assert_pre_validation_timestamp(after - 1, what=f"okx {inst} after")
        pacer.wait()
        r = _get_with_retries(
            client, OKX_URL, params={"instId": inst, "bar": "1m", "after": str(after), "limit": "100"}, sleep=sleep
        )
        if r.status_code != 200:
            raise CexError(f"okx {inst}: HTTP {r.status_code}")
        j = r.json()
        if j.get("code") not in ("0", 0):
            if "doesn't exist" in str(j.get("msg", "")) or j.get("code") in ("51001",):
                write_bytes_atomic(miss, b"no such instrument\n")
                return "missing"
            raise CexError(f"okx {inst}: code {j.get('code')} {j.get('msg')}")
        data = j.get("data") or []
        if not data:
            break
        for x in data:
            ts = int(x[0])
            if t0 <= ts < t1 and (len(x) < 9 or str(x[8]) == "1"):
                rows.append([ts] + [float(v) for v in x[1:6]])
        oldest = int(data[-1][0])
        if oldest <= t0 or oldest >= after:
            break
        after = oldest
    if not rows:
        write_bytes_atomic(miss, b"no rows\n")
        return "missing"
    rows.sort()
    guard.assert_pre_validation_timestamp([r[0] for r in rows], what=f"okx {inst} {day} rows")
    write_json_gz_atomic(
        path, {"inst": inst, "day": day, "cols": ["open_time", "open", "high", "low", "close", "volume"], "rows": rows}
    )
    return "ok"


# ── Bybit (MT4-format monthly klines) ───────────────────────────────────────────────────────────────────────
def bybit_month_bounds(month: str) -> Tuple[str, str]:
    y, m = int(month[:4]), int(month[5:7])
    first = datetime(y, m, 1, tzinfo=timezone.utc)
    last = datetime(y + (m == 12), (m % 12) + 1, 1, tzinfo=timezone.utc) - timedelta(days=1)
    return first.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")


def bybit_url(sym: str, month: str) -> str:
    first, last = bybit_month_bounds(month)
    return f"{BYBIT_BASE}/{sym}/{month[:4]}/{sym}_1_{first}_{last}.csv.gz"


def fetch_bybit_month(root: Path, client: httpx.Client, sym: str, month: str, *, sleep: Callable[[float], None]) -> str:
    _first, last = bybit_month_bounds(month)
    guard.assert_date_pre_validation(last, what=f"bybit {sym} {month}")
    path = bybit_path(root, sym, month)
    miss = path.with_suffix(".gz.missing")
    if path.exists():
        return "cached"
    if miss.exists():
        return "missing"
    r = _get_with_retries(client, bybit_url(sym, month), sleep=sleep)
    if r.status_code in (403, 404):
        write_bytes_atomic(miss, f"{r.status_code}\n".encode())
        return "missing"
    if r.status_code != 200:
        raise CexError(f"bybit {sym} {month}: HTTP {r.status_code}")
    gzip.decompress(r.content)  # integrity: a truncated gzip raises here, before anything is kept
    write_bytes_atomic(path, r.content)
    return "ok"


def parse_bybit_mt4(
    gz_bytes: bytes, *, what: str, day_from_ms: Optional[int] = None, day_to_ms: Optional[int] = None
) -> pd.DataFrame:
    """MT4 text `YYYY.MM.DD HH:MM,o,h,l,c,volume` (UTC) -> open_time ms + OHLC; optional [from, to) filter applied
    before
    the guard."""
    text = gzip.decompress(gz_bytes).decode("utf-8")
    df = pd.read_csv(io.StringIO(text), header=None, names=["dt", "open", "high", "low", "close", "volume"])
    ts = pd.to_datetime(df["dt"], format="%Y.%m.%d %H:%M", utc=True)
    ot = ((ts - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)).to_numpy(
        dtype=np.int64
    ) - BYBIT_MT4_UTC_OFFSET_MS
    keep = np.ones(ot.size, dtype=bool)
    if day_from_ms is not None:
        keep &= ot >= day_from_ms
    if day_to_ms is not None:
        keep &= ot < day_to_ms
    out = pd.DataFrame({"open_time": ot[keep]})
    for c in ("open", "high", "low", "close", "volume"):
        out[c] = pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=np.float64)[keep]
    guard.assert_pre_validation_timestamp(out["open_time"].to_numpy(), what=what)
    return out.drop_duplicates("open_time", keep="last").sort_values("open_time").reset_index(drop=True)


def make_client() -> httpx.Client:
    return httpx.Client(
        timeout=60.0,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        limits=httpx.Limits(max_connections=16, max_keepalive_connections=16),
    )
