"""
prereg_grid.py — pre-registration of the realistic grid of docs/research/X2_2027_GRID.md (registry line 12, committed
and pushed BEFORE any run of x2_2027_grid.py).

    cd backend
    python ../docs/research/x2_2027/prereg_grid.py     # appends line 12 of docs/research/x2_2027/registry.jsonl (once)

Same simulator (backend/models/x2/sim.py: parameters added, numbers of X2_2027 bit-identical, tests/test_x2_grid.py),
same bootstrap paths (U1 Ken French Mkt-RF 1926-07 .. 2026-07, block 21, seed 20270101, 20 000 paths, common random
numbers), same planning distribution of the Sharpe ratio (posterior of the N(0, 0.5^2) prior times the sample
likelihood; no new Sharpe estimate: the numbers are read from results/data.json), same three cost cases. No market data
other than the series already used by X2_2027 is read; nothing dated 2026-08-01 or later.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from research import registry  # noqa: E402

REGISTRY = HERE / "registry.jsonl"
STUDY = "x2_2027_grid"

TAX = 0.26
NET_MULTIPLES = [1.25, 1.5, 2.0]
FLOORS = [0.0, 0.5]
S_GRID = [-0.25, 0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2]      # integration grid, identical to X2_2027
S_FIXED = [0.0, 0.24, 0.34, 0.44, 0.54]                  # task item 2 (0.0 is on the integration grid)
S_RUN = sorted(set(S_GRID) | set(S_FIXED))

GRID = {
    "question": (
        "For net targets x1.25, x1.5, x2 (after 26 % tax on the year's gain) and floors F in {0, 0.5} of the initial "
        "capital: the best executable rule, P(target), P(W_T < 1/2), P(cushion exhausted), P(floor breached), median, "
        "mean, mean max drawdown, leverage used, next to the frictionless closed form; fixed-Sharpe sensitivity; a "
        "mixed portfolio X (aggressive) + Y (prudent) on common random numbers; a final table by P(W_T < 1/2)."),
    "label": "exploratory",
    "same_as_x2_2027": {
        "simulator": "backend/models/x2/sim.py; parameters floor, floor_protected, return_arrays added; with the "
                     "original parameters every output is bit-identical (tests/test_x2_grid.py: golden values "
                     "computed before the edit)",
        "paths": "U1 (Ken French Mkt-RF 1926-07-01 .. 2026-07-31, 26 296 bars, sha256 96c23b88e651cbfff3740a53f8225e59"
                 "ee39893371e96385a1d8125ec2cd9c89), block_bootstrap_paths(x, 0, 20000, 252, 252, mean_block 21), "
                 "default_rng(20270101); the same base paths are used by every cell, rule and s (common random "
                 "numbers); path for Sharpe s = base + s sd/sqrt(252)",
        "replication_check": "before anything else the grid script reproduces X2_2027 results/bootstrap.json "
                             "(P2 x=3.02, s=0.4, base costs, cap 20: p_target 0.47885; Browne 0.40225) to 1e-9; "
                             "otherwise it stops",
        "planning_distribution": "coherent reading of X2_2027 §3.1 (deviation 3): posterior of the GROSS Sharpe of "
                                 "Mkt-RF, N(0.4393, 0.0994^2), recomputed from results/data.json (sharpe_gross, se) "
                                 "with the N(0, 0.5^2) prior; no new Sharpe estimate. The pre-registered NET reading "
                                 "(0.327 +- 0.099) is stored in the JSON as a secondary integration only. The "
                                 "executable rules take their volatility x from the NET planning mean 0.327, as in "
                                 "X2_2027 (not recomputed)",
        "integration": "linear interpolation of the curve on the 8-point grid S_GRID clipped at the ends, N(mu, sd) "
                       "quadrature on 4001 points of (-6, 6) sd; as the weights are linear in the grid values, every "
                       "integrated quantity is a weighted sum over s of path-level values; Monte Carlo error = "
                       "standard deviation over the 20 000 paths of that weighted sum / sqrt(20000), which keeps the "
                       "correlation between s values (same paths). Intervals: +-1.96 SE. Medians and quantiles are "
                       "those of the MIXTURE over s (weighted pooled sample), not the integral of the conditional "
                       "medians used in X2_2027 (the distribution is bimodal); both are stored for the replicated cell",
        "cost_cases": {
            "base": {"cost_per_unit_turnover": 0.0005, "fin_spread_per_year": 0.02, "fixed_fee": 0.0, "band": 0.0},
            "fee": {"cost_per_unit_turnover": 0.0005, "fin_spread_per_year": 0.02,
                    "fixed_fee": "2 EUR per order on a total capital of 1000 EUR = 0.002 of the initial capital",
                    "band": 0.25},
            "stress": {"cost_per_unit_turnover": 0.0015, "fin_spread_per_year": 0.035, "fixed_fee": 0.0,
                       "band": 0.0},
            "note": "fee = base proportional costs + 2 EUR per order + no-trade band 25 % (the best band for the "
                    "constant-volatility rule at 2 EUR in X2_2027 §3.4); one band for every cell, not re-optimised",
        },
        "cap": 20, "ruin_floor": 0.01, "ewma_halflife": 20, "r": 0.0, "sigma0": "sd of the series, annualised",
    },
    "cells": {
        "targets": "net multiple m in {1.25, 1.5, 2}; gross b = 1 + (m - 1)/(1 - 0.26) = 1.33784, 1.67568, 2.35135 "
                   "(tax only on a gain; a loss is not netted)",
        "floor": "F = floor of WEALTH as a fraction of the initial capital: F = 0 accepts the loss of everything, "
                 "F = 0.5 never goes below 0.5 of the initial capital (maximum loss 50 %). This is the reading implied "
                 "by the closed form q = (1 - F)/(b - F); stated because the task text calls F 'perdita massima'",
        "frictionless_value": "Phi(Phi^-1(q) + s), q = (1 - F)/(b - F), Browne ceiling on the cushion: closed form at "
                              "each s and integrated over the planning distribution in closed form "
                              "Phi((Phi^-1(q) + mu)/sqrt(1 + sd^2))",
    },
    "rules": {
        "candidates_F0": "the X2_2027 procedure: P2 const_lock with x = x_star_hit(0.327, b); P3 Browne(b); "
                         "P4 three_level(b, h = 0.55, q_loss in {0.15, 0.25}); cap 20, base costs, 8-point grid",
        "new_extension_F>0 (DECLARED NEW, written before running)": (
            "volatility constant on the part above the floor. The floor F stays in cash; the policy runs on the "
            "cushion A = W - F: notional N = k A, k = min(x/sigma_hat, 20), the target and the stop are on total "
            "wealth W >= b; P2F: x = x_star_hit(0.327, b') with b' = (b - F)/(1 - F) the target of the cushion "
            "(closed form of the cushion problem); P3F: Browne on the cushion (target b - F); the account is "
            "closed when A <= 0.01 of the initial capital. P4 (three level) is not defined with a floor. "
            "Candidates for F = 0.5: P2F and P3F."),
        "vehicle_floor": "primary: only W >= 0 is enforced, a gap can push W below F (CFD or constant-proportion "
                         "rule), so P(floor breached) is measured; variant 'turbo_protected': W >= F (certificate "
                         "bought with the cushion only), stored for the F = 0.5 cells",
        "selection": "per cell, the candidate with the highest integrated P(target) (coherent reading); ties within "
                     "1 Monte Carlo SE go to the lower mean max drawdown; selection is written to the registry "
                     "(line 13) BEFORE the evaluation runs",
        "alternatives_reported": "the non-selected P2 / P3 of every cell are evaluated under the three cost cases as "
                                 "single rows, to show whether the choice made under base costs flips with 2 EUR "
                                 "fees or stress costs; the selected rule is NOT changed after the fact",
    },
    "item1_single": "6 cells x 3 cost cases: P(target), P(W<1/2), P(cushion exhausted = account closed, cushion <= "
                    "1 % of initial capital), P(floor breached), median, mean, mean max drawdown, max leverage k used, "
                    "mean leverage on the cushion / on total wealth, share of bars at the cap, orders; frictionless "
                    "value and the points lost to frictions (at s = 0.44 and integrated)",
    "item2_sharpe": "the same cells at fixed GROSS Sharpe s in {0, 0.24, 0.34, 0.44, 0.54} (the index gross Sharpe "
                    "of the grid of X2_2027; net of the 2 % spread: s - 0.117). Binomial intervals",
    "item3_mix": {
        "pairs": "X in {x2 F=0, x1.5 F=0} x Y in {x1.5 F=0.5, x1.25 F=0.5}, each with its OWN selected rule and "
                 "target; shares of X in {0, 0.1, 0.2, 0.3, 0.5}; buy-and-hold split of the capital (no "
                 "rebalancing between the sub-accounts); same paths for X and Y",
        "fixed_fee_rule": "a sub-account with share a of 1000 EUR pays 2 EUR per order on its own capital: "
                          "fixed_fee = 0.002/a (in units of its initial capital); band 0.5 if fee > 0.003 of the "
                          "sub-account (rule of X2_2027 §4), else 0.25",
        "metrics": "total capital: P(W >= 1.3378), P(W >= 1.6757), P(W >= 2.3514) (net x1.25, x1.5, x2), "
                   "P(W < 1/2), mixture median, mean max drawdown of the total path; correlation between the "
                   "terminal wealth of X and of Y (weighted Pearson over the mixture) and between the indicators "
                   "'reached its own target'",
    },
    "item4_final": "all singles (6) and all mixes (16), ordered by P(W_T < 1/2) ascending, in the 'fee' case "
                   "(2 EUR per order, the case the user faces), with P(>= x1.5), P(>= x2) and the base / stress "
                   "values; the 'best trade-off' rows are the Pareto-non-dominated ones in (P(<1/2) low, "
                   "P(>=1.5) high) and in (P(<1/2) low, P(>=2) high), with the intervals",
    "sensitivities": {
        "scenarios": "around the 'fee' case, one at a time, full tables recomputed (every single and every mix): "
                     "cap in {5, 10, 50}; financing spread in {0.5 %, 3.5 %, 5 %} (proportional cost 0.05 %); "
                     "proportional cost 0.15 % alone; floor vehicle turbo_protected; Sharpe = the fixed s values "
                     "of item 2",
        "question": "which assumption (maximum leverage, financing spread, Sharpe) changes the choice most: "
                    "measured as the change of P(W<1/2) and of P(>=1.5) of the Pareto rows and the change of the "
                    "Pareto set itself",
    },
    "seed": 20270101, "paths_per_cell": 20000,
    "forbidden": "no data dated >= 2026-08-01; no new market data; no new Sharpe estimate; no order, no key; "
                 "backend/agent/, frozen protocols and CLAUDE.md untouched",
    "not_verified_declared_in_advance": "existence of turbo certificates at 15-20x on the S&P 500, real financing "
                                        "spread of the issuer, intraday knock-out, EUR/USD (carried over from "
                                        "X2_2027 §5)",
    "verification": "an independent read-only Sonnet subagent checks the numbers of the final table against the "
                    "result files before the report is written",
}


def main() -> None:
    lines = registry.read_trials(REGISTRY)
    if any(str(ln.get("study", "")).startswith(f"{STUDY}.") for ln in lines):
        raise SystemExit("grid prereg already registered")
    e = registry.append_trial(
        study=f"{STUDY}.prereg", label="exploratory", config=GRID,
        dataset_window={"U1": ["1926-07-01", "2026-07-31"], "holdout_from": "2026-08-01"},
        metrics={}, note="pre-registration of the realistic grid; pushed before any run", path=REGISTRY)
    print(e["entry_hash"])


if __name__ == "__main__":
    main()
