"""
prereg_h5_opt1.py — optimisation round 1 of H5 (registry line before its evaluation). Discovery data only.

    cd backend && python ../docs/research/track_b_hl_01/prereg_h5_opt1.py

Trigger (task rule): the two H5 cells have a statistically real gross (t 3.45 / 3.46) and a net that is not promoted
(net t 3.34 / 3.40 but DSR 0.000 with the registered cross-trial variance, 0.86 / 0.72 with 1/T; threshold 0.95).
What fails is the deflation, not the costs (fees + slip + funding = 0.7 bp/day against 15 bp/day gross), so the
levers are breadth, execution and a regime filter with a stated mechanism; venue: none (no other venue is allowed
intraday for this account; Kraken only for very low-turnover hedges) — declared, not tested.
  1. breadth: h = 0, tiers mid + large pooled;
  2. execution: h = 0, large tier, maker exit (ALO at the decision close, live next day; else taker at its close);
  3. regime: h = 0, large tier, orders posted only when the coin's trailing 24h mean funding (rows stamped before
     the decision close) is > 0 (longs pay = long crowding, the fuel of long-liquidation sweeps);
  4. holding variance: h = 2, large tier, BTC beta hedge of the two held days (as H3);
  5. regime: h = 2, large tier, funding > 0 as in 3.
5 trials; N = 127. Same promotion rule as line 13 (net t >= 2, DSR >= 0.95 with N = 127 and the registered
cross-trial variance, deep-through, halves, without the best 5 days). This is the only optimisation round planned.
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
SPEC = HERE / "specs" / "h5_opt_round1.json"


def main() -> int:
    raw = SPEC.read_bytes()
    spec = json.loads(raw)
    cfg = dict(phase=1, family="H5", stage="optimisation round 1", spec_file="docs/research/track_b_hl_01/specs/"
               "h5_opt_round1.json", spec_sha256=hashlib.sha256(raw).hexdigest(), interval="1d",
               cells=len(spec["cells"]), cumulative_trials=spec["cumulative_trials"],
               levers=["breadth", "maker exit", "funding regime", "BTC hedge"], venue="not applicable (declared)",
               candidate_rule="as registry line 13 with N = 127")
    e = registry.append_trial("track_b_hl_01", label="exploratory", config=cfg,
                              dataset_window={"discovery": "[2023-03-14, 2026-01-01)", "interval": "1d"},
                              metrics={}, note="pre-registration: H5 optimisation round 1 (5 cells)", path=REGISTRY)
    print(e["entry_hash"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
