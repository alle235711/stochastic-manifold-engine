"""
make_prereg_draft.py — DRAFT pre-registration of a one-shot test on data from 2026-08-01 for every candidate that
passed the validation of docs/research/TRACK_B_HL_01.md. NOT frozen, NOT run: the test is done only after a second
model's audit, in another session.

    cd backend && python ../docs/research/track_b_hl_01/make_prereg_draft.py   # writes PREREG_TEST.draft.json

Inputs: results/validation.json (one-shot validation) and the frozen spec it names. If no candidate passed, the
script writes nothing and says so.
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date
from pathlib import Path

from scipy import stats as sps

HERE = Path(__file__).resolve().parent
OUT = HERE / "PREREG_TEST.draft.json"
Z95, Z80 = sps.norm.ppf(0.95), sps.norm.ppf(0.80)


def power(mu: float, sd_hac_daily: float, T: int) -> float:
    se = sd_hac_daily / math.sqrt(T)
    return float(sps.norm.cdf(mu / se - Z95)) if se > 0 else float("nan")


def main() -> int:
    vpath = HERE / "results" / "validation.json"
    if not vpath.exists():
        print("no validation result: nothing to draft")
        return 0
    v = json.loads(vpath.read_text())
    passed = [c for c in v["cells"] if c.get("pass")]
    if not passed:
        print("no candidate passed the validation: no draft written")
        return 0
    today = date(2026, 11, 28)
    t_avail = (today - date(2026, 8, 1)).days
    drafts = []
    for c in passed:
        n = c["net"]
        sd_hac = n["se_hac"] * math.sqrt(n["T"])
        mu_planning = min(n["mean"], c.get("discovery_net_mean", n["mean"]))
        t_needed = math.ceil(((Z95 + Z80) * sd_hac / mu_planning) ** 2) if mu_planning > 0 else None
        drafts.append(dict(
            status="DRAFT - not frozen, not run; requires a second-model audit in another session",
            rule=c["spec"], cell_id=c["id"],
            costs=c["spec"].get("costs") or "study.DEFAULT_COSTS (maker 0.00015, taker 0.00045, slip 30/15/5 bp)",
            book="crypto/hlb/book.run_book K=20 gross_cap 1.0 seed 20261128, exit as in the rule",
            data="Hyperliquid 4h candles + hourly funding, 2026-08-01T00:00Z .. test date, same downloader with the "
                 "cut moved by an explicit, registered change (the only code change allowed)",
            primary_metric="mean daily unit-exposure NET return over the test window (all calendar days)",
            success="one-sided Newey-West t >= 1.645 AND mean > 0; nothing else counts as success",
            planning_effect_daily=mu_planning, sd_hac_daily=sd_hac,
            days_available_on_2026_11_28=t_avail,
            power_at_available_days=power(mu_planning, sd_hac, t_avail),
            days_for_power_0_80=t_needed,
            kelly_validation=c.get("kelly")))
    OUT.write_text(json.dumps(drafts, indent=1, sort_keys=True))
    print(f"wrote {OUT} ({len(drafts)} drafts)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
