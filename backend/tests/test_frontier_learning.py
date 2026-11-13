"""
DISCOVERY_FRONTIER §4–§5 — the Bayesian learner with a cost per bet: closed forms against quadrature and against a
discrete simulation, limits, adversarial cases. Synthetic checks with fixed seeds (not market evidence).
"""

import math

import numpy as np
import pytest
from scipy import integrate
from scipy.special import expit
from scipy.stats import norm

from models.frontier import learning as L

GRID = [(k, p) for k in (0.0, 0.05, 0.3, 0.6, 0.9) for p in (0.001, 0.02, 0.3, 0.5, 0.95)]


def _logit(p):
    return math.log(p / (1 - p))


def test_occupation_density_matches_direct_time_integration():
    for g in (0.3, 2.0, 15.0):
        for y in (-4.0, -0.5, 0.2, 3.0, 9.0):
            direct = integrate.quad(lambda u: norm.pdf(y, u, math.sqrt(2 * u)), 0, g, limit=400)[0]
            assert float(L._occupation(np.array(y), g)) == pytest.approx(direct, rel=1e-8, abs=1e-13)
    y = np.linspace(-30, 30, 13)
    assert np.allclose(L._occupation(y, math.inf), np.minimum(1.0, np.exp(y)))


@pytest.mark.parametrize("kappa,p0", GRID)
def test_closed_forms_equal_the_green_function_integrals(kappa, p0):
    x0 = _logit(p0)
    xs = -80.0 if kappa == 0 else _logit(kappa)

    def tuition_integrand(x):
        w = expit(x)
        return ((1 - kappa) ** 2 - max(w - kappa, 0.0) * (2 - kappa - w)) * min(1.0, math.exp(x - x0))

    def loss_integrand(x):
        w = expit(x)
        return max(w - kappa, 0.0) * (w + kappa) * min(1.0, math.exp(-(x - x0)))

    pts = sorted({x0, xs})
    c1 = integrate.quad(tuition_integrand, -90, 90, points=pts, limit=800)[0]
    l0 = integrate.quad(loss_integrand, -90, 90, points=pts, limit=800)[0]
    assert L.tuition(kappa, p0) == pytest.approx(c1, rel=1e-8, abs=1e-10)
    assert L.false_discovery_loss(kappa, p0) == pytest.approx(l0, rel=1e-8, abs=1e-10)


@pytest.mark.parametrize("kappa,p0", [(0.3, 0.05), (0.0, 0.2), (0.6, 0.01), (0.2, 0.7)])
def test_finite_horizon_converges_to_the_closed_forms(kappa, p0):
    g = 250.0
    assert (1 - kappa) ** 2 * g - L.learner_growth_real(g, kappa, p0) == pytest.approx(L.tuition(kappa, p0), abs=1e-6)
    assert L.learner_loss_null(g, kappa, p0) == pytest.approx(L.false_discovery_loss(kappa, p0), abs=1e-6)


def test_classical_limits_without_costs():
    for p0 in (0.01, 0.3, 0.9):
        assert L.tuition(0.0, p0) == pytest.approx(math.log(1 / p0))  # regret of a prior weight p0
        assert L.false_discovery_loss(0.0, p0) == pytest.approx(math.log(1 / (1 - p0)))
        # Bayes value at large G = p0 G − H(p0): oracle minus the entropy of the prior
        g = 300.0
        h = -p0 * math.log(p0) - (1 - p0) * math.log(1 - p0)
        assert L.bayes_value(g, 0.0, p0) == pytest.approx(p0 * g - h, abs=1e-5)
    assert L.sign_learning_cost(0.0) == pytest.approx(math.log(2))


def test_continuity_monotonicity_and_limits_in_the_cost():
    for p0 in (0.01, 0.2, 0.6):
        # the two branches agree at p0 = kappa
        eps = 1e-9
        assert L.tuition(p0 + eps, p0) == pytest.approx(L.tuition(p0 - eps, p0), abs=1e-6)
        assert L.false_discovery_loss(p0 + eps, p0) == pytest.approx(L.false_discovery_loss(p0 - eps, p0), abs=1e-6)
        ks = np.linspace(0.0, 0.999, 400)
        loss = [L.false_discovery_loss(float(k), p0) for k in ks]
        assert all(b <= a + 1e-12 for a, b in zip(loss, loss[1:]))  # a higher cost makes the learner more careful
        assert loss[-1] < 1e-5
        assert L.tuition(0.999, p0) < 1e-4  # nothing to learn when the oracle earns nothing
    # tuition grows like the log-odds gap when the prior is small
    assert L.tuition(0.3, 1e-6) - L.tuition(0.3, 1e-3) == pytest.approx(0.49 * (_logit(1e-3) - _logit(1e-6)), rel=1e-6)


def test_bayes_value_is_nonnegative_and_beats_fixed_alternatives():
    rng = np.random.default_rng(21)
    for _ in range(40):
        kappa, p0, g = rng.uniform(0, 0.95), rng.uniform(0.005, 0.9), rng.uniform(0.2, 30)
        v = L.bayes_value(g, kappa, p0)
        assert v >= -1e-9
        # "always trade as the oracle" and "never trade" are admissible and cannot do better on average
        always = p0 * (1 - kappa) ** 2 * g - (1 - p0) * (1 - kappa) * (1 + kappa) * g
        assert v >= max(always, 0.0) - 1e-7
        assert L.learner_growth_real(g, kappa, p0) <= (1 - kappa) ** 2 * g + 1e-9


def test_first_trade_probabilities():
    kappa, p0 = 0.4, 0.02
    d = L.dead_zone_distance(kappa, p0)
    assert d == pytest.approx(_logit(kappa) - _logit(p0))
    assert L.prob_ever_trade_null(kappa, p0) == pytest.approx(p0 * (1 - kappa) / (kappa * (1 - p0)))
    # first-passage law of u + sqrt(2) B_u to the level d: density of an inverse Gaussian (mean d, shape d^2/2)
    dens = lambda t: d / math.sqrt(4 * math.pi * t ** 3) * math.exp(-(d - t) ** 2 / (4 * t))  # noqa: E731
    for g in (0.5, 3.0, 12.0):
        assert L.prob_trade_by(g, kappa, p0) == pytest.approx(integrate.quad(dens, 0, g)[0], rel=1e-7)
    assert L.prob_trade_by(1e4, kappa, p0) == pytest.approx(1.0)
    assert L.prob_trade_by(1e4, kappa, p0, real=False) == pytest.approx(L.prob_ever_trade_null(kappa, p0), rel=1e-6)
    assert integrate.quad(lambda t: t * dens(t), 0, np.inf)[0] == pytest.approx(d, rel=1e-6)  # E[first trade] = d
    assert L.dead_zone_distance(0.1, 0.5) == 0.0 and L.prob_trade_by(0.0, 0.1, 0.5) == 1.0
    assert L.dead_time_periods(0.5, 0.01, 0.05) == pytest.approx(math.log(99) / 0.00125)


def test_discrete_bets_agree_with_the_diffusion_formulas():
    """600 Gaussian bets of Sharpe 0.1 (G = 3 nats), cost = 40 % of the gross edge, prior 10 %."""
    edge, sd, cost, p0, n = 0.002, 0.02, 0.0008, 0.10, 600
    real = L.simulate_learner(edge, sd, cost, p0, n, 60000, True, seed=31)
    null = L.simulate_learner(edge, sd, cost, p0, n, 60000, False, seed=32)
    g, kappa = real["information"], real["kappa"]
    assert g == pytest.approx(3.0) and kappa == pytest.approx(0.4)
    assert real["mean_log_wealth"] == pytest.approx(L.learner_growth_real(g, kappa, p0), abs=4 * real["se"] + 0.01)
    assert -null["mean_log_wealth"] == pytest.approx(L.learner_loss_null(g, kappa, p0), abs=4 * null["se"] + 0.002)
    # discrete monitoring can only miss crossings: the fraction that ever trades is below the continuous formula
    assert real["frac_traded"] == pytest.approx(L.prob_trade_by(g, kappa, p0), abs=0.03)
    assert null["frac_traded"] <= L.prob_trade_by(g, kappa, p0, real=False) + 0.005
    assert null["frac_traded"] <= L.prob_ever_trade_null(kappa, p0)


def test_ville_bound_holds_for_any_horizon_in_simulation():
    """P(a non-existent edge is ever traded) <= prior odds / threshold odds, whatever the number of bets."""
    edge, sd, cost, p0 = 0.004, 0.02, 0.002, 0.05
    bound = L.prob_ever_trade_null(cost / edge, p0)
    for n in (200, 2000):
        out = L.simulate_learner(edge, sd, cost, p0, n, 40000, False, seed=40 + n)
        assert out["frac_traded"] <= bound + 3 * math.sqrt(bound / 40000)


def test_bayes_value_without_costs_is_the_learnable_information():
    """§2 meets §4: at kappa = 0 the Bayes learner's wealth is the mixture likelihood ratio, so its value is
    D = E_M log(1 − p0 + p0 L_G), with log L_G ~ N(±G, 2G)."""
    for p0, g in [(0.1, 2.0), (0.5, 0.7), (0.02, 9.0)]:
        s = math.sqrt(2 * g)

        def d_side(sign):
            f = lambda x: math.log(1 - p0 + p0 * math.exp(x)) * norm.pdf(x, sign * g, s)  # noqa: E731
            return integrate.quad(f, sign * g - 12 * s, sign * g + 12 * s, limit=400)[0]

        d = p0 * d_side(+1) + (1 - p0) * d_side(-1)
        assert L.bayes_value(g, 0.0, p0) == pytest.approx(d, abs=2e-7)
        for kappa in (0.2, 0.6):
            assert L.bayes_value(g, kappa, p0) < d  # a cost per bet only removes value


def test_edges_that_die_before_being_learnt():
    """Cor. 5.3: G <= d  ⇒  growth | real <= (1 − kappa)^2 G P(first passage <= G), and P <= e^(−(d−G)^2/4G)."""
    for kappa, p0 in [(0.3, 0.01), (0.5, 0.001), (0.2, 0.05)]:
        d = L.dead_zone_distance(kappa, p0)
        for g in np.linspace(0.05, 1.0, 7) * d:
            w1 = L.learner_growth_real(float(g), kappa, p0)
            exact = L.first_passage_prob(float(g), d)
            assert exact == pytest.approx(L.prob_trade_by(float(g), kappa, p0), rel=1e-12)
            assert w1 <= (1 - kappa) ** 2 * g * exact + 1e-12
            assert exact <= L.late_learning_fraction(float(g), d) + 1e-12
    assert L.late_learning_fraction(1.0, 6.0) == pytest.approx(math.exp(-25 / 4))
    assert L.late_learning_fraction(7.0, 6.0) == 1.0


def test_k_candidates_with_costs_bonferroni_emerges():
    """Thm 4.5 on 40 candidates, 800 discrete bets of Sharpe 0.1 (G = 4 nats), cost 40 % of the edge, p0 = 0.2."""
    edge, sd, cost, p0, k, n = 0.002, 0.02, 0.0008, 0.2, 40, 800
    a_k = L.needle_dead_zone(cost / edge, p0, k)
    assert a_k == pytest.approx(math.log(k) + math.log(0.4 / 0.6) + math.log(4))
    bound_false = L.false_candidates_bound(cost / edge, p0, k)
    assert bound_false == pytest.approx(0.25 * 1.5 * 39 / 40)
    real = L.simulate_needle_learner(edge, sd, cost, p0, k, n, 6000, True, seed=71)
    null = L.simulate_needle_learner(edge, sd, cost, p0, k, n, 6000, False, seed=72)
    g, kappa = real["information"], real["kappa"]
    # (ii) no candidate is ever traded below its own threshold a_K (algebra, holds on every path)
    assert real["min_loglr_when_traded"] >= a_k - 1e-9 and null["min_loglr_when_traded"] >= a_k - 1e-9
    # (iii) expected number of false candidates ever traded: bounded by prior odds / threshold odds, whatever K
    assert real["mean_false_ever_traded"] <= bound_false + 0.02
    assert null["mean_false_ever_traded"] <= L.false_candidates_bound(cost / edge, p0, k, real=False) + 0.02
    assert L.false_candidates_bound(cost / edge, p0, 10 ** 9, real=False) == pytest.approx(0.375)  # no K in it
    # (iv) growth on a real edge is below the oracle times the first-passage probability; never positive on a null
    cap = (1 - kappa) ** 2 * g * L.first_passage_prob(g, a_k)
    assert real["mean_log_wealth"] <= cap + 3 * real["se"]
    assert null["mean_log_wealth"] <= 0.0
    # more candidates: the same information is worth less (one candidate: no log K in the threshold)
    one = L.simulate_needle_learner(edge, sd, cost, p0, 1, n, 6000, True, seed=73)
    assert one["mean_log_wealth"] > real["mean_log_wealth"] + 5 * (one["se"] + real["se"])
    assert one["mean_log_wealth"] == pytest.approx(L.learner_growth_real(g, kappa, p0), abs=4 * one["se"] + 0.02)


def test_unknown_sign_and_gaussian_prior():
    for kappa in (0.0, 0.3, 0.7):
        g = 80.0
        gap = (1 - kappa) ** 2 * g - L.sign_learner_growth(g, kappa)
        assert gap == pytest.approx(L.sign_learning_cost(kappa), abs=2e-5)
    assert L.sign_threshold(0.5) == pytest.approx(math.log(3))
    # small lifetime information: the learner keeps ~ G^2 (symmetric prior, no cost)
    assert L.sign_learner_growth(0.01, 0.0) == pytest.approx(0.01 ** 2, rel=0.08)
    assert L.gaussian_prior_growth(0.01) == pytest.approx(0.01 ** 2, rel=0.03)
    assert L.gaussian_prior_growth(50.0) == pytest.approx(50 - 0.5 * math.log(101))


def test_decaying_edge():
    assert L.decaying_oracle_fraction(0.0) == 1.0 and L.decaying_oracle_fraction(1.0) == 0.0
    for k0 in (0.05, 0.2, 0.5, 0.9):
        direct = integrate.quad(lambda s: (1 - k0 / math.sqrt(s)) ** 2, k0 * k0, 1.0)[0]
        assert L.decaying_oracle_fraction(k0) == pytest.approx(direct, rel=1e-9)
    assert L.decaying_oracle_fraction(0.2) == pytest.approx(0.449, abs=1e-3)
    # a learner with prior 1 is the oracle; a sceptical one gets less
    g, k0 = 6.0, 0.2
    kap = L.decaying_kappa(k0, g)
    full = L.profile_growth_real(g, kap, 1 - 1e-12, n_nodes=200)
    assert full == pytest.approx(g * L.decaying_oracle_fraction(k0), rel=2e-3)
    assert L.profile_growth_real(g, kap, 0.05) < 0.6 * full
    # constant profile reproduces the stationary formula
    assert L.profile_growth_real(4.0, lambda u: 0.3, 0.1, n_nodes=160) == pytest.approx(
        L.learner_growth_real(4.0, 0.3, 0.1), rel=2e-3)


def test_adversarial_misspecified_edge_size_can_lose_money_on_a_real_edge():
    """Outside the hypotheses: the learner believes an edge 4x the true one. The posterior is wrong and the realised
    growth on a REAL (smaller) edge is negative: Thm 4.2–4.3 are statements about a correctly specified size."""
    out = L.simulate_learner(0.0005, 0.02, 0.0004, 0.5, 4000, 20000, True, seed=50, believed_edge=0.002)
    assert out["mean_log_wealth"] < 0


def test_input_validation():
    with pytest.raises(L.LearningInputError):
        L.tuition(1.0, 0.5)
    with pytest.raises(L.LearningInputError):
        L.false_discovery_loss(0.5, 0.0)
    with pytest.raises(L.LearningInputError):
        L.simulate_learner(0.0, 0.02, 0.0, 0.5, 10, 10, True)
