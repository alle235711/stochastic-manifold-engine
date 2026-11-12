"""
crypto/bulk.py — data.binance.vision bulk history (public, no key).

What exists (VERIFIED from github.com/binance/binance-public-data README + python/*, 2026-11-08):
  spot     : klines (all intervals 1s..1mo), trades, aggTrades            daily + monthly
  futures um/cm : klines, trades, aggTrades, indexPriceKlines, markPriceKlines, premiumIndexKlines
  path layout   : data/{spot | futures/um | futures/cm}/{daily|monthly}/<dataset>/<SYMBOL>[/<interval>]/<file>.zip
  each .zip has a sibling .zip.CHECKSUM ("<sha256>  <name>")
  spot timestamps are MICROSECONDS from 2025-01-01 (ms before; README note) — recognised per file by magnitude
  and normalised to ms in ONE place (`normalize_epoch_ms` / `EpochNs`); inconsistent values raise BulkTimestampError.

NOT VERIFIED (not in the README; the bucket listing is the only authority — `python -m crypto.events probe`):
  * futures/um/monthly/fundingRate/<SYMBOL>/<SYMBOL>-fundingRate-YYYY-MM.zip with columns
    calc_time, funding_interval_hours, last_funding_rate (known from earlier versions of the archive)
  * ANY liquidation history (e.g. data/futures/um/daily/liquidationSnapshot). The README lists none;
    if the probe finds nothing, liquidation cascades can only be studied from the live recorder
    (crypto.record), whose forceOrder feed is itself throttled (1 snapshot / symbol / second).

Listing uses the public S3 index of the bucket (delimiter=/ prefix=...), as in the archive's helper scripts.

Holdout: every month-level entry point refuses holdout months BEFORE any network call
(crypto.holdout); parsed timestamps are re-checked.
"""

from __future__ import annotations

import hashlib
import io
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

import httpx
import numpy as np
import pandas as pd

from . import holdout

BASE_URL = "https://data.binance.vision"
S3_INDEX = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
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
    "taker_buy_base",
    "taker_buy_quote",
    "ignore",
]
FUNDING_COLS = ["calc_time", "funding_interval_hours", "last_funding_rate"]


class BulkError(RuntimeError):
    pass


class BulkTimestampError(BulkError):
    """A timestamp column of an archive file is not a plausible epoch in ms / µs / ns (or mixes units)."""


# ── the single place where archive timestamps get their unit ────────────────────────────────────────
# Every reader of the archive (klines, trades, aggTrades, bookTicker, fundingRate; spot and USDⓈ-M) goes through
# `normalize_epoch_ms` / `EpochNs`. The unit is recognised per FILE from the order of magnitude of the values:
# a plausible epoch (2014-01-01 .. 2100-01-01) is ~1e12 in ms, ~1e15 in µs, ~1e18 in ns; the three bands are
# 1000x apart, so they never overlap. Spot files switch from ms to µs on 2025-01-01 (README of binance-public-data);
# the USDⓈ-M files stay in ms. Anything outside the three bands, or a file mixing two of them, is an explicit error
# naming the file (`what`: symbol / key) and the value — never a silent mis-scaling.
EPOCH_MIN_MS = 1_388_534_400_000  # 2014-01-01 UTC
EPOCH_MAX_MS = 4_102_444_800_000  # 2100-01-01 UTC
_UNITS = (("ms", 1), ("us", 1_000), ("ns", 1_000_000))


def epoch_unit(value: int) -> Optional[str]:
    """'ms' | 'us' | 'ns' by order of magnitude, None if `value` is a plausible epoch in none of them."""
    v = int(value)
    for name, f in _UNITS:
        if EPOCH_MIN_MS * f <= v < EPOCH_MAX_MS * f:
            return name
    return None


def _unit_factor(unit: str) -> int:
    return dict(_UNITS)[unit]


def _bad_epoch(what: str, column: str, value, extra: str = "") -> BulkTimestampError:
    return BulkTimestampError(
        f"{what}: column {column!r}: value {value} is not a plausible epoch timestamp "
        f"(expected ms ~{EPOCH_MIN_MS:.1e}..{EPOCH_MAX_MS:.1e}, µs x1e3 or ns x1e6){extra}"
    )


def normalize_epoch_ms(ts, *, what: str = "timestamps", column: str = "timestamp") -> np.ndarray:
    """
    Epoch timestamps of ONE file -> int64 milliseconds. Unit by magnitude (ms / µs / ns, floor division);
    a non-finite or non-integral value, a value outside every band, or two different units in the same file
    raise `BulkTimestampError` naming `what` (symbol / file) and the offending value.
    """
    arr = np.asarray(ts)
    if arr.size == 0:
        return np.zeros(0, dtype=np.int64)
    if arr.dtype.kind == "f":
        bad = ~np.isfinite(arr) | (arr != np.floor(arr))
        if bad.any():
            raise _bad_epoch(what, column, arr[bad][0], " (non-finite or fractional)")
    elif arr.dtype.kind not in "iu":
        raise _bad_epoch(what, column, arr[0], f" (dtype {arr.dtype})")
    arr = arr.astype(np.int64)
    lo, hi = int(arr.min()), int(arr.max())
    u_lo, u_hi = epoch_unit(lo), epoch_unit(hi)
    if u_lo is None:
        raise _bad_epoch(what, column, lo)
    if u_hi is None:
        raise _bad_epoch(what, column, hi)
    if u_lo != u_hi:
        raise _bad_epoch(what, column, hi, f"; the file mixes units: min {lo} is {u_lo}, max {hi} is {u_hi}")
    f = _unit_factor(u_lo)
    return arr if f == 1 else arr // f


def to_ms(ts, *, what: str = "timestamps", column: str = "timestamp") -> np.ndarray:
    """Alias of `normalize_epoch_ms` (kept for the callers that already import it)."""
    return normalize_epoch_ms(ts, what=what, column=column)


class EpochNs:
    """
    Streaming twin of `normalize_epoch_ms` for the readers that cannot hold a file in memory: the unit is fixed by
    the FIRST value of the file and every later value must be in the same band (else `BulkTimestampError`).
    `to_ns` returns integer nanoseconds without a float round-trip.
    """

    def __init__(self, what: str, column: str = "timestamp"):
        self.what, self.column = what, column
        self._unit: Optional[str] = None

    def to_ns(self, value) -> int:
        try:
            v = int(value)
        except (TypeError, ValueError):
            try:
                x = float(value)
            except (TypeError, ValueError):
                raise _bad_epoch(self.what, self.column, repr(value)) from None
            if not np.isfinite(x) or x != int(x):
                raise _bad_epoch(self.what, self.column, repr(value), " (non-finite or fractional)") from None
            v = int(x)
        unit = epoch_unit(v)
        if unit is None:
            raise _bad_epoch(self.what, self.column, v)
        if self._unit is None:
            self._unit = unit
        elif unit != self._unit:
            raise _bad_epoch(
                self.what, self.column, v, f"; the file mixes units: first value was {self._unit}, this is {unit}"
            )
        return v * 1_000_000 // _unit_factor(unit)


def _read_csv_bytes(data: bytes, columns: Sequence[str]) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise BulkError(f"expected exactly one CSV in the archive, found {zf.namelist()}")
        raw = zf.read(names[0])
    first = raw.split(b"\n", 1)[0].decode("utf-8", "replace").strip()
    has_header = not first.split(",")[0].strip().lstrip("-").replace(".", "").isdigit()
    if has_header:
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.strip() for c in df.columns]
        if set(columns) - set(df.columns):  # header with different names: fall back to position
            df.columns = list(columns[: df.shape[1]]) + list(df.columns[len(columns) :])
    else:
        df = pd.read_csv(io.BytesIO(raw), header=None, names=list(columns), usecols=range(len(columns)))
    return df


def parse_klines_zip(data: bytes, *, check_holdout: bool = True, what: str = "klines") -> pd.DataFrame:
    df = _read_csv_bytes(data, KLINE_COLS)
    df["open_time"] = normalize_epoch_ms(df["open_time"].to_numpy(), what=what, column="open_time")
    df["close_time"] = normalize_epoch_ms(df["close_time"].to_numpy(), what=what, column="close_time")
    for c in ("open", "high", "low", "close", "volume", "quote_volume"):
        df[c] = df[c].astype(float)
    df["count"] = df["count"].astype("int64")
    df = df[["open_time", "open", "high", "low", "close", "volume", "quote_volume", "count"]]
    df = df.sort_values("open_time", kind="stable").drop_duplicates("open_time").reset_index(drop=True)
    if check_holdout:
        holdout.assert_times_clean(df["open_time"].to_numpy(), what=what)
    return df


def parse_funding_zip(data: bytes, *, check_holdout: bool = True, what: str = "fundingRate") -> pd.DataFrame:
    df = _read_csv_bytes(data, FUNDING_COLS)
    out = (
        pd.DataFrame(
            {
                "calc_time": normalize_epoch_ms(df["calc_time"].to_numpy(), what=what, column="calc_time"),
                "interval_h": pd.to_numeric(df["funding_interval_hours"], errors="coerce"),
                "rate": pd.to_numeric(df["last_funding_rate"], errors="coerce"),
            }
        )
        .dropna(subset=["rate"])
        .sort_values("calc_time", kind="stable")
        .drop_duplicates("calc_time")
        .reset_index(drop=True)
    )
    if check_holdout:
        holdout.assert_times_clean(out["calc_time"].to_numpy(), what=what)
    return out


class BulkClient:
    def __init__(
        self,
        *,
        cache_dir: Optional[Path] = None,
        transport: Optional[httpx.BaseTransport] = None,
        base_url: str = BASE_URL,
        index_url: str = S3_INDEX,
        timeout_s: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        retries: int = 3,
    ):
        self.base_url, self.index_url = base_url.rstrip("/"), index_url
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._c = httpx.Client(
            transport=transport,
            timeout=timeout_s,
            follow_redirects=True,
            headers={"User-Agent": "sme-crypto-research/0.1 (public data)"},
        )
        self._sleep, self.retries = sleep, retries
        self.downloads = 0

    # ── bucket index ──
    def _index_pages(self, prefix: str, delimiter: Optional[str]):
        marker = ""
        while True:
            params = {"prefix": prefix, "max-keys": "1000"}
            if delimiter:
                params["delimiter"] = delimiter
            if marker:
                params["marker"] = marker
            root = ET.fromstring(self._get(self.index_url, params=params).content)
            yield root
            trunc = (root.findtext("s3:IsTruncated", default="false", namespaces=_NS) or "false").lower() == "true"
            if not trunc:
                return
            marker = (
                root.findtext("s3:NextMarker", namespaces=_NS)
                or ([k.text for k in root.findall("s3:Contents/s3:Key", _NS)] or [""])[-1]
            )
            if not marker:
                return

    def list_prefixes(self, prefix: str) -> List[str]:
        """Immediate 'directories' under prefix (e.g. the symbols of a dataset)."""
        out: List[str] = []
        for root in self._index_pages(prefix, "/"):
            out += [p.text for p in root.findall("s3:CommonPrefixes/s3:Prefix", _NS) if p.text]
        return out

    def list_keys(self, prefix: str) -> List[str]:
        out: List[str] = []
        for root in self._index_pages(prefix, None):
            out += [k.text for k in root.findall("s3:Contents/s3:Key", _NS) if k.text]
        return out

    # ── files ──
    def _get(self, url: str, params=None) -> httpx.Response:
        last: Optional[Exception] = None
        for attempt in range(self.retries):
            try:
                r = self._c.get(url, params=params)
                if r.status_code in (404, 403) or r.status_code < 400:
                    return r
                last = BulkError(f"HTTP {r.status_code} for {url}")
            except httpx.TransportError as exc:
                last = exc
            self._sleep(1.5 * (attempt + 1))
        raise BulkError(f"giving up on {url}: {last}")

    def fetch(self, key: str, *, verify_checksum: bool = True) -> Optional[bytes]:
        """Bytes of a bucket object or None if it does not exist. Verified against its .CHECKSUM."""
        if self.cache_dir:
            cached = self.cache_dir / key
            if cached.exists():
                return cached.read_bytes()
        r = self._get(f"{self.base_url}/{key}")
        if r.status_code in (404, 403):
            return None
        data = r.content
        self.downloads += 1
        if verify_checksum:
            c = self._get(f"{self.base_url}/{key}.CHECKSUM")
            if c.status_code == 200 and c.text.strip():
                want = c.text.split()[0].lower()
                got = hashlib.sha256(data).hexdigest()
                if want != got:
                    raise BulkError(f"CHECKSUM mismatch for {key}: expected {want}, got {got}")
        if self.cache_dir:
            dest = self.cache_dir / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        return data

    def fetch_to_file(self, key: str, dest: Path, *, verify_checksum: bool = True, chunk: int = 1 << 20) -> bool:
        """
        Stream a bucket object to `dest` in constant memory (daily bookTicker/trades files can be large; the
        laptop has 8 GB). sha256 is computed while streaming and checked against the sibling .CHECKSUM; the file
        appears at `dest` only when complete and verified (written to `dest.part`, then renamed).
        Returns False if the object does not exist (404/403).
        """
        dest = Path(dest)
        if dest.exists():
            return True
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        url = f"{self.base_url}/{key}"
        last: Optional[Exception] = None
        for attempt in range(self.retries):
            try:
                h = hashlib.sha256()
                with self._c.stream("GET", url) as r:
                    if r.status_code in (404, 403):
                        return False
                    if r.status_code >= 400:
                        raise BulkError(f"HTTP {r.status_code} for {url}")
                    with open(part, "wb") as fh:
                        for block in r.iter_bytes(chunk):
                            h.update(block)
                            fh.write(block)
                break
            except (httpx.TransportError, BulkError) as exc:
                last = exc
                self._sleep(1.5 * (attempt + 1))
        else:
            part.unlink(missing_ok=True)
            raise BulkError(f"giving up on {url}: {last}")
        self.downloads += 1
        if verify_checksum:
            c = self._get(f"{url}.CHECKSUM")
            if c.status_code == 200 and c.text.strip():
                want = c.text.split()[0].lower()
                if want != h.hexdigest():
                    part.unlink(missing_ok=True)
                    raise BulkError(f"CHECKSUM mismatch for {key}: expected {want}, got {h.hexdigest()}")
        part.replace(dest)
        return True

    def close(self) -> None:
        self._c.close()


# ── dataset helpers ───────────────────────────────────────────────────────────────────────
_MONTH_RE = re.compile(r"-(\d{4})-(\d{2})\.zip$")


def months_from_keys(keys: Sequence[str]) -> List[str]:
    out = []
    for k in keys:
        m = _MONTH_RE.search(k)
        if m and not k.endswith(".CHECKSUM"):
            out.append(f"{m.group(1)}-{m.group(2)}")
    return sorted(set(out))


def kline_key(market: str, symbol: str, interval: str, month: str) -> str:
    root = "data/spot" if market == "spot" else "data/futures/um"
    return f"{root}/monthly/klines/{symbol}/{interval}/{symbol}-{interval}-{month}.zip"


def funding_key(symbol: str, month: str) -> str:
    return f"data/futures/um/monthly/fundingRate/{symbol}/{symbol}-fundingRate-{month}.zip"


def load_klines_month(
    client: BulkClient, market: str, symbol: str, interval: str, month: str, *, today: Optional[date] = None
) -> Optional[pd.DataFrame]:
    if not holdout.is_allowed_month(month, today):
        raise holdout.HoldoutViolation(f"{market} {symbol} {interval} {month}: month is in the holdout")
    data = client.fetch(kline_key(market, symbol, interval, month))
    key = kline_key(market, symbol, interval, month)
    return None if data is None else parse_klines_zip(data, what=f"{market}:{symbol}:{interval}:{month} [{key}]")


def load_funding_month(
    client: BulkClient, symbol: str, month: str, *, today: Optional[date] = None
) -> Optional[pd.DataFrame]:
    if not holdout.is_allowed_month(month, today):
        raise holdout.HoldoutViolation(f"{symbol} fundingRate {month}: month is in the holdout")
    data = client.fetch(funding_key(symbol, month))
    return (
        None
        if data is None
        else parse_funding_zip(data, what=f"fundingRate:{symbol}:{month} [{funding_key(symbol, month)}]")
    )


def probe(client: BulkClient) -> Dict[str, object]:
    """List what the archive really contains (answers the 'which datasets exist' question on the user's machine)."""
    out: Dict[str, object] = {}
    for label, prefix in (
        ("spot_monthly", "data/spot/monthly/"),
        ("spot_daily", "data/spot/daily/"),
        ("um_monthly", "data/futures/um/monthly/"),
        ("um_daily", "data/futures/um/daily/"),
        ("cm_monthly", "data/futures/cm/monthly/"),
    ):
        out[label] = sorted(p[len(prefix) :].strip("/") for p in client.list_prefixes(prefix))
    um_all = set(out["um_monthly"]) | set(out["um_daily"])  # type: ignore[arg-type]
    out["has_fundingRate"] = "fundingRate" in um_all
    out["liquidation_datasets"] = sorted(d for d in um_all if "liquid" in d.lower() or "force" in d.lower())
    return out
