"""
audit/fetch_hl.py — independent raw-data fetcher for the TRACK_B_HL_01 audit (written from scratch; does not import
backend/crypto/hlb).

Public read-only Hyperliquid `info` endpoint only (POST of read-only request types: meta, candleSnapshot,
fundingHistory). No key, no account endpoint.

DATE CUT OF THE AUDIT: nothing with a timestamp >= 2026-01-01T00:00:00Z (start of the validation window, registry line 0)
is requested or kept. Every request's endTime is clipped to CUT_MS - 1 and every parsed row is dropped (and counted) if
its open time or close time is >= CUT_MS.

    python fetch_hl.py meta   --out DIR
    python fetch_hl.py candles --interval 1d|4h --start 2023-01-01 --out DIR [--coins A,B]
    python fetch_hl.py funding --start 2025-10-08 --end 2025-10-14 --coins A,B --out DIR
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

URL = "https://api.hyperliquid.xyz/info"
CUT_MS = 1767225600000  # 2026-01-01T00:00:00Z
assert datetime.fromtimestamp(CUT_MS / 1000, tz=timezone.utc) == datetime(2026, 1, 1, tzinfo=timezone.utc)
READ_ONLY_TYPES = {"meta", "candleSnapshot", "fundingHistory"}


def ms(day: str) -> int:
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def post(body: dict, tries: int = 8) -> object:
    assert body["type"] in READ_ONLY_TYPES
    for k in range(tries):
        try:
            r = requests.post(URL, json=body, timeout=40)
            if r.status_code == 429:
                time.sleep(2 + 3 * k)
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            time.sleep(1 + 2 * k)
    raise RuntimeError(f"failed {body}")


def clip_end(end_ms: int) -> int:
    return min(int(end_ms), CUT_MS - 1)


def fetch_meta(out: Path) -> None:
    m = post({"type": "meta"})
    (out / "meta.json").write_text(json.dumps(m))
    print("meta", len(m["universe"]), "coins,", sum(1 for u in m["universe"] if u.get("isDelisted")), "delisted")


def fetch_candles(out: Path, interval: str, start_ms: int, end_ms: int, coins: list[str]) -> None:
    rows, dropped = [], 0
    end_ms = clip_end(end_ms)
    for i, c in enumerate(coins):
        data = post({"type": "candleSnapshot", "req": {"coin": c, "interval": interval, "startTime": start_ms,
                                                      "endTime": end_ms}})
        for d in data:
            if int(d["t"]) >= CUT_MS or int(d["T"]) >= CUT_MS:
                dropped += 1
                continue
            rows.append(dict(coin=c, t=int(d["t"]), T=int(d["T"]), o=float(d["o"]), h=float(d["h"]), l=float(d["l"]),
                             c=float(d["c"]), v=float(d["v"]), n=int(d["n"])))
        if (i + 1) % 25 == 0:
            print(i + 1, "/", len(coins), len(rows), flush=True)
        time.sleep(0.35)
    import pandas as pd
    df = pd.DataFrame(rows)
    p = out / f"candles_{interval}.parquet"
    df.to_parquet(p)
    print("wrote", p, df.shape, "dropped_at_parse", dropped, "max T", int(df["T"].max()))


def fetch_funding(out: Path, start_ms: int, end_ms: int, coins: list[str]) -> None:
    rows, dropped = [], 0
    end_ms = clip_end(end_ms)
    for c in coins:
        s = start_ms
        while s <= end_ms:
            data = post({"type": "fundingHistory", "coin": c, "startTime": s, "endTime": end_ms})
            if not data:
                break
            for d in data:
                if int(d["time"]) >= CUT_MS:
                    dropped += 1
                    continue
                rows.append(dict(coin=c, time=int(d["time"]), rate=float(d["fundingRate"]), premium=float(d["premium"])))
            nxt = int(data[-1]["time"]) + 1
            if nxt <= s or len(data) < 500:
                break
            s = nxt
            time.sleep(0.4)
        time.sleep(0.3)
    import pandas as pd
    df = pd.DataFrame(rows)
    p = out / "funding.parquet"
    df.to_parquet(p)
    print("wrote", p, df.shape, "dropped_at_parse", dropped)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["meta", "candles", "funding"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--interval", default="1d")
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default="2025-12-31")
    ap.add_argument("--coins", default="")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.what == "meta":
        fetch_meta(a.out)
        return 0
    meta = json.loads((a.out / "meta.json").read_text())
    coins = a.coins.split(",") if a.coins else [u["name"] for u in meta["universe"]]
    end_ms = ms(a.end) + 86_400_000 - 1
    if a.what == "candles":
        fetch_candles(a.out, a.interval, ms(a.start), end_ms, coins)
    else:
        fetch_funding(a.out, ms(a.start), end_ms, coins)
    return 0


if __name__ == "__main__":
    sys.exit(main())
