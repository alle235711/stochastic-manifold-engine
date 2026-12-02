"""
research/datakit/hyperliquid_archive/h5_days.py — exact list of (coin, UTC day) with an H5 position open, discovery
window.

Input: the three REGISTERED H5 trade tables of quantdesk-data/track_b_hl_01_v1 (PR #8 of that repository), read ONLY
through
`research.datakit.loader.load_registered_table` (date guard + sha256 pinned below):

    C1  7c4c23cf9923  k 2.5, tier large,        h 0   799 trades   sha256 2dc17d07…
    C2  cc60bef4e2c2  k 2.5, tier large,        h 2   687 trades   sha256 65a67a88…
    C3  5edeb4c12ef4  k 2.5, tiers mid + large, h 0  1177 trades   sha256 dd0d2eb7…

A trade is open on every UTC day from its fill day (`fill_open_ms`) to its exit day (`exit_close_ms`), both included.
Output `h5_days.csv` (coin, day, day_ms, cells, n_positions) and `h5_days.provenance.json`; the CSV is the job list of
`fetch` and `derive` (plain text, not a parquet).

    python -m research.datakit.hyperliquid_archive.h5_days --trades-dir DIR [--out-dir DIR]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from research.datakit import loader

from . import SCHEMA
from .io_utils import sha256_file, write_json_atomic

HERE = Path(__file__).resolve().parent
DAY_MS = 86_400_000
CELLS: Dict[str, Dict[str, str]] = {
    "C1": {
        "file": "trades_discovery_7c4c23cf9923.parquet",
        "sha256": "2dc17d07c02145aa445f18c3f6f75975e3cfbc15d53b526ed8434553ff1f26c3",
        "trades": 799,
    },
    "C2": {
        "file": "trades_discovery_cc60bef4e2c2.parquet",
        "sha256": "65a67a884d82ecf3fa4329e0e064ba00188941bb5836e3728193a5c0cd73671e",
        "trades": 687,
    },
    "C3": {
        "file": "trades_discovery_5edeb4c12ef4.parquet",
        "sha256": "dd0d2eb7e6edd0214e8ebdd3437ec6890873f2d312c87d70ed87ba3e1630cb26",
        "trades": 1177,
    },
}


def build_h5_days(trades_dir: Path) -> pd.DataFrame:
    rows: List[pd.DataFrame] = []
    for cell, spec in CELLS.items():
        path = Path(trades_dir) / spec["file"]
        df = loader.load_registered_table(path, time_columns=["fill_open_ms", "exit_close_ms"], sha256=spec["sha256"])
        if len(df) != spec["trades"]:
            raise ValueError(f"{cell}: {len(df)} trades, expected {spec['trades']}")
        fd = df["fill_open_ms"].to_numpy(np.int64) // DAY_MS
        ed = df["exit_close_ms"].to_numpy(np.int64) // DAY_MS
        for coin, a, b in zip(df["coin"].astype(str).to_numpy(), fd, ed):
            for d in range(int(a), int(b) + 1):
                rows.append(pd.DataFrame({"coin": [coin], "day_idx": [d], "cell": [cell]}))
    allr = pd.concat(rows, ignore_index=True)
    g = (
        allr.groupby(["coin", "day_idx"], sort=True)
        .agg(cells=("cell", lambda s: "|".join(sorted(set(s)))), n_positions=("cell", "size"))
        .reset_index()
    )
    g["day_ms"] = g["day_idx"].astype(np.int64) * DAY_MS
    g["day"] = pd.to_datetime(g["day_ms"], unit="ms", utc=True).dt.strftime("%Y-%m-%d")
    return g[["coin", "day", "day_ms", "cells", "n_positions"]]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--trades-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, default=HERE)
    a = ap.parse_args(argv)
    g = build_h5_days(a.trades_dir)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    out = a.out_dir / "h5_days.csv"
    g.to_csv(out, index=False, lineterminator="\n")
    write_json_atomic(
        a.out_dir / "h5_days.provenance.json",
        {
            "schema": SCHEMA,
            "source": "quantdesk-data/track_b_hl_01_v1 (registered H5 trade tables, PR #8)",
            "cells": {c: {k: v for k, v in s.items()} for c, s in CELLS.items()},
            "rule": "a position is open on every UTC day from its fill day to its exit day, both included",
            "rows": int(len(g)),
            "coins": int(g["coin"].nunique()),
            "first_day": str(g["day"].min()),
            "last_day": str(g["day"].max()),
            "csv_sha256": sha256_file(out),
        },
    )
    print(f"{len(g)} coin-days, {g['coin'].nunique()} coins, {g['day'].min()} .. {g['day'].max()} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
