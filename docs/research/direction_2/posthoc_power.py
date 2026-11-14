# flake8: noqa: E501
"""
POST-HOC (after V1 and its diagnosis): dispersion, concentration and power of the cell that the diagnosis singled out
(15-minute window, down move with |r| >= 4 %, class F = zOI <= -2, Z = 4, entry d = 1, exit h = 48 bars), at bar level
(one unit per distinct event-bar: a market-wide cascade counts once). Used only to size the confirmatory test of the
next session (MDE on the untouched 2025-01 -> 2026-07 window). Same events table as V1; nothing new is downloaded.

Run (from backend/): python ../docs/research/direction_2/posthoc_power.py <workdir> [--registry]
"""
import importlib.util, json, sys
from pathlib import Path
import numpy as np, pandas as pd

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("qff", HERE / "quickcheck_forced_flow.py"); q = importlib.util.module_from_spec(spec); spec.loader.exec_module(q)
ev = pd.read_parquet(Path(sys.argv[1]) / "events.parquet")
out = {"note": "POST HOC; sizing of the next confirmatory test only"}
for label, (lo, hi) in {"ge4pct": (0.04, 1.0), "2to4pct": (0.02, 0.04)}.items():
    g = ev[(ev.w == 3) & (ev.Z == 4) & (ev.r <= -lo) & (ev.r > -hi) & (ev.zoi <= -2)]
    for col in ("R_d1_h48", "R_d0_h48", "R_d1_h12"):
        bar = g.groupby("t")[col].mean().dropna()
        day = bar.groupby(bar.index.floor("D")).sum()
        n_bars, T_days = len(bar), 1096
        mu_bar, sd_bar = float(bar.mean()), float(bar.std())
        rng = np.random.default_rng(20261114)
        days = bar.index.floor("D")
        ud = np.unique(days)
        idx = {d: np.where(days == d)[0] for d in ud}
        v = bar.to_numpy()
        sums = np.array([v[idx[d]].sum() for d in ud]); cnts = np.array([len(idx[d]) for d in ud])
        boots = []
        for _ in range(2000):
            k = rng.integers(0, len(ud), len(ud)); boots.append(sums[k].sum() / cnts[k].sum())
        se = float(np.std(boots))
        top5 = day.sort_values(ascending=False).head(5)
        out[f"{label}_{col}"] = {
            "events": int(len(g)), "event_bars": n_bars, "bars_per_day": round(n_bars / T_days, 3),
            "mean_bar_pct": round(100 * mu_bar, 3), "sd_bar_pct": round(100 * sd_bar, 3), "se_cluster_day_pct": round(100 * se, 3),
            "t": round(mu_bar / se, 2), "p05_bar_pct": round(100 * float(bar.quantile(0.05)), 3), "min_bar_pct": round(100 * float(bar.min()), 3),
            "share_of_sum_top5_days": round(float(top5.sum() / bar.sum()), 3) if bar.sum() != 0 else None,
            "mean_bar_without_top5_days_pct": round(100 * float(bar[~bar.index.floor("D").isin(top5.index)].mean()), 3),
            "top5_days": [str(d.date()) for d in top5.index],
            # MDE for a confirmatory window of 577 days (2025-01-01 -> 2026-07-31) with the same bar rate and dispersion
            "mde_one_sided_5pct_power80_pct_577d": round(100 * (1.645 + 0.842) * se * np.sqrt(T_days / 577), 3),
        }
print(json.dumps(out, indent=1))
(HERE / "posthoc_power.json").write_text(json.dumps(out, indent=1))
if "--registry" in sys.argv:
    sys.path.insert(0, str(HERE.parents[2] / "backend"))
    from research.registry import append_trial
    e = append_trial(q.STUDY + ".posthoc_power", label="exploratory", metrics=out,
                     config={"post_hoc": True, "cells": ["w3 down |r|>=4% F", "w3 down 2-4% F"], "cols": ["R_d1_h48", "R_d0_h48", "R_d1_h12"]},
                     dataset_window={"start": q.START.isoformat(), "end_exclusive": q.END.isoformat()},
                     note="POST HOC sizing of the confirmatory test (bar-level dispersion, concentration, MDE)", path=q.REGISTRY)
    print(e["entry_hash"])
