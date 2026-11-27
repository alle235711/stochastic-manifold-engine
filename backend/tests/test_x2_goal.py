"""Tests of models/x2 (closed forms of docs/research/X2_2027.md §1 and the path simulator). Synthetic only."""

import math

import numpy as np
import pytest
from scipy.stats import norm

from models.x2.goal import (
    GoalInputError, digital_call_probability, frontier_given_loss, martingale_bound, p_ceiling, p_hit_constant,
    p_terminal_constant, p_terminal_max_constant, sharpe_for_ceiling, target_after_tax, three_level, x_star_hit,
    x_star_terminal,
)
from models.x2.sim import Policy, block_bootstrap_paths, gbm_paths, simulate


def test_user_formula_and_its_maximiser():
    # P = Phi(s - x/2 - ln2/x), max at x = sqrt(2 ln 2), value Phi(s - sqrt(2 ln 2))
    for s in (-0.3, 0.0, 0.7, 1.5):
        xs = np.linspace(0.05, 5, 20001)
        p = p_terminal_constant(s, xs, 2.0)
        assert np.allclose(p, norm.cdf(s - xs / 2 - math.log(2) / xs))
        assert abs(xs[np.argmax(p)] - math.sqrt(2 * math.log(2))) < 1e-3
        assert abs(p.max() - float(p_terminal_max_constant(s, 2.0))) < 1e-9
    assert abs(x_star_terminal(2.0) - 1.1774100225154747) < 1e-12


def test_target_after_tax():
    assert abs(target_after_tax(0.26) - 2.3513513513513513) < 1e-12
    assert abs(target_after_tax(0.0) - 2.0) < 1e-15
    with pytest.raises(GoalInputError):
        target_after_tax(1.0)


def test_first_passage_limits():
    b = 2.0
    # s = 0: P(hit) increases to 1/b as x -> infinity (optional stopping)
    vals = [float(p_hit_constant(0.0, x, b)) for x in (1.0, 4.0, 16.0, 64.0)]
    assert all(v1 <= v2 + 1e-12 for v1, v2 in zip(vals, vals[1:])) and vals[0] < vals[1]
    assert abs(vals[-1] - 0.5) < 0.01 and vals[-1] <= 0.5 + 1e-12
    # hitting is always at least as likely as ending above
    for s in (0.0, 0.5, 1.0):
        for x in (0.5, 1.0, 2.0):
            assert float(p_hit_constant(s, x, b)) >= float(p_terminal_constant(s, x, b)) - 1e-12


def test_ceiling_martingale_bound_and_ordering():
    b = target_after_tax(0.26)
    assert abs(float(p_ceiling(0.0, b)) - 1 / b) < 1e-12
    assert abs(martingale_bound(b) - 1 / b) < 1e-15
    for s in (0.0, 0.3, 0.8):
        c = float(p_ceiling(s, b))
        assert c >= x_star_hit(s, b)["p"] - 1e-9 >= float(p_terminal_max_constant(s, b)) - 1e-9
    assert abs(float(p_ceiling(sharpe_for_ceiling(0.5, b), b)) - 0.5) < 1e-12
    # a negative Sharpe is a positive one on the short side; at any s the stop-at-target policy stays below it
    assert abs(float(p_ceiling(-0.3, b)) - float(p_ceiling(0.3, b))) < 1e-15
    for s in (-0.25, -0.5):
        assert x_star_hit(s, b)["p"] <= float(p_ceiling(s, b)) + 1e-9


def test_three_level_recovers_ceiling_and_frontier_is_monotone():
    b, s = 2.35, 0.4
    full = three_level(s, b, 0.5, 1 - 1 / b - 1e-12)
    assert abs(full["p_target"] - float(p_ceiling(s, b))) < 1e-6
    # budget identity under Q
    t = three_level(s, b, 0.5, 0.3)
    assert abs(b * t["q_A"] + 0.5 * (1 - t["q_A"] - t["q_C"]) - 1.0) < 1e-12
    prev = 1.0
    for beta in (0.55, 0.4, 0.3, 0.2, 0.1, 0.05):
        p = frontier_given_loss(s, b, 0.5, beta)["p_target"]
        assert p <= prev + 1e-12
        prev = p


def test_fair_digital_attains_ceiling():
    for s in (0.0, 0.4, 1.0):
        out = digital_call_probability(s, 0.2, 2.35)
        assert abs(out["p_target"] - float(p_ceiling(s, 2.35))) < 1e-6
    # an implied-volatility premium and a negative skew make the upside digital dearer: lower probability
    fair = digital_call_probability(0.4, 0.2, 2.35)["p_target"]
    dear = digital_call_probability(0.4, 0.2, 2.35, sigma_implied=0.22, skew=-0.2)["p_target"]
    assert dear < fair


def test_simulator_matches_closed_forms_on_gbm():
    rng = np.random.default_rng(7)
    b, s, sig = 2.0, 0.5, 0.2
    R = gbm_paths(s, sig, 6000, 1000, 1000, rng)
    kw = dict(steps_per_year=1000, b_eval=b, sigma0=sig, sigma_known=sig, ruin=0.0)
    xs = x_star_terminal(b)
    out = simulate(R, Policy("const", x=xs, lock=False), **kw)
    assert abs(out["p_target"] - float(p_terminal_constant(s, xs, b))) < 0.02
    xh = 2.0
    out = simulate(R, Policy("const_lock", x=xh), **kw)
    assert abs(out["p_target"] - float(p_hit_constant(s, xh, b))) < 0.03
    out = simulate(R, Policy("browne", b=b), **kw)
    assert abs(out["p_target"] - float(p_ceiling(s, b))) < 0.04
    # failure ends near zero: P(W_T < 1/2) ~ 1 - P(target) (up to the paths a discrete hedge leaves in between)
    assert abs(out["p_below_half"] - (1 - out["p_target"])) < 0.05


def test_const_policy_never_stops_by_default():
    rng = np.random.default_rng(13)
    R = gbm_paths(0.4, 0.2, 4000, 252, 252, rng)
    b = 2.35
    kw = dict(steps_per_year=252, b_eval=b, sigma0=0.2, sigma_known=0.2)
    plain = simulate(R, Policy("const", x=x_star_terminal(b)), **kw)
    assert abs(plain["p_target"] - float(p_terminal_constant(0.4, x_star_terminal(b), b))) < 0.03


def test_browne_is_a_fair_game_at_zero_sharpe():
    rng = np.random.default_rng(11)
    R = gbm_paths(0.0, 0.3, 6000, 500, 500, rng)
    out = simulate(R, Policy("browne", b=2.0), steps_per_year=500, b_eval=2.0, sigma0=0.3, sigma_known=0.3, ruin=0.0)
    assert abs(out["mean_W"] - 1.0) < 0.05
    assert out["p_target"] <= 0.5 + 0.02


def test_costs_and_caps_only_lower_the_probability():
    rng = np.random.default_rng(3)
    b, s, sig = 2.35, 0.4, 0.18
    R = gbm_paths(s, sig, 4000, 252, 252, rng)
    base = simulate(R, Policy("browne", b=b), steps_per_year=252, b_eval=b, sigma0=sig, sigma_known=sig)
    capped = simulate(R, Policy("browne", b=b), steps_per_year=252, b_eval=b, sigma0=sig, sigma_known=sig, lev_cap=5)
    costly = simulate(R, Policy("browne", b=b), steps_per_year=252, b_eval=b, sigma0=sig, sigma_known=sig,
                      cost=0.002, fin_spread=0.03)
    assert capped["p_target"] <= base["p_target"] + 1e-12
    assert costly["p_target"] <= base["p_target"] + 1e-12


def test_bootstrap_sets_the_sharpe():
    rng = np.random.default_rng(5)
    x = rng.standard_t(3, size=5000) * 0.01 + 0.0004
    paths = block_bootstrap_paths(x, 0.8, 400, 252, 252, 20, rng)
    v = paths.ravel()
    sd = x.std(ddof=1)
    assert abs(v.mean() - 0.8 * sd / math.sqrt(252)) < 0.15 * sd / math.sqrt(252) * 10
    assert abs(v.std() - sd) < 0.1 * sd
