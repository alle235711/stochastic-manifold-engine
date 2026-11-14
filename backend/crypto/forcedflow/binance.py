# flake8: noqa: E501
"""
crypto/forcedflow/binance.py — Binance data layer of the forced-flow confirmation study (public data, GET only).

Downloads 5m kline months and daily `metrics` zips of data.binance.vision into a resumable cache, verifies each zip
against its .CHECKSUM, and loads (close, open interest) per symbol and window with the cut applied at parse time.
Integrity counts only; no price statistic is computed here.

CLI (from backend/): python -m crypto.forcedflow.binance download --universe primary|broad [--threads N] | status
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import httpx
import pandas as pd

from crypto import holdout
from crypto.forcedflow import parsers_binance as P
from crypto.forcedflow.rules import PRIMARY_UNIVERSE, Windows, kraken_symbol

BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = BACKEND / "data" / "crypto" / "forcedflow" / "binance"
BASE_URL = "https://data.binance.vision"
USER_AGENT = "sme-research/0.1 (public data)"
HOLDOUT_MONTH = "2026-08"
HOLDOUT_DAY = "2026-08-01"
KRAKEN_INSTRUMENTS = BACKEND / "data" / "crypto" / "forcedflow" / "kraken_instruments_2026-11-14.json"
EXPLORE_UNIVERSE = Path("/home/user/quantdesk-data/explore_v1/universe.csv")
_DAY = timedelta(days=1)


# ── windows, keys ─────────────────────────────────────────────────────────────────────────────────────────────────
def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def window_bounds(window_index: int) -> Tuple[int, int, int]:
    """(warm-up start ms, window start ms, window end ms) of Windows().binance_confirm[window_index]."""
    s, e = Windows().binance_confirm[window_index]
    return _ms(s) - 86_400_000, _ms(s), _ms(e)


def _utc(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc)


def months_in(start_ms: int, end_ms: int) -> List[str]:
    """'YYYY-MM' of every calendar month intersecting [start_ms, end_ms)."""
    d, last = _utc(start_ms).date().replace(day=1), _utc(end_ms - 1).date()
    out = []
    while d <= last:
        out.append(f"{d.year:04d}-{d.month:02d}")
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def days_in(start_ms: int, end_ms: int) -> List[str]:
    d, last = _utc(start_ms).date(), _utc(end_ms - 1).date()
    out = []
    while d <= last:
        out.append(d.isoformat())
        d += _DAY
    return out


def kline_key(symbol: str, month: str) -> str:
    return f"data/futures/um/monthly/klines/{symbol}/5m/{symbol}-5m-{month}.zip"


def metrics_key(symbol: str, day: str) -> str:
    return f"data/futures/um/daily/metrics/{symbol}/{symbol}-metrics-{day}.zip"


def _assert_key_allowed(month: Optional[str] = None, day: Optional[str] = None) -> None:
    if (month is not None and month >= HOLDOUT_MONTH) or (day is not None and day >= HOLDOUT_DAY):
        raise holdout.HoldoutViolation(f"refusing to build a key for month={month} day={day} (holdout)")


def window_keys(symbol: str, window_index: int, listed: Optional[Tuple[str, str]] = None) -> List[Tuple[str, str]]:
    """[(kind, key)] for one symbol and window; decided before any request. `listed` = (first_day, last_day) ISO."""
    w0, _, w1 = window_bounds(window_index)
    holdout.assert_window(w0, w1, what=f"{symbol} window {window_index}")
    months, days = months_in(w0, w1), days_in(w0, w1)
    if listed:
        f, last = listed
        fm, lm = f[:7], last[:7]
        months = [m for m in months if fm <= m <= lm]
        days = [d for d in days if f <= d <= last]
    out = []
    for m in months:
        _assert_key_allowed(month=m)
        out.append(("klines", kline_key(symbol, m)))
    for d in days:
        _assert_key_allowed(day=d)
        out.append(("metrics", metrics_key(symbol, d)))
    return out


# ── download ──────────────────────────────────────────────────────────────────────────────────────────────────────
class Downloader:
    def __init__(self, root: Path = DEFAULT_ROOT, threads: int = 40, transport: Optional[httpx.BaseTransport] = None,
                 sleep=time.sleep, base_url: str = BASE_URL):
        self.root, self.threads, self._sleep, self.base_url = Path(root), threads, sleep, base_url.rstrip("/")
        self._c = httpx.Client(
            transport=transport, timeout=60.0, follow_redirects=True, headers={"User-Agent": USER_AGENT},
            limits=httpx.Limits(max_connections=max(threads * 2, 16), max_keepalive_connections=max(threads, 8)),
        )

    def _get(self, url: str) -> httpx.Response:
        last: Optional[Exception] = None
        for attempt in range(4):
            try:
                r = self._c.get(url)
                if r.status_code in (403, 404) or r.status_code < 400:
                    return r
                last = RuntimeError(f"HTTP {r.status_code}")
            except httpx.TransportError as exc:
                last = exc
            self._sleep(1.0 * (attempt + 1))
        raise RuntimeError(f"giving up on {url}: {last}")

    def fetch_one(self, key: str) -> str:
        """-> 'ok' | 'skipped' | 'missing' | 'badchecksum' (raises on persistent network failure; nothing recorded)."""
        dest = self.root / key
        if dest.exists():
            return "skipped"
        for suffix in (".missing", ".badchecksum"):
            if dest.with_name(dest.name + suffix).exists():
                return "skipped"
        dest.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(3):
            r = self._get(f"{self.base_url}/{key}")
            if r.status_code in (403, 404):
                dest.with_name(dest.name + ".missing").write_text("404\n")
                return "missing"
            data = r.content
            c = self._get(f"{self.base_url}/{key}.CHECKSUM")
            if c.status_code == 200 and c.text.strip():
                if c.text.split()[0].lower() != hashlib.sha256(data).hexdigest():
                    continue
            part = dest.with_name(dest.name + ".part")
            part.write_bytes(data)
            part.replace(dest)
            return "ok"
        dest.with_name(dest.name + ".badchecksum").write_text("checksum mismatch x3\n")
        return "badchecksum"

    def run(self, keys: Sequence[str], progress_every: int = 2000) -> Dict[str, int]:
        counts = {"ok": 0, "skipped": 0, "missing": 0, "badchecksum": 0, "error": 0}
        done = 0
        with ThreadPoolExecutor(self.threads) as ex:
            futs = [ex.submit(self.fetch_one, k) for k in keys]
            for f in as_completed(futs):
                try:
                    counts[f.result()] += 1
                except Exception as exc:  # network failure: not recorded, resumable
                    counts["error"] += 1
                    print(f"error: {exc}", file=sys.stderr)
                done += 1
                if done % progress_every == 0:
                    print(f"{done}/{len(keys)} {counts}", flush=True)
        return counts

    def close(self) -> None:
        self._c.close()


# ── loader ────────────────────────────────────────────────────────────────────────────────────────────────────────
def load_symbol_window(symbol: str, window_index: int, root: Path = DEFAULT_ROOT) -> Tuple[pd.Series, pd.Series, dict]:
    """close: float64 Series indexed by CLOSE time (UTC, = open_time + 5 min), sorted, unique (keep first), only bars with
    open_time in [warm-up start, window end). oi: float64 Series of sum_open_interest indexed by create_time (UTC), sorted,
    unique, only create_time in [warm-up start, window end). info: counts (days_expected, days_missing_404,
    days_bad_checksum, days_parse_error, months_missing, rows_dropped_by_cut_klines, rows_dropped_by_cut_metrics)."""
    root = Path(root)
    w0, _, w1 = window_bounds(window_index)
    holdout.assert_window(w0, w1, what=f"{symbol} window {window_index}")
    info = dict(days_expected=0, days_missing_404=0, days_bad_checksum=0, days_parse_error=0, months_missing=0,
                months_bad_checksum=0, months_parse_error=0, rows_dropped_by_cut_klines=0,
                rows_dropped_by_cut_metrics=0)
    kl, mt = [], []
    for m in months_in(w0, w1):
        _assert_key_allowed(month=m)
        p = root / kline_key(symbol, m)
        if p.exists():
            try:
                df, dr = P.parse_klines_zip(p.read_bytes(), w0, w1, what=f"{symbol} {m}")
                kl.append(df)
                info["rows_dropped_by_cut_klines"] += dr
            except P.ParseError:
                info["months_parse_error"] += 1
        else:
            info["months_bad_checksum" if p.with_name(p.name + ".badchecksum").exists() else "months_missing"] += 1
    for d in days_in(w0, w1):
        _assert_key_allowed(day=d)
        info["days_expected"] += 1
        p = root / metrics_key(symbol, d)
        if p.exists():
            try:
                df, dr = P.parse_metrics_zip(p.read_bytes(), w0, w1, what=f"{symbol} {d}")
                mt.append(df)
                info["rows_dropped_by_cut_metrics"] += dr
            except P.ParseError:
                info["days_parse_error"] += 1
        elif p.with_name(p.name + ".badchecksum").exists():
            info["days_bad_checksum"] += 1
        else:
            info["days_missing_404"] += 1
    if kl:
        k = pd.concat(kl, ignore_index=True)
        idx = pd.to_datetime(k["close_time_ms"].to_numpy(), unit="ms", utc=True)
        close = pd.Series(k["close"].to_numpy(float), index=idx, dtype="float64")
        close = close[~close.index.duplicated(keep="first")].sort_index()
    else:
        close = pd.Series([], index=pd.DatetimeIndex([], tz="UTC"), dtype="float64")
    if mt:
        m_ = pd.concat(mt, ignore_index=True)
        idx = pd.to_datetime(m_["create_time_ms"].to_numpy(), unit="ms", utc=True)
        oi = pd.Series(m_["sum_open_interest"].to_numpy(float), index=idx, dtype="float64")
        oi = oi[~oi.index.duplicated(keep="first")].sort_index()
    else:
        oi = pd.Series([], index=pd.DatetimeIndex([], tz="UTC"), dtype="float64")
    return close, oi, info


# ── universes ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _kraken_bases(path: Path) -> set:
    inst = json.loads(Path(path).read_text())["instruments"]
    out = set()
    for i in inst:
        s = i["symbol"]
        if s.startswith("PF_") and s.endswith("USD") and i.get("category") not in ("xStocks", "Forex") and not i.get("tradfi"):
            out.add(s[3:-3])
    return out


def broad_candidates(kraken_instruments_path: Path = KRAKEN_INSTRUMENTS, explore_universe_csv: Path = EXPLORE_UNIVERSE):
    """BroadUniverseRule candidates: (all, broad_only, listed) with listed[sym] = (first_day, last_day) ISO from the csv.
    The 90-day listing filter is applied later, per event."""
    kb = _kraken_bases(kraken_instruments_path)
    u = pd.read_csv(explore_universe_csv)
    u = u[(u["tradfi"].astype(str).str.lower() != "true") & u["symbol"].str.endswith("USDT")]
    u = u[pd.to_datetime(u["last_ts"], utc=True) >= pd.Timestamp("2025-01-01", tz="UTC")]
    syms, listed = [], {}
    for _, r in u.iterrows():
        if kraken_symbol(r["symbol"])[3:-3] in kb:
            syms.append(r["symbol"])
            listed[r["symbol"]] = (str(r["first_ts"])[:10], str(r["last_ts"])[:10])
    syms = sorted(set(syms))
    prim = set(PRIMARY_UNIVERSE)
    return syms, [s for s in syms if s not in prim], listed


def broad_universe(kraken_instruments_path: Path = KRAKEN_INSTRUMENTS, explore_universe_csv: Path = EXPLORE_UNIVERSE) -> List[str]:
    """Broad-ONLY symbols (the 40 primary ones excluded); use broad_candidates for both sets."""
    return broad_candidates(kraken_instruments_path, explore_universe_csv)[1]


# ── CLI ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _plan(universe: str):
    if universe == "primary":
        return [(s, wi, None) for s in PRIMARY_UNIVERSE for wi in (0, 1)]
    _, broad, listed = broad_candidates()
    return [(s, 1, listed[s]) for s in broad]


def cmd_download(universe: str, threads: int, root: Path) -> int:
    plan = _plan(universe)
    keys = [k for s, wi, lst in plan for _, k in window_keys(s, wi, lst)]  # all keys decided before any request
    print(f"{universe}: {len(plan)} symbol-windows, {len(keys)} files", flush=True)
    d = Downloader(root, threads)
    try:
        counts = d.run(keys)
    finally:
        d.close()
    print(json.dumps(counts))
    return 0 if counts["error"] == 0 else 1


def cmd_status(root: Path) -> int:
    for uni in ("primary", "broad"):
        try:
            plan = _plan(uni)
        except OSError as exc:
            print(f"{uni}: not available ({exc})")
            continue
        tot: Dict[Tuple[int, str], Dict[str, int]] = {}
        per: List[str] = []
        for s, wi, lst in plan:
            c = {"klines_ok": 0, "klines_404": 0, "metrics_ok": 0, "metrics_404": 0, "bad_checksum": 0, "absent": 0}
            for kind, k in window_keys(s, wi, lst):
                p = root / k
                if p.exists():
                    c[f"{kind}_ok"] += 1
                elif p.with_name(p.name + ".missing").exists():
                    c[f"{kind}_404"] += 1
                elif p.with_name(p.name + ".badchecksum").exists():
                    c["bad_checksum"] += 1
                else:
                    c["absent"] += 1
            per.append(f"{uni} w{wi} {s}: {c}")
            t = tot.setdefault((wi, uni), {})
            for a, b in c.items():
                t[a] = t.get(a, 0) + b
        print("\n".join(per))
        for (wi, u), t in sorted(tot.items()):
            print(f"TOTAL {u} window {wi}: {t}")
    return 0


def main(argv: Optional[Iterable[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="crypto.forcedflow.binance")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download")
    d.add_argument("--universe", choices=("primary", "broad"), required=True)
    d.add_argument("--threads", type=int, default=40)
    d.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    s = sub.add_parser("status")
    s.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    a = ap.parse_args(list(argv) if argv is not None else None)
    return cmd_download(a.universe, a.threads, a.root) if a.cmd == "download" else cmd_status(a.root)


if __name__ == "__main__":
    sys.exit(main())
