"""
prereg_phase0.py — Phase 0 of docs/research/TRACK_B_HL_01.md, written BEFORE any market data is downloaded or loaded.

    cd backend && python ../docs/research/track_b_hl_01/prereg_phase0.py     # appends line 1 (once)

Registry: docs/research/track_b_hl_01/registry.jsonl, format and tool backend/research/registry.py (hash chain).
Why a new file: the most recent registry in the repo is docs/research/x2_2027/registry.jsonl, which belongs to the
2027 forward protocol (Track A as read from the task: "do not touch its code, protocol or registry"); every study of
the project keeps its own chain with the same tool, and this one does the same.

Before this line only METADATA was touched: Hyperliquid `meta` (current universe, 235 perps, 56 flagged isDelisted;
szDecimals, maxLeverage, marginTables) and three row-count/first-last-timestamp probes (BTC candleSnapshot 4h / 1h /
15m and one fundingHistory page) to measure the depth of the free API. No price, return, volume or funding value was
read or printed.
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
CUTOFF = "2026-08-01T00:00:00Z"

PHASE0 = {
    "phase": 0,
    "question": (
        "Which exploitable inefficiency exists on Hyperliquid for a 1000 EUR account, using the absence of capacity "
        "limits at retail size, net of the real costs of that account, compatible with Track B (x2/year with "
        "fractional Kelly and controlled drawdown)? 'No inefficiency found' with the evidence is a valid outcome."
    ),
    "cutoff": {
        "rule": "no market data with timestamp >= 2026-08-01T00:00:00Z is downloaded, read or used",
        "at_source": "every candleSnapshot / fundingHistory request carries endTime = 1785542400000 - 1 ms; "
                     "Tardis/other daily files only for dates <= 2026-07-31",
        "at_parse": "rows with t >= cutoff dropped inside the parser and counted",
        "at_load": "loader asserts max(ts) < cutoff and raises crypto.holdout.HoldoutViolation (never caught)",
        "test": "backend/tests/test_hlb_cutoff.py (offline)",
        "current_data": "forbidden for calibration; allowed: fee table, instrument metadata (tick, lot, max leverage, "
                        "margin tables), documentation",
    },
    "source_inventory_known_before_data": {
        "hl_info_candleSnapshot": {
            "depth_measured_2026-11-28": {"4h": "2024-08-17T08:00 .. 2026-07-31T20:00 (4282 bars BTC)",
                                           "1h": "2026-05-04T05:00 .. 2026-07-31T23:00 (2131 bars)",
                                           "15m_and_finer": "nothing before the cutoff (only the last 5000 candles)",
                                           "1d": "full history (5000 days > life of the venue)"},
            "fields": "t, T, o, h, l, c, v (base volume), n (number of trades), s, i",
            "cost": "free, no key; REST weight 20, 1200 weight/min per IP",
            "licence": "public API; Terms of Use not readable (JS shell), NON VERIFICATO",
        },
        "hl_info_fundingHistory": {"depth": "full history, hourly; fields coin, fundingRate, premium, time",
                                    "page": "500 rows per response (measured)", "cost": "free, no key"},
        "hl_info_meta": "current universe incl. delisted (isDelisted), szDecimals, maxLeverage, marginTables: CURRENT "
                        "metadata -> survivorship and leverage-history bias declared (max leverage changes over time; "
                        "perps removed from the main dex universe, if any, are invisible)",
        "hl_s3_hyperliquid_archive": "L2 book snapshots (market_data) and asset_ctxs; REQUESTER PAYS (AWS credentials "
                                     "needed) -> not used without the user's go-ahead; cost estimate in sources/",
        "hl_s3_hl_mainnet_node_data": "node_fills / node_trades / explorer_blocks; requester pays -> as above",
        "tardis_dev": "Hyperliquid tick data; first day of each month free without key (to be verified in sources/); "
                      "other days paid (to be priced in sources/)",
        "binance_data_vision": "free; not an execution venue for this account (EEA); only as an external reference if "
                               "a hypothesis needs it (declared then)",
        "quantdesk_data_direction_next_hl_v1": "NOT used: its partB is sealed for another study's confirmation",
    },
    "split": {
        "discovery": "[first available bar, 2026-01-01T00:00Z)",
        "validation": "[2026-01-01T00:00Z, 2026-08-01T00:00Z) — the final 7 months in time, read ONCE, only for "
                      "candidates frozen in discovery (registry line written before the read)",
        "note": "1h candles exist only from 2026-05-04, i.e. inside validation: no 1h-based hypothesis can be "
                "discovered; the 4h grid (from 2024-08-17) and the 1d grid are the discovery resolutions",
    },
    "cost_model": {
        "account": "new account, 1000 EUR (~1150 USDC), 14-day volume ~ 0 -> fee tier 0",
        "fees_perp_tier0": {"maker": 0.00015, "taker": 0.00045,
                             "status": "VERIFICATO 2026-11-24 (docs/research/direction_next/sources/venues_funding.md); "
                                       "re-verified today in sources/ before any evaluation (amendment if different)"},
        "fee_sensitivities_labelled": "staking / referral discounts as labelled sensitivity only; stress x1.5",
        "taker_price": "decision price (bar close) moved against us by slip_tier = half-spread + latency move; "
                       "calibrated on pre-cutoff DISCOVERY tick days if a free tick source exists, else declared "
                       "defaults large 5 bp / mid 15 bp / small 30 bp, sensitivity x0.5 and x2",
        "funding": "actual hourly HL funding on every held hour: long pays size*price*rate (price = hourly close as "
                   "proxy of the oracle, declared)",
        "margin": "isolated per position; leverage <= min(policy, maxLeverage from current meta); maintenance margin = "
                  "1/(2*maxLeverage) of notional (to be re-verified in sources/); liquidation simulated when the bar "
                  "extreme against the position crosses the liquidation price (last-trade extreme, pessimistic vs "
                  "mark price); the whole isolated margin is lost",
        "lots": "min order 10 USD; size rounded down to szDecimals; prices to 5 significant figures and "
                "6 - szDecimals decimals, buy limits rounded down, sell limits up",
        "latency_scenarios": {"home_italy": "decision -> order on book 500 ms (to be measured against docs on the "
                                            "API/validator location)", "vps_near_api": "100 ms"},
    },
    "fill_rule": {
        "maker": "post-only (ALO) limit placed at the bar open t0 (+ latency); filled iff the bar prints STRICTLY "
                 "through the limit by at least one tick (buy: low <= L - tick; sell: high >= U + tick); never on "
                 "touch. Under price-time priority a print through L requires every resting bid >= L to be consumed, "
                 "so the fill is complete whatever the queue position (back of the queue declared); ALO rejected "
                 "(no fill) if the bar open is already through the limit",
        "latency_bias": "a through-print inside [t0, t0 + latency) would not fill us; with 4h bars this is measured on "
                        "tick days if available, otherwise declared as an optimistic bias",
        "fill_price": "the limit, maker fee",
        "block_ordering": "HL in-block ordering of cancels / post-only vs GTC/IOC to be verified in sources/ and used "
                          "for any intra-bar cancel logic (none in the 4h designs)",
        "markouts": "signed log(P/L) from the fill at horizons: fill-bar close, +1, +3, +6 bars (4h grid), declared "
                    "now",
        "taker": "at the decision instant: bar close moved by slip_tier, taker fee",
    },
    "statistics": {
        "unit": "daily (UTC) net return of a unit-exposure portfolio (marks at 4h bar closes)",
        "hac": "Newey-West, lag floor(4 (T/100)^(2/9))",
        "bootstrap": "circular block bootstrap, block 10 days, seed 20261128, 10000 replications",
        "gross_real": "one-sided HAC t of the GROSS daily mean >= 3.0 (fixed now)",
        "net_pass_discovery": "net HAC t >= 2.0 AND deflated Sharpe (Bailey-Lopez de Prado 2014) >= 0.95 with N = "
                              "number of trials of this study at that point; project-wide N reported too",
        "eroded_by_costs": "gross real and net not -> optimisation loop on maker execution, venue, regime filter, "
                           "DISCOVERY only, each round a registered trial",
        "validation": "one shot per frozen candidate; success = net one-sided HAC t >= 1.645 on the validation mean",
        "mde": "(z_0.95 + z_0.80) * SE_HAC",
        "kelly": "f* = mu/sigma^2 of the daily net series; f in {0.25, 0.5} f*; 365-day block-bootstrap paths with "
                 "margin and liquidation; P(x2 in 12 months), median log growth, max drawdown; with the point "
                 "Sharpe and with the lower 95% CI bound",
    },
    "trial_counting": "every hypothesis and every variant (regime filters, execution modes) gets a registry line "
                      "BEFORE it is evaluated; abandoned-after-first-look variants count",
    "scope": {
        "closed_directions": "the 'Governance della ricerca: due binari' section named in the task is NOT in "
                             "CLAUDE.md on main (d5b90c4) nor on any branch; closed directions are taken from "
                             "CLAUDE.md and the closure tables of DIRECTION_NEXT_2.md §1 and later reports (X2_2027, "
                             "BAD_NEWS_REBOUND); the two 'reopenable' directions could not be identified, so none is "
                             "used as such",
        "track_a": "taken to be the X2_2027 forward protocol; not touched",
        "no_orders": "public data only, no keys, no account endpoint",
    },
}


def main() -> int:
    if REGISTRY.exists() and REGISTRY.read_text().strip():
        print("registry already has lines; phase 0 is written once", file=sys.stderr)
        return 1
    e = registry.append_trial(STUDY, label="exploratory", config=PHASE0,
                              dataset_window={"cutoff": CUTOFF, "data_read": "none (metadata only)"},
                              metrics={}, note="phase 0: inventory, split, cost model, fill rule (before any data)",
                              path=REGISTRY)
    print(e["entry_hash"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
