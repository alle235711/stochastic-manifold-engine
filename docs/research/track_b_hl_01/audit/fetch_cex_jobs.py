"""
audit/fetch_cex_jobs.py — threaded download of the Binance USD-M 1m files (last, index, mark) for a jobs CSV
(coin, sym, date); uses fetch_cex.get_vision. Date cut enforced there (no day >= 2026-01-01).
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_cex import KINDS, get_vision  # noqa: E402


def one(job):
    coin, sym, day = job
    out = []
    for kind, tag in KINDS.items():
        df = get_vision(sym, kind, day)
        if df is None:
            out.append((coin, sym, day, tag, None))
        else:
            df.insert(0, "kind", tag)
            df.insert(0, "coin", coin)
            df["sym"] = sym
            out.append((coin, sym, day, tag, df))
    return out


def main(jobs_csv: Path, out: Path, workers: int = 8, chunk: int = 200) -> None:
    j = pd.read_csv(jobs_csv)
    jobs = list(zip(j.coin, j.sym, j.date))
    missing = []
    part = 0
    for lo in range(0, len(jobs), chunk):  # chunked: each part is written as soon as it is complete
        dfs = []
        with ThreadPoolExecutor(workers) as ex:
            for res in ex.map(one, jobs[lo:lo + chunk]):
                for coin, sym, day, tag, df in res:
                    if df is None:
                        missing.append((coin, sym, day, tag))
                    else:
                        dfs.append(df)
        if dfs:
            r = pd.concat(dfs, ignore_index=True)
            if r["open_time"].max() > 10**14:
                r["open_time"] = r["open_time"] // 1000
            r.to_parquet(out / f"binance_1m_stress_part{part:03d}.parquet")
            part += 1
        print(min(lo + chunk, len(jobs)), "/", len(jobs), flush=True)
    pd.DataFrame(missing, columns=["coin", "sym", "date", "kind"]).to_csv(out / "binance_missing_stress.csv", index=False)
    print("done parts", part, "missing", len(missing))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
