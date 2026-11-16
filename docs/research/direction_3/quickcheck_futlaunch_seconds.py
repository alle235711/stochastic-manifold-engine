"""Quick check for DIRECTION_3 (study N2): how fast is the reaction to a Binance futures-launch announcement?
Same events as study N (exploration window: announcements before 2023-12-20); Binance spot 1-SECOND klines.

Run from `backend/`:
    python ../docs/research/direction_3/quickcheck_futlaunch_seconds.py prereg
    python ../docs/research/direction_3/quickcheck_futlaunch_seconds.py fetch DATA_DIR
    python ../docs/research/direction_3/quickcheck_futlaunch_seconds.py run DATA_DIR

PRE-REGISTRATION (written before any 1-second price was downloaded)
------------------------------------------------------------------------------------------------------------------
Why: study N found the whole effect inside the first two minutes (+5.2 % on average; +7.5 % in 2023, 97 % positive)
and nothing afterwards. Whether a retail program that learns of the announcement from the public endpoint and acts
D seconds later keeps any of it is a question of seconds, never measured in this project.
Events: the 103 events with status ok of study N (file futlaunch_events.csv). s0 = floor(t0 to the second).
Prices: Binance spot 1-second klines (open, high, low, close) of <BASE>USDT; bars without trades are absent: the last
close is carried forward for the PROFILE only, never for an execution price.
Profile (descriptive): P(D) = close of the last 1-second bar that opens before s0 + D; cumulative reaction
    A(D) = ln(P(D) / P(-60)), D in {-30, -10, -5, -2, -1, 0, 1, 2, 3, 5, 10, 20, 30, 60, 120, 300, 900} seconds;
    share of the 5-minute reaction already done at D: A(D) / A(300), on the events with A(300) >= 2 %.
Capture (the tradeable part, pessimistic): buy at the HIGH of the first 1-second bar with trades opening in
    [s0 + D, s0 + D + 5), D in {1, 2, 3, 5, 10, 30}; none -> no trade (counted). Sell at the LOW of the first bar with
    trades opening in [s0 + X, s0 + X + 5), X in {60, 300 (PRIMARY), 900}. G(D, X) = ln(sell / buy), gross.
    Costs are parameters: 0.10 % (two taker legs on a 5 bp venue), 0.20 %, 0.80 % (two legs on a 40 bp spot venue).
Statistics: mean, median, share > 0, CI90 by bootstrap clustered on the UTC day (2000 draws, seed 20261116); all
    events, 2023 only, and by size of the 5-minute reaction.
Decision rule KQ8 (fixed now): the reaction form is chosen as the direction to pursue only if, on the 2023 events,
    mean G(3 s, 300 s) >= +1.0 % with the CI90 lower end > 0. If mean G(3, 300) < +0.3 %: closed as a retail-speed
    trade (the move is over before a 3-second program can act). In between: reported, not chosen as primary.
Cells looked at: 6 delays x 3 exits = 18 (primary: D = 3 s, X = 300 s, year 2023).
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from quickcheck_futlaunch import DAY, HARD_END_MS, REGISTRY, SEED, VISION, _get, bulk, cluster_ci, day_str, registry  # noqa: E402

PROFILE = (-30, -10, -5, -2, -1, 0, 1, 2, 3, 5, 10, 20, 30, 60, 120, 300, 900)
DELAYS = (1, 2, 3, 5, 10, 30)
EXITS = (60, 300, 900)
PREREG = {
    "events": "the status-ok events of study N (announcements before 2023-12-20)",
    "prices": "Binance spot 1s klines; carry-forward for the profile only",
    "profile_seconds": list(PROFILE),
    "capture": "buy at the HIGH of the first traded 1s bar in [s0+D, s0+D+5); sell at the LOW of the first traded bar in "
               "[s0+X, s0+X+5); D in 1,2,3,5,10,30; X in 60,300,900; gross log return",
    "costs_parameters": [0.001, 0.002, 0.008],
    "bootstrap": {"cluster": "UTC day", "draws": 2000, "seed": SEED, "ci": 0.90},
    "decision_rule_KQ8": "chosen only if on 2023 events mean G(3s,300s) >= +1.0% with CI90 lower > 0; closed as a "
                         "retail-speed trade if mean G(3,300) < +0.3%; in between reported, not primary",
    "cells": 18,
}


def fetch(data: Path) -> None:
    if not any(t["study"] == "direction3.quickcheck_futlaunch_seconds.prereg" for t in registry.read_trials(REGISTRY)):
        raise SystemExit("pre-registration line missing")
    out = data / "spot1s"
    out.mkdir(parents=True, exist_ok=True)
    ev = pd.read_csv(data / "futlaunch_events.csv")
    ev = ev[ev["status"] == "ok"]

    def one(r) -> str:
        client = httpx.Client(timeout=120, follow_redirects=True)
        days = {day_str(int(r.t0) - 120_000), day_str(int(r.t0) + 1_000_000)}
        got = []
        for d in sorted(days):
            p = out / f"{r.spot}_{d}.parquet"
            if p.exists():
                got.append(d)
                continue
            if d >= "2024-01-01":
                raise RuntimeError("beyond the exploration window")
            z = _get(client, f"{VISION}/spot/daily/klines/{r.spot}/1s/{r.spot}-1s-{d}.zip")
            if z.status_code != 200:
                continue
            df = bulk.parse_klines_zip(z.content, check_holdout=False, what=f"{r.spot} 1s {d}")
            df = df[df["open_time"] < HARD_END_MS]
            a, b = int(r.t0) - 180_000, int(r.t0) + 1_200_000        # keep only the window around the event
            df[(df["open_time"] >= a) & (df["open_time"] < b)][["open_time", "open", "high", "low", "close", "volume"]].to_parquet(p, index=False)
            got.append(d)
        return f"{r.spot}:{len(got)}"

    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(one, list(ev.itertuples())))
    print(len(res), "events fetched;", sum(1 for x in res if x.endswith(":0")), "without 1s files", flush=True)


def stat(v: np.ndarray, day: np.ndarray) -> dict:
    ok = np.isfinite(v)
    v, day = v[ok], day[ok]
    if v.size < 8:
        return {"n": int(v.size)}
    return {"n": int(v.size), "mean": float(v.mean()), "median": float(np.median(v)), "share_pos": float((v > 0).mean()),
            "ci90": cluster_ci(v, day)}


def run(data: Path) -> None:
    out = data / "spot1s"
    ev = pd.read_csv(data / "futlaunch_events.csv")
    ev = ev[ev["status"] == "ok"]
    rows = []
    for r in ev.itertuples():
        parts = [pd.read_parquet(p) for p in sorted(out.glob(f"{r.spot}_*.parquet"))]
        if not parts:
            continue
        df = pd.concat(parts).drop_duplicates("open_time").sort_values("open_time")
        df = df[df["volume"] > 0]
        if df.empty:
            continue
        t = df["open_time"].to_numpy()
        s0 = int(r.t0) // 1000 * 1000
        cl, hi, lo = df["close"].to_numpy(), df["high"].to_numpy(), df["low"].to_numpy()

        def p_at(d):  # close of the last bar opening before s0 + d
            i = np.searchsorted(t, s0 + d * 1000, side="left") - 1
            return cl[i] if i >= 0 else np.nan

        def first_bar(d):
            i = np.searchsorted(t, s0 + d * 1000, side="left")
            return i if i < t.size and t[i] < s0 + (d + 5) * 1000 else -1

        row = {"spot": r.spot, "day": int(r.t0) // DAY, "year": int(day_str(int(r.t0))[:4]),
               "frac_ms": int(r.t0) - s0, "bars_first_5s": int(((t >= s0) & (t < s0 + 5000)).sum())}
        base = p_at(-60)
        for d in PROFILE:
            row[f"A{d}"] = float(np.log(p_at(d) / base)) if np.isfinite(base) and np.isfinite(p_at(d)) else np.nan
        for d in DELAYS:
            ib = first_bar(d)
            for x in EXITS:
                ix = first_bar(x)
                row[f"G{d}_{x}"] = float(np.log(lo[ix] / hi[ib])) if ib >= 0 and ix >= 0 else np.nan
        rows.append(row)
    df = pd.DataFrame(rows)
    day = df["day"].to_numpy()
    res = {"events": int(len(df)), "by_year_counts": df["year"].value_counts().to_dict(), "profile": {}, "capture": {}, "capture_2023": {}}
    big = df["A300"] >= 0.02
    for d in PROFILE:
        v = df[f"A{d}"].to_numpy()
        share = (df.loc[big, f"A{d}"] / df.loc[big, "A300"]).to_numpy()
        res["profile"][str(d)] = {"mean": float(np.nanmean(v)), "median": float(np.nanmedian(v)),
                                  "mean_2023": float(np.nanmean(v[df["year"].to_numpy() == 2023])),
                                  "median_share_of_5min_move": float(np.nanmedian(share)), "n_big": int(big.sum())}
    y23 = df["year"].to_numpy() == 2023
    for d in DELAYS:
        for x in EXITS:
            v = df[f"G{d}_{x}"].to_numpy()
            res["capture"][f"D{d}_X{x}"] = stat(v, day)
            res["capture_2023"][f"D{d}_X{x}"] = stat(v[y23], day[y23])
    for name, lo_, hi_ in (("A300<2%", -9, 0.02), ("2-10%", 0.02, 0.10), (">=10%", 0.10, 9)):
        m = ((df["A300"] >= lo_) & (df["A300"] < hi_)).to_numpy()
        res.setdefault("capture_by_move", {})[name] = {f"D{d}_X300": stat(df[f"G{d}_300"].to_numpy()[m], day[m]) for d in (1, 3, 10)}
    p = res["capture_2023"]["D3_X300"]
    verdict = ("chosen" if (p.get("mean", 0) >= 0.01 and p.get("ci90", [0, 0])[0] > 0) else
               "closed as a retail-speed trade" if p.get("mean", 0) < 0.003 else "reported, not primary")
    res["decision_KQ8"] = verdict
    res["no_entry_bar"] = {f"D{d}": int(df[f"G{d}_300"].isna().sum()) for d in DELAYS}
    (HERE / "quickcheck_futlaunch_seconds.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial("direction3.quickcheck_futlaunch_seconds", label="exploratory", config=PREREG,
                          dataset_window={"start": "2020-01-01", "end_exclusive": "2023-12-20"}, metrics=res,
                          note="seconds profile and pessimistic capture of the announcement reaction (exploration)", path=REGISTRY)
    print("events", len(df), res["by_year_counts"], "no entry bar", res["no_entry_bar"])
    print("profile  D: mean% | 2023 mean% | median share of the 5-min move")
    for d in PROFILE:
        q = res["profile"][str(d)]
        print(f"  {d:5d}s  {100*q['mean']:6.2f}  {100*q['mean_2023']:6.2f}  {q['median_share_of_5min_move']:.2f}")
    f = lambda s: (f"n={s['n']} mean {100*s['mean']:.2f}% med {100*s['median']:.2f}% pos {s['share_pos']:.2f} "
                   f"ci [{100*s['ci90'][0]:.2f}, {100*s['ci90'][1]:.2f}]") if "mean" in s else str(s)
    for k in res["capture"]:
        print(f"  {k:9s} all: {f(res['capture'][k])} | 2023: {f(res['capture_2023'][k])}")
    for k, v in res["capture_by_move"].items():
        print(" ", k, {a: f(b) for a, b in v.items()})
    print("KQ8:", verdict)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prereg":
        e = registry.append_trial("direction3.quickcheck_futlaunch_seconds.prereg", label="exploratory", config=PREREG,
                                  dataset_window={"start": "2020-01-01", "end_exclusive": "2023-12-20"},
                                  metrics={"status": "pre-registration; no 1-second price downloaded yet"},
                                  note="written before the fetch", path=REGISTRY)
        print(e["entry_hash"])
    elif cmd == "fetch":
        fetch(Path(sys.argv[2]))
    elif cmd == "run":
        run(Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)
