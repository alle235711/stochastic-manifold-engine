"""
diagnostic_listing_weighted.py — D6 (plan = registry line explore_x2.listing_age.diagnostics.plan3): one post hoc look
at a listing-weighted book on discovery. Not confirmed anywhere; reopens nothing.

    cd backend && DATAKIT_ROOT=/path/to/explore_v1 python ../docs/research/explore_x2/diagnostic_listing_weighted.py
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "backend"))

from research import registry  # noqa: E402
from research.listing_age import rules  # noqa: E402
from research.listing_age.book import run_book  # noqa: E402
from research.listing_age.data import build_panel  # noqa: E402
from research.listing_age.stats import summarize  # noqa: E402

REG = REPO / rules.REGISTRY_REL


def main() -> int:
    if not any(e["study"] == f"{rules.STUDY}.diagnostics.plan3" for e in registry.read_trials(REG)):
        raise SystemExit("plan3 line missing")
    lo, hi = rules.WINDOWS.e1
    panel = build_panel(lo, hi, period="discovery")
    t = panel.grid[:-1]
    mask = (t >= lo) & (t <= hi)
    rule = dataclasses.replace(rules.PRIMARY, n_full=1000)
    res = run_book(panel.arrays, rule, panel.btc)
    r = res.r_net[mask] * 50.0  # each short = NAV/20, no cap
    s = summarize(r, lambdas=(0.5, 1.0))
    expo = res.n_short[mask] / 20.0
    out = {"net": s, "legs_mean_per_day": {k: float(v[mask].mean() * 50) for k, v in res.legs.items()},
           "short_notional_mean": float(expo.mean()), "short_notional_max": float(expo.max()),
           "kelly_lambda_full": float(s["mean"] / s["sd"] ** 2)}
    (HERE / "results" / "diagnostic_listing_weighted.json").write_text(json.dumps(out, indent=1) + "\n")
    registry.append_trial(f"{rules.STUDY}.diagnostics3", label="exploratory",
                          config={"plan": "diagnostics.plan3", "post_hoc": True, "frozen": False},
                          dataset_window={"period": "discovery", "days": [lo, hi]},
                          metrics={k: s[k] for k in ("T", "mean", "t_nw", "sharpe_annual", "max_drawdown_lambda1")},
                          note="post hoc listing-weighted look; not confirmed; reopens nothing", path=REG)
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
