"""
prereg_h4.py — registry line for family H4, written BEFORE H4 is evaluated and BEFORE the premium data (from the
funding download, still running) has been loaded. After the H3 gross stage (line 5).

    cd backend && python ../docs/research/track_b_hl_01/prereg_h4.py

Mechanism test, declared post hoc (after the line-2 and H3 gross stages, where no cell reached gross t >= 3 and the
gross of the deep-fill reversal came from a few days): H1 states that a wick reverts because Hyperliquid's oracle
and mark prices do not follow the venue's own last trade. If so, the reversal after the fill bar should live in the
fills whose bar shows a venue-specific dislocation of the book against the oracle (fundingHistory `premium`: impact
price for 6000 USDC vs oracle, averaged over each hour), and not in fills made during a market-wide move (oracle
moving too). H4 holds a fill beyond its fill bar only in the first case. The in-block priority of cancels / ALO
(sources/hyperliquid.md §3) would allow a protective intra-bar cancel when the oracle moves; that variant needs the
oracle path inside the bar, which no free pre-cutoff source provides (Tardis derivative_ticker would): NOT tested.
16 cells; N = 108 after this line.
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
SPEC = HERE / "specs" / "h4_round1.json"


def main() -> int:
    raw = SPEC.read_bytes()
    spec = json.loads(raw)
    cfg = dict(
        phase=1, family="H4", post_hoc=True, spec_file="docs/research/track_b_hl_01/specs/h4_round1.json",
        spec_sha256=hashlib.sha256(raw).hexdigest(),
        rule=("H1 fills on both sides (post-only at C_b exp(-+k sigma_b), strict trade-through); at the fill-bar close, "
              "pm = mean of the 4 hourly `premium` rows stamped t_f+1h .. t_f+4h; a long is held h more bars iff "
              "pm <= -p0, a short iff pm >= +p0, otherwise it exits at the fill-bar close (taker); every held fill "
              "carries the BTC beta hedge of H3"),
        grid=dict(k=[3, 4], p0=[0.001, 0.003], h=[1, 3], tier=[1, 2]), cells=len(spec["cells"]),
        cumulative_trials=spec["cumulative_trials"],
        tests="as line 2 (gross_real t >= 3; net_pass t >= 2 and DSR >= 0.95 with N = cumulative_trials)",
        diagnostic_declared=("difference of the per-trade markout after the fill bar (mk3 - mk0) between dislocated "
                             "and non-dislocated fills, k = 3, both sides, tiers 1-2"),
    )
    e = registry.append_trial("track_b_hl_01", label="exploratory", config=cfg,
                              dataset_window={"discovery": "[2024-08-17, 2026-01-01)"}, metrics={},
                              note="pre-registration of H4 (16 cells), mechanism test of H1, post hoc",
                              path=REGISTRY)
    print(e["entry_hash"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
