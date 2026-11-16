"""Quick check for DIRECTION_3: how much does a cross-sectional book of weak hourly signals earn as a function of
the cost per unit of turnover? (`explore_v1`, discovery period only, read only through research.datakit.loader.)

Run from `backend/` with DATAKIT_ROOT=<quantdesk-data>/explore_v1:

    python ../docs/research/direction_3/quickcheck_breadth.py prereg
    python ../docs/research/direction_3/quickcheck_breadth.py run

PRE-REGISTRATION (written to the registry before the first run)
------------------------------------------------------------------------------------------------------------------
Why: the earlier direction documents excluded cross-sectional forecasting "by arithmetic" with an ASSUMED Sharpe of
1-2. Here it is measured, and as a function of the cost, because the cost is the variable a retail user can change
(venue choice): Kraken / Hyperliquid taker ~5 bp + half spread, zero-fee venues ~ half spread only.

Data: Binance USD-M 1-hour klines of `explore_v1`, 2020-01-01 <= t < 2025-01-01; 2020 is warm-up, results on
2021-01-01 .. 2024-12-31. O[t] = Open of the bar that opens at t.
Universe at each UTC midnight: symbols with >= 30 days of bars, ranked by the median daily quote volume of the
previous 30 days (nothing after the midnight is used); top N, N in {50 (PRIMARY), 100}; fixed for that day.
Signal known at t: REV_L = -(O[t]/O[t-L] - 1), L in {1 (PRIMARY), 4, 24} hours.
Weights: signal demeaned across the universe members with a finite signal, divided by the sum of absolute values
(dollar-neutral, gross exposure 1), recomputed every hour.
Delay d in {1 (PRIMARY: weights decided with O[t] are traded at O[t+1] and earn O[t+2]/O[t+1]-1), 0 (reported only as a
contaminated upper bound: the same print enters the signal and the entry price)}.
Turnover per hour = sum_i |w[t,i] - w[t-1,i]|; net = gross - c * turnover, c in {0, 1, 2, 3, 5, 7.5} bp (one way).
Funding ignored (dollar-neutral, hourly rotation). Statistics on UTC-day sums: mean, sd, annualised Sharpe
(sqrt(365)), Kelly growth SR_d^2/2 per day, per calendar year.
Cells: 3 L x 2 N x 2 d = 12. Decision rule KQ5 (fixed now): 'breadth at low cost' is a candidate only if at least
one of the six d = 1 cells has annualised net Sharpe >= 4 at c = 2 bp on 2021-2024 pooled AND >= 2 in each of the
four years. The primary cell (L = 1, N = 50, d = 1) is reported first whatever it says.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "backend"))
from research import registry  # noqa: E402
from research.datakit.loader import load  # noqa: E402

REGISTRY = HERE / "registry_direction3.jsonl"
COSTS_BP = (0.0, 1.0, 2.0, 3.0, 5.0, 7.5)
LOOKBACKS = (1, 4, 24)
UNIVERSES = (50, 100)
DELAYS = (1, 0)
H = 3_600_000
T0 = int(pd.Timestamp("2021-01-01", tz="UTC").timestamp() * 1000)

PREREG = {
    "data": "explore_v1 klines_perp, discovery (2020-01-01 <= t < 2025-01-01), results on 2021-2024",
    "universe": "top N by median daily quote volume of the previous 30 days at each UTC midnight; N in 50 (primary), 100",
    "signal": "REV_L = -(O[t]/O[t-L]-1), L in 1 (primary), 4, 24 h", "weights": "demeaned / sum|.|, gross 1",
    "delay_bars": [1, 0], "costs_bp_one_way": list(COSTS_BP), "funding": "ignored",
    "statistics": "UTC-day sums; annualised Sharpe sqrt(365); Kelly growth SR_d^2/2; by year",
    "cells": 12,
    "decision_rule_KQ5": "candidate only if one of the six d=1 cells has net annualised Sharpe >= 4 at c = 2 bp on "
                         "2021-2024 AND >= 2 in each year; primary cell L=1, N=50, d=1 reported first",
}


def panel():
    df = load("klines_perp")[["symbol", "open_time", "open", "quote_volume"]]
    o = df.pivot(index="open_time", columns="symbol", values="open")
    q = df.pivot(index="open_time", columns="symbol", values="quote_volume")
    grid = np.arange(o.index.min(), o.index.max() + H, H)
    return o.reindex(grid), q.reindex(grid)


def universe_mask(o: pd.DataFrame, q: pd.DataFrame, n: int) -> np.ndarray:
    day = (o.index.to_numpy() // 86_400_000)
    dq = q.groupby(day).sum(min_count=20)                      # daily quote volume (days with >= 20 bars)
    med = dq.rolling(30, min_periods=30).median().shift(1)     # previous 30 days only
    rank = med.rank(axis=1, ascending=False)
    top = (rank <= n)
    return top.reindex(day).to_numpy()


def run_cell(o: np.ndarray, mask: np.ndarray, t_ms: np.ndarray, lookback: int, delay: int) -> dict:
    T = o.shape[0]
    sig = np.full_like(o, np.nan)
    sig[lookback:] = -(o[lookback:] / o[:-lookback] - 1.0)
    sig[~mask] = np.nan
    ret = np.full_like(o, np.nan)
    ret[:-1] = o[1:] / o[:-1] - 1.0                             # ret[t] = O[t+1]/O[t]-1 (bar t)
    x = sig - np.nanmean(sig, axis=1, keepdims=True)
    w = x / np.nansum(np.abs(x), axis=1, keepdims=True)
    w = np.nan_to_num(w, nan=0.0)
    gross = np.zeros(T)
    r = np.nan_to_num(ret, nan=0.0)
    if delay == 0:
        gross = (w * r).sum(1)
    else:
        gross[:-delay] = (w[:-delay] * r[delay:]).sum(1)        # w[t] earns bar t+delay
    turn = np.zeros(T)
    turn[1:] = np.abs(w[1:] - w[:-1]).sum(1)
    keep = (t_ms >= T0) & (t_ms < t_ms[-1] - 2 * H)
    day = t_ms[keep] // 86_400_000
    year = pd.to_datetime(t_ms[keep], unit="ms").year.to_numpy()
    out = {"mean_gross_bp_per_hour": float(gross[keep].mean() * 1e4), "mean_turnover_per_hour": float(turn[keep].mean()),
           "names_mean": float((w[keep] != 0).sum(1).mean()), "by_cost": {}}
    for c in COSTS_BP:
        net = gross[keep] - c * 1e-4 * turn[keep]
        d = pd.Series(net).groupby(day).sum()
        sr_d = d.mean() / d.std()
        yr = pd.Series(net).groupby(year).apply(lambda s: float(s.groupby(day[s.index]).sum().pipe(lambda z: z.mean() / z.std() * np.sqrt(365))))
        out["by_cost"][str(c)] = {"mean_pct_per_day": float(d.mean() * 100), "sd_pct_per_day": float(d.std() * 100),
                                  "sharpe_ann": float(sr_d * np.sqrt(365)), "kelly_growth_pct_per_day": float(50 * sr_d ** 2) if sr_d > 0 else 0.0,
                                  "sharpe_by_year": {str(k): float(v) for k, v in yr.items()}}
    return out


def cmd_run() -> None:
    o, q = panel()
    t_ms = o.index.to_numpy()
    res = {}
    for n in UNIVERSES:
        mask = universe_mask(o, q, n)
        for L in LOOKBACKS:
            for d in DELAYS:
                res[f"N{n}_L{L}_d{d}"] = run_cell(o.to_numpy(), mask, t_ms, L, d)
    ok = False
    for k, v in res.items():
        if k.endswith("_d1"):
            c2 = v["by_cost"]["2.0"]
            if c2["sharpe_ann"] >= 4 and all(s >= 2 for s in c2["sharpe_by_year"].values()):
                ok = True
    res["decision_KQ5"] = "candidate" if ok else "not a candidate"
    (HERE / "quickcheck_breadth.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial("direction3.quickcheck_breadth", label="exploratory", config=PREREG,
                          dataset_window={"start": "2021-01-01", "end_exclusive": "2025-01-01"}, metrics=res,
                          note="cross-sectional hourly reversal as a function of the cost per unit turnover", path=REGISTRY)
    for k, v in res.items():
        if isinstance(v, dict):
            print(k, f"gross {v['mean_gross_bp_per_hour']:.2f} bp/h turnover {v['mean_turnover_per_hour']:.2f}",
                  {c: (round(x["sharpe_ann"], 1), round(x["mean_pct_per_day"], 3)) for c, x in v["by_cost"].items()})
    print("KQ5:", res["decision_KQ5"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prereg":
        e = registry.append_trial("direction3.quickcheck_breadth.prereg", label="exploratory", config=PREREG,
                                  dataset_window={"start": "2021-01-01", "end_exclusive": "2025-01-01"},
                                  metrics={"status": "pre-registration; not run yet"},
                                  note="written before the first run", path=REGISTRY)
        print(e["entry_hash"])
    elif cmd == "run":
        cmd_run()
    else:
        raise SystemExit(__doc__)
