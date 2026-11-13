"""
DISCOVERY_FRONTIER §2 and §6 — growth <= learnable information, testing bounds, Gaussian requirements, breadth.
Synthetic checks of the mathematics with fixed seeds (not market evidence).
"""

import math

import numpy as np
import pytest
from scipy.stats import norm

from models.frontier import evidence as E


def _laws(rng, k, n, conc=1.0):
    return rng.dirichlet(np.ones(n) * conc, size=k)


# ── Thm 2.1: no wealth ratio grows faster than the evidence ─────────────────────────────────────────
def test_growth_never_exceeds_kl_for_any_supermartingale_ratio():
    rng = np.random.default_rng(1)
    worst = -math.inf
    for _ in range(300):
        n = int(rng.integers(2, 9))
        p0, p = _laws(rng, 2, n, rng.uniform(0.3, 3.0))
        # a random admissible wealth ratio: R = (strategy law / null law) * exp(−cost), any cost >= 0
        q = rng.dirichlet(np.ones(n))
        ratio = q / p0 * math.exp(-rng.uniform(0, 0.5))
        assert E.is_supermartingale_under(p0, ratio)
        worst = max(worst, E.expected_log_wealth(p, ratio) - E.kl(p, p0))
    assert worst <= 1e-12


def test_bayes_bettor_attains_the_learnable_information_exactly():
    rng = np.random.default_rng(2)
    for _ in range(100):
        k, n = int(rng.integers(2, 6)), int(rng.integers(2, 8))
        hyp = _laws(rng, k, n)
        p0 = rng.dirichlet(np.ones(n))
        prior = rng.dirichlet(np.ones(k))
        b = E.information_budget(hyp, p0, prior)
        m = E.mixture(hyp, prior)
        # the mixture bettor has wealth ratio dM/dP0; its prior-averaged growth is D
        got = sum(prior[i] * E.expected_log_wealth(hyp[i], m / p0) for i in range(k))
        assert got == pytest.approx(b["learnable"], abs=1e-12)
        assert b["learnable"] == pytest.approx(b["oracle"] - b["identify"], abs=1e-12)
        assert 0 <= b["identify"] <= math.log(k) + 1e-12
        # any other strategy does worse on average (Gibbs)
        q = rng.dirichlet(np.ones(n))
        other = sum(prior[i] * E.expected_log_wealth(hyp[i], q / p0) for i in range(k))
        assert other <= b["learnable"] + 1e-12


def test_counterexample_cash_beats_buy_and_hold_without_information():
    """Thm 2.1 needs the benchmark to be the numéraire under the null. Against buy-and-hold of a driftless asset the
    ratio (half in cash)/(buy-and-hold) has E_0 > 1: a positive log out-performance with zero information."""
    r = np.array([-0.06, 0.06])
    p0 = np.array([0.5, 0.5])  # martingale price: no information anywhere
    ratio = (1 + 0.5 * r) / (1 + r)
    assert not E.is_supermartingale_under(p0, ratio)
    drag = E.expected_log_wealth(p0, ratio)
    assert drag > 0
    assert drag == pytest.approx(3 * 0.06 ** 2 / 8, rel=0.02)  # ~ (3/8) sigma^2 per period
    # the overlay account (active position −1/2 against cash) IS a supermartingale under the same null
    assert E.is_supermartingale_under(p0, 1 - 0.5 * r)


# ── Thm 2.3: no test beats the learnable information ───────────────────────────────────────────────
def test_testing_lower_bounds_hold_and_bretagnolle_huber_is_not_vacuous():
    rng = np.random.default_rng(3)
    for _ in range(300):
        n = int(rng.integers(2, 10))
        p0, m = _laws(rng, 2, n, rng.uniform(0.2, 5.0))
        d = E.kl(m, p0)
        best = E.best_test_error_sum(p0, m)
        assert best >= 1 - math.sqrt(d / 2) - 1e-12
        assert best >= 0.5 * math.exp(-d) - 1e-12
        assert E.testing_lower_bound(d) <= best + 1e-12
    assert E.testing_lower_bound(8.0) == pytest.approx(0.5 * math.exp(-8.0))  # Pinsker is vacuous there


# ── Prop. 6.1: Gaussian shift ──────────────────────────────────────────────────────────────────────
def test_required_information_is_the_neyman_pearson_frontier():
    g = E.required_information(alpha=0.05, beta=0.20, two_sided=False)
    assert g == pytest.approx((norm.isf(0.05) + norm.isf(0.20)) ** 2 / 2)
    # simulate the likelihood-ratio test of N(0,1)^n against N(m,1)^n with ||m||^2 / 2 = g
    rng = np.random.default_rng(4)
    s = math.sqrt(2 * g)
    z0 = rng.standard_normal(400_000)
    z1 = z0 + s
    thr = norm.isf(0.05)
    assert (z0 > thr).mean() == pytest.approx(0.05, abs=0.002)
    assert (z1 > thr).mean() == pytest.approx(0.80, abs=0.003)
    assert E.power(g, alpha=0.05, two_sided=False) == pytest.approx(0.80, abs=1e-9)


def test_headline_numbers_of_the_document():
    assert E.required_information() == pytest.approx(3.924, abs=2e-3)
    assert E.required_information(n_trials=100) == pytest.approx(9.34, abs=1e-2)
    days = 1827  # 2020-01-01 .. 2024-12-31
    assert E.min_provable_sharpe(days) * math.sqrt(365) == pytest.approx(1.25, abs=0.01)
    assert E.min_provable_sharpe(days, n_trials=100) * math.sqrt(365) == pytest.approx(1.93, abs=0.01)
    assert E.min_provable_sharpe(577, two_sided=False) * math.sqrt(365) == pytest.approx(1.98, abs=0.01)
    # an edge worth log(1.01) a day at full Kelly has daily Sharpe sqrt(2 g)
    sr = math.sqrt(2 * math.log(1.01))
    assert E.lifetime_needed(sr) == pytest.approx(394, abs=2)
    assert E.lifetime_needed(sr, n_trials=100) == pytest.approx(939, abs=3)


def test_deflated_sharpe_benchmark_matches_the_expected_maximum_and_the_needle_boundary():
    rng = np.random.default_rng(5)
    shares = []
    for k in (10, 100, 1000):
        sim = rng.standard_normal((20000, k)).max(axis=1).mean()
        bench = E.expected_max_null_sharpe(k, 1.0)  # T = 1: units of one standard error
        assert bench == pytest.approx(sim, abs=0.03)
        shares.append(0.5 * bench ** 2 / math.log(k))
    # the information of a Sharpe ratio sitting at the benchmark is BELOW log K and approaches it slowly:
    # the two thresholds agree to leading order only (0.54, 0.70, 0.76 of log K at K = 10, 100, 1000)
    assert shares == pytest.approx([0.54, 0.70, 0.76], abs=0.01)
    assert E.expected_max_null_sharpe(1e12, 1.0) ** 2 / 2 / math.log(1e12) > 0.88


# ── Prop. 6.3: breadth with dependence ─────────────────────────────────────────────────────────────
def test_effective_breadth_closed_forms():
    for n, rho in [(5, 0.3), (50, 0.55), (300, 0.6)]:
        r = E.equicorrelated(n, rho)
        assert E.effective_breadth(r, r) == pytest.approx(n)
        assert E.effective_breadth(r, np.ones((n, n))) == pytest.approx(E.breadth_common_signal(n, rho))
        assert E.breadth_common_signal(n, rho) < 1 / rho
        assert E.effective_breadth(r, np.eye(n)) == pytest.approx(E.breadth_idiosyncratic_signal(n, rho))
        assert E.breadth_idiosyncratic_signal(n, rho) >= n
    assert E.breadth_common_signal(300, 0.55) == pytest.approx(1.81, abs=0.01)  # crypto calibration of §6.4


def test_information_rate_is_the_kl_of_the_panel_and_transfer_coefficient_is_cauchy_schwarz():
    rng = np.random.default_rng(6)
    n = 6
    a = rng.standard_normal((n, n))
    sigma = a @ a.T + n * np.eye(n)
    mu = rng.standard_normal(n) * 0.1
    # KL(N(mu, S) || N(0, S)) = mu' S^-1 mu / 2
    assert E.information_rate(np.outer(mu, mu), sigma) == pytest.approx(0.5 * mu @ np.linalg.solve(sigma, mu))
    best = np.linalg.solve(sigma, mu)
    assert E.transfer_coefficient_sq(best, mu, sigma) == pytest.approx(1.0)
    for _ in range(200):
        w = rng.standard_normal(n)
        assert E.transfer_coefficient_sq(w, mu, sigma) <= 1 + 1e-12
    # long-only equal weights on a long-short alpha lose almost everything
    mu_ls = np.array([1, -1, 1, -1, 1, -1]) * 0.01
    assert E.transfer_coefficient_sq(np.ones(n), mu_ls, np.eye(n)) == pytest.approx(0.0, abs=1e-12)


def test_design_effect_matches_simulation():
    rng = np.random.default_rng(7)
    sizes = np.array([1, 1, 2, 5, 20, 40])
    rho = 0.5
    deff = E.design_effect(sizes, rho)
    assert deff == pytest.approx(1 + rho * ((sizes ** 2).sum() / sizes.sum() - 1))
    reps = 40000
    tot = np.zeros(reps)
    for m in sizes:
        common = rng.standard_normal(reps)
        tot += (math.sqrt(rho) * common[:, None] + math.sqrt(1 - rho) * rng.standard_normal((reps, m))).sum(axis=1)
    var_mean = (tot / sizes.sum()).var()
    assert var_mean * sizes.sum() == pytest.approx(deff, rel=0.03)
    assert E.information_from_events(786, 0.0048, 0.08) == pytest.approx(1.41, abs=0.01)


def test_evidence_needed_by_a_test_is_the_binary_divergence():
    """Thm 2.3(c): for EVERY test, d(power || size) <= KL(alternative || null); and the Gaussian frontier obeys it."""
    rng = np.random.default_rng(8)
    for _ in range(300):
        n = int(rng.integers(2, 10))
        p0, m = _laws(rng, 2, n, rng.uniform(0.3, 3.0))
        t = E.size_and_power(p0, m, rng.random(n) < 0.5)
        assert E.binary_kl(t["power"], t["size"]) <= E.kl(m, p0) + 1e-12
    for alpha, beta in [(0.05, 0.2), (0.01, 0.1), (1e-4, 0.5)]:
        need = E.evidence_needed(alpha, beta)
        assert need >= (1 - beta) * math.log(1 / alpha) - math.log(2) - 1e-12
        assert need <= E.required_information(alpha, beta, two_sided=False)  # the Gaussian test cannot beat it
    assert E.evidence_needed(0.05, 0.2) == pytest.approx(1.906, abs=1e-3)


def test_sharpe_deflation_and_design_gate():
    # 100 trials on 5 years: an annualised Sharpe below sqrt(2 log 100 / 5) = 1.36 leaves nothing to a learner
    days = 5 * 365
    assert math.sqrt(2 * math.log(100) / 5) == pytest.approx(1.357, abs=1e-3)
    assert E.deflated_sharpe_sq(1.25 / math.sqrt(365), days, 100) == 0.0
    eff = math.sqrt(E.deflated_sharpe_sq(1.5 / math.sqrt(365), days, 100) * 365)
    assert eff == pytest.approx(math.sqrt(1.5 ** 2 - 2 * math.log(100) / 5), abs=1e-9)
    assert E.deflated_sharpe_sq(0.1, 100, 1) == pytest.approx(0.01)
    # the F1-like design of §6.5: 4635 events, design effect 6.37, 0.48 % per event against 8 % or 5.7 % sd
    for sd, expect in ((0.08, "NON PROVABILE"), (0.057, "NON PROVABILE")):
        g = E.information_from_events(4635, 0.0048, sd, design=6.37)
        gate = E.design_gate(g)
        assert gate["verdict"] == expect and gate["power"] < 0.8
    assert E.design_gate(E.information_from_events(4635, 0.0048, 0.038, design=1.0))["verdict"] == "PROVABILE"


def test_input_validation():
    with pytest.raises(E.EvidenceInputError):
        E.evidence_needed(0.5, 0.9)
    assert E.binary_kl(0.5, 0.0) == math.inf
    with pytest.raises(E.EvidenceInputError):
        E.kl([0.5, 0.6], [0.5, 0.5])
    with pytest.raises(E.EvidenceInputError):
        E.required_information(alpha=0.0)
    with pytest.raises(E.EvidenceInputError):
        E.equicorrelated(3, 1.0)
    assert E.kl([1.0, 0.0], [0.0, 1.0]) == math.inf
    assert E.lifetime_needed(0.0) is None
