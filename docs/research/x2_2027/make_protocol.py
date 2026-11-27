"""
make_protocol.py — writes PROTOCOL_2027.draft.json from the decisions of X2_2027.md §4 and the selected cells of
results/summary.json / results/fees_summary.json (no data is read here).

    cd backend && python ../docs/research/x2_2027/make_protocol.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"


def main() -> None:
    summ = json.loads((RES / "summary.json").read_text())
    corr = json.loads((RES / "summary_corrected.json").read_text())
    fees = json.loads((RES / "fees_summary.json").read_text())
    theory = json.loads((RES / "theory.json").read_text())
    data = json.loads((RES / "data.json").read_text())
    reg = (HERE / "registry.jsonl").read_text().strip().splitlines()
    prereg_hash = json.loads(reg[0])["entry_hash"]
    u1 = summ["per_underlying"]["U1"]["selected"]
    f1 = fees["per_underlying"]["U1"]["best_per_fee"]["0.002"]
    c1 = corr["per_underlying"]["U1"]
    grid25 = next(c for c in c1["cells"] if c["policy"] == "P2_lock_grid_x2.5" and c["costs"] == "base")

    proto = {
        "protocol_id": "x2_2027",
        "version": "0.1-draft",
        "status": (
            "DRAFT, not frozen. To freeze: copy to PROTOCOL_2027.json with every field marked USER_DECISION filled, "
            "commit, write its sha256 as a line of docs/research/x2_2027/registry.jsonl (study x2_2027.freeze, "
            "label confirmatory) and push, all BEFORE 2027-01-01T00:00:00+01:00. After freezing nothing in it changes "
            "during 2027; a change is a new protocol, effective from 2028-01-01. If the file is not frozen in time, "
            "the forward year does not exist (paper books started later are exploratory, labelled as such)."),
        "basis": {
            "report": "docs/research/X2_2027.md",
            "prereg_registry_line_1": prereg_hash,
            "selected_cell_U1_proportional_costs": {k: u1.get(k) for k in (
                "policy", "costs", "cap", "p_target_bar", "p_target_at_mean_minus_sd", "p_target_at_mean_plus_sd",
                "p_below_half_bar", "median_W_bar", "mean_maxdd_bar")},
            "selected_cell_U1_fee_2eur_per_order_prereg_reading": f1,
            "consistent_reading_U1": {"posterior_gross": c1["posterior_gross"], "selected": c1["selected"],
                                      "x_2p5": grid25, "fee_2eur": c1["fee_2eur_best"], "verdict": c1["verdict"]},
            "planning_sharpe_U1": {k: data["U1"][k] for k in ("sharpe_net", "se", "post_mean", "post_sd")},
        },
        "objective": {
            "primary": "W_2027-12-31 >= b x W_2027-01-04 for the REAL book and for paper book B1, b = 1 + 1/(1 - 0.26) "
                       "= 2.351351 (x2 net of a 26 % tax on the year's net gain)",
            "knowledge": "one year of daily records under frozen rules: implementation shortfall, realised costs per "
                         "order and per unit of turnover, realised index Sharpe (descriptive), crypto funding yield, "
                         "operational reliability; for the choices of 2028",
            "declared_risk": "the policy is all-or-nothing by construction (X2_2027 Prop. 3): P(W_T < W_0/2) is about "
                             "1 - P(x2); the real capital can go to ~0 (turbo knock-out / ruin floor). Accepted by "
                             "the user at freeze (field user_acceptance)",
        },
        "user_decisions": {
            "real_capital_eur": "USER_DECISION: R in [0, 1000]; with a fixed fee F per order the fee fraction is F/R "
                                "(X2_2027 §3.4): below ~400 EUR with 2 EUR orders the probability drops by several "
                                "points",
            "vehicle": "USER_DECISION among vehicles.allowed (verified on the user's own account before freeze)",
            "broker_fee_per_order_eur": "USER_DECISION (read on the user's price list); sets the band of the rule",
            "user_acceptance": "USER_DECISION: free text, 'accetto la perdita del capitale reale'",
            "tax_rate_assumed": 0.26,
        },
        "calendar": {
            "timezone": "Europe/Rome",
            "start": "first trading day of 2027 of the vehicle (expected 2027-01-04): first decision at decision_time",
            "end": "last trading day of 2027 of the vehicle: position closed at decision_time; valuation = cash",
            "decision_time": "17:15 Europe/Rome on each trading day of the vehicle (US cash session open, before the "
                             "Xetra close); missed decision = no trade that day (hold)",
            "tau": "remaining trading days / 252 (the policy's time left)",
        },
        "instrument": {
            "exposure": "long S&P 500 (price index) in EUR",
            "reference_price": "S&P 500 index level at decision_time from ONE declared feed (USER_DECISION: broker "
                               "quote of the vehicle's underlying, or a public delayed feed); the same feed for every "
                               "paper book",
            "fx": "non-quanto vehicles add EURUSD risk: P&L recorded in EUR; the paper books use the same EUR P&L",
        },
        "vehicles": {
            "allowed": {
                "V1_turbo": "open-end turbo long certificates on the S&P 500 listed on SeDeX (Borsa Italiana); "
                            "outside the ESMA CFD caps (Q&A 5.10 of 2018, VERIFICATO on a summary; still outside after "
                            "the ESMA statement of 2026-02-24 = inference); knock-out = loss of that certificate "
                            "(VERIFICATO on the BNP brochure only); availability of S&P 500 turbos at 15-20x NOT "
                            "VERIFIED: check before freeze, a lower available leverage lowers the cap (cap 10: P ~0.44, "
                            "cap 5: ~0.26); choose at each rebalance the certificate whose leverage is "
                            "closest to the target notional / amount invested, knock-out distance >= 5 %; financing "
                            "Euribor 1M + issuer spread (spread NON TROVATO: read it on the KID before freeze)",
                "V2_cfd": "index CFD on the S&P 500 (ESMA cap 20:1 retail, 50 % close-out, negative balance "
                          "protection; VERIFICATO in PREMIA_X2 sources); only if the account allows it with the "
                          "real capital (IBKR margin-account minimum 2000 EUR, NON VERIFICATO)",
            },
            "excluded": ["Hyperliquid and any venue not authorised in the EEA (X2_2027 §5)",
                         "naked short options", "any instrument without a KID available to an Italian retail client"],
        },
        "policy_primary_B1": {
            "name": "P2_lock: constant volatility with stop at the target",
            "rule": "notional N_t = k_t W_t, k_t = min(x / sigma_hat_t, cap); x constant",
            "x": "USER_DECISION, default 2.5 (selected cell 3.02; P flat for x in [2, 4], x = 2.5 has the lowest ruin "
                 "at equal P: X2_2027 §6 point 7)",
            "code_reference": "backend/models/x2/sim.py (simulate, Policy('const_lock')): the daily recorder MUST call "
                              "the same function on its own records; its sha256 is part of the freeze",
            "cap": 20,
            "sigma_hat": "EWMA of squared daily (decision_time to decision_time) index returns, half-life 20 trading "
                         "days, started from the 60 trading days before 2027-01-04 (realised, computed on 2026-12-31)",
            "band": "trade only if |N_target - N_now| > band * max(|N_target|, |N_now|); band = 0.25, or 0.5 if the "
                    "fee per order exceeds 0.3 % of the real capital (amendment 1 results)",
            "stop_target": "if W net of the exit cost >= b W_0: close everything, stay in cash until year end",
            "ruin": "if W <= 0.01 W_0: close everything; the book is finished",
            "rounding": "notional rounded down to the vehicle's lot; a target below one lot = no position",
        },
        "safety_stops": [
            "feed missing or stale > 15 min at decision_time: no trade that day",
            "vehicle not quoted (market maker absent) at decision_time: retry once at 17:25, else no trade",
            "turbo knocked out: its value is 0; the next decision uses the remaining W",
            "venue changes a leverage limit: cap = min(new limit, 20), incident logged",
            "never add real capital during 2027; never withdraw except at the stop or at the end",
            "no discretionary order: any order not produced by the rule is an incident and is reported",
        ],
        "paper_books": {
            "B1": "primary policy on the reference price, cost model of the vehicle (mirror of the real book)",
            "B0_const_xstar": "constant x = sqrt(2 ln b) = 1.308, no stop (the user's formula)",
            "B_kelly": "constant x = planning Sharpe of U1 (Kelly), no stop",
            "B2_lock": "constant x = x_star_hit(planning s, b), stop at target",
            "B3_browne": "Browne digital replication x = phi(eta)/(Phi(eta) sqrt(tau)), eta = Phi^-1(W/b), cap 20, "
                         "band 0.25",
            "B4_three_level": "three-level claim, h = 0.55, q_loss = 0.15 (floor on part of the paths)",
            "B_digital": "one-shot: on 2027-01-04 buy on paper an OESX (Euro Stoxx 50) December-2027 call spread with "
                         "payoff/premium = b at the Eurex daily settlement prices (if a December-2027 series is "
                         "listed; NON VERIFICATO); held to expiry",
            "B_carry": "hedged BTC/ETH carry on paper: short perpetual (Kraken EEA) + long spot, L = 2, funding as "
                       "published by the venue every settlement; measures the 2027 funding yield",
            "B_btc_browne": "Browne on the BTC perpetual (Kraken EEA), cap 2 and cap 10 (two books)",
        },
        "costs_and_taxes": {
            "recorded": "every order: time, side, quantity, price, mid at decision_time, fee, financing charged",
            "paper_cost_model": "proportional 0.0005 per unit of notional turnover + the vehicle's financing spread "
                                "read on its KID (USER_DECISION; 2 %/yr in X2_2027) on the notional + the broker fee "
                                "per order (user_decisions)",
            "tax": "computed once on 2027-12-31 at 26 % on the year's net gain of the real book (category of "
                   "certificates / CFDs: NON VERIFICATO, X2_2027 §5); success is judged on W after this tax",
        },
        "daily_record": [
            "date", "decision_time_actual", "reference_price", "sigma_hat", "tau", "W_before", "x_target",
            "k_target", "N_target", "N_held_after", "orders", "fees", "financing", "W_after_close",
            "locked", "ruined", "feed_status", "incidents", "model_W_same_prices (B1 paper)",
        ],
        "endpoints": {
            "E1_primary": {"what": "success indicator W_T >= b, real book and B1",
                           "inference": "none: one Bernoulli draw; reported with the predicted P (Brier term)"},
            "E2_shortfall": {"what": "W_real - W_B1 per day and at the end (implementation shortfall)",
                             "inference": "mean daily difference with Newey-West SE; MDE declared at freeze from the "
                                          "number of orders (expected tens to a few hundred)"},
            "E3_costs": {"what": "realised cost per order and per unit of turnover vs the model (0.0005 + fee)",
                         "inference": "one-sample t on per-order costs; with n orders MDE ~ 2.5 sd/sqrt(n)"},
            "E4_index_sharpe": {"what": "realised Sharpe of the index excess return in 2027",
                                "inference": "descriptive only: SE ~ 1.0 in one year, MDE ~ 2.5 (alpha 5 % "
                                             "one-sided, power 80 %) against s ~ 0.33"},
            "E5_carry_yield": {"what": "funding yield of B_carry, net", "inference": "HAC mean; reported with SE"},
            "E6_operations": {"what": "share of decisions executed on time, feed incidents, knock-outs, cap hits"},
            "multiplicity": "E2, E3, E5 form one Benjamini-Hochberg family at q = 0.10; E1, E4, E6 descriptive",
        },
        "what_this_year_cannot_tell": [
            "whether the index Sharpe is 0, 0.3 or 0.6 (E4 is descriptive)",
            "whether P(x2) was 0.45 or 0.55 (E1 is one draw)",
        ],
        "theory_reference": {
            "ceiling_tax26_s_0_0p2_0p4": [r["ceiling"] for r in theory["rows"]
                                          if r["b"] == "tax26" and r["s"] in (0.0, 0.2, 0.4)],
        },
    }
    text = json.dumps(proto, indent=1, ensure_ascii=False)
    (HERE / "PROTOCOL_2027.draft.json").write_text(text + "\n")
    print(hashlib.sha256(text.encode()).hexdigest())


if __name__ == "__main__":
    main()
