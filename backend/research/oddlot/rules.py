"""
research/oddlot/rules.py — THE pre-registration of quick check QO1 (pure, no I/O).
================================================================================
Direction (docs/research/DIRECTION_NEXT_2.md): US issuer tender offers for cash for common stock (EDGAR form
SC TO-I) whose offer document has the odd-lot clause of Rule 13e-4(f)(3): a holder of fewer than 100 shares who
tenders all of them is accepted before proration. A small account buys <= 99 shares a few sessions before the
scheduled expiration and tenders them at the purchase price.

QO1 asks one question on the DISCOVERY window only (initial SC TO-I filed 2016-01-01 ... 2022-12-31): does that
round trip, priced pessimistically, earn a positive net return per event? The CONFIRMATION window (initial filing
2023-01-01 ... with every date before 2026-08-01) is not listed, fetched or read by this session.

Everything that decides the verdict is a constant of this module; its sha256 goes into the registry line written
and pushed BEFORE any price of any event is requested. Parser development used EDGAR text of 2015 offers only
(window DEV); no price of any tender-offer issuer was requested before the registry line.
"""

from __future__ import annotations

from datetime import date

CUTOFF = date(2026, 8, 1)  # exclusive; nothing dated on/after this day is requested or read

WINDOWS = {
    # initial SC TO-I filing date windows (inclusive)
    "dev": (date(2015, 1, 1), date(2015, 12, 31)),  # parser development, EDGAR text only, never priced in QO1
    "discovery": (date(2016, 1, 1), date(2022, 12, 31)),  # QO1
    # "confirmation": 2023-01-01 .. (expiration + 120 days) < 2026-08-01 — NOT used in this session
}
OUTCOME_HORIZON_DAYS = 180  # amendments filed within (initial filing, initial filing + 180 d] are read
PRICE_LAST_DAY = {"dev": date(2016, 12, 31), "discovery": date(2023, 12, 29)}  # last day any price may be requested

# ----------------------------------------------------------------------------- event definition
EVENTS = {
    "source": "EDGAR full-text search (efts.sec.gov), form SC TO-I (initial filings only), phrases "
    '"odd lot" OR "odd lots", union of both queries, grouped by accession number',
    "issuer_filter": "first SIC code of the hit present and not in FUND_SICS (investment companies cannot be "
    "bought by EU retail: PRIIPs) ",
    "offer_filter": "cash offer for common/ordinary shares: the filing text contains 'offer to purchase' and one of "
    "'common stock'/'common shares'/'ordinary shares'/'class a common'; excluded if the first 6000 characters of the "
    "offer document contain 'offer to exchange' (exchange offers, split-offs, warrant exchanges)",
    "terms": "T_pess = min over the initial filing AND every amendment read of every offer price matched by the "
    "range patterns (low end) and the fixed-price patterns of terms.py; E0 = first expiration date matched in "
    "the initial filing (scheduled expiration known at commencement)",
    "ticker": "first parenthetical ticker of the EFTS display name, else the first ticker of the submissions JSON; "
    "none -> excluded, counted (no_ticker)",
    "integrity": "excluded and counted (and reported apart) if T_pess / entry price is outside [0.5, 2.0] "
    "(ticker reuse or a unit error), if the price series has no bar on the entry day, or if the entry price > "
    "CAPITAL_USD (not even one share)",
    "outcome": "amendments SC TO-I/A with the same SEC file number, filed in (filing, filing + 180 d]: COMPLETED if "
    "an amendment filed ON OR AFTER E0 matches COMPLETED_PATTERNS and is not an extension-only amendment (matches "
    "EXTENSION_PATTERNS without 'final results'/'preliminary results') — date = filing date of the first such "
    "amendment; TERMINATED if any amendment (any date) matches TERMINATED_PATTERNS and none is COMPLETED; else "
    "UNKNOWN. (Before E0, amended offer texts repeat generic phrases such as 'accepted for purchase'.)",
}
FUND_SICS = frozenset({6722, 6726})
COMPLETED_PATTERNS = (
    r"final results",
    r"accepted for (?:purchase|payment)",
    r"(?:has|have) accepted for purchase",
    r"accepted\s+[\d,]+\s+shares\s+for\s+purchase",
)
EXTENSION_PATTERNS = (
    r"extend(?:ed|s|ing)?\s+the\s+(?:expiration\s+date|tender\s+offer|offer)",
    r"(?:has|have)\s+extended",
)
RESULT_PATTERNS = (r"final results", r"preliminary results")
TERMINATED_PATTERNS = (
    r"terminat(?:ed|ing|ion of) (?:the|its|our) (?:tender |exchange )?offer",
    r"(?:the|its|our) (?:tender )?offer (?:has been|was|is) terminated",
    r"withdr[ae]wn? (?:the|its|our) (?:tender )?offer",
)

# ----------------------------------------------------------------------------- the round trip (rule R_OL)
ENTRY_SESSIONS_BEFORE_E0 = 3  # entry session D = 3 NYSE sessions before the scheduled expiration E0
# (E0 itself if a session, else the previous session, is the anchor). Brokers close instructions 1-2 sessions
# before the expiration: 3 is a feasible, slightly early choice. Extensions announced later only lengthen holding.
ENTRY_PRICE = "HIGH of session D, un-adjusted for later splits (pessimistic: the worst print of the day)"
EXIT = {
    "completed": "cash T_pess per share, paid PAYMENT_SESSIONS_AFTER_COMPLETION sessions after the filing date of "
    "the first COMPLETED amendment (Rule 13e-4(f)(5): prompt payment). Odd-lot holders tendering at the purchase "
    "price receive the final purchase price >= the low end of the range; no proration by Rule 13e-4(f)(3)",
    "terminated": "LOW of the first session after the filing date of the first TERMINATED amendment",
    "unknown": "excluded from the primary statistic, counted; sensitivity S_UNK: exit at the LOW of the session "
    "2 sessions after E0",
}
PAYMENT_SESSIONS_AFTER_COMPLETION = 3
SHARES_MAX = 99  # odd lot: fewer than 100 shares, all tendered
CAPITAL_USD = 1080.0  # 1000 EUR at 1.08 (fixed; FX risk not modelled)
SHARES_RULE = "shares = min(99, floor(CAPITAL_USD / entry)); notional = shares * entry"

COSTS = {
    # fixed USD per event (buy commission + voluntary corporate-action fee + misc), proportional on notional
    "primary": {"fixed_usd": 10.0, "prop": 0.0020,
                "why": "Fineco-like: US order commission + unknown corporate-action fee + FX 2 x 0.10 % (NON VERIFICATO)"},
    "ibkr_like": {"fixed_usd": 2.0, "prop": 0.0005, "why": "IBKR-like minimum commission, no CA fee (NON VERIFICATO)"},
    "gross": {"fixed_usd": 0.0, "prop": 0.0, "why": "existence, not executability"},
}
WITHHOLDING_NOTE = (
    "US withholding on tender proceeds paid to non-US holders (Section 302 dividend test) is NOT a cost in QO1: it is "
    "a cash-flow/administrative question (refund via a US return) treated by arithmetic in the report"
)

# ----------------------------------------------------------------------------- statistics and gate
STATS = {
    "unit": "event (equal weight)",
    "bootstrap": "clustered by calendar month of the entry session, 5000 draws, seed 20261124",
    "ci": "two-sided 90 %; one-sided 95 % lower bound = 5 % quantile",
    "secondary_reported_never_decisive": [
        "gross and ibkr_like costs",
        "per year; Dutch auction vs fixed price; completed vs terminated",
        "without the 3 best events; median; share > 0",
        "S_UNK (unknown outcomes as terminations)",
        "integrity-excluded events shown apart",
        "market-adjusted: minus the SPY close-to-close return over [D, exit] (SPY from the same source)",
        "book simulation: 1080 USD, positions taken in entry order while cash allows, growth in %/calendar day over "
        "the window, versus +0.5 %/day",
    ],
}
GATE = {
    "name": "QO1",
    "min_events_with_outcome": 30,
    "max_excluded_share": 0.40,  # (no_terms + no_ticker + no_price + unknown) / eligible offers
    "conditions_all_required": [
        "mean net R (primary costs) >= +0.50 % per event",
        "one-sided 95 % lower bound of the mean > 0",
        "mean > 0 without the 3 best events",
        "median net R > 0",
    ],
    "verdicts": {
        "PASS": "direction kept: the next session runs the one-shot confirmation on the confirmation window",
        "FAIL": "direction closed at the quick check",
        "INDETERMINATE": "too few events with an outcome, or too many exclusions: no decision, direction not chosen",
    },
}
PRIORS = {
    "note": "judgements written before any price, registered with this line (not measurements)",
    "P_QO1_pass": 0.40,
    "P_confirmation_pass_given_QO1_pass": 0.60,
    "P_confirmation_pass": 0.25,
    "P_reach_0.5pct_per_day_net": 0.01,
    "why_target_unlikely": "with ~30-40 eligible offers a year and the whole 1000 EUR in each, +0.5 %/day "
    "(ln 1.005 x 365 = 1.82 a year) needs ~5 % net per event on average; plausible odd-lot spreads are 1-3 %",
}
SEED = 20261124
N_BOOT = 5000


def prereg() -> dict:
    """The full pre-registration as one JSON-able mapping (goes into the registry line)."""
    return {
        "study": "direction_next2_QO1_oddlot",
        "cutoff_exclusive": CUTOFF.isoformat(),
        "windows": {k: [a.isoformat(), b.isoformat()] for k, (a, b) in WINDOWS.items()},
        "outcome_horizon_days": OUTCOME_HORIZON_DAYS,
        "price_last_day": {k: v.isoformat() for k, v in PRICE_LAST_DAY.items()},
        "events": EVENTS,
        "fund_sics": sorted(FUND_SICS),
        "completed_patterns": list(COMPLETED_PATTERNS),
        "terminated_patterns": list(TERMINATED_PATTERNS),
        "extension_patterns": list(EXTENSION_PATTERNS),
        "result_patterns": list(RESULT_PATTERNS),
        "entry_sessions_before_E0": ENTRY_SESSIONS_BEFORE_E0,
        "entry_price": ENTRY_PRICE,
        "exit": EXIT,
        "payment_sessions_after_completion": PAYMENT_SESSIONS_AFTER_COMPLETION,
        "shares_max": SHARES_MAX,
        "capital_usd": CAPITAL_USD,
        "shares_rule": SHARES_RULE,
        "costs": COSTS,
        "withholding_note": WITHHOLDING_NOTE,
        "stats": STATS,
        "gate": GATE,
        "priors": PRIORS,
        "seed": SEED,
        "n_boot": N_BOOT,
        "price_source": "Yahoo Finance chart API v8 (query1.finance.yahoo.com), interval 1d, period2 <= "
        "PRICE_LAST_DAY; splits from a second request (interval 1mo, events=split, period2 = 2026-07-31) used only "
        "to un-adjust; every bar dated >= CUTOFF is dropped in the parser loop",
    }
