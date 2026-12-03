"""
etf_scanner/study_rules.py — THE pre-registration of the daily ETF rebound calibration (pure constants).
================================================================================
Question (the user's, to be measured, not defended): after a sharp drop of a
liquid ETF (>= 4 % from the highest close of the last k sessions of its own
venue, or the same drop normalised by an EWMA volatility), how often does it
happen, and what are the returns of a long position opened the next session
and closed 1, 2 or 3 sessions later; how often do they exceed the experimental
threshold +0.5 %?

This file, the code that computes the numbers (venues, bars, universe, signals,
study_daily) and the catalogue are hashed (sha256) into line 1 of
docs/research/etf_rebound/registry.jsonl BEFORE any price of the study is
downloaded; the same line is pushed to quantdesk-data (etf_rebound_v1/PREREG.json)
as an external timestamp. Nothing here changes afterwards; a change is an
amendment logged in the registry before the data it touches are read, and
`study_daily` refuses to run when a hashed file differs from line 1.

Everything is causal: an event is seen at the close of session t with closes
up to t (and dividends with ex-date <= t); the volatility of the normalised
rule is known at the close of t-k; the entry is a price of session t+1.
"""

from __future__ import annotations

from datetime import date

PREREG_VERSION = 1
STUDY = "etf_rebound"

# ----------------------------------------------------------------------------------------------- holdout and windows
CUTOFF = date(2026, 8, 1)        # nothing dated on/after this is requested or kept (also crypto.holdout, min of both)
WINDOWS = {
    "price_request": ["2007-01-01", "2026-08-01"],     # [start, end) of every Yahoo daily request
    "signal_first": "2008-01-02",                      # first session t that can carry an event
    "signal_last_rule": "per venue: the last session t whose t+3 (H_MAX) is a session <= 2026-07-31",
    "in_sample": "everything before the cutoff (user instruction): no pre-cutoff period is reserved",
    "holdout": "2026-08-01 onward, never read by this study; a confirmation runs there once, with a new frozen "
               "pre-registration written after this calibration",
    "guard": "research.holdout_guard.assert_development_only with windows dev = [2007-01-01, 2026-07-31], holdout = "
             "[2026-08-01, 2099-12-31] (an explicit Windows object; the Reader's protocol file is not used); "
             "every request window and the last exit date are checked; crypto.holdout.HoldoutViolation on any "
             "parsed row dated on/after the cutoff (never caught)",
}
H_MAX = 3

# ----------------------------------------------------------------------------------------------- universe and data
UNIVERSE = {
    "catalogue": "backend/etf_scanner/data/etf_catalogue.csv (sha256 in line 1)",
    "steps": [
        "1 drop leveraged_or_inverse",
        "2 quote type: services.ticker_lookup.validate_ticker type == ETF, else the Yahoo chart metadata "
        "instrumentType (cached); Yahoo currency must match the catalogue (GBX == GBp); unverified -> dropped",
        "3 ISIN de-dup (universe.dedupe_isin): EUR listings first; most liquid by median close*volume (listing "
        "currency) over the last 250 sessions before the cutoff (volume only, no return is computed); then "
        "primary_listing, venue order, ticker",
        "4 exposure de-dup (universe.dedupe_exposure): one fund per index_key; UCITS first; then the earliest "
        "first valid raw close of the frozen panel; then ACC; then ticker",
    ],
    "populations": {
        "UCITS": "role == tradable after the four steps (PRIMARY population)",
        "US": "role == benchmark (US ETFs whose index differs from every UCITS row): reference only",
    },
    "min_history": "a listing enters the event scan from its first session with a full window (k closes) and, for "
                   "the normalised rule, >= 20 valid returns before t-k",
}
DATA = {
    "source": "Yahoo daily bars through etf_scanner.bars.MultiVenueYahooSource (agent.data.market_cache."
              "fetch_with_retry, 3 attempts), suffix kept, venue calendar of exchange_calendars 4.13.4",
    "raw": "auto_adjust=False, actions=True: raw (split-adjusted) O/H/L/C/V, cash dividends (ex-date rows), "
           "Adj Close — used for events and outcomes",
    "adjusted": "auto_adjust=True — used only for the trend split (12-month slope/R^2)",
    "normalisation": "bars.normalize_daily: venue sessions only (non-session rows dropped and counted), missing "
                     "sessions NaN (never filled), GBX -> GBP, causal 100x glitch repair, dividend unit check, "
                     "stale rows (volume 0, O=H=L=C=previous close) -> NaN, open_ok = open in [low, high]",
    "freeze": "panels written once to backend/data/etf_scanner/etf_rebound_v1/ (git-ignored) and delivered to "
              "quantdesk-data etf_rebound_v1/ with MANIFEST.json (sha256, rows, first/last date); the run reads "
              "only the frozen panels and checks the sha256 recorded in the freeze line of the registry",
    "survivorship": "the catalogue is a list of ETFs alive on 2026-12-02: delisted/merged ETFs are absent "
                    "(declared; ETFs of large issuers rarely close, but the bias favours survivors)",
}

# ----------------------------------------------------------------------------------------------- events
DEFINITIONS = {
    "pct_2": {"rule": "pct", "k": 2, "threshold": 0.04},
    "pct_3": {"rule": "pct", "k": 3, "threshold": 0.04},
    "pct_5": {"rule": "pct", "k": 5, "threshold": 0.04},
    "sig_2": {"rule": "sig", "k": 2, "z_star": 2.5},
    "sig_3": {"rule": "sig", "k": 3, "z_star": 2.5},
    "sig_5": {"rule": "sig", "k": 5, "z_star": 2.5},
}
DECLUSTER_SESSIONS = 5
TREND_SPLIT = {"window": "12m (252 sessions, adjusted closes, 90 % coverage)", "at": "t - k", "min_slope": 0.0,
               "min_r2": 0.6}
DATA_QUALITY = {
    "confirmation": "an event on listing L at session t is CONFIRMED when another listing of the same ISIN and the "
                    "same ISO currency in the frozen panel (e.g. EUNL.DE / SWDA.MI / IWDA.AS) has, at the same date "
                    "and with the same k, a dividend-corrected drawdown dd_k >= 0.5 x the event's dd_k; UNCONFIRMED "
                    "when every such sibling with an evaluable dd_k at t is below that; UNKNOWN (kept) without one. "
                    "Uses closes up to t only (no outcome).",
    "min_ratio": 0.5,
    "use": "sensitivity only: each UCITS oc cell is re-measured without the UNCONFIRMED events and printed next to "
           "it; it is not a trial, does not enter K and never selects; the share of UNCONFIRMED events per "
           "definition is reported (bad Yahoo prints of European listings would show up there)",
}
EVENTS = {
    "reference": "ref_k(t) = max over the k sessions t-k..t-1 of the venue of (C_s - cash dividends with ex-date "
                 "in (s, t]); all k closes and C_t must be valid (signals.reference_high)",
    "pct": "dd_k(t) = 1 - C_t / ref_k(t) >= 0.04",
    "sig": "z_k(t) = ln(C_t / ref_k(t)) / sqrt(k * sigma2) <= -2.5, sigma2 = EWMA of the squared dividend-"
           "inclusive daily log returns up to t-k (agent.sniper.levels.ewma_forecast, lambda 0.94, n_init 20); "
           "z_star = 2.5 is a declared choice (4 % over 3 sessions is 2.2 sigma at 1.05 % daily vol)",
    "decluster": "per (listing, definition): the first trigger is the event; the next 5 sessions cannot carry "
                 "another event of that definition",
    "seen_at": "close of session t of the listing's venue (the scanner's EOD run); nothing of t+1 is used",
}

# ----------------------------------------------------------------------------------------------- outcomes
OUTCOMES = {
    "entries": {
        "oc": "OPEN of session t+1 (market-on-open order decided after the close of t): executable",
        "lc": "LOW of session t+1: the best fill of the day, NOT executable (upper bound of a limit-buy rebound)",
    },
    "horizons": [1, 2, 3],
    "return": "R_h = (C_{t+h} + D(t+1, t+h]) / E - 1 with E the entry price, D the cash dividends with ex-date in "
              "(t+1, t+h] (a buyer at t+1 is not entitled to a dividend going ex on t+1); sessions of the "
              "listing's venue",
    "validity": "oc needs open_ok at t+1 (open in [low, high], > 0); lc needs low > 0 at t+1; both need a valid "
                "C_{t+h}; a missing or stale price makes the outcome not evaluable (counted, never substituted)",
    "threshold": 0.005,
    "exceed": "share of events with R_h >= +0.5 % (closing price)",
    "touch": "share of events with max(High_{t+1..t+h}) >= 1.005 * E (a +0.5 % take-profit touched; descriptive, "
             "Yahoo highs of European listings are not audited prints)",
    "baseline": "the same R_h on every evaluable session of the same population and window on which that "
                "definition does NOT trigger (unconditional entry); contrast = event mean - baseline mean",
    "costs_round_trip": {"base": 0.0010, "retail_1000_eur": 0.0050},
    "cost_note": "base = spread + commission on a large ticket; retail_1000_eur = ~2 EUR per side on a 1000 EUR "
                 "ticket (40 bp) + 10 bp spread. Net figures only for the executable entry (oc)",
}

# ----------------------------------------------------------------------------------------------- statistics
STATS = {
    "per_cell": ["n events", "not evaluable", "events per year (total, per listing-year)", "mean", "median", "sd",
                 "p05 p25 p75 p95 min max", "90% CI of the mean (cluster bootstrap)", "exceed share + 90% CI",
                 "touch share", "baseline mean / exceed / touch", "contrast event - baseline + 90% CI",
                 "net mean at both costs (oc)", "share of the total from the 5 best events", "per-year mean"],
    "bootstrap": {"cluster": "ISO week of the event session t (events of different ETFs in the same week are "
                             "one cluster)", "B": 4000, "seed": 20261202, "ci": 0.90,
                  "code": "research.bad_news.stats.cluster_boot_mean / cluster_boot_diff (reused unchanged)"},
    "cells": "population (UCITS, US) x definition (6) x entry (oc, lc) x horizon (1, 2, 3) = 72",
    "secondary_splits": {
        "trend": "pct_3, UCITS, oc, h = 1..3: regular 12-month uptrend at t-3 (adjusted closes, slope_ann > 0 and "
                 "R^2 >= 0.6) vs not",
        "asset": "pct_3, UCITS, oc, h = 1..3: sector ETFs vs broad equity vs other",
        "label": "descriptive, never decisive",
    },
    "trials": "every cell and split cell counts as a trial (K = 72 + 6 + 9 = 87); any positive cell is reported "
              "with the Bonferroni level 0.10 / K next to it",
}
PRIMARY = {
    "population": "UCITS", "definition": "pct_3", "entry": "oc", "h": 1,
    "statistic": "contrast (event mean - baseline mean) with its 90% CI, and the exceed share vs baseline",
}
SELECTION_RULE = (
    "Mechanical choice of the configuration proposed for the one-shot confirmation on the holdout: among the 18 "
    "executable UCITS cells (6 definitions x oc x h = 1..3) with n >= 30 events and a contrast whose lower 90% "
    "bound is > 0, the one with the highest lower 90% bound of (mean R_h - 10 bp). If no cell qualifies, no "
    "configuration is proposed and the calibration is reported as a null ('rebound = 0 +- X'). The +0.5 % "
    "exceed share never selects; it is reported."
)

# ----------------------------------------------------------------------------------------------- declared priors
PRIOR_LOOKS = [
    "QC-D1 (docs/research/SCENARIOS_PROBABILITY.md §4): S&P 500 stocks 2006-2015, z <= -3, open t+1 -> close t+5: "
    "+15.6 bp [-3.6, +35.6]; positive only with VIX >= 25 (+90 bp), mostly 2008. Seen before this study.",
    "bad_news_rebound (docs/research/BAD_NEWS_REBOUND.md): nine Select Sector SPDRs 2006-2015, beta-excess crash "
    "<= -max(3 %, 4 sigma): 13 events, +0.47 % [-1.16, +2.42] net at 5 sessions. Seen before this study.",
    "Track B governance (CLAUDE.md): 'rimbalzo dopo cattive notizie' is a closed line. This study is not a "
    "reopening: no news conditioning, diversified ETFs only, 1-3 sessions; it is labelled exploratory and is "
    "outside Track B's venues (Hyperliquid / Kraken).",
    "Before line 1 (2026-12-02): a connectivity check downloaded the last 10 daily bars (2026-11-18..12-02, "
    "after the cutoff) of SWDA.MI, SXR8.DE and SPY and printed the last two rows; metadata requests returned "
    "4-5 daily bars of the catalogue tickers for 2020-01-02..01-08 (and 2023-01-02..01-06 for ten of them). "
    "No return, drawdown or event was computed from them.",
]

PREREG = {
    "version": PREREG_VERSION,
    "study": STUDY,
    "cutoff": CUTOFF.isoformat(),
    "windows": WINDOWS,
    "h_max": H_MAX,
    "universe": UNIVERSE,
    "data": DATA,
    "definitions": DEFINITIONS,
    "decluster_sessions": DECLUSTER_SESSIONS,
    "trend_split": TREND_SPLIT,
    "data_quality": DATA_QUALITY,
    "events": EVENTS,
    "outcomes": OUTCOMES,
    "stats": STATS,
    "primary": PRIMARY,
    "selection_rule": SELECTION_RULE,
    "prior_looks": PRIOR_LOOKS,
}


# =====================================================================================================================
# Step 2 — first-passage (hitting-time) calibration of a +0.5 % take-profit after a pre-close entry.
# Study `etf_hitting_time`, its own registry docs/research/etf_hitting_time/registry.jsonl: line 1 = HT_PREREG + the
# sha256 of the code below, written and pushed BEFORE the frozen panels are read for this question. Everything above
# this banner is the etf_rebound pre-registration and is not changed (that study is closed: its code is the one of
# its registry line 1; after Step 2 its commands refuse to run on this tree because bars.py and this file changed).
# =====================================================================================================================
HT_VERSION = 1
HT_STUDY = "etf_hitting_time"

HT_QUESTION = (
    "An ETF in a regular multi-month uptrend closes >= 4 % below the highest dividend-corrected close of its last k "
    "sessions, still in the lower quarter of the day's range. Bought at that close, with a resting (GTC) limit sell at "
    "+0.5 % from the entry, how long until the limit fills (first passage), how deep is the adverse excursion before "
    "it, and how many positions are still open after H_max sessions? The same for every comparable session without "
    "the drop (baseline): a high fill rate is expected from volatility alone, so only the contrast says anything.")

HT_DATASET = {
    "name": "quantdesk-data etf_rebound_v1 (daily Yahoo panels frozen by the etf_rebound study, 63 listings, "
            "2007-01-01 <= session < 2026-08-01)",
    "manifest_sha256": "2e9ec0d36584e4e600b97888b98701e3b91b24a4a0f6e17b93b36bcd0ca4d7cc",
    "files": {
        "daily_raw.csv.gz": "1d96a27225029d59b2d8c81f2197645432dc3eb6cb3c111b9c529ad7986234b0",
        "daily_adjusted.csv.gz": "37f0ff98eee8eb941073fb2edc5dc08dee42858847a88fba988ac63f73ac8f25",
        "universe.csv": "b71c973cab88bcedfb3d956818bf50524ffc032ceeab7cb72779a50fa93c47a8",
    },
    "anchor": {"study": "etf_rebound.prereg",
               "entry_hash": "f5651a01c7d9df70d6c501aa8bfda951eebdca705d40156d77b710352a8b39b0"},
    "read": "only through study_hitting_time.load_panels: every file's sha256 is checked before it is parsed; "
            "nothing is downloaded; any row dated on/after 2026-08-01 raises crypto.holdout.HoldoutViolation",
    "universe": "the 45 listings of universe.csv (35 UCITS = role tradable, PRIMARY; 10 US benchmarks, reference); "
                "the other 18 listings of the panel are used only as same-ISIN siblings by the cross-listing check",
}

HT_WINDOWS = {
    "signal_first": "2008-01-02",
    "signal_last_rule": "per venue: the last session t0 whose t0 + 20 (H_MAX) is a session <= 2026-07-31",
    "holdout": "2026-08-01 onward: never read; nothing of it is in the frozen panels",
    "guard": "research.holdout_guard.assert_development_only with dev = [2007-01-01, 2026-07-31], holdout = "
             "[2026-08-01, 2099-12-31] (the windows of etf_rebound) on the signal window and the last exit session",
}

HT_DATA_QUALITY = {
    "guard": "etf_scanner.bars.apply_quality_guard on every raw daily frame: flat bars (O = H = L = C) and zero-volume "
             "rows of a listing that reports volume are blanked (prices NaN, never filled or replaced)",
    "cross_listing": "etf_scanner.bars.cross_listing_guard: a session whose close differs by more than 1.5 % from the "
                     "same ISIN and ISO currency listings of the panel (the sibling's close with one sibling; the "
                     "median of the group, own close included, with two or more) is blanked (both listings when "
                     "there are two)",
    "adjusted": "the adjusted closes (trend) are blanked on the same sessions as the raw ones",
    "trigger_bar": "the t0 bar must be valid after the guard (finite O/H/L/C, H > L)",
    "paths": "an invalid bar in t0+1 .. t0+H_MAX before the fill censors the path: counted, never evaluated",
    "report": "flagged rows per label, per venue and per year; censored paths per year",
}

HT_ENTRY = {
    "price": "C[t0], the close of the trigger session (daily proxy of the price seen by the pre-close scanner between "
             "T-25 and T-5 minutes; the gap between the two is not measurable on daily bars and is declared)",
    "target": "P_tp = C[t0] * (1 + delta), a resting limit from session t0 + 1 (a fill in the last minutes of t0 is "
              "ignored: conservative)",
    "fill": "etf_scanner.hitting.first_passage: gap up (valid open >= P_tp) -> fill at the open; else High >= P_tp -> "
            "fill at P_tp; sessions of the listing's venue",
    "dividends": "cash dividends with ex-date in (t0, exit] are added to the return; the limit sees raw prices",
    "mae": "min(0, min Low / C[t0] - 1) before the fill (conservative: the fill session's low counts on a touch fill, "
           "not on a gap fill); also `mae_prior` (bars strictly before the fill session)",
}

HT_TRIGGER = {
    "drop": "dd_k(t0) = 1 - C[t0] / ref_k(t0) >= 0.04, ref_k = max over t0-k..t0-1 of the dividend-corrected closes "
            "(etf_scanner.signals.drawdown_k, all k closes valid)",
    "trend": "etf_scanner.signals.is_regular_trend(signals.trend_metrics(adjusted closes up to t0-k, 252)) with its "
             "declared defaults: slope_ann > 0, R^2 >= 0.6, positive months >= 0.6, max drawdown of the window <= 0.20",
    "near_low": "(C[t0] - L[t0]) / (H[t0] - L[t0]) <= 0.25: the close is still in the lower quarter of the day's range",
    "decluster": "per (listing, definition): the first trigger is the event, the next 5 sessions cannot carry another",
}
HT_THRESHOLD = 0.04
HT_RANGE_POS_MAX = 0.25
HT_DECLUSTER = 5
HT_KS = (2, 3, 5)
HT_DELTAS = (0.005, 0.0075, 0.010)
HT_H_MAX = 20
HT_HIT_HORIZONS = (1, 3, 5, 10, 20)
HT_POLICY_HORIZONS = (5, 10, 20)
HT_SENSITIVITY = {
    "no_near_low": "k = 3, delta = 0.005, UCITS: drop + trend, without the near-low condition",
    "no_trend": "k = 3, delta = 0.005, UCITS: drop + near-low, without the trend condition",
}
HT_BASELINE = (
    "every session t of the same listings and window with a valid bar, an evaluable dd_k(t) < 0.04 and a regular "
    "trend at t-k (the trend condition of the event): the same first passage from C[t] (unconditional entry at the "
    "close of a trend day). Baselines of the sensitivity rows drop the condition the row drops.")

HT_STATS = {
    "per_cell": ["n events, censored, evaluable", "hit share within 1, 3, 5, 10, 20 sessions + 90 % CI, baseline, "
                 "contrast + 90 % CI", "days to fill: median, p90 (filled only); gap-fill share",
                 "MAE: median, p10, min (all evaluable), median of filled and of unfilled; mae_prior median",
                 "still open at H = 5, 10, 20: share, MTM mean / median / p10",
                 "policy return (take profit, else sell at Close[t0+H]) at H = 5, 10, 20: mean + 90 % CI, median, net "
                 "of 10 and 50 bp, baseline mean, contrast + 90 % CI", "per year: n, hit within 20, policy mean at 20"],
    "denominator": "evaluable paths at H_MAX (filled before any invalid bar, or fully observed for 20 sessions); "
                   "every horizon h <= 20 is read on that same set",
    "bootstrap": {"cluster": "calendar month of t0 (holding periods of up to 20 sessions overlap within a month)",
                  "B": 4000, "seed": 20261203, "ci": 0.90,
                  "code": "research.bad_news.stats.cluster_boot_mean / cluster_boot_diff (unchanged)"},
    "costs_round_trip": {"base": 0.001, "retail_1000_eur": 0.005},
    "cells": "population (UCITS, US) x k (2, 3, 5) x delta (0.5, 0.75, 1.0 %) = 18, + 2 sensitivity rows = K = 20",
}

HT_PRIMARY = {
    "population": "UCITS", "k": 3, "delta": 0.005, "h": 20,
    "statistics": "(1) hit share within 20 sessions vs baseline (contrast, 90 % CI); (2) mean policy return at H = 20 "
                  "net of the base cost (10 bp) with its 90 % CI and its contrast with the baseline",
}
HT_SELECTION_RULE = (
    "The primary configuration is proposed for a one-shot confirmation on data from 2026-08-01 on (a new frozen "
    "pre-registration) only if BOTH the lower 90 % bound of its mean policy return at H = 20 net of 10 bp is > 0 AND "
    "the lower 90 % bound of the contrast of that return with the baseline is > 0. Otherwise nothing is proposed and "
    "the result reads 'no edge of the +0.5 % take-profit beyond volatility' (null). Hit shares never select; the "
    "other 19 rows are descriptive (K = 20 reported next to them).")

HT_PRIOR_LOOKS = [
    "etf_rebound (Step 1, docs/research/ETF_REBOUND_CALIBRATION.md) on the same frozen panels: buying the open after a "
    "4 % drop has no mean edge at 1-3 sessions (UCITS pct_3 open->close(t+1) -0.09 % [-0.23, +0.04]); the share of "
    "+0.5 % touches from the next open (high of t+1..t+h) was 59.5 / 74.0 / 80.3 % at h = 1 / 2 / 3 for pct_2 UCITS "
    "against 36.1 / 56.4 / 65.6 % baseline, and the -0.5 % tail grew as much as the +0.5 % one (volatility).",
    "etf_rebound post hoc (registry line 5 of that study): degenerate Yahoo bars on European listings before 2017; "
    "re-measured on range-valid bars the primary stayed null.",
    "No first-passage from the close, no trend/near-low conditioning and no horizon beyond 3 sessions has been "
    "computed on these panels before this line.",
    "Track B governance (CLAUDE.md): 'rimbalzo dopo cattive notizie' is a closed line; this calibration conditions on "
    "no news, uses diversified ETFs only and is labelled exploratory, outside Track B's venues.",
]

HT_PREREG = {
    "version": HT_VERSION,
    "study": HT_STUDY,
    "question": HT_QUESTION,
    "cutoff": CUTOFF.isoformat(),
    "dataset": HT_DATASET,
    "windows": HT_WINDOWS,
    "data_quality": HT_DATA_QUALITY,
    "entry": HT_ENTRY,
    "trigger": HT_TRIGGER,
    "threshold": HT_THRESHOLD,
    "range_pos_max": HT_RANGE_POS_MAX,
    "decluster": HT_DECLUSTER,
    "ks": list(HT_KS),
    "primary_k": HT_PRIMARY["k"],
    "deltas": list(HT_DELTAS),
    "h_max": HT_H_MAX,
    "hit_horizons": list(HT_HIT_HORIZONS),
    "policy_horizons": list(HT_POLICY_HORIZONS),
    "sensitivity": HT_SENSITIVITY,
    "baseline": HT_BASELINE,
    "stats": HT_STATS,
    "primary": HT_PRIMARY,
    "selection_rule": HT_SELECTION_RULE,
    "prior_looks": HT_PRIOR_LOOKS,
}
