"""Regenerates the numerical tables quoted in docs/research/DISCOVERY_FRONTIER.md (fixed seeds, synthetic only).

    cd backend && PYTHONPATH=. python ../docs/research/frontier/make_tables.py > ../docs/research/frontier/tables.txt

Every number is a check of the mathematics (closed forms against quadrature / Monte Carlo); none is market evidence.
"""
import math

import numpy as np

from models.frontier import evidence as E
from models.frontier import learning as L
from models.frontier import needle as N
from models.frontier import transfer as T

print("== T1 Gaussian needle: lower (G-logK)^+, exact D (Monte Carlo), Thm 3.1 integral, Cor 3.2 closed bound")
for K in (100, 10000):
    lam = math.log(K)
    for r in (0.5, 0.8, 1.0, 1.25, 2.0):
        G = r * lam
        mc = N.gaussian_exact_mc(G, K, n_draws=60000 if K <= 100 else 24000, seed=7)
        print(f"K={K:6d} G/logK={r:4} G={G:6.2f} lower={N.lower(G, K):6.3f} exact={mc['value']:6.3f}+-{mc['se']:.3f} "
              f"integral={N.gaussian_upper_integral(G, K):6.3f} closed={N.gaussian_upper_closed(G, K):6.3f}")
print("== T2 learnable share D/G (closed bound) at G = r log K")
for K in (1e2, 1e4, 1e8, 1e16):
    row = [f"r={r}: {N.gaussian_upper_closed(r * math.log(K), K) / (r * math.log(K)):.4f}" for r in (0.3, 0.5, 0.8)]
    row += [f"r={r}: [{N.lower(r * math.log(K), K) / (r * math.log(K)):.3f}, "
            f"{N.gaussian_upper_closed(r * math.log(K), K) / (r * math.log(K)):.3f}]" for r in (1.5, 2.0, 4.0)]
    print(f"K={K:.0e}  " + "  ".join(row))
print("== T3 lottery family, K = 1000 (lump = log-likelihood ratio when the event happens)")
for q, lump in ((0.02, 40.0), (0.05, 40.0), (0.2, 40.0), (0.05, math.log(100.0))):
    o = N.lottery(q, q * math.exp(-lump), 1000)
    print(f"q={q:5} lump={lump:6.2f} oracle G={o['oracle']:7.4f} D={o['learnable']:7.4f} (G-logK)^+={o['lower']:6.3f} "
          f"call={o['call']:7.4f} drag={o['others_drag']:6.4f} upper={o['upper']:7.4f} penalty G-D={o['penalty']:6.4f} "
          f"q logK={q * math.log(1000):6.4f}")
print("== T4 learner with a cost per bet: d, likelihood ratio needed, tuition C1, C1/(1-k)^2, false-discovery loss L0,")
print("   P(a non-existent edge is ever traded)")
for p0 in (0.5, 0.1, 0.01, 0.001):
    for k in (0.0, 0.2, 0.5, 0.8):
        d = L.dead_zone_distance(k, p0)
        print(f"p0={p0:5} kappa={k:3} d={d:6.3f} LR={math.exp(d):8.1f} C1={L.tuition(k, p0):6.3f} "
              f"C1/(1-k)^2={L.tuition(k, p0) / (1 - k) ** 2:6.3f} L0={L.false_discovery_loss(k, p0):8.5f} "
              f"P0={L.prob_ever_trade_null(k, p0):7.4f}")
print("== T5 finite lifetime information G: P(first trade | real), P(first trade | null), growth | real, oracle, share,")
print("   loss | null, Bayes value")
for (p0, k) in ((0.1, 0.3), (0.01, 0.3)):
    d = L.dead_zone_distance(k, p0)
    for G in (1, 3, 6, 10, 20):
        w = L.learner_growth_real(G, k, p0)
        print(f"p0={p0} kappa={k} d={d:.2f} G={G:3} P1={L.prob_trade_by(G, k, p0):.3f} "
              f"P0={L.prob_trade_by(G, k, p0, False):.4f} W1={w:7.4f} oracle={(1 - k) ** 2 * G:6.3f} "
              f"share={w / ((1 - k) ** 2 * G):.3f} loss0={L.learner_loss_null(G, k, p0):.5f} "
              f"V={L.bayes_value(G, k, p0):.5f} cap={(1 - k) ** 2 * G * L.late_learning_fraction(G, d):.4f}")
print("== T6 unknown sign: threshold on |log-odds|, cost of learning C(kappa), C/(1-kappa)^2")
for k in (0, 0.2, 0.5, 0.8, 0.95):
    print(f"kappa={k:4} threshold={L.sign_threshold(k):.3f} C={L.sign_learning_cost(k):.4f} "
          f"C/(1-k)^2={L.sign_learning_cost(k) / (1 - k) ** 2:.3f}")
print("== T7 exponentially decaying edge (lifetime information G = 6, prior 0.1): oracle fraction F(kappa0),")
print("   learner share of G, stationary learner share of G (same kappa, no decay)")
for k0 in (0.05, 0.1, 0.2, 0.3, 0.5):
    G = 6.0
    print(f"kappa0={k0:4} F={L.decaying_oracle_fraction(k0):.4f} "
          f"learner={L.profile_growth_real(G, L.decaying_kappa(k0, G), 0.1) / G:.4f} "
          f"stationary={L.learner_growth_real(G, k0, 0.1) / G:.4f}")
print("== T8 minimum provable edge (5 % size, 80 % power): information needed (nats), wealth factor of the frictionless")
print("   oracle, daily and annualised Sharpe, full-Kelly growth in % per day")
for T_, lab in ((1827, "discovery 2020-2024"), (577, "validation 2025-01..2026-07")):
    for K in (1, 10, 100, 1000):
        for two in (True, False):
            g = E.required_information(n_trials=K, two_sided=two)
            sr = E.min_provable_sharpe(T_, n_trials=K, two_sided=two)
            print(f"{lab:28} T={T_} K={K:5} {'two-sided' if two else 'one-sided'} G_min={g:5.2f} x{math.exp(g):9.0f} "
                  f"SR_day={sr:.4f} SR_ann={sr * math.sqrt(365):.2f} g={100 * sr * sr / 2:.3f} %/day")
print("   model-free necessary evidence d(1-beta||alpha): "
      + ", ".join(f"({a},{b}): {E.evidence_needed(a, b):.3f}" for a, b in ((0.05, 0.2), (0.01, 0.2), (0.001, 0.2))))
print("   power of the validation window (one-sided 5 %) for annualised Sharpe 1, 1.5, 2: "
      + ", ".join(f"{E.power(577 * sr * sr / 365 / 2, two_sided=False):.3f}" for sr in (1.0, 1.5, 2.0)))
print("   target log(1.01)/day at full Kelly: daily Sharpe "
      f"{math.sqrt(2 * math.log(1.01)):.4f}, days needed two-sided K=1: "
      f"{E.lifetime_needed(math.sqrt(2 * math.log(1.01))):.0f}, K=100: "
      f"{E.lifetime_needed(math.sqrt(2 * math.log(1.01)), n_trials=100):.0f}")
print("== T9 deflated-Sharpe benchmark E[max of K nulls] in standard errors, its information, share of log K")
for K in (10, 100, 1000, 10 ** 6, 10 ** 12):
    b = E.expected_max_null_sharpe(K, 1.0)
    print(f"K={K:14d} E max={b:.3f} information={b * b / 2:.3f} log K={math.log(K):.3f} share={b * b / 2 / math.log(K):.3f}")
print("   Sharpe deflation SR_eff^2 = SR^2 - 2 log K / T, T = 5 years: "
      + ", ".join(f"K={K}: SR*={math.sqrt(2 * math.log(K) / 5):.2f}" for K in (10, 100, 1000)))
print("== T10 breadth with equicorrelated residuals: common signal N/(1+(N-1)rho), idiosyncratic tr(R^-1)")
for n, rho in ((15, 0.72), (160, 0.53), (249, 0.55), (391, 0.55), (391, 0.62)):
    print(f"N={n:4} rho={rho} common={E.breadth_common_signal(n, rho):6.2f} idiosyncratic="
          f"{E.breadth_idiosyncratic_signal(n, rho):8.1f}")
print("== T11 a-priori gate of an event design (one-sided 5 %, 80 % power): n events, clustering sum m^2/n, within-day")
print("   correlation, effect and sd per event -> design effect, effective n, information, power, verdict")
designs = [
    ("F1 p1_lo unhedged, sd 8 %", 4635, 10.77, 0.55, 0.0048, 0.08),
    ("F1 p1_lo unhedged, sd 5.7 %", 4635, 10.77, 0.55, 0.0048, 0.057),
    ("same events, market-hedged (rho_w ~ 0.05, sd x sqrt(1-0.55))", 4635, 10.77, 0.05, 0.0048, 0.057 * math.sqrt(0.45)),
    ("same, hedged, effect 0.2 %", 4635, 10.77, 0.05, 0.0020, 0.057 * math.sqrt(0.45)),
    ("delta-neutral carry, sd 0.5 %", 4635, 10.77, 0.30, 0.0048, 0.005),
    ("F1 p1_hi unhedged, sd 8 %", 4771, 48.84, 0.55, 0.0048, 0.08),
]
for name, n, m2, rho, mean, sd in designs:
    deff = 1 + rho * (m2 - 1)
    g = E.information_from_events(n, mean, sd, deff)
    gate = E.design_gate(g)
    print(f"{name:62} deff={deff:6.2f} n_eff={n / deff:7.0f} G={g:7.2f} power={gate['power']:.3f} {gate['verdict']}")
print("== T12 one learner, discrete bets (600 bets of Sharpe 0.1, cost 40 % of the edge, prior 0.1): simulation vs theory")
real = L.simulate_learner(0.002, 0.02, 0.0008, 0.10, 600, 60000, True, seed=31)
null = L.simulate_learner(0.002, 0.02, 0.0008, 0.10, 600, 60000, False, seed=32)
g, k = real["information"], real["kappa"]
print(f"real: growth {real['mean_log_wealth']:.4f}+-{real['se']:.4f} (theory {L.learner_growth_real(g, k, 0.1):.4f}), "
      f"traded {real['frac_traded']:.3f} (continuous-time formula {L.prob_trade_by(g, k, 0.1):.3f})")
print(f"null: growth {null['mean_log_wealth']:.5f}+-{null['se']:.5f} (theory {-L.learner_loss_null(g, k, 0.1):.5f}), "
      f"traded {null['frac_traded']:.4f} (formula {L.prob_trade_by(g, k, 0.1, False):.4f}; ever "
      f"{L.prob_ever_trade_null(k, 0.1):.4f})")
mis = L.simulate_learner(0.0005, 0.02, 0.0004, 0.5, 4000, 20000, True, seed=50, believed_edge=0.002)
ok = L.simulate_learner(0.0005, 0.02, 0.0004, 0.5, 4000, 20000, True, seed=50)
print(f"misspecified size (believed 4x the true edge): growth on a REAL edge {mis['mean_log_wealth']:.3f}; "
      f"correctly specified: {ok['mean_log_wealth']:.4f}")
print("== T13 K candidates with a cost per bet (Thm 4.5): 800 bets of Sharpe 0.1 (G = 4), cost 40 %, p0 = 0.2")
for K in (1, 10, 40, 160):
    out = L.simulate_needle_learner(0.002, 0.02, 0.0008, 0.2, K, 800, 4000, True, seed=71)
    nul = L.simulate_needle_learner(0.002, 0.02, 0.0008, 0.2, K, 800, 4000, False, seed=72)
    a = L.needle_dead_zone(0.4, 0.2, K)
    cap = 0.36 * 4.0 * L.first_passage_prob(4.0, a)
    print(f"K={K:4} a_K={a:5.2f} growth|real={out['mean_log_wealth']:.4f}+-{out['se']:.4f} cap={cap:.4f} "
          f"real traded={out['frac_real_traded']:.3f} false ever traded: {out['mean_false_ever_traded']:.4f} (real), "
          f"{nul['mean_false_ever_traded']:.4f} (null); bounds {L.false_candidates_bound(0.4, 0.2, K):.4f} / "
          f"{L.false_candidates_bound(0.4, 0.2, K, real=False):.4f}; "
          f"min log-LR when traded={min(out['min_loglr_when_traded'], nul['min_loglr_when_traded']):.2f}")
print("== T14 transfer, synthetic perp/spot pair (phi = 0.9 per step, basis shock 8 bp): lowest basis decile")
for load, name in ((0.1, "perp price leg unpredictable (edge = carry)"), (0.0, "spot unpredictable")):
    m = T.simulate_two_leg_market(2_000_000, phi=0.9, sd_factor=0.002, sd_basis_shock=0.0008, spot_loading=load,
                                  seed=62)
    b = m["basis"]
    lo = b <= np.quantile(b, 0.1)
    print(f"{name:44} basis={1e4 * b[lo].mean():7.2f} bp  E db={1e4 * m['basis_change'][lo].mean():6.2f}  "
          f"perp price={1e4 * m['r_perp'][lo].mean():6.2f}  carry={1e4 * m['carry_perp'][lo].mean():6.2f}  "
          f"spot={1e4 * m['r_spot'][lo].mean():6.2f}  predicted spot={1e4 * load * b[lo].mean():6.2f} bp")
rng = np.random.default_rng(64)
x = rng.integers(0, 5, 600_000)
f = np.array([-0.004, -0.001, 0.0, 0.001, 0.004])[x] + 0.01 * rng.standard_normal(600_000)
for beta, noise in ((1.0, 0.002), (0.7, 0.01), (1.3, 0.02)):
    rb = beta * f + noise * rng.standard_normal(600_000)
    rho = np.corrcoef(f, rb)[0, 1]
    print(f"factor transfer beta={beta} rho={rho:.3f}: eta2(B|X)={T.eta_squared(rb, x):.5f} "
          f"rho^2 eta2(F|X)={T.factor_transfer(T.eta_squared(f, x), rho):.5f}")
