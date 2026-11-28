"""
prereg_h5.py — registry line for H5 (H1 on DAILY bars), written BEFORE the daily candles are downloaded.

    cd backend && python ../docs/research/track_b_hl_01/prereg_h5.py

Why (post hoc, declared): line 2, H3 and H4 (108 cells) found no gross t >= 3 on the 4h grid; the binding limit is
power: 471 discovery days give an MDE of an annual Sharpe of about 2.2. The 1d candleSnapshot is not truncated by
the 5000-candle limit (full history of every perp, 2023 on), so the same H1 mechanism can be tested on a discovery
window about 2.3 times longer. Same rule as H1 (post-only at C_b exp(-+k sigma_b) live during the next DAY, strict
trade-through, exit taker at the close of day fill+h), features on daily bars (sigma: EWMA half-life 30 days, seed
30; adv: median of 30 daily notionals; eligible: age >= 30 days, adv >= 200k USD; terciles), same book and costs.
Discovery = days closing before 2026-01-01 from the first day with an eligible coin. 12 cells; N = 120.
Funding before 2024-08-01 is not downloaded: the net stage is run only if a cell passes the gross test, after the
missing funding is fetched (declared now).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from research import registry  # noqa: E402

REGISTRY = HERE / "registry.jsonl"
SPEC = HERE / "specs" / "h5_daily_round1.json"


def main() -> int:
    raw = SPEC.read_bytes()
    spec = json.loads(raw)
    cfg = dict(phase=1, family="H5", post_hoc=True, spec_file="docs/research/track_b_hl_01/specs/h5_daily_round1.json",
               spec_sha256=hashlib.sha256(raw).hexdigest(), interval="1d",
               grid=dict(k=[2.5], h=[0, 2], side=[1, -1], tier=[0, 1, 2]), cells=len(spec["cells"]),
               cumulative_trials=spec["cumulative_trials"],
               tests="as line 2 (gross_real t >= 3; net only if gross_real, after fetching the missing funding)")
    e = registry.append_trial("track_b_hl_01", label="exploratory", config=cfg,
                              dataset_window={"discovery": "[first eligible day, 2026-01-01)", "interval": "1d"},
                              metrics={}, note="pre-registration of H5 (H1 on daily bars, 12 cells), post hoc",
                              path=REGISTRY)
    print(e["entry_hash"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
