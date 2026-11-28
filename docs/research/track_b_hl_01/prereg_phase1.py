"""
prereg_phase1.py — Phase 1 hypotheses of docs/research/TRACK_B_HL_01.md, registered BEFORE any of them is evaluated.

    cd backend && python ../docs/research/track_b_hl_01/prereg_phase1.py     # appends line 2 (once)

State at this line: the 4h / 1d / 1h candle download is running (blind pipeline: only row counts and coverage were
printed by the downloader); the funding download has not finished; no return, price level, volume or funding value
of any coin has been looked at by the author. The engine (crypto/hlb/grid, features, trades, book, stats) was
written and run ONLY on synthetic data (a fat-tailed martingale gives a negative gross for H1: the first print
through a resting limit lands beyond it, i.e. jump overshoot = adverse selection, as it should).

Tardis free Hyperliquid days exist (first day of each month, from 2024-10-29) but the sandbox egress IP is over its
transfer quota (HTTP 429 code 277): no tick-level calibration of spreads, latency moves or beyond-level notional.
Hence the taker slippage stays at the declared defaults of line 1 and the partial-fill bias of the candle fill rule
is handled by a required robustness check (deep-through, below).
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from research import registry  # noqa: E402

REGISTRY = HERE / "registry.jsonl"
STUDY = "track_b_hl_01"

COMMON = {
    "panel": "Hyperliquid main-dex perps, 4h candles (candleSnapshot), every coin of the meta universe incl. "
             "isDelisted; discovery = bars with close T < 2026-01-01; a trade is in discovery iff its exit-bar close "
             "is < 2026-01-01",
    "features": "crypto/hlb/features.compute: sigma = EWMA of 4h log returns, half-life 30 bars, seed 30, floor 0.2%; "
                "adv = 6 x rolling median over 180 bars of v*c; eligible = age >= 30 days, adv >= 200k USD, valid "
                "close and sigma; tier = cross-sectional tercile of adv among eligible coins at the decision bar "
                "(0 small, 1 mid, 2 large)",
    "book": "crypto/hlb/book.run_book: K = 20, w = 1/20 of capital per trade, gross cap 1.0 at unit leverage, one "
            "position per coin, seeded (20261128) random admission inside a bar, fixed notional, daily = UTC day of "
            "the bar close; costs maker 0.00015, taker 0.00045, taker slip by tier small 30 bp / mid 15 bp / large "
            "5 bp (declared defaults, no tick calibration), actual hourly funding (pessimistic inside the fill bar "
            "of a maker entry)",
    "series": "daily unit-exposure net return over all calendar days of the discovery window from the first day "
              "with an eligible coin (zeros included)",
    "gross_definition": "price increments only (entry at fill price to the exit-bar close), before fees, slip and "
                        "funding",
    "tests": {
        "gross_real": "one-sided HAC t of the daily GROSS mean >= 3.0",
        "net_pass": "net HAC t >= 2.0 AND deflated Sharpe >= 0.95 with N = all trials registered so far "
                    "(var_sr = cross-trial variance of daily Sharpe over the evaluated cells)",
        "candidate_robustness_required": [
            "deep-through fill (delta = 0.5: the bar must print beyond the limit by 0.5 sigma) keeps net mean > 0 "
            "(guards against tiny-notional wicks that would only partially fill a retail order)",
            "net mean > 0 in each half of the discovery window",
            "net mean > 0 after removing the 5 best days",
        ],
        "each robustness check": "is a registered trial",
    },
}

H1 = {
    "name": "H1 deep resting maker (DRM): thin-book overshoot reversal captured by post-only limits",
    "mechanism": (
        "Hyperliquid mark and liquidation prices follow an oracle built from external spot prices, not the venue's "
        "last trade, and the books of small perps are thin (the funding impact notional is only 6000 USDC). An "
        "impatient taker or a liquidation sweep prints far through a hollow book; the print does not move the oracle, "
        "so the price returns. The depth that would absorb the sweep is capacity-limited (a few hundred USD at k "
        "sigma), too small for an institution, enough for a 1000 EUR account."
    ),
    "relation_to_closed": "not market making (one-sided conditional limits held for hours, no spread capture); "
                          "different from KQ5 (cross-sectional hourly reversal on Binance, taker, close-to-close) by "
                          "venue, execution (fill at the limit, maker fee) and universe (thin HL perps); different "
                          "from forced flow A' (Binance liquidation crashes, OI filter, taker on Kraken)",
    "rule": "crypto/hlb/trades.drm_trades: at T_b post-only buy at C_b exp(-k sigma_b) (or sell at C_b exp(+k "
            "sigma_b)), live during bar b+1; ALO rejected if O_{b+1} is through the limit; filled iff l_{b+1} <= L - "
            "tick (strict trade-through, delta = 0); exit taker at the close of bar b+1+h",
    "grid": {"k": [2, 3, 4], "h": [0, 1, 3], "side": [1, -1], "tier": [0, 1, 2]},
    "cells": 54,
    "primary_cell_declared_now": {"k": 3, "h": 1, "side": 1, "tier": 0},
    "markouts": "mk0 fill->fill-bar close, mk1, mk3, mk6 bars after the fill bar (as line 1)",
}

H1T = {
    "name": "H1-T taker control: same shock, entered at the shock-bar close as taker",
    "purpose": "decomposition: reversal signal vs the maker entry price",
    "rule": "crypto/hlb/trades.taker_reversal_trades: logret_b <= -k sigma_{b-1} (long) / >= +k sigma_{b-1} (short); "
            "entry C_b taker + slip; exit at the close of b+1+h",
    "grid": {"k": [3], "h": [1], "side": [1, -1], "tier": [0, 1, 2]},
    "cells": 6,
}

H2 = {
    "name": "H2 lead-lag: small Hyperliquid perps lag a large BTC 4h move",
    "mechanism": "slow arbitrage of thin books after a market-wide move; capacity-limited",
    "rule": "crypto/hlb/trades.leadlag_trades: z = r_BTC,b / sigma_BTC,b-1; z >= z0: long coins of the tier with "
            "residual r_i,b - beta_i,b-1 r_BTC,b < 0 (beta: 180-bar rolling OLS); z <= -z0: short residual > 0; "
            "taker entry at C_b, exit at the close of b+1+h",
    "grid": {"z0": [2, 3], "h": [0, 2], "tier": [0, 1]},
    "cells": 8,
}

CONSIDERED_NOT_TESTED = {
    "HL premium / funding convergence (perp vs oracle)": "the F1 question on another venue (carry priced) -> excluded",
    "funding at the payment instant": "closed (DIRECTION_NEXT)",
    "cross-venue gap HL vs Binance at 4h": "cross-venue convergence, closed as KQ1 / thinbook family -> excluded",
    "short new HL listings / hyperps": "E1 closed; hyperps excluded in DIRECTION_NEXT_2 row C",
    "listing / delisting announcements": "annreact / delist closed (speed channel, venue coverage)",
    "intraday (<= 1h) microstructure": "no free pre-cutoff 1h-or-finer history in discovery (1h starts 2026-05-04); "
                                       "tick data needs Tardis (quota) or S3 requester-pays (credentials)",
    "pure market making": "closed",
}


def main() -> int:
    lines = registry.read_trials(REGISTRY)
    if len(lines) != 1:
        print(f"expected exactly line 1 in the registry, found {len(lines)}", file=sys.stderr)
        return 1
    cfg = {"phase": 1, "label": "exploratory", "common": COMMON, "H1": H1, "H1T": H1T, "H2": H2,
           "trials_registered_by_this_line": 54 + 6 + 8, "cumulative_trials": 68,
           "considered_not_tested": CONSIDERED_NOT_TESTED}
    e = registry.append_trial(STUDY, label="exploratory", config=cfg,
                              dataset_window={"discovery": "[2024-08-17, 2026-01-01)", "cutoff": "2026-08-01"},
                              metrics={}, note="phase 1: hypotheses H1 (54 cells), H1-T (6), H2 (8) before evaluation",
                              path=REGISTRY)
    print(e["entry_hash"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
