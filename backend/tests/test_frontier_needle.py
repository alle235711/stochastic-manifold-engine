"""
DISCOVERY_FRONTIER §3 — one real edge among K candidates: bounds of Thm 3.1 / Cor. 3.2, the lottery family, the
necessity of the orthogonality hypothesis. Synthetic checks with fixed seeds (not market evidence).
"""

import math

import numpy as np
import pytest

from models.frontier import evidence as E
from models.frontier import needle as N


def test_gaussian_bounds_bracket_the_exact_value():
    for k, g in [(10, 0.5), (10, 4.0), (100, 2.0), (100, 4.6), (100, 9.0), (1000, 5.0), (1000, 9.0)]:
        mc = N.gaussian_exact_mc(g, k, n_draws=30000, seed=11)
        lo, up_i, up_c = N.lower(g, k), N.gaussian_upper_integral(g, k), N.gaussian_upper_closed(g, k)
        assert lo - 4 * mc["se"] <= mc["value"] <= up_i + 4 * mc["se"], (k, g, mc, lo, up_i)
        assert up_i <= up_c + 1e-9
        assert up_c <= g + 1e-12


def test_closed_bound_dominates_the_integral_on_a_grid():
    for k in (2, 10, 1e3, 1e6, 1e12):
        for g in np.linspace(0.01, 3 * math.log(k) + 5, 60):
            assert N.gaussian_upper_integral(float(g), k) <= N.gaussian_upper_closed(float(g), k) + 1e-9


def test_phase_transition_sharpens_with_k():
    """At G = r log K the learnable share D/G goes to 0 for r < 1 and to 1 − 1/r for r > 1 as K grows."""
    below = [N.gaussian_upper_closed(0.5 * math.log(k), k) / (0.5 * math.log(k)) for k in (1e2, 1e4, 1e8, 1e16)]
    assert all(b2 < b1 for b1, b2 in zip(below, below[1:]))
    assert below[-1] < 0.02
    for k in (1e4, 1e8, 1e16):
        g = 2.0 * math.log(k)
        share_lo, share_up = N.lower(g, k) / g, N.gaussian_upper_closed(g, k) / g
        assert share_lo == pytest.approx(0.5)
        assert share_up - share_lo < 0.12
    assert N.phase(0.3 * math.log(1e6), 1e6) == "below"
    assert N.phase(math.log(1e6) + 3, 1e6) == "above"


def test_single_candidate_has_no_penalty():
    assert N.gaussian_upper_integral(2.5, 1) == pytest.approx(2.5, abs=1e-6)
    assert N.lower(2.5, 1) == 2.5


def test_lottery_penalty_is_q_log_k_not_log_k():
    """Evidence arriving in one lump of size >> log K with probability q: the learner loses ~ q log K (Ex. 3.4)."""
    k = 1000
    for q in (0.02, 0.05, 0.2):
        out = N.lottery(q, q * math.exp(-40.0), k)
        assert out["lower"] <= out["learnable"] + 1e-12 <= out["upper"] + 1e-9
        assert out["penalty"] == pytest.approx(q * math.log(k), rel=0.02)
        assert out["penalty"] < 0.25 * math.log(k)
    # the same information spread over small lumps is not learnable
    small = N.lottery(0.05, 0.0005, k)
    assert small["learnable"] < 0.02 * small["oracle"]
    assert small["learnable"] <= small["upper"] + 1e-12


def test_the_learnable_information_is_a_call_on_the_evidence_struck_at_log_k():
    """Thm 3.1(iii): E(l − log K)^+ − E_0(log A)^- <= D <= E(l − log K)^+ + E exp(−|l − log K|) (product model)."""
    for k in (50, 1000, 20000):
        for q, lump in ((0.02, 40.0), (0.2, 25.0), (0.6, 15.0), (0.05, 3.0)):
            out = N.lottery(q, q * math.exp(-lump), k)
            assert out["call"] - out["others_drag"] <= out["learnable"] + 1e-12
            assert out["lower_refined"] <= out["learnable"] + 1e-12
            lo = math.log((1 - q) / (1 - q * math.exp(-lump)))
            slack = q * math.exp(-abs(lump - math.log(k))) + (1 - q) * math.exp(-abs(lo - math.log(k)))
            assert out["learnable"] <= out["call"] + slack + 1e-12
    big = N.lottery(0.05, 0.05 * math.exp(-40.0), 1000)
    assert big["lower_refined"] > 0.95 * big["learnable"] > 0  # tight for lumpy evidence, where (G − log K)^+ is 0
    assert big["lower"] == 0.0
    rng = np.random.default_rng(13)
    ell = 6.0 + math.sqrt(12.0) * rng.standard_normal(200_000)
    assert N.call_on_evidence(ell, 500) <= N.upper_from_log_wealth(ell, 500) + 1e-3 + math.log(2)


def test_general_bound_from_log_wealth_samples_agrees_with_the_gaussian_integral():
    rng = np.random.default_rng(12)
    g, k = 6.0, 500
    ell = g + math.sqrt(2 * g) * rng.standard_normal(400_000)
    assert N.upper_from_log_wealth(ell, k) == pytest.approx(N.gaussian_upper_integral(g, k), abs=0.01)


def test_orthogonality_is_needed_duplicated_candidates_break_the_upper_bound():
    """K copies of the same candidate: the learner faces one hypothesis, D = G, above the K-candidate bound."""
    g, k = 2.0, 1000
    # exact finite check on a discretised Gaussian shift: all K hypotheses equal ⇒ mixture = that law
    x = np.linspace(-10, 14, 4001)
    p0 = np.exp(-0.5 * x ** 2)
    p0 /= p0.sum()
    a = math.sqrt(2 * g)
    p1 = np.exp(-0.5 * (x - a) ** 2)
    p1 /= p1.sum()
    budget = E.information_budget(np.tile(p1, (5, 1)), p0, np.full(5, 0.2))
    assert budget["identify"] == pytest.approx(0.0, abs=1e-12)
    assert budget["learnable"] == pytest.approx(g, rel=1e-3)
    assert budget["learnable"] > N.gaussian_upper_closed(g, k) + 1.0  # the bound for 1000 ORTHOGONAL candidates


def test_input_validation():
    with pytest.raises(N.NeedleInputError):
        N.lower(-1.0, 10)
    with pytest.raises(N.NeedleInputError):
        N.lottery(0.5, 1.5, 10)
    assert N.gaussian_upper_closed(0.0, 10) == 0.0
