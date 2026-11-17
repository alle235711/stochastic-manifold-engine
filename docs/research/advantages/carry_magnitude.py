"""
carry_magnitude.py — how much is the funding carry worth (the "balance-sheet premium" row of ADVANTAGES.md)?

Exploratory, discovery window only (2020-01-01 <= t < 2025-01-01), funding rates only: no price, no kline, no
strategy. Reads explore_v1 exclusively through research.datakit.loader (DATAKIT_ROOT = the explore_v1 folder).
Registry of this study (own hash chain): docs/research/advantages/registry_advantages.jsonl.

    cd backend
    DATAKIT_ROOT=/path/to/quantdesk-data/explore_v1 python ../docs/research/advantages/carry_magnitude.py prereg
    DATAKIT_ROOT=/path/to/quantdesk-data/explore_v1 python ../docs/research/advantages/carry_magnitude.py run

`prereg` appends the rule (line 1) and must be committed and pushed before `run` reads a single funding row.

Rule (frozen in PREREG below):
  * funding received by a SHORT perpetual = last_funding_rate of each settlement (positive => longs pay shorts);
  * per symbol, daily sum by UTC date of calc_time; a symbol-day exists iff it has >= 1 settlement;
  * symbols with >= 365 symbol-days enter the cross-section;
  * BTCUSDT and ETHUSDT: mean %/day overall and by year, share of positive days, worst rolling 30-day sum;
  * cross-section: per-symbol mean %/day (median, quartiles); equal-weight mean across symbols alive each day,
    averaged over days;
  * cash-and-carry upper bound on capital, gross of every cost and of the basis: mean x L / (L + 1) for a perp
    leverage cap L in {2, 3, 5, 10} (spot leg fully paid, perp margin = notional / L).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from research import registry  # noqa: E402

REGISTRY = HERE / "registry_advantages.jsonl"
OUT = HERE / "results" / "carry_magnitude.json"
STUDY = "advantages.carry_magnitude"

PREREG = {
    "question": "upper bound of the funding carry (balance-sheet premium) for a hedged short-perp / long-spot book",
    "data": "explore_v1 funding via research.datakit.loader, period=discovery (2020-01-01 <= t < 2025-01-01)",
    "reads": "funding rates only; no price, no kline, no metrics",
    "sign": "short perpetual receives last_funding_rate (positive => longs pay shorts)",
    "daily": "sum of settlements per UTC date of calc_time; symbol-day exists iff >= 1 settlement",
    "min_symbol_days": 365,
    "reference_symbols": ["BTCUSDT", "ETHUSDT"],
    "metrics": [
        "reference: mean %/day overall and by year, share of positive days, worst rolling 30-day sum",
        "cross-section: per-symbol mean %/day median/q25/q75, n symbols",
        "equal-weight mean across symbols alive each day, averaged over days",
        "cash-and-carry upper bound on capital = mean * L/(L+1), L in {2,3,5,10}, gross of costs and basis",
    ],
    "leverage_caps": [2, 3, 5, 10],
    "decision": (
        "descriptive: the number enters ADVANTAGES.md as an upper bound of the balance-sheet premium; it is "
        "compatible with +1 %/day only if the L=2 bound on BTC/ETH or on the equal-weight mean is >= 1 %/day"
    ),
    "label": "exploratory",
}


def prereg() -> None:
    if REGISTRY.exists() and registry.read_trials(REGISTRY):
        raise SystemExit(f"{REGISTRY} already has lines: prereg is line 1 only")
    e = registry.append_trial(f"{STUDY}.prereg", label="exploratory", config=PREREG,
                              dataset_window={"period": "discovery", "start": "2020-01-01", "end_exclusive": "2025-01-01"},
                              metrics={}, note="pre-registration; committed and pushed before any funding row is read",
                              path=REGISTRY)
    print(e["entry_hash"])


def _daily(df: pd.DataFrame) -> pd.Series:
    t = pd.to_datetime(df["calc_time"].to_numpy(dtype=np.int64), unit="ms", utc=True)
    return pd.Series(df["last_funding_rate"].to_numpy(dtype=float), index=t).groupby(t.floor("D")).sum()


def run() -> None:
    trials = registry.read_trials(REGISTRY) if REGISTRY.exists() else []
    if not trials or trials[0]["study"] != f"{STUDY}.prereg":
        raise SystemExit("no pre-registration in the registry: run `prereg`, commit and push first")
    if trials[0]["config_hash"] != registry.config_hash(PREREG):
        raise SystemExit("PREREG differs from the registered line 1")
    if any(t["study"] == STUDY for t in trials):
        raise SystemExit("already run (one result line per pre-registration)")

    from research.datakit import loader

    raw = loader.load("funding", None, period="discovery")
    per_sym = {s: _daily(g) for s, g in raw.groupby("symbol")}
    caps = PREREG["leverage_caps"]

    def describe(d: pd.Series) -> dict:
        roll = d.rolling(30).sum().dropna()
        by_year = {str(y): 100 * float(v.mean()) for y, v in d.groupby(d.index.year)}
        m = 100 * float(d.mean())
        return {"days": int(d.size), "mean_pct_per_day": m, "annual_pct_simple": 365 * m,
                "share_positive_days": float((d > 0).mean()), "by_year_mean_pct_per_day": by_year,
                "worst_30d_sum_pct": 100 * float(roll.min()) if roll.size else None,
                "carry_bound_pct_per_day_on_capital": {str(L): m * L / (L + 1) for L in caps}}

    ref = {s: describe(per_sym[s]) for s in PREREG["reference_symbols"] if s in per_sym}
    eligible = {s: d for s, d in per_sym.items() if d.size >= PREREG["min_symbol_days"]}
    means = np.array([100 * d.mean() for d in eligible.values()])
    panel = pd.concat(eligible, axis=1)
    ew = panel.mean(axis=1, skipna=True)
    ew_mean = 100 * float(ew.mean())
    metrics = {
        "reference": ref,
        "cross_section": {"n_symbols": int(means.size), "n_symbols_total": len(per_sym),
                          "median_pct_per_day": float(np.median(means)),
                          "q25_pct_per_day": float(np.quantile(means, 0.25)),
                          "q75_pct_per_day": float(np.quantile(means, 0.75))},
        "equal_weight": {"days": int(ew.size), "mean_pct_per_day": ew_mean, "annual_pct_simple": 365 * ew_mean,
                         "by_year_mean_pct_per_day": {str(y): 100 * float(v.mean()) for y, v in ew.groupby(ew.index.year)},
                         "carry_bound_pct_per_day_on_capital": {str(L): ew_mean * L / (L + 1) for L in caps}},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(metrics, indent=1, sort_keys=True))
    e = registry.append_trial(STUDY, label="exploratory", config=PREREG,
                              dataset_window={"period": "discovery", "start": "2020-01-01", "end_exclusive": "2025-01-01"},
                              metrics=metrics, note="funding only; discovery window", path=REGISTRY)
    print(json.dumps(metrics, indent=1, sort_keys=True))
    print("registry:", e["entry_hash"])


if __name__ == "__main__":
    {"prereg": prereg, "run": run}[sys.argv[1]]()
