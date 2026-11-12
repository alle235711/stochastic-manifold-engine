"""
CEILING_THEORY §3 — slowly varying laws: the tracking cost is Theta(eps^(2/3)) (Thm 3.2, 3.3) and pooled
information is not the mean local information (Prop. 3.6). Fixed seeds.
"""

import numpy as np
import pytest

from models.ceiling import nonstationary as NS


def test_tent_path_is_in_the_class_and_matches_the_proof():
    for eps in (0.1, 0.02, 0.003):
        m = NS.block_length(eps)
        assert m % 2 == 0 and m**3 <= eps**-2 < (m + 2) ** 3
        phi = NS.tent(m)
        assert phi[-1] == 0.0 and phi.max() == pytest.approx(1.0)
        assert np.sum(phi**2) == pytest.approx(m / 3 + 2 / (3 * m))  # used in the proof of Thm 3.2
        rng = np.random.default_rng(0)
        signs = rng.choice([-1, 1], size=50)
        theta = NS.tent_path(40 * m + m - 1, eps, signs)  # 40 full blocks and an incomplete one
        assert NS.in_class(theta, eps)
        assert np.max(np.abs(np.diff(theta))) == pytest.approx(eps / 2)  # the path uses the whole budget
        assert np.all(theta[40 * m:] == 0.5)
    with pytest.raises(NS.NonStationaryInputError):
        NS.block_length(0.2)


def test_window_bet_is_causal():
    rng = np.random.default_rng(1)
    y = (rng.random(500) < 0.5).astype(float)
    b = NS.window_bets(y, 20)
    y2 = y.copy()
    y2[300:] = 1 - y2[300:]  # changing the future must not change the past bets, nor the bet AT the change
    b2 = NS.window_bets(y2, 20)
    assert np.array_equal(b[:301], b2[:301])
    assert b[100] == pytest.approx(np.clip(y[80:100].mean(), 0.125, 0.875))
    assert np.all(b[:20] == 0.5)
    e = NS.ewma_bets(y, 20.0)
    e2 = NS.ewma_bets(y2, 20.0)
    assert np.array_equal(e[:301], e2[:301]) and e[0] == 0.5


def test_tracking_regret_scales_like_eps_two_thirds_and_respects_both_bounds():
    """Thm 3.3 (upper bound) and Thm 3.2 (lower bound) on the hard tent paths; log-log slope 2/3."""
    rng = np.random.default_rng(2)
    eps_grid = [3e-2, 1e-2, 3e-3, 1e-3, 3e-4]
    regrets = []
    for eps in eps_grid:
        m = NS.optimal_window(eps)
        n = max(40 * m, 4000)
        theta = NS.tent_path(n, eps, rng.choice([-1, 1], size=n))
        r = NS.tracking_regret(theta, window=m, reps=60, seed=3)
        bounds = NS.tracking_bounds(eps, n)
        assert bounds["lower"] <= r["regret"] <= bounds["upper"]
        regrets.append(r["regret"])
    slope = np.polyfit(np.log(eps_grid), np.log(regrets), 1)[0]
    assert slope == pytest.approx(2 / 3, abs=0.05)


def test_no_causal_bet_beats_the_minimax_lower_bound_on_random_tent_paths():
    """Thm 3.2: averaged over the random signs, every strategy tried loses at least eps^(2/3)/384."""
    rng = np.random.default_rng(4)
    eps = 2e-3
    m_star = NS.optimal_window(eps)
    n = 60 * NS.block_length(eps)
    lower = NS.tracking_bounds(eps)["lower"]
    best = np.inf
    # windows and exponential weights of several lengths, and the constant bet 1/2 (a window longer than the sample)
    for kind, length in [("window", 0.25 * m_star), ("window", 0.5 * m_star), ("window", m_star),
                         ("window", 2 * m_star), ("ewma", 0.3 * m_star), ("ewma", m_star), ("window", n + 1)]:
        tot = 0.0
        for rep in range(6):
            theta = NS.tent_path(n, eps, rng.choice([-1, 1], size=n))
            kw = {kind: max(2, int(round(length)))}
            tot += NS.tracking_regret(theta, reps=30, seed=10 + rep, **kw)["regret"]
        best = min(best, tot / 6)
    assert best >= lower
    # the hard paths are built so that the signs cannot be learnt: the constant bet is the best of those tried and
    # loses eps^2 m^2 / 24 ~ eps^(2/3)/24, i.e. the lower bound has the right order (constant 384 vs ~24)
    assert best == pytest.approx(eps ** 2 * NS.block_length(eps) ** 2 / 24, rel=0.1)
    assert best < 30 * lower


def test_wrong_window_is_worse_in_both_directions():
    eps = 1e-3
    m = NS.optimal_window(eps)
    theta = NS.sawtooth_path(20_000, eps)  # full amplitude: the law really moves, a long window is biased
    assert NS.in_class(theta, eps) and theta.min() < 0.26 and theta.max() > 0.74
    good = NS.tracking_regret(theta, window=m, reps=80, seed=5)["regret"]
    assert good <= NS.tracking_bounds(eps, theta.size)["upper"]
    assert NS.tracking_regret(theta, window=max(2, m // 12), reps=80, seed=5)["regret"] > 1.5 * good  # variance
    assert NS.tracking_regret(theta, window=8 * m, reps=80, seed=5)["regret"] > 1.5 * good  # bias


def test_pooled_information_is_not_the_mean_local_information():
    """Prop. 3.6: I_pooled = mean_t I_t + I(X; tau) − I(X; tau | Y), and the gap has either sign."""
    rng = np.random.default_rng(6)
    for _ in range(50):
        laws = rng.dirichlet(np.ones(6), size=int(rng.integers(2, 6))).reshape(-1, 2, 3)
        assert abs(NS.pooled_vs_local_information(laws)["residual"]) < 1e-12
    # (a) two regimes, X and Y independent inside each, but both marginals move together: pooled > local = 0
    a = np.outer([0.9, 0.1], [0.9, 0.1])
    b = np.outer([0.1, 0.9], [0.1, 0.9])
    r = NS.pooled_vs_local_information([a, b])
    assert r["local_mean"] == pytest.approx(0.0, abs=1e-14) and r["pooled"] > 0.2
    # (b) the dependence flips sign between regimes: pooled = 0 < local
    c = np.array([[0.4, 0.1], [0.1, 0.4]])
    d = np.array([[0.1, 0.4], [0.4, 0.1]])
    r = NS.pooled_vs_local_information([c, d])
    assert r["pooled"] == pytest.approx(0.0, abs=1e-14) and r["local_mean"] > 0.15
