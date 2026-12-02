"""
audit/fetch_cex.py — public CEX reference data for the audit of point 3 (written from scratch).

  Binance USD-M perpetual, from data.binance.vision (public, static files, GET only):
      futures/um/daily/{klines,indexPriceKlines,markPriceKlines}/<SYM>/1m/<SYM>-1m-<YYYY-MM-DD>.zip
  OKX perpetual swap last-trade 1m candles, from the public REST endpoint /api/v5/market/history-candles (GET only).

Date cut of the audit: no date >= 2026-01-01 is requested (checked before every request).

    python fetch_cex.py binance --pairs "AAVE:AAVEUSDT,kPEPE:1000PEPEUSDT" --days 2025-10-09,2025-10-10 --out DIR
    python fetch_cex.py okx --pairs "AAVE:AAVE-USDT-SWAP" --days 2025-10-10 --out DIR
"""
from __future__ import annotations

import argparse
import io
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

CUT_DATE = datetime(2026, 1, 1, tzinfo=timezone.utc).date()
VISION = "https://data.binance.vision/data/futures/um/daily"
KINDS = {"klines": "last", "indexPriceKlines": "index", "markPriceKlines": "mark"}
COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume", "count", "tbv", "tbqv", "ignore"]


def _check(day: str) -> datetime:
    d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if d.date() >= CUT_DATE:
        raise RuntimeError(f"{day} is on/after the audit cut {CUT_DATE}")
    return d


def get_vision(sym: str, kind: str, day: str) -> pd.DataFrame | None:
    _check(day)
    url = f"{VISION}/{kind}/{sym}/1m/{sym}-1m-{day}.zip"
    for k in range(4):
        try:
            r = requests.get(url, timeout=60)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
            raw = z.read(z.namelist()[0]).decode()
            df = pd.read_csv(io.StringIO(raw), header=None if not raw.lower().startswith("open_time") else 0)
            df = df.iloc[:, :12]
            df.columns = COLS
            df = df.apply(pd.to_numeric, errors="coerce")
            return df[["open_time", "open", "high", "low", "close", "volume"]]
        except requests.RequestException:
            time.sleep(1 + k)
    return None


def fetch_binance(pairs: dict, days: list, out: Path) -> None:
    rows = []
    missing = []
    for coin, sym in pairs.items():
        for day in days:
            for kind, tag in KINDS.items():
                df = get_vision(sym, kind, day)
                if df is None:
                    missing.append((coin, sym, kind, day))
                    continue
                df.insert(0, "kind", tag)
                df.insert(0, "coin", coin)
                df["sym"] = sym
                rows.append(df)
        print(coin, sym, flush=True)
    res = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    # open_time unit: ms until 2024, may be us from 2025 for spot only (USD-M stays ms); normalise defensively
    if len(res):
        ot = res["open_time"].to_numpy()
        if ot.max() > 10**14:
            res["open_time"] = res["open_time"] // 1000
    res.to_parquet(out / "binance_1m.parquet")
    pd.DataFrame(missing, columns=["coin", "sym", "kind", "day"]).to_csv(out / "binance_missing.csv", index=False)
    print("wrote", res.shape, "missing", len(missing))


def fetch_okx(pairs: dict, days: list, out: Path) -> None:
    rows = []
    url = "https://www.okx.com/api/v5/market/history-candles"
    for coin, inst in pairs.items():
        for day in days:
            d0 = _check(day)
            t0 = int(d0.timestamp() * 1000)
            t1 = t0 + 86_400_000
            after = t1  # records OLDER than `after`
            got = 0
            while after > t0:
                for k in range(5):
                    try:
                        r = requests.get(url, params=dict(instId=inst, bar="1m", after=after, limit=100), timeout=30)
                        if r.status_code == 429:
                            time.sleep(1 + k)
                            continue
                        j = r.json()
                        break
                    except Exception:
                        time.sleep(1 + k)
                        j = {"data": []}
                data = j.get("data", [])
                if not data:
                    break
                for x in data:
                    ts = int(x[0])
                    if t0 <= ts < t1:
                        rows.append((coin, inst, ts, float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])))
                        got += 1
                oldest = int(data[-1][0])
                if oldest >= after:
                    break
                after = oldest
                time.sleep(0.12)
            print(coin, day, got, flush=True)
    df = pd.DataFrame(rows, columns=["coin", "inst", "open_time", "open", "high", "low", "close", "volume"]).drop_duplicates(["coin", "open_time"])
    df.to_parquet(out / "okx_1m.parquet")
    print("wrote", df.shape)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["binance", "okx"])
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--days", required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    pairs = dict(x.split(":") for x in a.pairs.split(","))
    days = a.days.split(",")
    (fetch_binance if a.what == "binance" else fetch_okx)(pairs, days, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
