"""
prereg_h5_candidates.py — registry line BEFORE the net stage of the two H5 cells that passed the gross test
(registry line 12: H1 daily, k = 2.5, long, large tier, h = 0 and h = 2; gross t 3.45 and 3.46, gross without the 5
best days t 1.53 and 1.00), and before their required robustness variant (deep-through fill, delta = 0.5).

    cd backend && python ../docs/research/track_b_hl_01/prereg_h5_candidates.py

Funding before 2024-08-01 was fetched only for the 57 coins that these four cells fill before 2024-08-31 (raw kind
funding_e, 2023-02-01 .. 2024-07-31); the net figures of these cells use actual funding for every held hour.
Decision rule (line 2, unchanged): a cell is a candidate iff net HAC t >= 2.0 AND DSR >= 0.95 with N = 122, AND its
deep-through variant has net mean > 0, AND net mean > 0 in each half of the discovery window, AND net mean > 0
without the 5 best days. The 2 deep-through variants are trials (N = 120 + 2 = 122).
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
SPEC = HERE / "specs" / "h5_candidates.json"


def main() -> int:
    raw = SPEC.read_bytes()
    spec = json.loads(raw)
    cfg = dict(phase=1, family="H5", stage="net of gross-real cells + robustness",
               spec_file="docs/research/track_b_hl_01/specs/h5_candidates.json",
               spec_sha256=hashlib.sha256(raw).hexdigest(), interval="1d", cells=len(spec["cells"]),
               cumulative_trials=spec["cumulative_trials"],
               candidate_rule=("net t >= 2.0 and DSR >= 0.95 (N=122); deep-through net mean > 0; net mean > 0 in "
                               "each half; net mean > 0 without the 5 best days"))
    e = registry.append_trial("track_b_hl_01", label="exploratory", config=cfg,
                              dataset_window={"discovery": "[2023-03-14, 2026-01-01)", "interval": "1d"},
                              metrics={}, note="pre-registration: net stage of the gross-real H5 cells + robustness",
                              path=REGISTRY)
    print(e["entry_hash"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
