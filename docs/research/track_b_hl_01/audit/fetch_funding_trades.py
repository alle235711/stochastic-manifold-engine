"""
audit/fetch_funding_trades.py — hourly funding rows (rate + premium) of the Hyperliquid `fundingHistory` endpoint for the
holding windows of the trades of the three H5 cells (read from the derived trade lists in quantdesk-data
track_b_hl_01_v1/; no raw data of the study is used). Overlapping windows of one coin are merged.

Date cut of the audit: nothing >= 2026-01-01T00:00:00Z (see fetch_hl.py).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_hl import CUT_MS, clip_end, post  # noqa: E402

H = 3_600_000


def main(trades_dir: Path, out: Path) -> None:
    wins = {}
    for f in sorted(trades_dir.glob("trades_discovery_*.parquet")):
        t = pd.read_parquet(f, columns=["coin", "fill_open_ms", "exit_close_ms"])
        for c, a, b in zip(t["coin"], t["fill_open_ms"], t["exit_close_ms"]):
            wins.setdefault(c, []).append((int(a), int(b) + 1))
    merged = {}
    for c, w in wins.items():
        w.sort()
        cur = [w[0][0], w[0][1]]
        res = []
        for a, b in w[1:]:
            if a <= cur[1]:
                cur[1] = max(cur[1], b)
            else:
                res.append(tuple(cur))
                cur = [a, b]
        res.append(tuple(cur))
        merged[c] = res
    n_req = sum(len(v) for v in merged.values())
    print("coins", len(merged), "windows", n_req, flush=True)
    rows, dropped, k = [], 0, 0
    for c, w in merged.items():
        for a, b in w:
            s, e = a, clip_end(b)
            while s <= e:
                data = post({"type": "fundingHistory", "coin": c, "startTime": s, "endTime": e})
                if not data:
                    break
                for d in data:
                    if int(d["time"]) >= CUT_MS:
                        dropped += 1
                    else:
                        rows.append((c, int(d["time"]), float(d["fundingRate"]), float(d["premium"])))
                nxt = int(data[-1]["time"]) + 1
                if nxt <= s or len(data) < 500:
                    break
                s = nxt
            k += 1
            if k % 100 == 0:
                print(k, "/", n_req, len(rows), flush=True)
            time.sleep(0.25)
    df = pd.DataFrame(rows, columns=["coin", "time", "rate", "premium"]).drop_duplicates(["coin", "time"])
    df.to_parquet(out / "funding_trades.parquet")
    print("wrote", df.shape, "dropped_at_parse", dropped)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
