"""Metadata only (no price is read): how many announcement events of the confirmation window 2024-01-01 .. 2026-07-31
have a Binance market BEFORE the announcement (so that the reaction can be measured), and how many of those tokens
had a Kraken Futures perpetual open at that time (so that an execution can be measured on Kraken prints).

Run from `backend/`:  python ../docs/research/direction_3/count_confirmation_events.py ANN_DIR KRAKEN_INSTRUMENTS_JSON
Existence of a market = an HTTP HEAD on the daily 1-minute kline file of the UTC day before the announcement
(data.binance.vision). File names only; nothing is downloaded.
"""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import announcements as an  # noqa: E402
from quickcheck_futlaunch import parse_symbols, spot_base  # noqa: E402

A_MS = int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
B_MS = an.CUTOFF_MS
DAY = 86_400_000
VISION = "https://data.binance.vision/data"


def day(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def events(ann_dir: Path) -> pd.DataFrame:
    rows = []
    a = pd.read_csv(ann_dir / "binance_announcements_listing.csv")
    a = a[(a["release_ms"] >= A_MS) & (a["release_ms"] < B_MS)]
    for r in a.itertuples():
        t = str(r.title)
        if "Futures Will Launch" in t:
            fam, toks = "FUT_LAUNCH", [spot_base(s) for s in parse_symbols(t)]
        elif re.search(r"Alpha and Binance Futures", t):
            fam, toks = "ALPHA_FUT", an.tickers_listing(t)
        elif re.search(r"HODLer Airdrop|Launchpool|Megadrop", t):
            fam, toks = "AIRDROP", an.tickers_listing(t)
        elif re.search(r"Binance Will List", t):
            fam, toks = "SPOT_LIST", an.tickers_listing(t)
        else:
            continue
        for tk in toks:
            rows.append({"family": fam, "t0": int(r.release_ms), "ticker": tk})
    d = pd.read_csv(ann_dir / "binance_announcements_delisting.csv")
    d = d[(d["release_ms"] >= A_MS) & (d["release_ms"] < B_MS)]
    for r in d.itertuples():
        t = str(r.title)
        if an.classify_delisting(t) == "DELIST_SPOT":
            for tk in an.tickers_delisting(t):
                rows.append({"family": "DELIST_SPOT", "t0": int(r.release_ms), "ticker": tk})
    return pd.DataFrame(rows).drop_duplicates(["family", "ticker", "t0"]).reset_index(drop=True)


def main(ann_dir: Path, kraken_json: Path) -> None:
    ev = events(ann_dir)
    inst = json.loads(kraken_json.read_text())["instruments"]
    kopen = {}
    for i in inst:
        s = i.get("symbol", "")
        if s.startswith("PF_") and s.endswith("USD") and i.get("openingDate"):
            kopen[s[3:-3]] = int(datetime.fromisoformat(i["openingDate"].replace("Z", "+00:00")).timestamp() * 1000)
    alias = {"BTC": "XBT"}

    def one(r) -> dict:
        c = httpx.Client(timeout=30, follow_redirects=True)
        d = day(r.t0 - DAY)
        out = {"spot_before": False, "perp_before": False}
        s = f"{r.ticker}USDT"
        if c.head(f"{VISION}/spot/daily/klines/{s}/1m/{s}-1m-{d}.zip").status_code == 200:
            out["spot_before"] = True
        for p in (f"{r.ticker}USDT", f"1000{r.ticker}USDT", f"1000000{r.ticker}USDT"):
            if c.head(f"{VISION}/futures/um/daily/klines/{p}/1m/{p}-1m-{d}.zip").status_code == 200:
                out["perp_before"] = True
                break
        k = kopen.get(alias.get(r.ticker, r.ticker))
        out["kraken_perp_before"] = bool(k is not None and k < r.t0)
        return out

    with ThreadPoolExecutor(12) as ex:
        res = list(ex.map(one, list(ev.itertuples())))
    ev = pd.concat([ev, pd.DataFrame(res)], axis=1)
    ev["any_binance"] = ev["spot_before"] | ev["perp_before"]
    ev["year"] = pd.to_datetime(ev["t0"], unit="ms").dt.year
    ev["dayid"] = ev["t0"] // DAY
    g = ev.groupby("family").agg(events=("ticker", "size"), spot_before=("spot_before", "sum"), perp_before=("perp_before", "sum"),
                                 any_binance=("any_binance", "sum"), kraken_perp_before=("kraken_perp_before", "sum"))
    g["binance_and_kraken"] = ev[ev["any_binance"] & ev["kraken_perp_before"]].groupby("family").size()
    print(g.fillna(0).astype(int).to_string())
    m = ev[ev["any_binance"]]
    print("measurable on Binance:", len(m), "events on", m["dayid"].nunique(), "days; by year", m.groupby("year").size().to_dict())
    print(m.groupby(["family", "year"]).size().unstack(fill_value=0).to_string())
    ev.drop(columns=["dayid"]).to_csv(HERE / "confirmation_events_metadata.csv", index=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
