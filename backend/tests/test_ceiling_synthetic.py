"""
CEILING_THEORY §6 — verification with known truth: synthetic markets with known information and known costs.
The ceilings of §4–§5 are respected by simulated optimal strategies and (nearly) attained where the theory says so.
"""

import math

import numpy as np
import pytest

from models.ceiling import bounds as B
from models.ceiling import mi
from models.ceiling import synthetic as S

PX = [0.25, 0.5, 0.25]
EDGES = [0.3, 0.0, -0.3]
SIGMA = 0.01


def test_gaussian_pair_and_time_varying_correlation_have_the_stated_information():
    x, y, info = S.gaussian_pair(100000, 0.6, seed=1)
    assert info == pytest.approx(-0.5 * math.log(1 - 0.36)) and np.corrcoef(x, y)[0, 1] == pytest.approx(0.6, abs=0.01)
    xa, ya, _ = S.gaussian_pair(50000, 0.4, seed=2, phi_x=0.9, phi_noise=0.9)
    assert np.corrcoef(xa[1:], xa[:-1])[0, 1] == pytest.approx(0.9, abs=0.02)  # persistent, same marginal law
    assert xa.std() == pytest.approx(1.0, abs=0.05) and ya.std() == pytest.approx(1.0, abs=0.05)
    rho = np.linspace(0.0, 0.8, 5000)
    xt, yt, it = S.gaussian_tv(rho, seed=3)
    assert it[0] == 0.0 and it[-1] == pytest.approx(-0.5 * math.log(1 - 0.64))
    with pytest.raises(S.SyntheticInputError):
        S.gaussian_tv([0.5, 1.0])


def test_markov_channel_information_and_stationary_law():
    d = S.markov_channel(300000, [[0.9, 0.1], [0.2, 0.8]], [[0.7, 0.3], [0.4, 0.6]], seed=2)
    assert d["stationary"] == pytest.approx([2 / 3, 1 / 3])
    assert np.bincount(d["x"]) / 300000 == pytest.approx(d["stationary"], abs=0.01)
    assert mi.discrete_mi(d["x"], d["y"])["mi"] == pytest.approx(d["information"], abs=0.003)
    joint = d["joint"]
    assert joint.sum() == pytest.approx(1.0) and d["information"] == pytest.approx(
        float(np.sum(joint * np.log(joint / np.outer(joint.sum(1), joint.sum(0))))))
    with pytest.raises(S.SyntheticInputError):
        S.markov_channel(10, [[0.5, 0.6], [0.5, 0.5]], [[1.0], [1.0]])


def test_signal_market_features_have_the_stated_information():
    mk = S.signal_market(200000, 0.3, 0.01, seed=4, n_features=4, feature_noise=1.0)
    assert mk["information"] == pytest.approx(B.info_gauss(0.3))
    assert mk["rho_features"] == pytest.approx(0.3 / math.sqrt(1.25))
    g = mi.gaussian_mi(mk["features"], mk["returns"])
    assert g["mi"] == pytest.approx(mk["information_features"], abs=0.003)
    assert g["mi"] < mk["information"]  # noisy features lose information (data processing)
    # no look-ahead: the observation at t does not depend on the return of the period that follows it
    clean = S.signal_market(5000, 0.3, 0.01, seed=5)
    assert np.corrcoef(clean["signal"][1:], clean["returns"][:-1])[0, 1] == pytest.approx(0.0, abs=0.05)
    assert np.corrcoef(clean["signal"], clean["returns"])[0, 1] == pytest.approx(0.3, abs=0.04)
    with pytest.raises(S.SyntheticInputError):
        S.signal_market(10, 1.0, 0.01)


def test_binary_market_closed_form_equals_the_generic_optimum_and_respects_every_ceiling():
    truth = S.binary_market_truth(PX, EDGES, SIGMA)
    info = truth["information"]
    assert S.binary_optimal_growth(PX, EDGES, SIGMA, 0.0) == pytest.approx(info, abs=1e-13)  # Cor. 5.1 is attained
    previous = info
    for c in (0.0, 0.0005, 0.001, 0.002, 0.003, 0.0035, 0.005):
        g = S.binary_optimal_growth(PX, EDGES, SIGMA, c)
        generic = B.cost_adjusted_information(truth["joint"], truth["values"], c)  # Thm 4.2, solved by root finding
        assert g == pytest.approx(generic, abs=1e-12)
        pointwise = sum(
            p * d * max(0.0, 1.0 - c / math.sqrt(2.0 * truth["variance_proxy"] * d)) if d > 0 else 0.0
            for p, d in zip(PX, truth["pointwise"])
        )
        assert g <= pointwise + 1e-12 <= info + 1e-12  # Thm 4.5 and Cor. 5.1
        assert g <= previous + 1e-15  # non-increasing in the cost
        previous = g
        # ... and the ceiling is zero exactly when no conditional mean leaves the band of the costs
        assert (g == 0.0) == (c >= SIGMA * max(abs(e) for e in EDGES))
    assert S.binary_optimal_growth(PX, EDGES, SIGMA, 0.0035) == 0.0  # |mu| = 0.003 <= c
    # the pointwise information threshold of Thm 4.5: below it a state earns nothing
    for p, d, e in zip(PX, truth["pointwise"], EDGES):
        c = SIGMA * abs(e) * 0.9
        if d <= B.pointwise_information_threshold(c, truth["variance_proxy"]):
            assert S.binary_optimal_position(e, SIGMA, c) == 0.0 or c < SIGMA * abs(e)


def test_binary_market_simulation_attains_the_optimum_and_a_cap_on_leverage_lowers_it():
    c = 0.002
    mk = S.binary_market(300000, PX, EDGES, SIGMA, seed=3)
    pos = np.array([S.binary_optimal_position(e, SIGMA, c) for e in EDGES])[mk["x"]]
    sim = S.simulate_round_trip(mk["returns"], pos, c)
    exact = S.binary_optimal_growth(PX, EDGES, SIGMA, c)
    assert abs(sim["growth"] - exact) < 4 * sim["se"]  # the optimum is attained (law of large numbers)
    assert sim["growth"] <= B.cost_adjusted_information(mk["joint"], mk["values"], c) + 4 * sim["se"]
    # Prop. 4.8: with leverage cap L the growth is at most L E(|mu| − c)^+
    for L in (1.0, 2.0, 5.0):
        capped = S.simulate_round_trip(mk["returns"], np.clip(pos, -L, L), c)
        bound = L * sum(p * max(abs(SIGMA * e) - c, 0.0) for p, e in zip(PX, EDGES))
        assert capped["growth"] <= min(bound, exact) + 4 * capped["se"]
    # a persistent signal (Markov chain with the same stationary law) changes nothing for the round-trip class
    tr = [[0.9, 0.05, 0.05], [0.025, 0.95, 0.025], [0.05, 0.05, 0.9]]
    pi = S.stationary_law(np.array(tr))
    mk2 = S.binary_market(300000, pi, EDGES, SIGMA, seed=4, transition=tr)
    pos2 = np.array([S.binary_optimal_position(e, SIGMA, c) for e in EDGES])[mk2["x"]]
    sim2 = S.simulate_round_trip(mk2["returns"], pos2, c)
    assert abs(sim2["growth"] - S.binary_optimal_growth(pi, EDGES, SIGMA, c)) < 4 * sim2["se"]
    with pytest.raises(S.SyntheticInputError):
        S.binary_market(10, PX, EDGES, SIGMA, transition=[[0.5, 0.5, 0.0], [0.5, 0.5, 0.0], [0.0, 0.0, 1.0]])


def test_gaussian_soft_threshold_attains_the_leading_order_ceiling_and_its_turnover():
    rho, sigma, c = 0.05, 0.01, 2e-4
    mk = S.signal_market(2_000_000, rho, sigma, seed=3)
    mu = rho * sigma * mk["signal"]
    var = sigma**2 * (1 - rho**2)
    pos = S.soft_threshold_position(mu, var, c, leverage=20.0)
    sim = S.simulate_round_trip(mk["returns"], pos, c)
    lead = B.gaussian_ceiling(rho, sigma, c)
    assert sim["growth"] == pytest.approx(lead, rel=0.12)  # nearly attained (leading order, quadratic approx.)
    assert sim["growth"] <= B.gaussian_ceiling(rho, sigma, c, a=1.0) and sim["growth"] <= mk["information"]
    assert sim["turnover"] == pytest.approx(B.gaussian_turnover(rho, sigma, c), rel=0.02)
    assert sim["min_factor"] > 0
    # costs above the signal: nothing is traded
    flat = S.soft_threshold_position(mu, var, 10 * rho * sigma * 6)
    assert np.all(flat == 0.0)
    # the information–turnover trade-off: more cost, less growth, less turnover
    prev_g, prev_t = float("inf"), float("inf")
    for cc in (0.0, 1e-4, 2e-4, 4e-4):
        r = S.simulate_round_trip(mk["returns"][:400000], S.soft_threshold_position(mu[:400000], var, cc, 20.0), cc)
        assert r["growth"] < prev_g + 3 * r["se"] and r["turnover"] < prev_t + 1e-12
        prev_g, prev_t = r["growth"], r["turnover"]


def test_carried_positions_cannot_beat_the_static_ceiling_at_the_one_way_cost():
    """Prop. 5.6 with white signals: the carried band policy stays below the static soft-threshold ceiling."""
    rho, sigma, c1 = 0.05, 0.01, 2e-4
    mk = S.signal_market(400_000, rho, sigma, seed=3)
    s2 = sigma**2 * (1 - rho**2)
    target = rho * sigma * mk["signal"] / s2
    pos = np.empty(target.size)
    held = 0.0
    thr = c1 / s2
    for t in range(target.size):  # move toward the target only as far as the band edge
        d = target[t] - held
        held += math.copysign(max(abs(d) - thr, 0.0), d)
        pos[t] = max(min(held, 20.0), -20.0)
    sim = S.simulate_carried(mk["returns"], pos, c1)
    ceiling = B.gaussian_ceiling(rho, sigma, c1)
    assert sim["growth"] <= ceiling + 3 * sim["se"]
    assert sim["growth"] > 0.5 * ceiling  # and the policy is not trivial
    # breaking the wealth factor is reported, not hidden
    bust = S.simulate_round_trip([-0.5, 0.1], [4.0, 1.0], 0.0)
    assert bust["growth"] == float("-inf") and bust["min_factor"] < 0
    with pytest.raises(S.SyntheticInputError):
        S.simulate_carried([0.1, 0.1], [1.0], 0.0)


def test_estimated_information_feeds_the_verdict_end_to_end():
    """From a simulated market to the §5 verdict: the estimator + the cost + the ceiling, with the truth known."""
    mk = S.signal_market(20000, 0.05, 0.01, seed=8)
    est = mi.estimate_mi(mk["signal"], mk["returns"], n_perm=39, seed=8)
    assert est["lo"] <= mk["information"] <= est["hi"] or est["mi"] == pytest.approx(mk["information"], abs=0.003)
    n_day = 1000.0  # periods per day
    sigma_h = 0.01
    # unknown fee: the information bound alone cannot exclude 1 %/day (n I = 1.25 nats/day), nothing else can be said
    v = B.verdict(est["lo"], est["hi"], sigma_h, n_day, None, p_independence=est["p_value"])
    assert v["verdict"] == B.VERDICT_UNDETERMINED
    # a prohibitive cost excludes it; zero cost with a significant signal does not
    assert B.verdict(est["lo"], est["hi"], sigma_h, n_day, 0.02, p_independence=est["p_value"])["verdict"] == \
        B.VERDICT_EXCLUDED
    assert B.verdict(est["lo"], est["hi"], sigma_h, n_day, 0.0, p_independence=est["p_value"])["verdict"] in (
        B.VERDICT_NOT_EXCLUDED, B.VERDICT_UNDETERMINED)
