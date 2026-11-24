"""
research/direction_next/rules.py — THE pre-registration of the quick checks of DIRECTION_NEXT.
================================================================================
Direction: "ex-funding capture". A perpetual pays funding at discrete instants (Binance USDⓈ-M every 1/4/8 h,
Hyperliquid every hour) only to the positions open AT that instant. A position opened just before the instant on the
side that RECEIVES the funding and closed just after it collects the whole payment |f| and bears the price move
across the instant. If the market prices the payment at the instant (the price jumps against the receiver by |f|, like
a share going ex-dividend), nothing is left; if it does not, a capacity-limited cash flow is left, which is the kind of
opportunity the user's hypothesis is about (too small per event for a professional, sized for a 1000 EUR account).

This file is written, committed and pushed BEFORE any price or funding of the event sets is read. Its sha256 goes in
line 1 of docs/research/direction_next/registry.jsonl. Nothing here performs I/O.

Quantities, for a settlement instant T with funding f (fraction paid at T, positive = longs pay shorts), s = sign(f),
B- = the 1-hour bar [T-1h, T), B+ = the 1-hour bar [T, T+1h) (open = first trade in the hour, close = last trade):

    k = |f|                                   cash received by the receiver (long if f < 0, short if f > 0)
    x = -s * ln(O(B+) / C(B-))                price move across the instant, signed for the receiver
    G = k + x                                 gross capture of "in just before T, out just after T"
    a = -s * ln(C(B-) / O(B-))                drift over the hour before T, signed for the receiver
    b = -s * ln(C(B+) / O(B+))                drift over the hour after T, signed for the receiver
    lambda = -mean(x) / mean(k)               share of the payment priced at the instant (1 = fully, 0 = not at all)

Net capture = G - c, with c a round-trip cost (two taker fees + two half-spreads) from a grid fixed here.
"""

from __future__ import annotations

from datetime import datetime, timezone

STUDY = "direction_next"
VERSION = 1


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp() * 1000)


HOUR_MS = 3_600_000
CUTOFF_ISO = "2026-08-01T00:00:00"  # holdout start (crypto/holdout_freeze.json); nothing on/after it is read
CUTOFF_MS = _ms(CUTOFF_ISO)
INSTANT_TOLERANCE_MS = 60_000  # a settlement time farther than this from an exact hour is not an event (counted)

BOOTSTRAP = {"B": 2000, "seed": 20261124, "cluster": "UTC day of T", "ci": "percentile 90 % (5 %, 95 %)"}

# ---------------------------------------------------------------- Q1: Binance USDⓈ-M, explore_v1, discovery only
Q1 = {
    "name": "QN1_binance_discovery",
    "data": "quantdesk-data/explore_v1 through research.datakit.loader, period='discovery' only (no validation access)",
    "window": {"T_from": "2020-01-01T01:00:00", "T_to_inclusive": "2024-12-31T23:00:00"},
    "universe": "every symbol of explore_v1 universe.csv (delisted included), every settlement",
    "funding_field": "last_funding_rate at calc_time (normalised to the nearest second, then to the nearest hour "
    "within 60 s; otherwise excluded and counted as off_hour)",
    "bars": "klines_perp 1h: B- open_time = T - 1h, B+ open_time = T; both must exist with count >= 1 "
    "(else excluded and counted)",
    "thresholds": [0.0010, 0.0025, 0.0050, 0.0100],  # |f| per settlement
    "sides": ["pooled", "long", "short"],  # long = receiver is long (f < 0)
    "costs": [0.0010, 0.0020, 0.0030],  # round trip, fraction of notional
    "primary": {"threshold": 0.0025, "side": "pooled", "cost": 0.0020, "statistic": "mean(G) - cost over events"},
    "cost_rationale": "Binance USDⓈ-M taker 0.05 % x 2 (crypto/fees.json, user-provided) + 0.05 % x 2 half-spread "
    "(assumed for alts in extreme-funding states; trade prices may already embed one bounce: deliberately pessimistic)",
    "secondary_reported_never_decisive": [
        "lambda, mean a, mean b per cell",
        "per year",
        "without the 5 best days",
        "per-day mean (days equally weighted)",
        "causal selector: |f_prev| >= threshold with side from sign(f_prev) and the cash flow of T "
        "(f_prev = previous settlement of the same symbol)",
        "capacity screen: quote_volume of B+ >= 100000 USDT",
        "events per day",
    ],
}

# ---------------------------------------------------------------- Q2: Hyperliquid core perps, part A only
PART_A = {"T_from": "2026-04-29T16:00:00", "T_to_inclusive": "2026-06-14T23:00:00"}
PART_B = {"T_from": "2026-06-15T00:00:00", "T_to_inclusive": "2026-07-31T23:00:00"}
PART_SPLIT_MS = _ms("2026-06-15T00:00:00")  # bars with open time >= this are part B (sealed)
HL_FETCH_FROM_MS = _ms("2026-04-29T15:00:00")  # first 1h candle the info endpoint still serves (probe, 2026-11-24)

Q2 = {
    "name": "QN2_hyperliquid_partA",
    "data": "Hyperliquid info endpoint (meta, fundingHistory, candleSnapshot 1h) for every perp listed by meta "
    "(delisted flagged included); fetched once into quantdesk-data/direction_next_hl_v1 with sha256; rows on/after "
    "2026-08-01 dropped in the parser loop and counted; part B written sealed, never read in this session",
    "window": PART_A,
    "reserved_for_confirmation": PART_B,
    "funding_field": "fundingRate (fraction per hour) at time (within 60 s of an exact hour)",
    "bars": "candleSnapshot 1h: B- t = T - 1h, B+ t = T; both must exist with n >= 1",
    "thresholds": [0.0001, 0.00025, 0.0005, 0.0010, 0.0025],  # |f| per hourly settlement
    "sides": ["pooled", "long", "short"],
    "costs": [0.0010, 0.0015, 0.0025],
    "primary": {"threshold": 0.0010, "side": "pooled", "cost": 0.0015, "statistic": "mean(G) - cost over events"},
    "cost_rationale": "Hyperliquid base-tier taker 0.045 % x 2 (to be verified on the official page) + 0.03 % x 2 "
    "half-spread (assumed)",
    "secondary_reported_never_decisive": Q1["secondary_reported_never_decisive"][:-1]
    + ["capacity screen: notional volume of B+ (v * close) >= 100000 USD", "events per day"],
}

# ---------------------------------------------------------------- Q3: capacity and the target arithmetic (HL part A)
Q3 = {
    "name": "QN3_hyperliquid_capacity",
    "events": "Q2 primary cell",
    "capital_usd": 1000.0,  # 1000 EUR treated as 1000 USD for an upper bound (declared)
    "leverage": [3, 5, 10],
    "participation_cap": 0.05,  # at most 5 % of the notional volume of B+
    "bound": "g_ub = (1/D) * sum_e min(L*W, phi*V_e) * (G_e - c) / W over the D calendar days of part A, at the "
    "MEASURED G_e (an upper bound on the arithmetic, not a forecast); fixed cost 20 EUR/month = 0.066 %/day reported "
    "next to it",
}

# ---------------------------------------------------------------- verdicts and the gate of the direction
VERDICT_RULE = {
    "PASS": "lower bound of the 90 % cluster-bootstrap CI of mean(G) - cost > 0 (primary cell)",
    "NEGATIVE": "point estimate of mean(G) - cost <= 0",
    "INDETERMINATE": "otherwise",
}
DIRECTION_GATE = (
    "The direction goes to a confirmation session only if Q1 = PASS and the Q2 primary point estimate is > 0. "
    "Otherwise it is closed at the quick check. Reserved and untouched for a confirmation: explore_v1 validation "
    "(2025-01-01 <= t < 2026-08-01, only through a frozen registry trial) and Hyperliquid part B "
    "(2026-06-15 .. 2026-07-31). No parameter of this file is changed after the data are read."
)
MULTIPLICITY = {
    "Q1_cells": len(Q1["thresholds"]) * len(Q1["sides"]) * len(Q1["costs"]),
    "Q2_cells": len(Q2["thresholds"]) * len(Q2["sides"]) * len(Q2["costs"]),
    "primary_tests": 2,
    "note": "every cell is reported; only the two primary cells decide; all of them count in K for any later use",
}

PREREG = {
    "study": STUDY,
    "version": VERSION,
    "direction": "ex-funding capture on perpetuals (minutes across the discrete funding instant), user venue "
    "Hyperliquid, existence test on Binance",
    "cutoff": CUTOFF_ISO,
    "instant_tolerance_ms": INSTANT_TOLERANCE_MS,
    "bootstrap": BOOTSTRAP,
    "Q1": Q1,
    "Q2": Q2,
    "Q3": Q3,
    "verdict_rule": VERDICT_RULE,
    "direction_gate": DIRECTION_GATE,
    "multiplicity": MULTIPLICITY,
    "looked_before_prereg": [
        "Hyperliquid metadata probe (2026-11-24): 235 perps in meta (56 flagged delisted); funding times are 2-45 ms "
        "after the hour; 1h candle open differs from the previous close in 18 of 48 BTC bars (open = first trade); "
        "earliest 1h candle served 2026-04-29 15:00 UTC; one BTC funding value of 2026-05-01 was printed by mistake "
        "(BTC is not an extreme-funding coin; declared)",
        "explore_v1 parquet schemas and universe counts (651 symbols, 26 delisted); no value read",
        "the project documents (F1 measured the 24 h price after extreme funding from the open AFTER the instant: "
        "the across-instant move x was never measured)",
    ],
}
