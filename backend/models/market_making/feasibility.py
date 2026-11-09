"""
§5 — feasibility limit (C1_THEORY.md §5, DIMOSTRATO as an accounting identity + Poisson expectation).

Daily return on capital C (gross of the residual-inventory term, whose expectation is zero under the martingale
hypothesis H4 of §1, but whose variance is not):
    R = (1/C) sum_j N_j (h_j + mk_j − f),   N_j = q_j p_j notional,  h_j half-spread captured (relative),
                                            mk_j markout (relative, signed), f maker fee.
Expectation for a stationary quote at depth delta on both sides, order notional N, fill rates lambda_b, lambda_a:
    E[R] = (86400 (lambda_b + lambda_a) N / C) * c(delta),      c(delta) = delta + mu(delta) − f,
subject to the participation cap  86400 (lambda_b + lambda_a) N <= pi * V  (V = daily quote volume).
Required net capture per unit of turnover for a target r: c_req = r / (turnover / C).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

SECONDS_PER_DAY = 86400.0


def required_capture(target_daily_return: float, turnover_multiple: float) -> float:
    """Net capture per unit of turnover needed to earn `target` per day at `turnover_multiple` x capital per day."""
    if turnover_multiple <= 0:
        raise ValueError("turnover multiple must be positive")
    return target_daily_return / turnover_multiple


def turnover_needed(target_daily_return: float, capture: float) -> float:
    """Turnover (multiples of capital per day) needed for `target` at net capture `capture` (inf if capture <= 0)."""
    return float("inf") if capture <= 0 else target_daily_return / capture


def capture_table(
    targets: Sequence[float] = (0.001, 0.005, 0.01), multiples: Sequence[float] = (1, 2, 5, 10, 20, 50, 100)
) -> List[Dict[str, float]]:
    """Rows (target, turnover multiple, required capture in bps)."""
    return [
        {"target": t, "turnover_x": m, "capture_bps": required_capture(t, m) * 1e4} for t in targets for m in multiples
    ]


def expected_daily_return(
    lam_bid_per_s: float,
    lam_ask_per_s: float,
    order_notional: float,
    capital: float,
    capture: Optional[float],
    *,
    participation_cap: Optional[float] = None,
    daily_volume_quote: Optional[float] = None,
) -> Dict[str, Optional[float]]:
    """
    E[R] for constant quotes. `capture` is the net (or gross, the caller says which) capture per unit of turnover;
    None (unknown fee) propagates to None. The participation cap scales the turnover down when binding.
    """
    fills_per_day = SECONDS_PER_DAY * (lam_bid_per_s + lam_ask_per_s)
    turnover = fills_per_day * order_notional
    cap_binding = False
    if participation_cap is not None and daily_volume_quote is not None:
        limit = participation_cap * daily_volume_quote
        if turnover > limit:
            turnover, cap_binding = limit, True
    return {
        "fills_per_day": fills_per_day,
        "turnover_quote": turnover,
        "turnover_x_capital": turnover / capital,
        "participation_binding": cap_binding,
        "expected_daily_return": None if capture is None else turnover * capture / capital,
    }
