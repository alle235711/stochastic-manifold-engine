"""
execution/accounting.py
================================================================================
Pure average-cost accounting for a signed fill (no I/O, no state).

Extracted verbatim from PaperBroker._apply_fill so that other components (the
execution agent's ledger) can share it WITHOUT importing
execution.PaperBroker, whose import instantiates the module-level singleton
and opens paper_broker.db. PaperBroker re-imports it under the old name.
"""

from __future__ import annotations

from typing import Tuple


def apply_fill(qty: float, avg: float, delta: float,
               price: float) -> Tuple[float, float, float]:
    """
    Avg-cost position update for a signed fill.

    Args:
        qty   current signed position (>0 long, <0 short)
        avg   current average entry price
        delta signed fill quantity (+buy, −sell)
        price fill price
    Returns:
        (new_qty, new_avg, realized_pnl)
    """
    new_qty = qty + delta
    realized = 0.0

    opening_or_increasing = qty == 0 or (qty > 0) == (delta > 0)
    if opening_or_increasing:
        denom = abs(qty) + abs(delta)
        new_avg = (abs(qty) * avg + abs(delta) * price) / denom if denom \
            else 0.0
    else:
        # Reducing, closing, or flipping the position.
        closing = min(abs(delta), abs(qty))
        direction = 1.0 if qty > 0 else -1.0
        realized = (price - avg) * closing * direction
        if abs(delta) <= abs(qty):
            new_avg = avg  # partial/full close keeps the entry basis
        else:
            new_avg = price  # flipped through zero → new basis at fill

    if abs(new_qty) < 1e-12:
        new_qty = 0.0
        new_avg = 0.0
    return new_qty, new_avg, realized
