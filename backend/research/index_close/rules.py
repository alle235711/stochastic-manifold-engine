"""
research/index_close/rules.py — THE pre-registration of study S3 "index close" (frozen by sha256).
================================================================================
Written and pushed BEFORE any price of the source was read (registry line 1:
docs/research/index_close/registry.jsonl). Every constant used by design, freeze,
confirmation and portfolio is here; any change after line 1 is an amendment, logged
as its own registry line before the step it affects. Draft followed:
docs/research/SCENARIOS_PROBABILITY.md §6.1; every difference is listed in
DIFFERENCES_FROM_DRAFT.
"""

from __future__ import annotations

STUDY = "index_close.s3"

DATA = {
    "source": "HistData.com free ASCII 1-minute bar quotes, pair SPXUSD (S&P 500 CFD of an unnamed provider, "
              "BID quotes only, volume column always 0); no key, no login; form token posted to /get.php",
    "files": ["2010", "2011", "2012", "2013", "2014", "2015", "2016", "2017", "2018", "2019", "2020", "2021",
              "2022", "2023", "2024", "2025", "2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06",
              "2026-07"],
    "files_sha256": {
        "2010": "d88b3db298075c3f938bcaf21abe0e80da30d1c994a194ac2c0229ac6aeaa129",
        "2011": "1f0d9ed95731e05c014b5b6194a91cd4f81fd6e4c1f5aac2158972a509a4f135",
        "2012": "868b0cfef7934dca64b9de72b2d7644a898b49716173ea67c493eb1eda3ce143",
        "2013": "7f69eca0096793b193cbaaacc4987a9b96fc55e0c628c50d8de4c752dbf1c611",
        "2014": "19c1f1995aaec4355b03eca690856c3061d39464d2d34ef4a67336ba97eb6c96",
        "2015": "b53bcafa90bb4fc17af12b62f09603c46827cae28a46214fc91e4baad79116c4",
        "2016": "f853cdb12bc33054967bb521b909572eb1edadc96c51cf0a4dfde3a63a357b57",
        "2017": "0df85b8f0f0c6adec40bd29bb8fb8290b5d58d9b551c99aa073a58f75297d58c",
        "2018": "b29ee026c351470929208def4c65cb4bb0adfc252b9453646adb463ee22bdec0",
        "2019": "c1f0eeba5b55834a8a6e3a88cd1d8ec69592d192419c1cd2a909a67a5aa324fe",
        "2020": "29ef33d74507484ef6f8cb2b0beec0d4477fde1e5b582b07ca04366bd984c23a",
        "2021": "14f2f6f6070e8a096f377d5d1ddf646c5c742f76912cc1fbe4ecbfb9d9221278",
        "2022": "fe8869fae70a4e536ce429daae9265e1904dc6323b5e6112ff13aa2bc5790c40",
        "2023": "ed12d6f59929101f2e09c2f1c5028f39ab8af3b36841b41532d13f7f68c3aef9",
        "2024": "759e1911963f4b3275cc30a35f8937435afb03ee1eaac2f6a28aa0c9c7068da7",
        "2025": "5a3729fd46686a0d88d43b7f64f7915bd5df43c940a8fa72ad63e348b64b2ae7",
        "2026-01": "3b68a5b357979857fe89e1b4940272bdf73a2ccd3e200ecaada067d0bc34662c",
        "2026-02": "175fb8d71b5f4bdfdb610784aff6a1f4252130304972d671d64d4d98e3abe72d",
        "2026-03": "cdf8bf5b39bd26cd548dbab0c462d80387e8e1e54ce772e58c6de8932a352983",
        "2026-04": "3d6cf30c3f29558fdedf8911178ded118b45799cdf397cc06b19653ae4f76593",
        "2026-05": "a16ca6850ff44b32ad8c5cd8579c3711492001b8bc81df9a161f079344bd725c",
        "2026-06": "2d969628d3d660bf27b1b5c95c57e778ec8ed502a8ce896ccca8de37d3a7105d",
        "2026-07": "1b3cd6d9ef551e71e7f05fdc0ca22af40b2e7d571360a8a545d54321d2653c2c",
    },
    "clock_rule": "file stamp = New York local time for file dates < 2019-01-01; from 2019-01-01 file stamp = UTC-4 "
                  "during EU summer time (last Sunday of March .. last Sunday of October) and UTC-5 otherwise "
                  "(= New York time except in the US/EU DST mismatch weeks, where it is New York - 1 h). Decided "
                  "from row presence only (CME daily break / pre-2021 halt), 2026-11-24; the HistData FAQ "
                  "('EST without daylight saving') is contradicted by the data and NOT used",
    "regime_series": "FRED VIXCLS and VXVCLS daily closes, fredgraph.csv with cosd=1990-01-01 coed=2026-07-31, "
                     "downloaded after this line; rows dated >= 2026-08-01 dropped at parse",
    "holdout": "nothing dated >= 2026-08-01 00:00 UTC is requested or kept: file list fixed before any request "
               "(last file 2026-07), rows with UTC >= cut-off dropped and counted in the parser, "
               "crypto.holdout.assert_times_clean on what is returned; HoldoutViolation never caught",
    "delivery": "quantdesk-data/index_close_v1/ (raw zips, FRED csv, MANIFEST.json with sha256)",
}

WINDOWS = {
    "design": ["2010-11-15", "2015-12-31"],
    "design_warmup_sessions": 250,
    "confirmation": ["2016-01-01", "2026-07-31"],
    "confirmation_halves": [["2016-01-01", "2020-12-31"], ["2021-01-01", "2026-07-31"]],
    "never": ">= 2026-08-01",
}

SESSIONS = {
    "calendar": "NYSE full-day holidays (pandas rules as agent/nyse.py) + unscheduled closures 2012-10-29/30, "
                "2018-12-05, 2025-01-09; early closes (13:00: day after Thanksgiving, Jul 3, Dec 24) EXCLUDED as "
                "trading days; a previous early-close session gives C_prev at its 13:00 close",
    "bar_label": "1-minute bars labelled by their OPEN minute (New York); a bar covers [m, m+1)",
}

# New York minute-of-day windows [a, b) and which field of the bar is used.
INSTANTS = {
    "C_prev": {"window": "[close-5, close) of the previous session", "field": "close of the last bar"},
    "P_1000": {"window": [595, 600], "field": "close of the last bar"},
    "P_1530": {"window": [925, 930], "field": "close of the last bar"},
    "entry": {"window": "[930+L, 935+L), L = latency in minutes", "field": "open of the first bar"},
    "exit": {"window": [959, 975], "field": "open of the first bar (time-triggered order sent 15:59:00)"},
    "P_close": {"window": [955, 960], "field": "close of the last bar (only for r_LH and buy-and-hold)"},
    "missing": "a session missing any instant its variant needs is excluded and counted, never filled",
}

FEATURES = {
    "ROD": "ln P_1530 - ln C_prev (rest of day incl. overnight; Baltussen-Da-Lammers-Martens r_ROD)",
    "r_LH": "ln P_close - ln P_1530 (last half hour, for the volatility estimate only)",
    "sigma_hat": "sqrt of EWMA (alpha = 2/21, span 20) of r_LH^2 over sessions strictly before t with a valid "
                 "r_LH; needs >= 10 such values",
    "regime_a": "state 1 iff VIX at the last FRED observation dated < t >= median of the 252 observations ending there",
    "regime_b": "state 1 iff VXV/VIX at the last observation dated < t (both valid) < 1 (term structure inverted)",
}

MODEL = {
    "forecast": "rhat_t = beta_{s_t} * ROD_t, s_t in {0, 1} the regime state; beta_s = OLS through the origin of g_t "
                "on ROD_t over fit sessions with state s, g_t = ln P_exit - ln P_entry of the variant (no stop)",
    "design_evaluation": "expanding window inside the design: beta_s from design sessions < t only; a session is "
                         "evaluated after the first 250 design sessions and when its state has >= 50 fit sessions",
    "frozen_fit": "beta_s on all design sessions (the selected variant), written to the freeze line",
    "decision_at_15_30": "trade iff |rhat_t| > c_base(P_1530) + delta; side = sign(rhat_t)",
    "stop": "stop at P_entry * (1 -/+ 1.5 sigma_hat_t) (long/short), checked on every bar from the entry bar to "
            "the bar before the exit bar on bid low/high; fill = min(open, stop) - slip (long), max(open, stop) + "
            "slip (short), slip = 1.0 index point; no take-profit",
    "trade_return": "long P_out/P_entry - 1, short 1 - P_out/P_entry (per unit notional, bid to bid); net = gross - cost",
    "no_trade": "sigma_hat undefined, regime undefined, beta undefined or a needed instant missing",
}

COSTS = {
    "round_trip_base": "max(3 bp, 1 bp + 0.5 pt / P_entry)",
    "round_trip_stress": "max(5 bp, 1 bp + 1.0 pt / P_entry)",
    "components": "1 bp = 2 x IBKR IBUS500 commission 0.005% (VERIFIED); spread in index points: IG US 500 0.4 pt "
                  "in US hours (non-EU page, NOT VERIFIED for the EU entity), IBKR adds an unpublished liquidity-"
                  "provider spread to the futures spread (ES tick 0.25 pt); bid data => one full spread per round "
                  "trip; no overnight financing (flat before 16:00)",
    "flat_grid_bp": [0, 1, 2, 3, 5, 8, 10],
    "portfolio": "per order max(1 USD, 0.005% x notional) + spread (base 0.5 pt, stress 1.0 pt) per round trip",
}

VARIANTS = [
    {"id": f"V{i + 1}", "regime": r, "delta_bp": d, "latency_min": lat}
    for i, (r, d, lat) in enumerate((r, d, lat) for r in ("a", "b") for d in (0.0, 2.0) for lat in (1, 5))
]
K_DESIGN = len(VARIANTS)   # 8 = the draft's maximum

SELECTION = {
    "statistic": "t_HAC of the mean net return per trade at the STRESS cost, on the design evaluation sessions",
    "eligible": "variants with >= 100 evaluated trades",
    "rule": "argmax of the statistic; ties -> lowest id",
}

GATE_G0 = {
    "when": "after the design, before the freeze is used and before any confirmation price is read",
    "shrinkage": "s_shr = sign(s) sqrt(max(0, s^2 - 2 ln K / n_eff)), s = mean/sd per trade (stress net, design "
                 "evaluation), K = 8, n_eff = n (se_iid/se_hac)^2",
    "predicted_n_c1": "design trades per evaluated session x number of confirmation sessions with every needed "
                      "instant present (row-presence metadata only)",
    "predicted_se_c1": "sd_design / sqrt(n_c1) x (se_hac/se_iid)_design",
    "pass": "design mean net (stress) > 0 AND power = Phi(s_shr sd / se_c1 - 1.645) >= 0.80",
    "fail": "stop: no confirmation is run; verdict 'direzione chiusa al disegno' if mean <= 0, else "
            "'non dimostrabile con i dati disponibili'",
}

GATE_C1 = {
    "one_shot": "the confirm step refuses to run twice (registry check) and refuses unless G0 passed and the "
                "freeze line exists with the sha256 of this file",
    "C1a": "mean net per trade at the STRESS cost > 0 and t_HAC >= 1.645 (one-sided 5%; Newey-West lag "
           "floor(4 (T/100)^(2/9)), T = number of trades, trades in time order)",
    "C1b": "mean net per trade at the STRESS cost > 0 in each confirmation half",
    "pass": "C1a and C1b",
    "always_reported": ["gross and net (base, stress, flat grid)", "per year", "per VIX bucket (<15, 15-25, >=25)",
                        "without the 5 best trades and without the best 1% of trades", "MDE", "n excluded by reason"],
    "fail": "direction closed; no variant is tried",
}

GATE_OBJECTIVE = {
    "statistic": "mean daily log growth of the 1000 EUR account (portfolio below, base cost) over the confirmation",
    "threshold": "ln 1.005 per session",
    "role": "second gate, decides only if C1 passes; always reported",
}

PORTFOLIO = {
    "capital": 1000.0,
    "currency": "EUR treated as USD (EURUSD moves ignored, declared)",
    "sizing": "exposure multiple f_t = min(L_max, max(0, |rhat_t| - c_base) / sigma_hat_t^2), L_max = 10; "
              "units = floor(f_t NAV / P_entry) (1 unit = 1 index point x 1 USD, integer units, declared)",
    "esma": "initial margin 5% (20:1 major index); close-out when equity on a bar extreme < 50% of the initial "
            "margin, at that extreme - slip; negative balance protection (equity floored at 0)",
    "cash_rate": 0.0,
    "outputs": ["daily NAV", "Newey-West on daily log NAV returns", "max drawdown",
                "P(halving within 252 sessions) by stationary bootstrap (block 20, B = 2000, seed 20261124)",
                "comparison with cash (0) and buy-and-hold of the index price (15:59 bid, unlevered, no dividends)"],
}

APRIORI_POWER_ASSUMPTIONS = {
    "sd_per_trade_bp": [25.0, 35.0],
    "confirmation_sessions_with_all_instants": 2515,
    "fraction_of_sessions_traded": [1.0, 0.5, 0.25],
    "design_complete_sessions": 1258,
}

DIFFERENCES_FROM_DRAFT = [
    "data: HistData SPXUSD CFD bid 1-minute bars instead of IBKR SPY 5-minute TRADES (IBKR unavailable; the only "
    "free key-less source with 2010-2026 history found)",
    "design window 2010-11-15 -> 2015-12-31 instead of 2005-01 -> 2015-12 (source starts 2010-11-14); confirmation "
    "window unchanged",
    "predictor: ROD (previous close -> 15:30) with one slope per regime state instead of beta1 x1 + beta2 x2: "
    "Baltussen et al. (read in full): first-half-hour alone has negative out-of-sample R2 on ES, ROD dominates",
    "entry latency 1 or 5 minutes (a design variant) instead of the 15:35 5-minute bar; exit at the 15:59 1-minute "
    "bar instead of the 15:55 bar",
    "costs: max(flat bp of the draft, commission + spread in points / price), pessimistic at low index levels",
    "a-priori gate G0 (DISCOVERY_FRONTIER §8.6) added before the confirmation",
    "stop fill with 1-point slippage; sigma_hat = EWMA span 20 of r_LH^2",
    "integer units, ESMA close-out and negative balance protection in the portfolio",
]

KNOWN_RISKS_DECLARED_BEFORE_DATA = [
    "the CFD bid of an unnamed provider is not the IBKR IBUS500 price; both follow ES, the 30-minute return "
    "difference is assumed small and is not measurable here",
    "feed change visible in the metadata at 2019 (clock convention; quotes stop at 16:15 instead of trading to 17:15)",
    "2023 has 95 sessions with missing instants (excluded, counted)",
    "literature read before this line: post-2013 replications report a null slope on SPY 2013-2019 (blog) and on "
    "SPX 2022-2026 (vendor blog); KQ3 (DIRECTION_3) saw no end-of-day continuation on perpetuals in 2026",
    "my training covers the period; the design window 2011-2015 is a low-volatility period",
]


def as_config() -> dict:
    return {k: v for k, v in globals().items() if k.isupper()}
