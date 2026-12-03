"""
research/datakit/hyperliquid_archive/fetch.py — resumable acquisition of the public raw data (run from backend/).

    python -m research.datakit.hyperliquid_archive.fetch plan
    python -m research.datakit.hyperliquid_archive.fetch meta
    python -m research.datakit.hyperliquid_archive.fetch hl-candles --interval 1d --set universe
    python -m research.datakit.hyperliquid_archive.fetch hl-candles --interval 4h --set h5-days|crash
    python -m research.datakit.hyperliquid_archive.fetch hl-funding --set crash|h5-days
    python -m research.datakit.hyperliquid_archive.fetch cex --source binance|okx|bybit --set crash|h5-days
    python -m research.datakit.hyperliquid_archive.fetch map           # symbol_map.json / unmapped_hl_native.json
    python -m research.datakit.hyperliquid_archive.fetch all          # everything, in the order that serves the crash
    first

Sets:  crash     the coins with an H5 position open on 2025-10-09 → 13 plus the majors; window 2025-10-01 → 20 for HL
data
                 (funding, 4h candles) and the 5 days of the 1-minute grid for the CEX files
       h5-days   every (coin, day) of `h5_days.csv` (2724 coin-days, 147 coins)
       universe  every coin of `meta` plus every coin of h5-days (1d candles of the whole discovery window)

Date guard: every request window passes `guard.assert_pre_validation_timestamp` before it leaves (nothing on/after
2026-01-01T00:00:00Z); there is no flag to change that. Raw files are written atomically under `HL_ARCHIVE_ROOT`
(default backend/data/crypto/hyperliquid_archive, git-ignored) and an existing file is never requested again.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

from . import cex, guard, hl_client, symbols
from .io_utils import archive_root, read_json_gz, write_json_atomic, write_json_gz_atomic

HERE = Path(__file__).resolve().parent
DAY_MS = 86_400_000
HOUR_MS = 3_600_000
CRASH_GRID_DAYS = ["2025-10-09", "2025-10-10", "2025-10-11", "2025-10-12", "2025-10-13"]
CRASH_HL_START, CRASH_HL_END_EXCL = "2025-10-01", "2025-10-20"
MAJORS = ["BTC", "ETH", "SOL", "HYPE", "XRP", "DOGE", "SUI", "AVAX", "LINK", "ARB"]
DAILY_START = "2021-01-01"  # the audit engine starts here: the sigma seed of the H5 features depends on it
FOUR_H_START = "2024-08-01"  # the API holds only the last 5000 bars; earlier starts return what exists
FUNDING_MAX_SPAN_DAYS = 19  # 20 days x 24 h + 1 stamp <= 500 rows per page


def day_to_ms(day: str) -> int:
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def ms_to_day(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


# ── job planning (pure) ────────────────────────────────────────────────────────────────────────────────────────
def load_h5_days(path: Optional[Path] = None) -> pd.DataFrame:
    return pd.read_csv(path or (HERE / "h5_days.csv"), dtype={"coin": str, "day": str, "cells": str})


def crash_coins(h5: pd.DataFrame) -> List[str]:
    w = h5[h5["day"].isin(CRASH_GRID_DAYS)]
    return sorted(set(w["coin"]) | set(MAJORS))


def plan_funding_windows(
    day_indices: Sequence[int], max_span_days: int = FUNDING_MAX_SPAN_DAYS
) -> List[Tuple[int, int]]:
    """Greedy windows [start_ms, end_ms] (inclusive) that cover every day (UTC day index) with at most 500 hourly rows
    each.
    The end reaches the first stamp of the next day (the hour that closes at midnight is stamped there), clipped to the
    guard.
    """
    out: List[Tuple[int, int]] = []
    days = sorted(set(int(d) for d in day_indices))
    i = 0
    while i < len(days):
        d0 = days[i]
        j = i
        while j + 1 < len(days) and days[j + 1] - d0 <= max_span_days:
            j += 1
        start = d0 * DAY_MS
        end = min(days[j] * DAY_MS + DAY_MS + HOUR_MS - 1, guard.LAST_ALLOWED_MS)
        out.append((start, end))
        i = j + 1
    return out


def candle_end_ms() -> int:
    return guard.LAST_ALLOWED_MS


# ── paths ──────────────────────────────────────────────────────────────────────────────────────────────────────
def safe(coin: str) -> str:
    return coin.replace("/", "_").replace(":", "_")


def meta_path(root: Path) -> Path:
    return root / "raw" / "hl" / "meta.json.gz"


def candles_path(root: Path, interval: str, coin: str) -> Path:
    return root / "raw" / "hl" / f"candles_{interval}" / f"{safe(coin)}.json.gz"


def funding_path(root: Path, coin: str, start_ms: int, end_ms: int) -> Path:
    return root / "raw" / "hl" / "funding" / safe(coin) / f"{start_ms}_{end_ms}.json.gz"


def log_line(root: Path, **kw) -> None:
    p = root / "fetch_log.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    kw["utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(kw, sort_keys=True) + "\n")


# ── Hyperliquid ────────────────────────────────────────────────────────────────────────────────────────────────
def fetch_meta(root: Path, client: hl_client.HLClient) -> dict:
    p = meta_path(root)
    if p.exists():
        return read_json_gz(p)
    m = client.meta()
    if not isinstance(m, dict) or "universe" not in m:
        raise hl_client.HLClientError("meta: unexpected answer")
    write_json_gz_atomic(p, m)
    log_line(root, job="meta", status="ok", n=len(m["universe"]))
    return m


def meta_report(meta: dict) -> dict:
    """What `meta` exposes about retired coins (documented in the quality report)."""
    uni = meta["universe"]
    delisted = [u for u in uni if u.get("isDelisted")]
    return {
        "n_universe": len(uni),
        "n_isDelisted": len(delisted),
        "fields_of_a_delisted_entry": sorted(delisted[0].keys()) if delisted else [],
        "fields_of_an_active_entry": sorted(next(u for u in uni if not u.get("isDelisted")).keys()),
        "delisted_examples": [u["name"] for u in delisted[:12]],
        "top_level_keys": sorted(meta.keys()),
    }


def fetch_candles(root: Path, client: hl_client.HLClient, coin: str, interval: str, start_day: str) -> str:
    p = candles_path(root, interval, coin)
    if p.exists():
        return "cached"
    start, end = day_to_ms(start_day), candle_end_ms()
    rows = client.candles(coin, interval, start, end)
    write_json_gz_atomic(
        p,
        {
            "coin": coin,
            "interval": interval,
            "start_ms": start,
            "end_ms": end,
            "status": "ok" if rows else "empty",
            "rows": rows,
        },
    )
    return "ok" if rows else "empty"


def fetch_funding_window(root: Path, client: hl_client.HLClient, coin: str, start_ms: int, end_ms: int) -> str:
    p = funding_path(root, coin, start_ms, end_ms)
    if p.exists():
        return "cached"
    rows = client.funding(coin, start_ms, end_ms)
    write_json_gz_atomic(p, {"coin": coin, "start_ms": start_ms, "end_ms": end_ms, "rows": rows})
    return "ok" if rows else "empty"


def run_hl(
    root: Path,
    client: hl_client.HLClient,
    jobs: List[Tuple[str, Callable[[], str]]],
    *,
    label: str,
    max_seconds: Optional[float] = None,
) -> Dict[str, int]:
    t0 = time.monotonic()
    counts: Dict[str, int] = {}
    for i, (name, fn) in enumerate(jobs, 1):
        if max_seconds is not None and time.monotonic() - t0 > max_seconds:
            print(f"[{label}] time budget reached after {i - 1}/{len(jobs)} jobs", file=sys.stderr)
            break
        st = fn()
        counts[st] = counts.get(st, 0) + 1
        if st != "cached":
            log_line(root, job=label, name=name, status=st)
        if i % 25 == 0 or i == len(jobs):
            print(
                f"[{label}] {i}/{len(jobs)} {counts} 429s={client.n_429} waited={client.limiter.waited_s:.0f}s",
                file=sys.stderr,
                flush=True,
            )
    return counts


def hl_candle_jobs(
    root: Path, client: hl_client.HLClient, interval: str, coins: Iterable[str]
) -> List[Tuple[str, Callable[[], str]]]:
    start = DAILY_START if interval == "1d" else FOUR_H_START
    return [(f"{c}:{interval}", (lambda c=c: fetch_candles(root, client, c, interval, start))) for c in coins]


def hl_funding_jobs(
    root: Path, client: hl_client.HLClient, set_name: str, h5: pd.DataFrame
) -> List[Tuple[str, Callable[[], str]]]:
    jobs: List[Tuple[str, Callable[[], str]]] = []
    if set_name == "crash":
        s, e = day_to_ms(CRASH_HL_START), day_to_ms(CRASH_HL_END_EXCL) + HOUR_MS - 1
        for c in crash_coins(h5):
            jobs.append((f"{c}:{s}", (lambda c=c, s=s, e=e: fetch_funding_window(root, client, c, s, e))))
    else:
        for coin, g in h5.groupby("coin", sort=True):
            for s, e in plan_funding_windows((g["day_ms"] // DAY_MS).tolist()):
                jobs.append((f"{coin}:{s}", (lambda c=coin, s=s, e=e: fetch_funding_window(root, client, c, s, e))))
    return jobs


# ── CEX ────────────────────────────────────────────────────────────────────────────────────────────────────────
def binance_tasks(h5: pd.DataFrame, set_name: str) -> List[Tuple[str, List[str], str]]:
    """(coin, ordered Binance candidates, day) of the set; the crash set takes ALL 5 grid days of every crash coin."""
    tasks: List[Tuple[str, List[str], str]] = []
    if set_name == "crash":
        for c in crash_coins(h5):
            for d in CRASH_GRID_DAYS:
                tasks.append((c, symbols.binance_candidates(c), d))
    else:
        for c, d in zip(h5["coin"], h5["day"]):
            tasks.append((c, symbols.binance_candidates(c), d))
    uniq = sorted({(c, tuple(s), d) for c, s, d in tasks})
    return [(c, list(s), d) for c, s, d in uniq]


def run_binance(root: Path, tasks: List[Tuple[str, List[str], str]], workers: int = 10) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    served: Dict[Tuple[str, str], str] = {}
    client = cex.make_client()

    def one(coin: str, cands: List[str], day: str) -> Tuple[str, str, str]:
        for sym in cands:
            ok = True
            for kind in cex.BINANCE_KINDS:
                st = cex.fetch_binance_day(root, client, kind, sym, day, sleep=time.sleep)
                if st == "missing":
                    ok = False
                    break
            if ok:
                return coin, day, sym
        return coin, day, ""

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(one, *t) for t in tasks]
        for i, f in enumerate(as_completed(futs), 1):
            coin, day, sym = f.result()
            key = "ok" if sym else "missing"
            counts[key] = counts.get(key, 0) + 1
            if sym:
                served[(coin, day)] = sym
            if i % 200 == 0 or i == len(futs):
                print(f"[binance] {i}/{len(futs)} {counts}", file=sys.stderr, flush=True)
    sp = root / "raw" / "cex" / "binance_served.json"
    merged = json.loads(sp.read_text()) if sp.exists() else {}
    merged.update({f"{c}|{d}": s for (c, d), s in served.items()})
    write_json_atomic(sp, dict(sorted(merged.items())))
    return counts


def run_okx(root: Path, coins: List[str]) -> Dict[str, int]:
    client = cex.make_client()
    pacer = cex.OkxPacer(cex.OKX_MIN_INTERVAL_S, time.monotonic, time.sleep)
    counts: Dict[str, int] = {}
    for coin in coins:
        inst, _scale = symbols.okx_inst(coin)
        for d in CRASH_GRID_DAYS:
            st = cex.fetch_okx_day(root, client, inst, d, pacer=pacer, sleep=time.sleep)
            counts[st] = counts.get(st, 0) + 1
            if st == "missing":
                break  # no such instrument: do not ask for the other days
        print(f"[okx] {coin} {counts}", file=sys.stderr, flush=True)
    return counts


def run_bybit(root: Path, coins: List[str]) -> Dict[str, int]:
    client = cex.make_client()
    counts: Dict[str, int] = {}
    for coin in coins:
        sym, _scale = symbols.bybit_symbol(coin)
        st = cex.fetch_bybit_month(root, client, sym, "2025-10", sleep=time.sleep)
        counts[st] = counts.get(st, 0) + 1
    print(f"[bybit] {counts}", file=sys.stderr, flush=True)
    return counts


# ── symbol map ─────────────────────────────────────────────────────────────────────────────────────────────────
def write_symbol_map(root: Path, out_dir: Path, coins: List[str], requested: Optional[List[str]] = None) -> dict:
    """symbol_map.json for every coin; unmapped_hl_native.json = coins REQUESTED on Binance (crash set and H5 days) for
    which no file exists
    on any day; coins of `meta` that were never requested are listed apart (`not_requested`)."""
    smap = symbols.build_symbol_map(coins)
    served_p = root / "raw" / "cex" / "binance_served.json"
    served = json.loads(served_p.read_text()) if served_p.exists() else {}
    by_coin: Dict[str, set] = {}
    for key, sym in served.items():
        by_coin.setdefault(key.split("|")[0], set()).add(sym)
    for c, e in smap.items():
        e["binance_served"] = sorted(by_coin.get(c, []))
    req = set(requested) if requested is not None else set(coins)
    unmapped = {
        c: {
            "reason": (
                "requested on Binance USDⓈ-M (1m klines) but no file exists for any requested day (HTTP 404 on every "
                "candidate)"
            ),
            "binance_candidates_tried": smap[c]["binance"],
        }
        for c in sorted(req)
        if c in smap and c not in by_coin
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json_atomic(out_dir / "symbol_map.json", {"c3_weights": symbols.C3_WEIGHTS, "coins": smap})
    write_json_atomic(
        out_dir / "unmapped_hl_native.json",
        {"coins": unmapped, "n": len(unmapped), "not_requested": sorted(set(coins) - req)},
    )
    return {"mapped": len(req & set(by_coin)), "unmapped": len(unmapped), "not_requested": len(set(coins) - req)}


# ── CLI ────────────────────────────────────────────────────────────────────────────────────────────────────────
def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    sub.add_parser("meta")
    c1 = sub.add_parser("hl-candles")
    c1.add_argument("--interval", choices=["1d", "4h"], required=True)
    c1.add_argument("--set", dest="set_name", choices=["universe", "h5-days", "crash"], required=True)
    c2 = sub.add_parser("hl-funding")
    c2.add_argument("--set", dest="set_name", choices=["crash", "h5-days"], required=True)
    c3 = sub.add_parser("cex")
    c3.add_argument("--source", choices=["binance", "okx", "bybit"], required=True)
    c3.add_argument("--set", dest="set_name", choices=["crash", "h5-days"], required=True)
    sub.add_parser("map")
    c5 = sub.add_parser("all")
    c5.add_argument("--max-minutes", type=float, default=None)
    for p in (c1, c2, c5):
        p.add_argument("--max-seconds", type=float, default=None)
    a = ap.parse_args(argv)

    root = archive_root()
    h5 = load_h5_days()
    cc = crash_coins(h5)
    h5_coins = sorted(set(h5["coin"]))

    def hl() -> hl_client.HLClient:
        return hl_client.HLClient()

    if a.cmd == "plan":
        fw = sum(1 for _ in hl_funding_jobs(root, hl_client.HLClient.__new__(hl_client.HLClient), "h5-days", h5))
        print(
            json.dumps(
                {
                    "crash_coins": len(cc),
                    "h5_coins": len(h5_coins),
                    "h5_coin_days": int(len(h5)),
                    "hl_funding_windows_h5_days": fw,
                    "hl_funding_requests_crash": len(cc),
                    "binance_files_crash": len(cc) * len(CRASH_GRID_DAYS) * 3,
                    "binance_files_h5_days": int(len(h5)) * 3,
                    "limit_ms": guard.LIMIT_MS,
                    "validation_start_ms": guard.VALIDATION_START_MS,
                },
                indent=1,
            )
        )
        return 0
    if a.cmd == "meta":
        m = fetch_meta(root, hl())
        print(json.dumps(meta_report(m), indent=1))
        return 0
    if a.cmd == "hl-candles":
        client = hl()
        m = fetch_meta(root, client)
        meta_coins = [u["name"] for u in m["universe"]]
        coins = {
            "universe": sorted(set(meta_coins) | set(h5_coins)),
            "h5-days": sorted(set(h5_coins) | set(cc)),
            "crash": cc,
        }[a.set_name]
        run_hl(
            root,
            client,
            hl_candle_jobs(root, client, a.interval, coins),
            label=f"hl-candles-{a.interval}",
            max_seconds=a.max_seconds,
        )
        return 0
    if a.cmd == "hl-funding":
        client = hl()
        run_hl(
            root,
            client,
            hl_funding_jobs(root, client, a.set_name, h5),
            label=f"hl-funding-{a.set_name}",
            max_seconds=a.max_seconds,
        )
        return 0
    if a.cmd == "cex":
        if a.source == "binance":
            print(run_binance(root, binance_tasks(h5, a.set_name)))
        elif a.source == "okx":
            print(run_okx(root, cc))
        else:
            print(run_bybit(root, cc))
        return 0
    if a.cmd == "map":
        client = hl()
        m = fetch_meta(root, client)
        coins = sorted({u["name"] for u in m["universe"]} | set(h5_coins) | set(MAJORS))
        print(write_symbol_map(root, root / "derived", coins, sorted(set(h5_coins) | set(cc))))
        return 0
    if a.cmd == "all":
        client = hl()
        budget = a.max_minutes * 60 if a.max_minutes else None
        m = fetch_meta(root, client)
        meta_coins = [u["name"] for u in m["universe"]]
        run_hl(root, client, hl_funding_jobs(root, client, "crash", h5), label="hl-funding-crash")
        run_hl(root, client, hl_candle_jobs(root, client, "4h", sorted(set(h5_coins) | set(cc))), label="hl-candles-4h")
        run_hl(
            root,
            client,
            hl_candle_jobs(root, client, "1d", sorted(set(meta_coins) | set(h5_coins))),
            label="hl-candles-1d",
        )
        run_hl(
            root, client, hl_funding_jobs(root, client, "h5-days", h5), label="hl-funding-h5-days", max_seconds=budget
        )
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
