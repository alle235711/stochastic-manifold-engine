"""
audit/long_history.py — tail-frequency scenario (registered in B0 'bootstrap.stressed', clarified in the audit): Binance USD-M daily klines
(data.binance.vision monthly files, GET only) of the Hyperliquid-universe coins that had a Binance USDT perpetual before 2021, 2020-01..2025-12.
Statistic m^B_t = median over the basket coins (with a close on t-1) of ln(low_t / close_{t-1}); the stress threshold is the 3 % quantile of m^B over the
discovery days (2023-03-14 .. 2025-12-31) (the HL statistic cannot be computed on Binance); the historical share = fraction of 2020-01-01..2022-12-31
days with m^B <= threshold. Used ONLY for the frequency of crash days, never to estimate any edge.
No date >= 2026-01-01 is requested.
"""
from __future__ import annotations

import io
import json
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

URL = "https://data.binance.vision/data/futures/um/monthly/klines/{s}/1d/{s}-1d-{y}-{m:02d}.zip"
MONTHS = [(y, m) for y in range(2020, 2026) for m in range(1, 13)]


def sym(c: str) -> str:
    return ("1000" + c[1:] + "USDT") if (c[0] == "k" and c[1:].isupper()) else c + "USDT"


def get(args):
    s, y, m = args
    assert (y, m) < (2026, 1)
    for k in range(3):
        try:
            r = requests.get(URL.format(s=s, y=y, m=m), timeout=40)
            if r.status_code == 404:
                return s, y, m, None
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
            raw = z.read(z.namelist()[0]).decode()
            df = pd.read_csv(io.StringIO(raw), header=0 if raw[:4].lower() == "open" else None).iloc[:, :6]
            df.columns = ["t", "o", "h", "l", "c", "v"]
            return s, y, m, df.apply(pd.to_numeric, errors="coerce")
        except requests.RequestException:
            pass
    return s, y, m, None


def main(meta_path: Path, out: Path) -> None:
    meta = json.loads(meta_path.read_text())
    coins = [u["name"] for u in meta["universe"]]
    # basket: coins whose Binance perpetual exists in 2020-12 (file present)
    with ThreadPoolExecutor(12) as ex:
        probe = list(ex.map(get, [(sym(c), 2020, 12) for c in coins]))
    basket = [s for s, y, m, df in probe if df is not None]
    print("basket", len(basket), basket)
    jobs = [(s, y, m) for s in basket for (y, m) in MONTHS]
    rows = []
    with ThreadPoolExecutor(12) as ex:
        for s, y, m, df in ex.map(get, jobs):
            if df is not None:
                df["sym"] = s
                rows.append(df)
    d = pd.concat(rows, ignore_index=True)
    if d["t"].max() > 10**14:
        d["t"] = d["t"] // 1000
    d["day"] = d["t"] // 86_400_000
    d.to_parquet(out / "binance_daily_basket.parquet")
    print("wrote", d.shape)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
