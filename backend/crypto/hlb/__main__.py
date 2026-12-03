"""python -m crypto.hlb fetch|build|status — counts and coverage only, never a value."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from research.datakit.loader import read_guarded_file

from . import fetch as F
from . import store as S


def _iso(ms) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M")


def cmd_status() -> int:
    meta = read_guarded_file(S.V1 / "meta.parquet") if (S.V1 / "meta.parquet").exists() else None
    delisted = set(meta.loc[meta["isDelisted"], "coin"]) if meta is not None else set()
    for kind in S.KINDS[:-1]:
        p = S.V1 / f"{kind}.parquet"
        if not p.exists():
            print(f"{kind}: not built")
            continue
        tcol = "time" if kind == "funding" else "T"
        df = read_guarded_file(p, time_columns=(tcol,))  # whole-file holdout check, then counts only
        if df.empty:
            print(f"{kind}: empty")
            continue
        g = df.groupby("coin")[tcol].agg(["min", "max", "size"])
        d_with = len(set(g.index) & delisted)
        print(f"{kind}: coins={len(g)} rows={len(df)} delisted_with_data={d_with} "
              f"first={_iso(g['min'].min())} last={_iso(g['max'].max())}")
    for d in sorted(F.RAW.glob("*")):
        if d.is_dir():
            files = list(d.glob("*.json.gz"))
            print(f"raw/{d.name}: files={len(files)}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m crypto.hlb")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--what", choices=["meta", "candles", "funding", "all"], required=True)
    f.add_argument("--intervals", nargs="+", default=list(F.INTERVALS), choices=list(F.INTERVALS))
    f.add_argument("--coins", nargs="+")
    f.add_argument("--funding-start", default=F.DEFAULT_FUNDING_START)
    b = sub.add_parser("build")
    b.add_argument("--what", choices=["candles", "funding", "meta", "all"], default="all")
    sub.add_parser("status")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        res = F.run(a.what, a.intervals, a.coins, a.funding_start, log=lambda s: print(s, flush=True))
        print(f"done; errors={len(res['errors'])}")
        return 1 if res["errors"] else 0
    if a.cmd == "build":
        man = S.build(a.what)
        for k, v in man["files"].items():
            print(f"{k}: rows={v['rows']} coins={v['n_coins']}")
        return 0
    return cmd_status()


if __name__ == "__main__":
    sys.exit(main())
