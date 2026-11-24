"""
research/fda_calendar/rules_d1.py — DRAFT of the D1 rule (run-up before FDA goal dates). NOT REGISTERED, NOT EXECUTED.
================================================================================
Written while the D0 downloads were running, before the D0 gate. The D0 gate failed (registry line 6: V1 precision
0.90 < 0.95, V2 recall 0.655 < 0.70), so this draft was NOT written to the registry: a pre-registration on a calendar
that did not pass its validation would be meaningless. It is kept as the starting point for a future D1 on a
validated calendar; whoever uses it must register it (with the sha256 of the validated events) BEFORE reading a price.

Starting point: docs/research/SCENARIOS_INFORMATION.md §7.2 (rule R_PDUFA); differences in `DIFFERENCES`.
Pure module: constants only.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

PREREG_VERSION = "fda_calendar.d1.v1"

# ----------------------------------------------------------------------------------------------- windows
EXPLORE = (date(2016, 1, 1), date(2020, 12, 31))  # entry AND exit sessions inside; T inside
CONFIRM = (date(2021, 1, 1), date(2026, 7, 31))  # entry AND exit sessions inside; T inside; no data >= 2026-08-01
MAX_EXPLORATORY_LOOKS = 10  # each look = one registry line `fda_calendar.D1.explore`, numbered; the 11th is refused
EXPLORE_ALLOWED_CHANGES = (
    "entry offset in {-30, -20, -15, -10} sessions",
    "exit offset in {-1, -2, -3} sessions",
    "minimum lead (information instant -> entry) in {0, 5} sessions",
)

# ----------------------------------------------------------------------------------------------- events
EVENTS = "D0 calendar events.jsonl, frozen by sha256 in registry line fda_calendar.D0.freeze"
SESSIONS = "NYSE sessions = the days with a daily bar of SPY in the price source (no import from agent/)"
OPERATIVE_DATE = (
    "for an event and a session d, T(d) = the last goal date of the event's history whose EDGAR acceptance instant "
    "is <= 09:00 America/New_York of d (calendar.operative_date)"
)
ENTRY = (
    "buy at the OPEN of session d_e = the 20th session before s(T), where s(T) = the first session >= T and "
    "T = T(d_e); the event is skipped if T(d_e) is undefined or if d_e is not inside the window"
)
EXIT = (
    "sell at the CLOSE of the 2nd session before s(T) (= d_e + 18 sessions); EARLY EXIT at the OPEN of the first "
    "session after the acceptance of any document of the same CIK that announces the FDA outcome (outcome.py: "
    "APPROVED or CRL) or a new goal date of the same event, if accepted before the planned exit; the gap is counted "
    "(pessimistic reading of the draft)"
)
UNIVERSE_AT_ENTRY = {
    "prior_close_min_usd": 2.0,
    "market_cap_usd": [50e6, 5e9],  # shares outstanding (latest dei:EntityCommonStockSharesOutstanding accepted
    # before d_e) x prior close
    "median_dollar_volume_20s_min_usd": 1e6,
    "security": "common stock / ADS of the CIK on a US exchange; ticker = ticker_at_time of the D0 event, mapped "
    "to the source's permanent id; unresolved mapping => event lost, counted",
}
BOOK = {
    "max_positions": 3,
    "weight": "1/3 of NAV at entry, no rebalancing; unused slots in cash at 0 %",
    "priority": "nearest T, then lowest CIK",
    "same_cik_twice": "not allowed while a position is open",
}
LIFECYCLE = {
    "delisting_during_hold": "exit at the last traded price; performance delisting (bankruptcy, exchange rule) "
    "without a later price: last close x (1 - 0.30) (Shumway 1997 correction, pessimistic)",
    "acquisition_during_hold": "cash consideration at the closing date; stock deals: acquirer's close x ratio",
    "halt_at_entry": "no open => event skipped (counted)",
    "halt_at_exit": "next available price",
    "missing_bars": "event lost, counted by reason; never filled",
}

# ----------------------------------------------------------------------------------------------- costs
COSTS = {
    "half_spread": "Abdi-Ranaldo (2017) from the 21 sessions before entry (before exit for the sale), floor 2 bp, "
    "per side",
    "commission": "IBKR Pro Tiered: max(0.35 USD, 0.0035 USD x shares), cap 1 % of value, per order",
    "sec_fee": "0.0000206 x sold value",
    "fx": "none in the event statistic (USD); the 1000 EUR portfolio pays 0.002 % per conversion (IBKR) both ways",
    "stress_grid": {"spread_multiplier": [1, 2, 3], "commission": ["tiered", "fixed 1.00 USD min"]},
}

# ----------------------------------------------------------------------------------------------- statistic
BENCHMARK = (
    "equal-weight buy-and-hold of all source securities with SIC 2834/2836 in the market-cap band at month start, "
    "rebalanced monthly; event excess = log(net event gross return) - log(benchmark gross return) over the same "
    "open-to-close holding span"
)
PRIMARY = "mean over events of the net excess (log), CONFIRM window"
INFERENCE = {
    "clusters": "entry date (events entering on the same session form one cluster); robustness: ISO week",
    "bootstrap": {"B": 10000, "seed": 20261124, "type": "cluster bootstrap of the mean"},
    "hac": "Newey-West on the daily portfolio NAV, lag floor(4 (T/100)^(2/9))",
}
GATE_D1 = (
    "C1 passes iff (1) mean net excess >= +1.0 % per event, (2) one-sided 95 % bootstrap lower bound > 0, "
    "(3) mean > 0 in 2021-2023 and in 2024-2026-07 separately, (4) mean > 0 without the 5 best events. "
    "One shot; a failure closes scenario D for this rule (no variants on the CONFIRM window)."
)
REPORT_ALWAYS = (
    "n, clusters, per year, per market-cap tercile, without the 1/3/5 best events, MDE = (z0.95 + z0.80) x SE, "
    "events lost by reason (no price, no mapping, universe filter, halt), early exits by type"
)
POWER = (
    "planning values (CONJECTURES, to be replaced by D0 counts and source coverage before freezing): sigma_e = 20 %, "
    "deff = 1.2; with n events the SE is 20 % x sqrt(1.2 / n): n = 300 -> SE 1.26 %, MDE 3.1 %; n = 550 -> SE 0.93 %, "
    "MDE 2.3 %"
)

# ----------------------------------------------------------------------------------------------- execution
PORTFOLIO = {
    "capital_eur": 1000,
    "variants": ["cash account, leverage 1", "CFD on shares, leverage up to 5:1 (ESMA retail), financing = "
                 "reference rate + 3 %/year on the notional, no short"],
    "nav": "daily, marked at close; Newey-West mean, max drawdown, compound growth per session",
    "comparators": ["liquidity (EUR overnight rate, ESTR)", "biotech index (NASDAQ Biotechnology Index, total "
                    "return if available, else price)", "benchmark of BENCHMARK"],
}

PRICE_SOURCE_REQUIREMENT = (
    "daily OHLCV of US common stocks INCLUDING delisted / acquired / bankrupt ones, split-adjusted, with delisting "
    "dates; one source for the whole study; no key-less free source verified to satisfy this "
    "(docs/research/fda_calendar/sources/price_sources.md)"
)

DIFFERENCES = (
    "draft: T known at 09:00 ET of the entry day -> same, via the point-in-time history of the D0 event",
    "draft: early exit on an outcome or a postponement -> same; outcome from outcome.py (8-K text), not from FDA",
    "draft: clusters by week -> primary clusters by entry date, week as robustness (the task asks clusters by date)",
    "draft: benchmark SIC 2834/2836 monthly rebalanced -> same, log excess over the same holding span",
    "added: exploration 2016-2020 with at most 10 registered looks and a closed list of allowed changes",
    "added: delisting / acquisition / halt treatment (pessimistic) and the price-source requirement",
)


def prereg_d1(d0_events_sha256: str, d0_freeze_entry: str) -> Dict[str, Any]:
    return {
        "frozen": True,
        "status": "draft, not registered (D0 gate failed), not executed (no price read)",
        "prereg_version": PREREG_VERSION,
        "d0_events_sha256": d0_events_sha256,
        "d0_freeze_entry": d0_freeze_entry,
        "windows": {"explore": [EXPLORE[0].isoformat(), EXPLORE[1].isoformat()],
                    "confirm": [CONFIRM[0].isoformat(), CONFIRM[1].isoformat()]},
        "max_exploratory_looks": MAX_EXPLORATORY_LOOKS,
        "explore_allowed_changes": list(EXPLORE_ALLOWED_CHANGES),
        "events": EVENTS,
        "sessions": SESSIONS,
        "operative_date": OPERATIVE_DATE,
        "entry": ENTRY,
        "exit": EXIT,
        "universe_at_entry": UNIVERSE_AT_ENTRY,
        "book": BOOK,
        "lifecycle": LIFECYCLE,
        "costs": COSTS,
        "benchmark": BENCHMARK,
        "primary": PRIMARY,
        "inference": INFERENCE,
        "gate": GATE_D1,
        "report_always": REPORT_ALWAYS,
        "power": POWER,
        "portfolio": PORTFOLIO,
        "price_source_requirement": PRICE_SOURCE_REQUIREMENT,
        "differences_from_draft": list(DIFFERENCES),
    }
