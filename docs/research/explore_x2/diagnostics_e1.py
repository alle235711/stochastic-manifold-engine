"""
diagnostics_e1.py — post hoc diagnostics of the failed E1 (discovery only; plan = registry line
`explore_x2.listing_age.diagnostics.plan`, written before this script ran). They explain the failure; they cannot
reopen the direction and no rule derived from them is confirmed anywhere.

    cd backend && DATAKIT_ROOT=/path/to/explore_v1 python ../docs/research/explore_x2/diagnostics_e1.py

Writes docs/research/explore_x2/results/diagnostics_e1.json and appends one registry line.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize_scalar

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "backend"))

from research import registry  # noqa: E402
from research.listing_age import rules  # noqa: E402
from research.listing_age.book import run_book  # noqa: E402
from research.listing_age.data import build_panel  # noqa: E402

REG = REPO / rules.REGISTRY_REL
OUT = HERE / "results" / "diagnostics_e1.json"


def q(x, ps=(0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)):
    return {f"q{int(p * 100):02d}": float(np.quantile(x, p)) for p in ps}


def kelly_growth(x: np.ndarray):
    """max_f mean log(1 + f x) over 0 <= f < 1 / max(-x) (no ruin); returns (f*, g*)."""
    lo = float(np.min(x))
    f_max = 0.999 / (-lo) if lo < 0 else 10.0
    res = minimize_scalar(lambda f: -np.mean(np.log1p(f * x)), bounds=(0.0, f_max), method="bounded")
    return float(res.x), float(-res.fun), f_max


def main() -> int:
    lines = registry.read_trials(REG)
    if not any(e["study"] == f"{rules.STUDY}.diagnostics.plan" for e in lines):
        raise SystemExit("plan line missing")
    lo, hi = rules.WINDOWS.e1
    panel = build_panel(lo, hi, period="discovery")
    A = panel.arrays
    t = panel.grid[:-1]
    mask = (t >= lo) & (t <= hi)
    res = run_book(A, rules.PRIMARY, panel.btc)
    with np.errstate(invalid="ignore", divide="ignore"):
        R = np.where(np.isfinite(A["vwap"]) & np.isfinite(A["exit_px"]), A["exit_px"] / A["vwap"] - 1.0, 0.0)
    f = np.where(np.isfinite(A["fund_unit"]), A["fund_unit"], 0.0)
    short = (res.weights < 0) & mask[:, None]
    x = (-R + f + res.bench_hedge[:, None])  # unit short of i + unit long of the hedge basket (no hedge funding)

    out = {}
    # D1
    xs = x[short]
    nd = res.n_short
    day_mean = np.array([x[d][short[d]].mean() if short[d].any() else np.nan for d in range(len(t))])
    terc = np.nanquantile(nd[mask & (nd > 0)], [1 / 3, 2 / 3])
    groups = {"low": (nd > 0) & (nd <= terc[0]), "mid": (nd > terc[0]) & (nd <= terc[1]), "high": nd > terc[1]}
    out["D1"] = {
        "listing_days": int(short.sum()),
        "mean_x_per_listing_day": float(xs.mean()),
        "mean_over_days_of_day_mean_x": float(np.nanmean(day_mean[mask])),
        "n_short_terciles": [float(v) for v in terc],
        "by_concurrency": {
            k: {"days": int((g & mask).sum()), "mean_n_short": float(nd[g & mask].mean()),
                "day_mean_x": float(np.nanmean(day_mean[g & mask])),
                "listing_day_mean_x": float(x[short & g[:, None]].mean())}
            for k, g in groups.items()
        },
        "by_year_listing_day_mean_x": {},
    }
    import pandas as pd

    years = pd.to_datetime(t, unit="ms", utc=True).year.to_numpy()
    for y in sorted(set(years[mask].tolist())):
        sel = short & (years == y)[:, None]
        out["D1"]["by_year_listing_day_mean_x"][str(y)] = {"listing_days": int(sel.sum()),
                                                            "mean_x": float(x[sel].mean()) if sel.any() else None}
    # D2
    age = A["age"]
    d2 = {}
    for a0, a1 in ((1, 7), (7, 30), (30, 90)):
        sel = short & (age >= a0) & (age < a1)
        fs = f[sel]
        d2[f"[{a0},{a1})"] = {"listing_days": int(sel.sum()), "mean_funding_received_by_short": float(fs.mean()),
                              "share_short_pays": float(np.mean(fs < 0)), **q(fs, (0.01, 0.5, 0.99)),
                              "mean_price_leg_short": float((-R[sel]).mean()),
                              "mean_hedge_basket_same_days": float(np.broadcast_to(res.bench_hedge[:, None], R.shape)[sel].mean())}
    out["D2"] = d2
    # D3
    per = (x * short).sum(axis=0)
    have = short.sum(axis=0) > 0
    per = per[have]
    n_list = int(per.size)
    rate = n_list / int(mask.sum())
    fstar, gstar, fmax = kelly_growth(per)
    out["D3"] = {
        "n_listings": n_list,
        "listings_per_day": rate,
        "mean": float(per.mean()), "sd": float(per.std(ddof=1)), "skew": float(((per - per.mean()) ** 3).mean() / per.std() ** 3),
        **q(per),
        "min": float(per.min()), "max": float(per.max()),
        "kelly_f_per_listing": fstar, "f_max_no_ruin": fmax,
        "growth_per_listing": gstar,
        "implied_growth_per_day_if_independent": gstar * rate,
        "mean_concurrent_positions_at_f_star": float(res.n_short[mask].mean()),
        "implied_gross_short_exposure_at_f_star": float(res.n_short[mask].mean() * fstar),
        "note": "in-sample, optimistic: assumes the listings are independent bets; they overlap (~17 at a time) and share an alt factor",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    registry.append_trial(f"{rules.STUDY}.diagnostics", label="exploratory",
                          config={"plan": "diagnostics.plan", "post_hoc": True, "frozen": False},
                          dataset_window={"period": "discovery", "days": [lo, hi]},
                          metrics={"D1_mean_x_listing_day": out["D1"]["mean_x_per_listing_day"],
                                   "D3_growth_per_day_if_independent": out["D3"]["implied_growth_per_day_if_independent"],
                                   "D3_kelly_f": fstar},
                          note="post hoc; explains E1; reopens nothing", path=REG)
    print(json.dumps(out, indent=1))
    return 0


def main_clustering() -> int:
    lines = registry.read_trials(REG)
    if not any(e["study"] == f"{rules.STUDY}.diagnostics.plan2" for e in lines):
        raise SystemExit("plan2 line missing")
    out = clustering()
    path = HERE / "results" / "diagnostics_e1_clustering.json"
    path.write_text(json.dumps(out, indent=1) + "\n")
    registry.append_trial(f"{rules.STUDY}.diagnostics2", label="exploratory",
                          config={"plan": "diagnostics.plan2", "post_hoc": True, "frozen": False},
                          dataset_window={"period": "discovery", "days": list(rules.WINDOWS.e1)},
                          metrics={"D4_t_cluster_month": out["D4"]["t_cluster_month"], "D4_design_effect": out["D4"]["design_effect"],
                                   "D5_implied_rho": out["D5"]["implied_rho"]},
                          note="post hoc; explains E1; reopens nothing", path=REG)
    print(json.dumps(out, indent=1))
    return 0


def clustering() -> dict:
    """D4/D5 (plan2): clustering of the per-listing excess and the implied within-day correlation."""
    import pandas as pd

    lo, hi = rules.WINDOWS.e1
    panel = build_panel(lo, hi, period="discovery")
    A = panel.arrays
    t = panel.grid[:-1]
    mask = (t >= lo) & (t <= hi)
    res = run_book(A, rules.PRIMARY, panel.btc)
    with np.errstate(invalid="ignore", divide="ignore"):
        R = np.where(np.isfinite(A["vwap"]) & np.isfinite(A["exit_px"]), A["exit_px"] / A["vwap"] - 1.0, 0.0)
    f = np.where(np.isfinite(A["fund_unit"]), A["fund_unit"], 0.0)
    short = (res.weights < 0) & mask[:, None]
    x = -R + f + res.bench_hedge[:, None]
    per = (x * short).sum(axis=0)
    have = short.sum(axis=0) > 0
    month = pd.to_datetime(panel.listing_ms[have], unit="ms", utc=True).strftime("%Y-%m").to_numpy()
    v = per[have]
    df = pd.DataFrame({"m": month, "x": v})
    mu = v.mean()
    g = df.groupby("m")["x"].agg(["sum", "count"])
    resid = g["sum"] - g["count"] * mu
    se_cr = float(np.sqrt((resid ** 2).sum()) / len(v))
    se_iid = float(v.std(ddof=1) / np.sqrt(len(v)))
    big = g["count"].sort_values(ascending=False).index[:5]
    v2 = df[~df["m"].isin(big)]["x"].to_numpy()
    g2 = df[~df["m"].isin(big)].groupby("m")["x"].agg(["sum", "count"])
    r2 = g2["sum"] - g2["count"] * v2.mean()
    se2 = float(np.sqrt((r2 ** 2).sum()) / len(v2))
    # D5
    dm, vw, ns = [], [], []
    for d in np.nonzero(mask)[0]:
        k = short[d]
        n = int(k.sum())
        if n >= 2:
            xx = x[d][k]
            dm.append(xx.mean())
            vw.append(xx.var(ddof=1))
            ns.append(n)
    dm, vw, ns = np.array(dm), np.array(vw), np.array(ns)
    rho = float((dm.var(ddof=1) - np.mean(vw / ns)) / np.mean(vw * (1 - 1 / ns)))
    out = {
        "D4": {"n_listings": int(len(v)), "n_month_clusters": int(len(g)), "mean": float(mu),
               "se_iid": se_iid, "t_iid": float(mu / se_iid), "se_cluster_month": se_cr, "t_cluster_month": float(mu / se_cr),
               "design_effect": float((se_cr / se_iid) ** 2),
               "largest_5_months": [[str(m), int(g.loc[m, "count"]), float(g.loc[m, "sum"] / g.loc[m, "count"])] for m in big],
               "without_5_largest_months": {"n": int(len(v2)), "mean": float(v2.mean()), "t_cluster_month": float(v2.mean() / se2)}},
        "D5": {"days": int(len(dm)), "mean_n_short": float(ns.mean()), "mean_within_day_sd_x": float(np.sqrt(vw.mean())),
               "sd_day_mean_x": float(dm.std(ddof=1)), "implied_rho": rho},
    }
    return out


if __name__ == "__main__":
    sys.exit(main_clustering() if "--clustering" in sys.argv else main())
