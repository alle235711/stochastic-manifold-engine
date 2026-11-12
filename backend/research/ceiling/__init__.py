"""
research/ceiling — the map of the growth ceiling (docs/research/CEILING_THEORY.md §5, §6).

For every asset × horizon (1 s … 1 day) × family of observations (price only, book, trade flow, funding, external
underlying, all together) the map estimates the information per period Î with an interval, the cost per unit of
turnover ĉ, the net ceiling, and a verdict against the pessimistic +1 %/day target:

    ESCLUSO            the target is impossible for ANY strategy that uses those observations at that horizon
                       (reason: information alone — model-free — or costs, under the Gaussian shape H-G)
    NON ESCLUSO        a NECESSARY condition is met (never a proof of feasibility)
    NON DETERMINABILE  insufficient data (the MDE and the information required are reported), the interval straddles
                       the threshold, the fee is unknown, or the family is not available from that source

Streaming (one pass over the events, 1-second bars, constant memory), the holdout of `crypto.holdout` (and the
frozen split of recorded data) enforced by the loaders, one line per run in the trial registry
(`research/registry.py`). Output: report.md + map.csv + meta.json.

    python -m research.ceiling map --source bulk --symbols BTCUSDT --from 2024-01-02 --to 2024-01-04
    python -m research.ceiling map --source rec  --symbols SONYUSDT --from 2026-11-16 --to 2026-11-19 --rec-split F
    python -m research.ceiling plan ...      (what would be read; nothing is downloaded)

No order, no key, public data only (tests/test_ceiling_boundaries.py).
"""

VERSION = "ceiling.map.v1"
