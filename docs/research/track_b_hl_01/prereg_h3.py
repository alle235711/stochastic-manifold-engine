"""
prereg_h3.py — registry line for family H3, written BEFORE H3 is evaluated, AFTER the gross stage of line 2 (line 3).

    cd backend && python ../docs/research/track_b_hl_01/prereg_h3.py

POST HOC, declared: H3 is designed after seeing the funding-independent gross stage of the 68 line-2 cells (no cell
reached gross t >= 3; the long side of H1 was positive in 27/27 cells, the short side negative in most; per-trade
markouts at +6 bars were positive on BOTH sides in the mid/large tiers; daily gross of the long cells correlated
0.15-0.26 with BTC and 37-57 % of it came from 5 days). The question H3 asks: is the H1 reversal still there once
the market move is removed (beta hedge) and both sides are pooled, at the holdings where the markouts were largest?
Its 24 cells are added to the trial count (N = 92 after this line); the same tests as line 2 apply (gross t >= 3,
net t >= 2 and DSR >= 0.95 with N = 92, robustness checks for any candidate).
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
SPEC = HERE / "specs" / "h3_round1.json"


def main() -> int:
    raw = SPEC.read_bytes()
    spec = json.loads(raw)
    cfg = dict(
        phase=1, family="H3", post_hoc=True, spec_file="docs/research/track_b_hl_01/specs/h3_round1.json",
        spec_sha256=hashlib.sha256(raw).hexdigest(),
        rule=("H3 = H1 on BOTH sides at once (post-only buy at C_b exp(-k sigma_b) and sell at C_b exp(+k sigma_b) on "
              "every eligible coin of the tier, live during bar b+1, strict trade-through fill, one position per coin), "
              "exit taker at the close of bar fill+h; hedge 'BTC': each fill carries a BTC perp leg of side -s and "
              "notional beta*w (beta = 180-bar rolling OLS on BTC read at the decision bar, clipped [0, 3]) opened as "
              "taker at the BTC close of the fill bar and closed at the BTC close of the exit bar (taker fee + 5 bp "
              "slip each way, BTC funding while held); the fill-bar move is unhedged"),
        grid=dict(k=[3, 4], h=[3, 6], tier=[0, 1, 2], hedge=["BTC", "none"]), cells=len(spec["cells"]),
        cumulative_trials=spec["cumulative_trials"],
        tests="as line 2 (gross_real t >= 3; net_pass t >= 2 and DSR >= 0.95 with N = cumulative_trials)",
        why=("line-2 gross stage: long side positive in 27/27 H1 cells (max gross t 2.44), short side negative; daily "
             "gross corr with BTC 0.15-0.26 (long) / -0.22..-0.26 (short); markout +6 bars positive on both sides in "
             "the mid/large tiers"),
    )
    e = registry.append_trial("track_b_hl_01", label="exploratory", config=cfg,
                              dataset_window={"discovery": "[2024-08-17, 2026-01-01)"}, metrics={},
                              note="pre-registration of H3 (24 cells), post hoc after the line-2 gross stage",
                              path=REGISTRY)
    print(e["entry_hash"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
