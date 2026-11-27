"""
prereg.py — pre-registration of the measurements of docs/research/X2_2027.md (question: which automatable strategy
maximises P(x2 net of costs and Italian tax over 2027-01-01 .. 2027-12-31) for an Italian retail account of 1000 EUR,
with the ruin risk declared, and what is that probability with its error).

    cd backend
    python ../docs/research/x2_2027/prereg.py        # appends line 1 of docs/research/x2_2027/registry.jsonl (once)

Line 1 is committed and pushed BEFORE any of the data below is read in this study:
  * U1: Ken French daily factors file (Mkt-RF, RF), the copy frozen in quantdesk-data branch research/premia-x2,
    premia_x2_v1/raw/F-F_Research_Data_Factors_daily_CSV.zip (sha256 96c23b88...), rows >= 2026-08-01 dropped at parse;
    window already used by docs/research/PREMIA_X2.md (1926-07-01 .. 2026-07-31);
  * U2: explore_v1 (quantdesk-data), DISCOVERY window only (2020-01-01 <= t < 2025-01-01), BTCUSDT perpetual 1h
    klines + funding, read only through research.datakit.loader; window already used by PREMIA_X2 / ADVANTAGES.
Nothing dated on or after 2026-08-01 is read (crypto/holdout.py; HoldoutViolation never caught). No order, no key.

Author's prior exposure, declared: the general path of US equities 1926-2026 and of BTC 2020-2024 is known from
training data and PREMIA_X2 already published their Sharpe ratios (Mkt net of futures cost 0.43 +- 0.10; BTC spot
1.08 +- 0.43). This study does NOT use those Sharpe ratios as its edge: the bootstrap re-centres every series to a
grid of Sharpe ratios s, so the data contribute only the SHAPE (fat tails, gaps, volatility clustering); the edge is
a declared parameter, and the planning distribution of s is fixed below before the data are read.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from research import registry  # noqa: E402

REGISTRY = HERE / "registry.jsonl"
STUDY = "x2_2027"

S_GRID = [-0.25, 0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2]

PREREG = {
    "question": (
        "Max over pre-declared automatable policies of P(W_T >= b) on one calendar year, W_0 = 1, b = 1 + 1/(1 - tax), "
        "for an Italian retail account, with P(W_T < 1/2), median W_T, mean max drawdown, P(ruin); as a function of "
        "the true Sharpe ratio s of the traded excess return, and integrated over a planning distribution of s."
    ),
    "label": "exploratory",
    "targets": {
        "b_primary": "1 + 1/(1 - 0.26) = 2.351351 (derivatives, turbo certificates, perpetuals on a regulated venue: "
                     "26 %, the last two NON VERIFICATO in X2_2027 sources)",
        "b_sensitivity": "1 + 1/(1 - 0.33) = 2.492537 (crypto-assets from 2026)",
        "floor_h": 0.5,
        "horizon": "1 year: 252 bars (U1) / 365 bars (U2)",
    },
    "theory_used": {
        "constant": "P = Phi(s sqrt T - x sqrt T/2 - ln b/(x sqrt T)); x* = sqrt(2 ln b)",
        "first_passage": "Phi((gT - a)/(x sqrt T)) + exp(2ga/x^2) Phi((-gT - a)/(x sqrt T)), g = s x - x^2/2",
        "ceiling": "Phi(Phi^-1(e^{rT}/b) + s sqrt T) (Neyman-Pearson; Browne 1999 Thm 3.1)",
        "three_level": "W_T in {0, h, b}, Q(C) = q_loss (models.x2.goal.three_level)",
        "code": "backend/models/x2 (goal.py, sim.py), committed before this line",
    },
    "underlyings": {
        "U1_index": {
            "series": "Ken French daily Mkt-RF (excess return of the CRSP value-weighted market), 1926-07-01 .. "
                      "2026-07-31; stand-in for a turbo certificate / future on a broad equity index",
            "bars_per_year": 252, "mean_block": 21,
            "sensitivity_window": "2006-08-01 .. 2026-07-31 (shape of the last 20 years)",
        },
        "U2_btc": {
            "series": "BTCUSDT USD-M perpetual, daily close-to-close at 00:00 UTC from 1h klines, minus the funding "
                      "rates settled in (t, t+1] (the long pays), explore_v1 discovery 2020-01-01 .. 2024-12-31",
            "bars_per_year": 365, "mean_block": 21,
        },
    },
    "recentering": "x - mean(x) + s * sd(x)/sqrt(P), stationary block bootstrap (Politis-Romano), sd(x) of the "
                   "window; arithmetic Sharpe = s exactly in the resampling population",
    "s_grid": S_GRID,
    "paths_per_cell": 20000,
    "seed": 20270101,
    "account": {
        "r_collateral": 0.0,
        "ruin_floor": 0.01,
        "sigma_hat": "causal EWMA of squared bar returns, half-life 20 bars, started at the window's sd (annualised)",
        "rebalancing": "every bar (U1 daily close, U2 00:00 UTC), notional = k W, k = min(x / sigma_hat, cap)",
        "no_debt": "W >= 0 (turbo knock-out / negative-balance protection)",
        "stop": "lock policies go to cash once W net of the exit cost >= b",
    },
    "costs": {
        "U1_index": {"base": {"cost_per_unit_turnover": 0.0005, "fin_spread_per_year": 0.02},
                     "stress": {"cost_per_unit_turnover": 0.0015, "fin_spread_per_year": 0.035}},
        "U2_btc": {"base": {"cost_per_unit_turnover": 0.0006, "fin_spread_per_year": 0.0},
                   "stress": {"cost_per_unit_turnover": 0.0015, "fin_spread_per_year": 0.0},
                   "note": "funding is inside the series (the long pays it)"},
    },
    "leverage_caps": {"U1_index": {"primary": 20, "sensitivity": [5, 10, 50]},
                      "U2_btc": {"primary": 2, "sensitivity": [5, 10]}},
    "planning_sharpe": {
        "rule": "posterior of a N(0, 0.5^2) prior on s times a N(s_hat, SE^2) likelihood, where s_hat, SE are the "
                "sample arithmetic Sharpe of the window NET of the base fin_spread / sd and its delta-method SE "
                "(Lo 2002, Newey-West on the mean). P_bar = E[P(s)] by interpolation of the bootstrap curve on the "
                "s grid (linear, clipped at the grid ends); error band = P at the posterior mean +- 1 sd.",
        "kelly_reference": "constant x = posterior mean of s (Kelly at the planning Sharpe), no stop",
        "lock_reference": "const_lock at x = x_star_hit(posterior mean of s, b) from the closed form",
    },
    "policies": {
        "P0_const_xstar": "const, x = sqrt(2 ln b), no stop (the user's formula)",
        "P1_kelly": "const, x = planning s, no stop",
        "P2_lock": "const_lock, x = x_star_hit(planning s, b); grid x in {1, 1.5, 2, 2.5, 3, 4} reported as sensitivity",
        "P3_browne": "browne(b), cap = primary and sensitivities",
        "P4_three_level": "three_level(b, h_policy = 0.55, q_loss in {0.15, 0.25}), primary cap; evaluated at h = 0.5",
    },
    "variants_counted": "every (underlying x window x policy x cap x cost x tax) cell of the run is one row of "
                        "results/bootstrap.json; the number of cells is reported. No cell is a Sharpe estimate.",
    "sharpe_estimates_counted": "the sample Sharpe of U1 (full and last-20y) and U2 = 3 estimates; each is reported "
                                "with a one-sided 95 % Bonferroni lower bound over K = 185 (lines of the registries "
                                "under docs/research/** and docs/crypto/** at this commit) + 3",
    "selection_rule": "the recommended policy is the cell with the highest P_bar under BASE costs and PRIMARY cap "
                      "among P2/P3/P4 per underlying; ties within 1 Monte Carlo SE go to the lower mean max drawdown",
    "verdict_rule": {
        "reachable_50": "YES if P_bar >= 0.50 AND P(s = posterior mean - 1 sd) >= 0.45 for the selected cell; "
                        "NO if P_bar < 0.45; otherwise BORDERLINE",
        "decisive_term": "the largest single drop in the chain ceiling(s) -> daily discrete GBM -> + cap -> + costs "
                         "-> + historical shape, evaluated at the planning s (synthetic M1 + bootstrap M2)",
    },
    "synthetic_M1": "GBM with sigma = the window sd of each underlying, same policies, caps and costs, to separate "
                    "discreteness / cap / costs from the shape. No data beyond sigma.",
    "forbidden": "no data dated >= 2026-08-01; no validation window of explore_v1; no new Sharpe search",
}


def main() -> None:
    if REGISTRY.exists() and REGISTRY.read_text().strip():
        raise SystemExit("registry already has line 1")
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    e = registry.append_trial(
        study=f"{STUDY}.prereg", label="exploratory", config=PREREG,
        dataset_window={"U1": ["1926-07-01", "2026-07-31"], "U2": ["2020-01-01", "2024-12-31"],
                        "holdout_from": "2026-08-01"},
        metrics={}, note="pre-registration; pushed before the data are read", path=REGISTRY)
    print(e["entry_hash"])


if __name__ == "__main__":
    main()
