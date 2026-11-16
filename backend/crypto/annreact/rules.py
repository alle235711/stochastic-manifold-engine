"""THE pre-registration of the announcement-reaction confirmation (C1). Pure constants; nothing here does I/O.

Source of the rule: docs/research/DIRECTION_3.md section 6 (rule R_ann, windows, gates), frozen on 2026-11-16 before
any price of the confirmation window was downloaded. No parameter is new. What this session drops for lack of time
(80 minutes before the hard deadline) is listed in `DEVIATIONS`: every dropped item is a report-only item or a later
phase; nothing that decides C1 is changed.
"""
from __future__ import annotations

EVENTS_FILE = "docs/research/direction_3/confirmation_events_metadata.csv"
EVENTS_SHA256 = "a2e6fc509259351c3970cd268d261a5eb06b1fa6c12aa99b8f4757fa14619f67"

SEED = 20261116
DRAWS = 2000
DAY_MS = 86_400_000
WINDOW_BEFORE_MS = 180_000          # bars kept from t0 - 180 s
WINDOW_AFTER_MS = 1_200_000         # ... to t0 + 20 min (no price beyond it is ever stored)
CONFIRM_START_MS = 1_704_067_200_000        # 2024-01-01 00:00 UTC
CONFIRM_END_MS = 1_785_540_600_000          # 2026-07-31 23:30 UTC (exclusive)
HOLDOUT_DAY = "2026-08-01"                  # no file of this day or later is ever requested

PRIMARY = (3, 300)                  # D seconds after s0, X seconds after s0
DELAYS = (1, 2, 3, 5, 10, 30)
EXITS = (60, 300, 900)
SLOT_S = 5                          # entry bar opens in [s0 + D, s0 + D + 5), exit bar in [s0 + X, s0 + X + 5)

# family -> (value of `family` in the events file, column that must be True, price source, side)
FAMILIES = {
    "FL": ("FUT_LAUNCH", "spot_before", "spot", +1),
    "SL": ("SPOT_LIST", "perp_before", "perp", +1),
    "AD": ("AIRDROP", "perp_before", "perp", +1),
    "DL": ("DELIST_SPOT", "spot_before", "spot", -1),
}
PRIMARY_FAMILIES = ("FL", "SL")
PERP_PREFIXES = ("", "1000", "1000000")     # first <prefix><ticker>USDT with a 1m kline file on the UTC day before t0

GATE_C1 = {
    "mean_min": 0.0050,                     # mean G(3, 300) over FL u SL >= +0.50 %
    "lower95_min": 0.0010,                  # one-sided 95 % lower bound > +0.10 %
    "family_min_events": 20,                # mean > 0 in each primary family with at least 20 events with an outcome
    "mde_factor": 2.486,                    # MDE = 2.486 * SE (SE = sd of the cluster-bootstrap means)
}

EQUIVALENCE_E0 = {                          # exploration events (t0 < 2023-12-20), cell D = 3, X = 300
    "all": {"n": 92, "mean": 0.00985783848441233},
    "2023": {"n": 67, "mean": 0.01076400620424481},
    "tolerance": 1e-9,
}

DEVIATIONS = [
    "session limit 80 minutes: phases 2 (H2 entry filter), 4 (G1 Kraken execution), 6 (annwatch) are NOT run",
    "phase 5 (G2 portfolio) is run only if C1 passes and time is left; otherwise declared not run",
    "AD and DL (report-only families) are computed only if their data are fetched before the deadline; they never decide",
    "E0 covers the spot path; the aggTrades 1-second builder (perpetual path, family SL) is checked by E0b: on ONE "
    "exploration-window event, 1-second bars built from the SPOT aggTrades must equal the spot 1s klines (high, low) "
    "on the event window",
    "no audit by a second model: the checks are the unit tests (hand-built capture, truncation invariance, "
    "sentinel row, ms / microsecond units, one-shot refusal, events-hash pin)",
]

PREREG = {
    "question": "on the 2024-2026 announcements never looked at, does buying a few seconds after a Binance listing "
                "announcement and selling five minutes later still earn, at the worst prices of the second?",
    "source_of_rule": "docs/research/DIRECTION_3.md section 6 (R_ann); no new parameter",
    "time": "t0 = releaseDate (ms); s0 = floor(t0 / 1000) * 1000",
    "bars": "1-second bars labelled by their open, volume > 0 only. spot: archive 1s klines (high, low). perpetual: "
            "max and min of the aggTrades prices printed in the second",
    "entry": "first bar opening in [s0 + D, s0 + D + 5) s, at its HIGH; none -> no trade (counted)",
    "exit": "first bar opening in [s0 + X, s0 + X + 5) s, at its LOW; none -> no outcome (counted)",
    "outcome": "G(D, X) = ln(exit / entry), gross. Short side (DL): sell at the LOW of the entry bar, buy back at the "
               "HIGH of the exit bar, G = ln(entry_low / exit_high)",
    "primary_cell": {"D": 3, "X": 300},
    "secondary_cells": {"D": list(DELAYS), "X": list(EXITS)},
    "statistic": "mean per event; bootstrap clustered on the UTC day of t0 (2000 draws, seed 20261116, numpy "
                 "default_rng, resampling days, ratio of sums); one-sided 95 % lower bound = 5 % quantile of the "
                 "bootstrap means; SE = their standard deviation; MDE = 2.486 * SE",
    "events": {"file": EVENTS_FILE, "sha256": EVENTS_SHA256,
               "families": {k: {"family": v[0], "requires": v[1], "price": v[2], "side": v[3]} for k, v in FAMILIES.items()},
               "expected_counts": {"FL": 56, "SL": 30, "AD": 36, "DL": 94},
               "perp_symbol": "first of <ticker>USDT, 1000<ticker>USDT, 1000000<ticker>USDT with a USD-M 1m kline "
                              "file on the UTC day before t0 (file names only)",
               "unit": "one event per (announcement, token) row of the file"},
    "windows": {"confirmation": "2024-01-01 <= t0 < 2026-07-31 23:30 UTC; no price beyond t0 + 20 minutes",
                "holdout": "nothing dated 2026-08-01 or later is requested or read (crypto.holdout; HoldoutViolation "
                           "is never caught)"},
    "gate_E0": EQUIVALENCE_E0,
    "gate_C1": {"one_shot": True, "pooled_families": list(PRIMARY_FAMILIES),
                "passes_if": "mean >= +0.50 % AND one-sided 95 % lower bound > +0.10 % AND mean > 0 in each of the two "
                             "families with at least 20 events with an outcome",
                "if_fails": "direction closed; no variant (no other threshold, delay or family promoted). If it fails "
                            "with a positive estimate and MDE > 1 %: label 'not confirmed (power)', still closed",
                **GATE_C1},
    "always_reported": ["secondary cells", "by family", "by year", "mean without the 5 best days", "MDE",
                        "events without entry or exit bar", "AD and DL if fetched"],
    "deviations_from_DIRECTION_3_section_6": DEVIATIONS,
    "multiplicity_note": "this is the one confirmatory test of direction 3; eight exploratory quick checks preceded it "
                         "(registry_direction3.jsonl) and the primary cell passed in sample with t about 2",
}

# Amendment 1 (2026-11-16, before C1.start; found by gate E0b, no confirmation return computed): in the aggTrades path
# the event window was cut by the print time, which left one PARTIAL second at the start of the window (label
# t0 - 180.x s); the klines path cuts by the label of the second. Fixed: both cut by the label. On the E0b event the
# 1098 common bars had identical high, low and close; no cell of the rule reads a bar before s0 - 60 s.
AMENDMENT_1 = {
    "what": "aggTrades path: window cut by the label of the second instead of the print time",
    "found_by": "E0b (1099 bars from spot aggTrades vs 1098 spot 1s klines; the extra bar was the partial second at "
                "t0 - 180.774 s; high, low, close identical on the 1098 common bars)",
    "effect_on_rule": "none: no cell reads a bar before s0 - 60 s; perpetual events re-fetched with the fixed code "
                      "before C1.start",
}
