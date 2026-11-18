"""
prereg.py — pre-registration of the measurements of docs/research/PREMIA_X2.md (question: can known risk premia, at
the leverage an Italian retail client is allowed, reach x2 per year net, demonstrably?).

    cd backend
    python ../docs/research/premia_x2/prereg.py           # appends line 1 of registry_premia_x2.jsonl (once)

Line 1 must be committed and pushed BEFORE any of the data named below is downloaded or read:
  * Ken French data library daily factors (Mkt-RF, SMB, HML, RF, RMW, CMA, Mom), AQR "Time Series Momentum:
    Factors, Monthly" and AQR "Century of Factor Premia, Monthly" (published returns; downloaded once into a NEW
    folder of quantdesk-data, `premia_x2_v1/`, with a MANIFEST of sha256; rows dated on or after 2026-08-01 are
    dropped at parse and only counted);
  * explore_v1 (Binance USD-M perpetuals, spot twins, funding), DISCOVERY window only (2020-01-01 <= t < 2025-01-01),
    read exclusively through research.datakit.loader. The validation window is NOT used (design gate below).

Author's prior exposure, declared: the general path of BTC/ETH and of the TradFi factors in 2020-2026 is known to the
author from training data (not from this repository); no number of these series was computed in this project before
this line, except the funding magnitudes of docs/research/advantages (carry, BTC/ETH 2020-2024) and the frontier
calibration (volatilities, correlations; no returns). The crypto rows are therefore in-sample with respect to general
knowledge; the verdict rule below does not rely on them being out of sample (it uses upper bounds for exclusion).
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from research import registry  # noqa: E402

REGISTRY = HERE / "registry_premia_x2.jsonl"
STUDY = "premia_x2"

PREREG = {
    "question": (
        "Is there a combination of known risk premia, accessible to an Italian retail client at the leverage he is "
        "allowed, that reaches x2 per year net (log growth ln 2 = 0.693/yr, ~0.19 %/day) with a demonstrable net "
        "Sharpe? If not: the maximum reachable and the binding term (Sharpe, leverage, costs, capital, provability)."
    ),
    "label": "exploratory",
    "targets": {
        "g_pre_tax": "ln 2 per year (log growth of the account, net of costs, gross of tax)",
        "g_after_tax": "ln(1 + 1/(1 - 0.26)) = ln 2.351 per year (26 % on positive yearly P&L: derivatives, ETP/ETC)",
        "cash_reference": "growth of cash at the 1-month T-bill rate (Ken French RF) over the same window",
        "buy_and_hold_reference": "unlevered buy-and-hold of the same assets (BTC spot; equal-weight perps of the "
                                  "crypto universe; market Mkt for TradFi) over the same window",
    },
    "theory_used": {
        "growth": "g(k) = r_c + k mu - k^2 sigma^2 / 2 (continuous rebalancing); Kelly k* = mu / sigma^2; "
                  "fraction f of Kelly gives g = r_c + S^2 (f - f^2/2)",
        "required_sharpe": "S*(f) = sqrt((g_target - r_c) / (f - f^2/2)), r_c = cash yield actually earned on "
                           "collateral (0 on crypto venues, pessimistic)",
        "halving": "GBM: P(ever below W0/2) = (1/2)^(2/f - 1); finite horizon by the reflection formula; and by "
                   "stationary block bootstrap of the realised path",
        "path_growth": "realised: mean of log(1 + r_c,t + k x_t) per period x periods per year; any 1 + ... <= 0 = ruin",
    },
    "verdict_rule": {
        "S_star": "S*(f=1) with g_target = ln 2 and r_c = mean cash rate of the window (TradFi) or 0 (crypto venue)",
        "DIMOSTRATO": "Bonferroni-corrected one-sided 95 % lower bound of the NET annual Sharpe of a retail-accessible "
                      "portfolio >= S*(1) AND the leverage needed for ln 2 at that lower bound is <= the permitted "
                      "leverage of its venue",
        "COMPATIBILE_NON_DIMOSTRATO": "net point estimate >= S*(1) with permitted leverage, lower bound below",
        "ESCLUSO": "one-sided 95 % UPPER bound (uncorrected) of the Sharpe of the best portfolio < S*(1); exclusion "
                   "may use GROSS institutional series and in-sample tangency weights: they are upper bounds of what "
                   "a retail client can obtain net, so an exclusion on them is conservative",
        "best_portfolio": "among the pre-declared candidate portfolios accessible at each capital (1000, 10000), the "
                          "one with the highest Bonferroni lower bound of the net Sharpe; its point estimate, growth "
                          "at f = 1 and f = 1/2 (leverage capped), max drawdown, P(halving within 1 y, 5 y, ever) "
                          "are reported",
        "secondary_reports": "after-tax growth (26 % yearly, 4-year loss carry-forward); years needed to demonstrate "
                             "S >= S*(1) for a true Sharpe S (forward test)",
    },
    "multiplicity": (
        "K = number of primary Sharpe estimates in results (one per row flagged counted=true; every premium x "
        "universe x cost scenario that is computed is counted, kept or not). Bonferroni: one-sided alpha 0.05/K. "
        "Uncorrected bounds are reported next to the corrected ones. Sub-period slices (last 20 years) are "
        "descriptive, reported for every series, never selected on."
    ),
    "sharpe_inference": {
        "estimate": "annualised mean/sd of per-period net excess returns (daily x sqrt(365) crypto, daily x sqrt(252) "
                    "Ken French, monthly x sqrt(12) AQR)",
        "se": "delta method with Newey-West HAC (lag floor(4 (T/100)^(2/9))) on the mean and the iid Lo (2002) term "
              "for the sd: SE = sqrt(HAC_var_mean / sd^2 + S_p^2 / 2 / T) x sqrt(periods per year)",
        "bootstrap": "stationary block bootstrap (Politis-Romano), mean block 21 days (daily) or 6 months (monthly), "
                     "2000 replications, seed 20261118: percentile CI of S, and of the path statistics",
    },
    "tradfi": {
        "sources": {
            "kf_factors_daily": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
                                "F-F_Research_Data_Factors_daily_CSV.zip",
            "kf_momentum_daily": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
                                 "F-F_Momentum_Factor_daily_CSV.zip",
            "kf_5factors_daily": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
                                 "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip",
            "aqr_tsmom_monthly": "https://www.aqr.com/-/media/AQR/Documents/Insights/Data-Sets/"
                                 "Time-Series-Momentum-Factors-Monthly.xlsx",
            "aqr_century_monthly": "https://www.aqr.com/-/media/AQR/Documents/Insights/Data-Sets/"
                                   "Century-of-Factor-Premia-Monthly.xlsx",
        },
        "storage": "quantdesk-data/premia_x2_v1/ (raw files as downloaded + MANIFEST.json with sha256, size, url, "
                   "download time); never overwritten",
        "cut": "rows dated on or after 2026-08-01 dropped at parse, counted",
        "series": {
            "MKT": "KF Mkt-RF daily, full sample; accessible (index futures, CFD, UCITS ETF/ETP)",
            "SMB/HML/RMW/CMA/MOM": "KF daily long-short stock factors, full sample; NOT accessible to retail "
                                   "(shorting of thousands of stocks); reported as institutional references",
            "TSMOM": "AQR column of the diversified TSMOM factor (all asset classes); the four asset-class columns "
                     "are reported too (counted)",
            "CENTURY_ALL": "AQR century data: the all-styles all-asset-classes composite if a column with that meaning "
                           "exists, else the equal-weighted mean of every style x asset-class column",
            "CENTURY_FUT": "equal-weighted mean of the century columns whose asset class is NOT stock selection "
                           "(equity indices, fixed income/bonds, currencies, commodities): futures-implementable",
        },
        "gross_or_net": "all published TradFi series are treated as GROSS of transaction costs and fees unless the "
                        "file itself states otherwise (stated in the report either way)",
        "cost_scenarios": {
            "futures_retail": "excess return minus 1.0 %/yr per unit of the factor at its own volatility for TSMOM "
                              "and CENTURY_FUT (turnover + rolls + micro-contract commissions, pessimistic); MKT minus "
                              "0.5 %/yr per unit of notional (implied financing above the T-bill + rolls)",
            "cfd_retail": "excess return minus 2.5 %/yr per unit of gross notional (financing spread charged on long "
                          "and short, pessimistic; 1.5 %/yr = IBKR BM +/- 1.5 % NOT VERIFIED as sensitivity), gross "
                          "notional = 1 for MKT and 4 for TSMOM / CENTURY_FUT per unit of factor (assumed, NOT "
                          "measured: the published files carry no positions); collateral earns 0",
            "etp_retail": "MKT only: leverage 1-3x daily-reset UCITS ETP, TER 0.75 %/yr per unit of leverage above 1 "
                          "plus financing at the cash rate (modelled as excess return minus 0.75 %/yr x (k - 1))",
        },
        "accessibility_by_capital": {
            "1000": "CFD and ETP only (one micro future exceeds the capital many times)",
            "10000": "CFD, ETP; micro futures only in a few instruments (granularity: NOT measured, reported as "
                     "derived/assumed)",
        },
    },
    "crypto": {
        "data": "explore_v1 klines_perp, klines_spot, funding; period=discovery via research.datakit.loader",
        "clock": "decision at 00:00 UTC of day d with bars whose open_time < 00:00 d; fill at the OPEN of the 1h bar "
                 "opening at 01:00 d; holding return open(01:00 d) -> open(01:00 d+1); funding settlements with "
                 "calc_time in (01:00 d, 01:00 d+1] paid by longs / received by shorts (positive rate)",
        "universes": {
            "U1": ["BTCUSDT", "ETHUSDT"],
            "U2": "top 10 perps by trailing-30-day quote volume at the first day of each month, point in time, "
                  ">= 90 days of perp history, stablecoin bases excluded (USDC, BUSD, TUSD, FDUSD, DAI, USDP), "
                  "delisted symbols included; a symbol whose bars end mid-month is exited at its last available "
                  "hourly open",
        },
        "premia": {
            "BH_BTC_SPOT": "buy and hold BTC spot (benchmark; counted)",
            "BH_U2_PERP": "equal-weight long perps of U2, rebalanced daily, paying funding and costs (benchmark; "
                          "counted)",
            "TREND_U1": "time-series trend: s = mean over h in {7, 30, 90} days of sign(log C_d - log C_{d-h}); "
                        "weight w = s x (0.40 / sigma_hat) / N, sigma_hat = sqrt(EWMA of squared daily log returns, "
                        "halflife 30 d) x sqrt(365), >= 30 days of history; long and short; daily rebalance",
            "TREND_U2": "same rule on U2",
            "CARRY_U1": "short perp + long spot, 50/50 BTC/ETH, notional N = W / (1 + 1/L) per account (spot fully "
                        "paid, perp margin N/L), L = 2 headline and 3, 5 as sensitivity; rebalanced to target when the perp margin equity leaves "
                        "[0.75, 1.25] x initial margin; P&L = spot return - perp return + funding received",
        },
        "costs": {
            "perp_taker": "0.05 % per side (Kraken derivatives base, NOT VERIFIED; Hyperliquid 0.045 % VERIFIED)",
            "half_spread": "0.01 % BTC/ETH, 0.05 % other symbols",
            "spot": "0.40 % per side (Kraken spot maker base tier, VERIFIED) for CARRY_U1; 0.07 % (Hyperliquid spot "
                    "taker) as sensitivity",
            "turnover": "sum_i |w_i,d - w_i,d-1| per day (unit strategy), cost linear in leverage",
            "collateral_yield": "0 on crypto venues",
        },
        "leverage_caps": {
            "kraken_esma": 2,
            "hyperliquid": "venue maximum per asset (sources); scenario caps 3, 5, 10 reported",
            "rule": "the account scales the unit strategy by k; on any day with k x gross notional > cap the "
                    "positions of that day are scaled down to the cap (causal)",
        },
        "validation_window": (
            "NOT used. Design gate (DISCOVERY_FRONTIER Prop. 6.1): 577 days give power < 0.45 to reject S = 0 for a "
            "true S = 1.14 and ~0.05 to show S >= 1.14; spending the window cannot decide the question"
        ),
    },
    "combination": {
        "equal_risk": "monthly: each counted accessible premium scaled by the inverse of its trailing 12-month "
                      "volatility (causal), equal risk; on the common window of its members",
        "tangency_upper_bound": "in-sample mean-variance tangency on the common monthly window (biased upward, "
                                "labelled as an upper bound; used only for ESCLUSO)",
        "combined_sharpe_formula": "S_p^2 = s' R^-1 s for premia with Sharpe vector s and correlation R measured on "
                                   "the common window; reported next to the realised one",
        "candidates": {
            "1000": ["crypto: TREND_U1, TREND_U2, CARRY_U1, BH perps", "TradFi via CFD/ETP: MKT, TSMOM, CENTURY_FUT"],
            "10000": ["the same", "TradFi via futures cost scenario"],
        },
    },
    "decision_use": (
        "PREMIA_X2.md reports for every premium x venue: permitted leverage, net Sharpe (estimate, SE, bounds), "
        "contribution to x2; the verdict follows verdict_rule mechanically; no parameter of this line is changed "
        "after any data is read (amendments, if any, are new lines written before their data)."
    ),
}


def main() -> None:
    if REGISTRY.exists() and registry.read_trials(REGISTRY):
        raise SystemExit(f"{REGISTRY} already has lines: the pre-registration is line 1 only")
    e = registry.append_trial(
        f"{STUDY}.prereg",
        label="exploratory",
        config=PREREG,
        dataset_window={"tradfi": "full published sample, rows < 2026-08-01",
                        "crypto": "explore_v1 discovery 2020-01-01 <= t < 2025-01-01"},
        metrics={},
        note="pre-registration; committed and pushed before any listed data is downloaded or read",
        path=REGISTRY,
    )
    print(e["entry_hash"])


if __name__ == "__main__":
    main()
