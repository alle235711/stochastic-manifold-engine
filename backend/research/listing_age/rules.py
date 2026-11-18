"""
research/listing_age/rules.py — THE pre-registration of the listing-age study (explore_x2), as code.

Question. Does a dollar-neutral book that is SHORT the perpetuals listed in the last 1-90 days and LONG the liquid
established perpetuals earn a positive mean daily return NET of the funding the shorts pay and of taker costs?
(`DIRECTION_2.md` §5, row I, discarded this "by analogy with F1" without measuring it.)

Everything here is frozen by line 1 of docs/research/explore_x2/registry_explore_x2.jsonl, written and pushed BEFORE
any price or funding value of explore_v1 was read in this study. A change is an amendment line in the registry, never
an edit of this file after the fact (the config hash of line 1 pins these values).

Times are int64 ms UTC. A day d is the instant t_d = 00:00 UTC; the P&L of day d runs from the execution at t_d to
the execution at t_{d+1} = t_d + 24 h.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Dict, Tuple

DAY_MS = 86_400_000
HOUR_MS = 3_600_000


def day_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


STUDY = "explore_x2.listing_age"
REGISTRY_REL = "docs/research/explore_x2/registry_explore_x2.jsonl"  # relative to the repository root
DATASET = "explore_v1"
MANIFEST_SHA256 = "4acd0214bda3f887a75db5735c9180f807b9c2f2c920473a5f76d2e92a870c52"
UNIVERSE_SHA256 = "27c415a4fc0aca2a45edcd0c4910d92a4d7d4ecc521119de0ab7e395f23e8bb5"
PRE_EXISTING_FIRST_TS_MS = day_ms(date(2020, 1, 1))  # first_ts == dataset start => listed before 2020: never "new"


@dataclass(frozen=True)
class BookRule:
    """One book. The primary book is BookRule(); secondaries change one field each."""

    age_lo_days: float = 1.0  # short set: age_lo <= (t_d - L_i) / 1 day < age_hi
    age_hi_days: float = 90.0
    established_min_age_days: float = 180.0  # hedge set: age >= this (or listed before 2020)
    hedge: str = "top_volume"  # "top_volume" | "all_established" | "btc" | "none"
    hedge_top_n: int = 50  # by trailing quote volume over [t_d - 30 d, t_d)
    hedge_volume_days: int = 30
    n_full: int = 10  # short notional S = min(1, n_short / n_full) x NAV; each short <= NAV / n_full
    fee_per_side: float = 0.0005  # Kraken Futures taker 0.05 % (Hyperliquid 0.045 %)
    half_spread: str = "abdi_ranaldo"  # "abdi_ranaldo" | "fixed"
    half_spread_fixed: float = 0.0005  # used only when half_spread == "fixed"
    half_spread_floor: float = 0.0002
    half_spread_cap: float = 0.02
    half_spread_missing: float = 0.005  # no estimate (fewer than 12 bar pairs) => 0.5 % per side


PRIMARY = BookRule()

SECONDARY: Dict[str, BookRule] = {
    "age_1_30": BookRule(age_hi_days=30.0),
    "age_1_180": BookRule(age_hi_days=180.0, established_min_age_days=365.0),
    "age_7_90": BookRule(age_lo_days=7.0),
    "hedge_btc": BookRule(hedge="btc"),
    "hedge_all_established": BookRule(hedge="all_established"),
    "naked_short": BookRule(hedge="none"),
    "fixed_half_spread_5bp": BookRule(half_spread="fixed"),
}


@dataclass(frozen=True)
class Windows:
    """P&L days d (t_d inclusive bounds). E1 = discovery, C1 = validation (complete short set), tail = descriptive."""

    e1: Tuple[int, int] = (day_ms(date(2020, 1, 2)), day_ms(date(2024, 12, 30)))
    c1: Tuple[int, int] = (day_ms(date(2025, 1, 1)), day_ms(date(2026, 1, 31)))
    tail: Tuple[int, int] = (day_ms(date(2026, 2, 1)), day_ms(date(2026, 7, 30)))
    warmup_days: int = 45  # discovery data loaded before the C1 start for trailing windows (volume, spread)


WINDOWS = Windows()


@dataclass(frozen=True)
class Gates:
    e1_min_t: float = 2.0  # discovery: mean > 0 and Newey-West t >= 2.0, else the direction is closed (C1 not run)
    c1_min_t: float = 1.645  # validation, one shot: mean > 0 and NW t >= 1.645 (one-sided 5 %)
    mde_factor: float = 2.486  # z_0.95 + z_0.80 (one-sided)
    target_growth_per_day: float = math.log(2.0) / 365.0  # x2 per year, compound
    kelly_fraction: float = 0.5  # lambda* = clip(0.5 * mu_E1 / var_E1, lo, hi), fixed on discovery
    lambda_lo: float = 0.25
    lambda_hi: float = 3.0
    bootstrap_draws: int = 2000
    bootstrap_block_days: int = 10
    seed: int = 20261118
    best_days: int = 5
    project_gate_decisions_before: int = 20  # ANNOUNCEMENTS.md §7: "venti decisioni a cancello dell'intero programma"


GATES = Gates()


@dataclass(frozen=True)
class Conventions:
    execution: str = (
        "every trade of day d executes at the VWAP (quote_volume / volume) of the 1h perp bar opening at t_d; a symbol "
        "is tradable at t_d only if that bar exists with volume > 0"
    )
    exit_without_bar: str = (
        "a held symbol without a tradable bar at t_{d+1} is closed at the VWAP of its last bar with volume > 0 that "
        "opens in [t_d, t_{d+1}); with none, at VWAP_d (zero price return); costs charged as for any trade"
    )
    funding: str = (
        "settlements with calc_time rounded to the second in (t_d, t_{d+1}] accrue to the position held over day d: "
        "pnl = -w * rate * P(tau) / VWAP_d, P(tau) = close of the bar ending at tau (1 if missing); entry-instant "
        "settlement excluded, exit-instant included (F1 convention)"
    )
    costs: str = (
        "at t_d, sum_i |w_target - w_drift| * (fee + h_i); h_i = clip(S_AR / 2, floor, cap) from the 24 bars before "
        "t_d (crypto.f1.spread.trailing_spreads, Abdi-Ranaldo); missing estimate => half_spread_missing"
    )
    drift: str = "w_drift_i(t_{d+1}) = w_i (1 + R_i) / (1 + r_d_gross)"
    statistic: str = (
        "r_d = daily net return of the book per unit NAV (flat days included as 0); mean over the window; Newey-West "
        "SE with lag floor(4 (T/100)^(2/9)) (crypto.forcedflow.stats.newey_west_se); circular block bootstrap of the "
        "mean and of the growth mean log(1 + lambda r_d)"
    )
    benchmarks: str = (
        "cash (0) and buy-and-hold over the same days: equal-weight daily-rebalanced long of the hedge set, long BTCUSDT, "
        "and equal-weight long of the short set (the assets the book is short)"
    )


CONVENTIONS = Conventions()


def preregistration_config() -> Dict[str, Any]:
    """The config of registry line 1 (and of the later C1.start line, with frozen=True)."""
    return {
        "frozen": False,
        "study": STUDY,
        "hypothesis": (
            "H: perpetuals listed 1-90 days ago underperform liquid established perpetuals net of funding and taker "
            "costs; a dollar-neutral book short the former and long the latter has a positive mean daily return"
        ),
        "mechanism": (
            "overpricing at listing under short-sale costs (Miller 1977): attention/lottery demand and low float at "
            "listing, supply overhang (unlocks, airdrops, market-maker inventory) afterwards; the perpetual's funding "
            "is the shorting fee, so the test is NET of funding (the F1 lesson: carry can be priced)"
        ),
        "dataset": {
            "name": DATASET,
            "manifest_sha256": MANIFEST_SHA256,
            "universe_sha256": UNIVERSE_SHA256,
            "reader": "research.datakit.loader.load (only); validation needs a frozen trial of this registry",
            "listing_time": "universe.csv first_ts of the 1h perp klines; first_ts == 2020-01-01T00:00Z => pre-existing",
        },
        "primary": asdict(PRIMARY),
        "secondary": {k: asdict(v) for k, v in SECONDARY.items()},
        "windows_ms": asdict(WINDOWS),
        "gates": asdict(GATES),
        "conventions": asdict(CONVENTIONS),
        "decision_rules": {
            "E1": "discovery, primary book: mean > 0 and NW t >= 2.0; else direction closed and validation never read",
            "C1": (
                "validation 2025-01-01..2026-01-31, primary book, ONE shot: mean > 0 and NW t >= 1.645. Failed with a "
                "positive estimate and MDE = 2.486*SE above it => label 'non confermato (potenza)'. No variant either way"
            ),
            "T1": (
                "only if C1 passes: lambda* = clip(0.5 mu_E1/var_E1, 0.25, 3) fixed on discovery; target x2/year reached "
                "iff mean log(1 + lambda* r_d) on the C1 window >= ln2/365 (reported with its bootstrap CI)"
            ),
            "secondaries": "reported in both windows, never gate, never promoted to primary",
            "tail": "2026-02-01..2026-07-30 reported only (short set incomplete: explore_v1 needs >= 4320 bars)",
        },
        "power_a_priori": {
            "C1_T_days": 396,
            "one_sided_5pct_power_at_annual_SR": {"1.0": 0.27, "1.5": 0.47, "2.0": 0.67, "3.0": 0.93},
            "source": "DISCOVERY_FRONTIER.md Prop. 6.1: power = Phi(sqrt(T) SR_d - 1.645)",
        },
        "known_biases_declared_in_advance": [
            "survivorship: explore_v1 keeps only perps with >= 4320 hourly bars, i.e. it drops perps delisted within "
            "~6 months of listing (181 symbols 'lt_6_months'); conservative for H if those collapsed",
            "contamination: the analyst's training data cover part of 2025-26 (general market direction); the hedge "
            "removes the market direction, not all of it; the only clean test is forward from 2026-08-01 (not run)",
            "venue transfer: Binance prices and funding stand in for Hyperliquid / Kraken Futures execution",
            "costs: hourly VWAP + Abdi-Ranaldo half spread + 0.05 % fee approximate a taker executing over the hour",
        ],
    }
