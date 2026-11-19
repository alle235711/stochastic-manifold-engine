"""THE pre-registration of the delisting-short study (rule R_DL, gates E0, C-DL, G-DL1, G2). Pure constants, no I/O.

Source of the rule: docs/research/SCENARIOS_INFORMATION.md section 7.1 (draft of 2026-11-18/19). Every difference from
the draft is listed in `DEVIATIONS` with its reason; all of them were decided on metadata only (titles, release times,
archive file NAMES via HTTP HEAD, Kraken / Hyperliquid record TIMESTAMPS) before any price of the confirmation window
was downloaded. Written and pushed as line 1 of docs/crypto/delist/registry.jsonl before `fetch confirm`.
"""
from __future__ import annotations

# ── files ───────────────────────────────────────────────────────────────────────────────────────────────────────────
CATALOG_FILE = "docs/research/direction_3/data/binance_announcements_delisting.csv"      # catalog 161, titles + times
CATALOG_SHA256 = "f36becadf88767c5e21a08fe7fd67b637f4baadc635ec01c0a7955a8d510b96f"
EVENTS_FILE = "docs/crypto/delist/events_confirm.csv"   # built by `python -m crypto.delistreact events` (metadata only)
EVENTS_SHA256 = None                                    # pinned in the registry line 1 (config.events_sha256)
E0_EVENTS_FILE = "docs/research/direction_3/confirmation_events_metadata.csv"           # annreact's frozen DL set
E0_EVENTS_SHA256 = "a2e6fc509259351c3970cd268d261a5eb06b1fa6c12aa99b8f4757fa14619f67"
E0_REFERENCE_FILE = "docs/crypto/annreact/results/c1_events.csv"                       # annreact's per-event table
E0_REFERENCE_SHA256 = "8f7d86a6b7c875a3e5a603f2fa3e5bc3052afb42453cf6c922bc9c9876835587"
QC1_FILE = "docs/research/scenarios_information/results/qc1_delist_coverage.csv"       # Kraken / HL listed at t0
QC1_SHA256 = None                                       # pinned in the registry line 1 (config.qc1_sha256)

# ── time ────────────────────────────────────────────────────────────────────────────────────────────────────────────
DAY_MS = 86_400_000
CONFIRM_START_MS = 1_645_056_000_000        # 2022-02-17 00:00 UTC (first row of catalog 161: 2022-02-17 03:47)
CONFIRM_END_MS = 1_704_067_200_000          # 2024-01-01 00:00 UTC (exclusive)
E0_START_MS = 1_704_067_200_000             # 2024-01-01 (annreact window)
E0_END_MS = 1_785_540_600_000               # 2026-07-31 23:30 UTC (exclusive; annreact window)
HOLDOUT_DAY = "2026-08-01"                  # nothing dated on/after it is requested or read (crypto.holdout)
WINDOW_BEFORE_MS = 180_000                  # bars kept from t0 - 180 s ...
WINDOW_AFTER_MS = 3_700_000                 # ... to t0 + 3700 s (exit at 3600 s + 5 s slot); nothing beyond is stored

# ── rule R_DL (Binance spot, 1-second bars) ─────────────────────────────────────────────────────────────────────────
QUOTES = ("USDT", "BUSD", "BTC")            # first quote with a spot 1m kline file on the UTC day before t0 (HEAD)
PRIMARY = (30, 300)                         # D, X seconds after s0 = floor(t0 / 1 s)
SLOT_S = 5                                  # entry bar opens in [s0 + D, s0 + D + 5), exit bar in [s0 + X, s0 + X + 5)
DELAYS = (3, 10, 30, 60)                    # secondary (report only)
EXITS = (300, 900, 3600)                    # secondary (report only)
WORST_WINDOW = {"entry": (30, 90), "exit": (300, 360)}   # secondary W: lowest low / highest high over these windows

# ── statistics ──────────────────────────────────────────────────────────────────────────────────────────────────────
SEED = 20261119
DRAWS = 2000
MDE_FACTOR = 2.486                          # z_0.95 + z_0.80 with the one-sided 5 % test (as annreact)

GATE_CDL = {
    "mean_min": 0.010,                      # mean of the daily means >= +1.0 %
    "lower95_min": 0.003,                   # one-sided 95 % lower bound (day bootstrap) > +0.3 %
    "years": (2022, 2023),                  # mean of the daily means > 0 in each year (a year without a day fails)
    "drop_best_days": 2,                    # mean of the daily means > 0 without the 2 best days
}

E0_REFERENCE = {                            # docs/crypto/ANNOUNCEMENTS.md section 4, family DL (per-event statistic)
    "G30_300": {"n": 81, "days": 23, "mean": 0.065642550469955,
                "ci90": [0.04054402077043145, 0.08636074021235537]},
    "G3_300": {"n": 78, "days": 22, "mean": 0.09767104219484611,
               "ci90": [0.0698289102056872, 0.12212231022654682]},
    "tolerance": 1e-9,
    "per_event_tolerance": 1e-12,
}

# ── G-DL1: Kraken Futures prints ────────────────────────────────────────────────────────────────────────────────────
KRAKEN_FEE_TAKER = 0.0005                   # per side (FORCED_FLOW.md; NOT verified for the user's account)
FUNDING_PESSIMISTIC_PER_H = 0.0025          # the short pays 0.25 %/h for the holding time (no public history < 2025-11)
G1_ENTRY_S = (30, 90)                       # sell at the LOWEST taker-SELL print in [t0 + 30 s, t0 + 90 s]
G1_EXIT_S = (300, 360)                      # buy back at the HIGHEST taker-BUY print in [t0 + 300 s, t0 + 360 s]
G1_EXIT_FALLBACK_END_S = 3600               # if none: highest taker-buy in (t0+360, t0+3600]; then any side
G1_EXCLUDED_MAKER_TYPES = ("Assignment", "Unwind")   # not book prints (THINBOOK)
GATE_G1 = {
    "net_mean_min": 0.005,                  # mean of the daily net means > +0.5 %
    "share_of_spot_min": 0.5,               # >= half of the Binance G(30, 300) day-mean on the same events
    "lower90_min": 0.0,                     # one-sided 90 % lower bound (day bootstrap) > 0
}

# ── G2: portfolio ───────────────────────────────────────────────────────────────────────────────────────────────────
G2 = {"capital_usdt": 1000.0, "f_grid": (0.5, 1.0, 2.0), "f_primary": 1.0, "max_coins_per_day": 3,
      "max_leverage": 2.0, "maintenance_share_of_margin": 0.5,
      "gate": {"growth_min_per_day": 0.0010, "t_min": 1.645, "f_max": 1.0},
      "target_growth_per_day": 0.005}

DEVIATIONS = [
    "events: 12 announcement days with tickers in 2022-02-17 .. 2023-12-31, not 14: two DELIST_SPOT titles of 2022 "
    "('Multiple American-Style Daily Options', 'All American-Style Daily Options') carry no ticker",
    "quote chain USDT -> BUSD -> BTC instead of USDT only: in 2022-2023 only 15 of 42 delisted tickers had a USDT "
    "pair (HEAD on archive file names, no price); USDT-only would keep 8 of 12 days and none of 2022-03-01, "
    "2022-07-01, 2022-08-04. G is a log return in the quote; the BTC/USDT move over 270 s is noise of order 0.2 %",
    "spot 1s klines are the source; the aggTrades builder of annreact (E0b) is the fallback only if a 1s file is "
    "missing (HEAD: none is missing for the quoted pairs)",
    "event = FIRST DELIST_SPOT announcement of a ticker in the whole catalog 161 (no ticker repeats in 2022-2023)",
    "secondary cells extended (report only): entry 3/10/30/60 s x exit 300/900/3600 s, per-event mean, worst-in-window "
    "W; the draft listed entry 60 s, exit 3600 s and the per-coin mean",
    "G-DL1 events: 2024-2026 only. QC1 method on the 42 confirmation tickers (record timestamps only): 0 Kraken PF_ "
    "perpetuals (positive control PF_ETHUSD 2022-10-11: 48 candles), Hyperliquid 0 (all 500; before 2023-03 not "
    "queried, the venue had no such coins); so no 2022-2023 event can be replayed on a user venue",
    "G-DL1 prices: Kraken executions in [t0, t0 + 3600 s); the 1m-candle fallback of the draft is used only if the "
    "executions history is empty for the whole window while 1m candles show volume (history depth NOT verified)",
    "G-DL1 exit fallback added (the draft had none): no taker-buy print in [t0+300, t0+360] -> highest taker-buy in "
    "(t0+360, t0+3600], then highest print of any side in [t0+300, t0+3600]; still none -> no outcome, counted",
    "G-DL1 funding: a pessimistic constant 0.25 %/h paid by the short (Kraken public funding history starts "
    "2025-11-11); Hyperliquid prints of 2024-2026 are not retrievable from public endpoints -> not determinable",
    "power recomputed (config.power): 12 days and the day-level SD of 2024-2026 (15.5 % with the UTK day of "
    "-62.7 %, 5.6 % without it); the draft's 6.7 % was the per-event cluster SD times sqrt(days). With 15.5 % the "
    "power of condition 2 is 0.16 at a true 3.25 % and 0.40 at 6.5 %; with 5.6 % it is 0.58 and 0.99",
    "kept, not filtered: two pegged tokens (SUSD vs USDT, RENBTC vs BTC) are in the title list; they dilute the "
    "mean towards 0 and cannot create a false positive",
]

PREREG = {
    "study": "delist-short (scenario I of SCENARIOS_INFORMATION.md)",
    "question": "on Binance spot-delisting announcements of 2022-02-17 .. 2023-12-31 never priced by the project, does a "
                "short opened 30 s after publication and closed at 300 s still earn at the worst prices of the "
                "second; and how much of it survives on the Kraken Futures prints of the 2024-2026 events?",
    "source_of_rule": "docs/research/SCENARIOS_INFORMATION.md section 7.1; differences in `deviations`",
    "time": "t0 = releaseDate (ms) of the announcement; s0 = floor(t0 / 1000) * 1000",
    "events": {"catalog": CATALOG_FILE, "catalog_sha256": CATALOG_SHA256, "file": EVENTS_FILE,
               "family": "DELIST_SPOT of classify_delisting (direction_3/announcements.py, copied verbatim)",
               "tickers": "tickers_delisting (copied verbatim); event = first DELIST_SPOT announcement per ticker",
               "window": "2022-02-17 <= t0 < 2024-01-01",
               "pair": "first of <T>USDT, <T>BUSD, <T>BTC with a spot 1m kline file on the UTC day before t0 "
                       "(HEAD, file names only); none -> status no_pair, counted"},
    "bars": "spot 1s klines of data.binance.vision (labelled by their open; volume > 0), window [t0 - 180 s, "
            "t0 + 3700 s); if the 1s file is missing: 1-second bars from spot aggTrades (annreact builder, E0b)",
    "entry": "SELL at the LOW of the first bar opening in [s0 + 30, s0 + 35) s; none -> no trade (counted)",
    "exit": "BUY BACK at the HIGH of the first bar opening in [s0 + 300, s0 + 305) s; none -> no outcome (counted)",
    "outcome": "G = ln(entry_low / exit_high), gross, in the quote currency",
    "side_of_prints": "the LOW of a second is <= every taker-sell print of that second and the HIGH >= every "
                      "taker-buy print: the bar rule is at least as pessimistic as a right-side print rule",
    "primary_cell": {"D": PRIMARY[0], "X": PRIMARY[1]},
    "unit": "the announcement DAY (UTC): daily mean = equal-weight mean of the events of the day with an outcome",
    "statistic": "mean of the daily means; bootstrap of days (2000 draws, seed 20261119, numpy default_rng, "
                 "integers(0, T, (draws, T))); one-sided 95 % lower bound = 5 % quantile; SE = sd(ddof=1) of "
                 "the bootstrap means; MDE = 2.486 * SE",
    "gate_C_DL": {"one_shot": True, **{k: (list(v) if isinstance(v, tuple) else v) for k, v in GATE_CDL.items()},
                  "passes_if": "all four: mean >= +1.0 %; lower95 > +0.3 %; mean > 0 in 2022 and in 2023 (a year "
                               "with no day fails); mean > 0 without the 2 best days",
                  "if_fails": "direction closed; no variant on this window. Positive estimate with MDE > 1 % -> "
                              "label 'not confirmed (power)', still closed"},
    "secondary_report_only": {"cells": {"D": list(DELAYS), "X": list(EXITS)},
                              "per_event_mean": "per-event mean, bootstrap clustered on the day (annreact)",
                              "worst_in_window_W": WORST_WINDOW, "by_year": True, "by_quote": True},
    "always_reported": ["all cells", "mean without the best days", "by year", "MDE", "events without bar / pair"],
    "gate_E0": {"events": E0_EVENTS_FILE, "events_sha256": E0_EVENTS_SHA256, "reference_file": E0_REFERENCE_FILE,
                "reference_sha256": E0_REFERENCE_SHA256, "family": "DELIST_SPOT with spot_before (94)",
                "statistic": "annreact per-event summary (crypto.annreact.stats.summary, seed 20261116)",
                "passes_if": "the new code reproduces n, mean and ci90 of G(30,300) and G(3,300) within 1e-9 and "
                             "every per-event G and status of the reference table within 1e-12",
                "reference": E0_REFERENCE},
    "audit": "a second model audits the frozen code before C1 (time units, nothing after the decision instant, "
             "first announcement per coin, events hash, one-shot C1, side of prints); fixes are amendments "
             "written to the registry before C1.start",
    "gate_G_DL1": {"runs_only_if": "C-DL passed",
                   "events": "2024-2026 DL events with kraken == True in " + QC1_FILE + " (24 events, 16 days)",
                   "prices": "Kraken Futures public executions of PF_<T>USD in [t0, t0 + 3600 s); maker types "
                             "Assignment / Unwind excluded",
                   "entry": "SELL at the LOWEST price among taker-SELL prints in [t0 + 30 s, t0 + 90 s]; none -> no "
                            "trade (counted)",
                   "exit": "BUY BACK at the HIGHEST price among taker-BUY prints in [t0 + 300 s, t0 + 360 s]; "
                           "fallbacks in `deviations`",
                   "costs": {"taker_fee_per_side": KRAKEN_FEE_TAKER,
                             "funding_paid_by_short_per_h": FUNDING_PESSIMISTIC_PER_H},
                   "net": "ln(sell (1 - fee) / (buy (1 + fee))) - funding * hold_h",
                   "unit": "day with >= 1 Kraken outcome; same bootstrap (seed 20261119)",
                   **{k: v for k, v in GATE_G1.items()},
                   "passes_if": "net mean > +0.5 % AND >= half of the Binance G(30,300) day-mean on the same "
                                "events AND one-sided 90 % lower bound > 0",
                   "not_determinable": "no executions and no traded 1m candle in the windows of every event -> "
                                       "'not determinable from history', forward measurement designed instead",
                   "declared": "the Binance outcome of these events is known (annreact), their Kraken prices are not"},
    "gate_G2": {"runs_only_if": "C-DL passed and G-DL1 passed or was not determinable",
                "prices": "Kraken (G-DL1 events, 2024-01-01 .. 2026-07-31) or, if G-DL1 is not determinable, "
                          "Binance of the C-DL events (2022-02-17 .. 2023-12-31) with the Kraken costs",
                "book": "1000 USDT; on an announcement day notional f x NAV split equally over at most 3 coins "
                        "(alphabetical); leverage <= 2; liquidation if the worst price of the hold reaches "
                        "sell (1 + 0.5 / f) -> the position loses its margin share; cash earns 0",
                **{k: (list(v) if isinstance(v, tuple) else v) for k, v in G2.items()},
                "report": "daily NAV, compound growth per calendar day, Newey-West SE of the daily return, max "
                          "drawdown, mean without the best days, comparison with cash (0) and with +0.5 %/day"},
    "holdout": "nothing dated 2026-08-01 or later is requested or read (crypto.holdout; HoldoutViolation never "
               "caught; sentinel-row tests)",
    "deviations_from_draft": DEVIATIONS,
    "multiplicity_note": "first confirmatory test of scenario I; the 2024-2026 DL numbers were a post-hoc first look "
                         "(ANNOUNCEMENTS.md section 4); one-shot",
}

# Amendment 1 (2026-11-19, after the audit, before C1.start; no confirmation price downloaded yet).
AMENDMENT_1 = {
    "found_by": "audit by a second model on the frozen code (registry line 3)",
    "changes": [
        "5b: cmd_confirm builds and checks the whole table BEFORE writing C1.start: every pair event fetched with "
        "status ok or no_file, every result column present (confirm_precheck); otherwise it refuses without writing",
        "5c: cmd_confirm requires that the last passed E0 ran with the frozen code hashes; E0 re-run after this amendment",
        "N1: code_hashes also covers the reused modules (annreact capture/data/parsers/stats/rules, bulk, holdout, "
        "registry, forcedflow kraken/parsers_kraken/stats)",
        "N2: report-only sensitivity G_noexit_worst: an event with an entry and no exit bar is bought back at the "
        "highest HIGH of every bar from s0 + 300 s to the end of the stored window (t0 + 3700 s)",
        "N7: PREREG.gate_E0 key 'reference' (file path) renamed 'reference_file' (the registry line 1 keeps the dict)",
    ],
    "effect_on_rule": "none on the primary cell, the statistic or the gates",
}
