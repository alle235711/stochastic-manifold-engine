"""
CEILING_THEORY §2 — the discrete base case, checked numerically (fixed seeds).

Every theorem of §2 that makes a quantitative claim is tested on random instances: decomposition (Lemma 2.1),
Kelly (Cor. 2.2), information–turnover function (Prop. 2.4), ceiling and its bounds (Thm 2.5), information
threshold (Cor. 2.7), clipped likelihood-ratio rule (Thm 2.8), carried bets (Thm 2.9), fees (Lemma 2.11).
"""

import numpy as np
import pytest
from scipy.optimize import brentq, minimize

from models.ceiling import discrete as D

EXAMPLE = np.array([[0.30, 0.10, 0.05], [0.05, 0.25, 0.25]])


def _random_instance(rng):
    nx, ny = int(rng.integers(2, 5)), int(rng.integers(2, 5))
    P = rng.dirichlet(np.ones(nx * ny) * rng.uniform(0.3, 3.0)).reshape(nx, ny)
    P = np.maximum(P, 1e-6)
    P /= P.sum()
    beta = np.maximum(rng.dirichlet(np.ones(ny) * 2.0), 1e-3)
    beta /= beta.sum()
    return P, beta


def test_decomposition_and_kelly():
    rng = np.random.default_rng(11)
    for _ in range(50):
        P, beta = _random_instance(rng)
        odds = rng.uniform(1.5, 6.0, P.shape[1])
        b = rng.dirichlet(np.ones(P.shape[1]), size=P.shape[0])
        c = float(rng.uniform(0, 1))
        direct = float(np.sum(P * np.log(b * odds[None, :]))) - c * D.turnover(P, b, beta)
        assert D.growth_rate(P, odds, b, beta, c) == pytest.approx(direct, abs=1e-12)  # Lemma 2.1, first identity
        cond = D.conditional(P)
        px = P.sum(axis=1)
        loss = sum(px[i] * D.kl(cond[i], b[i]) for i in range(P.shape[0]))
        assert D.extracted_information(P, b, beta) == pytest.approx(D.info_beta(P, beta) - loss, abs=1e-12)
        assert D.extracted_information(P, b, beta) <= D.info_beta(P, beta) + 1e-12  # Cor. 2.2
        assert D.extracted_information(P, cond, beta) == pytest.approx(D.info_beta(P, beta), abs=1e-12)
        py = P.sum(axis=0)
        assert D.info_beta(P, py) == pytest.approx(D.mutual_information(P), abs=1e-12)  # beta = p_Y: I_beta = I(X;Y)
        assert D.info_beta(P, beta) == pytest.approx(D.mutual_information(P) + D.kl(py, beta), abs=1e-12)


def test_zero_bet_on_a_possible_outcome_is_minus_infinity():
    P = np.array([[0.5, 0.0], [0.25, 0.25]])
    b = np.array([[1.0, 0.0], [1.0, 0.0]])
    assert D.extracted_information(P, b, [0.5, 0.5]) == float("-inf")
    assert np.isfinite(D.extracted_information(P, [[1.0, 0.0], [0.5, 0.5]], [0.5, 0.5]))  # zero only where p = 0


def test_clipped_likelihood_ratio_rule_is_optimal_and_bounds_hold():
    rng = np.random.default_rng(1)
    worst = 0.0
    for trial in range(120):
        P, beta = _random_instance(rng)
        if trial % 3 == 0:
            beta = P.sum(axis=0)
        c = float(rng.choice([0.0, 0.01, 0.05, 0.2, 0.5, 1.0, 3.0]))
        r = D.ceiling(P, beta, c)
        assert r["gamma"] >= -1e-12
        assert r["gamma"] <= r["pinsker_huber"] + 1e-12  # Thm 2.5 (iii), upper
        assert r["gamma"] >= r["kelly_net"] - 1e-12  # Thm 2.5 (iii), lower
        assert r["pinsker_huber"] <= r["kelly_net"] + c * c / 8 + 1e-12
        assert r["gamma"] <= r["linear"] + 1e-12  # Thm 2.5 (iv)
        assert r["J"] <= r["rho_bar"] * r["T"] + 1e-12  # Prop. 2.4 (c)
        if c >= r["rho_bar"]:
            assert abs(r["gamma"]) < 1e-12 and r["T"] < 1e-12  # Thm 2.5 (ii): no trade
        else:
            assert r["gamma"] > 0
        cond = D.conditional(P)
        for i in range(P.shape[0]):  # Thm 2.8 against a generic optimiser
            q = cond[i]

            def neg(z):
                b = np.exp(z - z.max())
                b /= b.sum()
                return -(q @ np.log(b) - c * 0.5 * np.abs(b - beta).sum())

            star = D.optimal_bets_state(q, beta, c)
            f_star = q @ np.log(np.maximum(star, 1e-300)) - c * 0.5 * np.abs(star - beta).sum()
            ratio = q / np.maximum(star, 1e-300)
            assert ratio.max() - ratio.min() <= c + 1e-7  # posterior inside the no-trade region of the new bets
            best = -np.inf
            for _ in range(2):
                res = minimize(neg, np.log(rng.dirichlet(np.ones(len(q))) + 1e-3), method="Nelder-Mead",
                               options=dict(xatol=1e-9, fatol=1e-12, maxiter=3000))
                best = max(best, -res.fun)
            worst = max(worst, best - f_star)
    assert worst < 1e-9


def test_document_table_of_the_example():
    """The table of §2.5 (beta = p_Y)."""
    beta = EXAMPLE.sum(axis=0)
    assert D.mutual_information(EXAMPLE) == pytest.approx(0.200035, abs=1e-6)
    assert D.kelly_turnover(EXAMPLE, beta) == pytest.approx(0.2850, abs=1e-4)
    assert D.no_trade_cost(EXAMPLE, beta) == pytest.approx(1.5344, abs=1e-4)
    table = {0.01: (0.197185, 0.197193, 0.197198, 0.198732, 0.20003, 0.28354),
             0.10: (0.171535, 0.172287, 0.172785, 0.186999, 0.19926, 0.26973),
             0.30: (0.114535, 0.121746, 0.125785, 0.160925, 0.19213, 0.23461),
             1.00: (-0.084965, 0.013657, 0.040035, 0.069667, 0.08010, 0.06644)}
    for c, (kelly, gamma, ph, lin, j, t) in table.items():
        r = D.ceiling(EXAMPLE, beta, c)
        assert r["kelly_net"] == pytest.approx(kelly, abs=2e-6)
        assert r["gamma"] == pytest.approx(gamma, abs=2e-6)
        assert r["pinsker_huber"] == pytest.approx(ph, abs=2e-6)
        assert r["linear"] == pytest.approx(lin, abs=2e-6)
        assert r["J"] == pytest.approx(j, abs=1e-5) and r["T"] == pytest.approx(t, abs=1e-5)


def test_information_turnover_function_is_monotone_convex_and_has_the_right_slopes():
    beta = EXAMPLE.sum(axis=0)
    rho = D.no_trade_cost(EXAMPLE, beta)
    costs = np.unique(np.concatenate([np.linspace(0.0, rho * 1.05, 90), rho * (1 - np.array([1e-2, 1e-3, 1e-4]))]))
    cur = D.info_turnover_curve(EXAMPLE, beta, costs)
    # T and J decrease with the cost; Gamma is convex, non-increasing, Gamma(0) = I, Gamma = 0 beyond rho_bar
    assert np.all(np.diff(cur["T"]) <= 1e-9) and np.all(np.diff(cur["J"]) <= 1e-9)
    assert np.all(np.diff(cur["gamma"]) <= 1e-12)
    chord = np.diff(cur["gamma"]) / np.diff(costs)
    assert np.all(np.diff(chord) >= -1e-9)  # convex
    assert cur["gamma"][0] == pytest.approx(D.mutual_information(EXAMPLE), abs=1e-12)
    assert cur["gamma"][-1] == pytest.approx(0.0, abs=1e-12)
    assert cur["T"][0] == pytest.approx(D.kelly_turnover(EXAMPLE, beta), abs=1e-9)  # T(I) = T_K
    # envelope (Thm 2.5 (v)): −T(c) is a subgradient of Gamma at c, so every chord slope lies between the two ends
    assert np.all(chord >= -cur["T"][:-1] - 1e-9) and np.all(chord <= -cur["T"][1:] + 1e-9)
    # the curve T(J) is convex: chord slopes dT/dJ increase with J (points ordered by increasing J)
    order = np.argsort(cur["J"])
    J, T = cur["J"][order], cur["T"][order]
    keep = np.concatenate([[True], np.diff(J) > 1e-9])
    J, T = J[keep], T[keep]
    chords = np.diff(T) / np.diff(J)
    assert np.all(np.diff(chords) >= -1e-6)
    # Prop. 2.4 (c)-(e): T >= J / rho_bar, with equality in the limit J -> 0; (d): Pinsker
    assert np.all(T >= J / rho - 1e-10)
    small = (J > 0) & (J < 1e-3)  # costs just below rho_bar: the linear bound is attained in the limit
    assert small.any() and np.min(T[small] / J[small]) < 1.02 / rho
    ib, tk = D.info_beta(EXAMPLE, beta), D.kelly_turnover(EXAMPLE, beta)
    assert np.all(T >= tk - np.sqrt(np.maximum(ib - J, 0) / 2) - 1e-10)


def test_binary_no_trade_region_and_stopping_short_of_kelly():
    beta = np.array([0.4, 0.6])
    c = 0.2
    half_width = c * beta[0] * beta[1]
    for q1 in np.linspace(0.05, 0.95, 37):
        b = D.optimal_bets_state([q1, 1 - q1], beta, c)
        if abs(q1 - beta[0]) <= half_width + 1e-12:
            assert np.allclose(b, beta, atol=1e-12)
        else:
            sign = np.sign(q1 - beta[0])
            assert q1 - b[0] == pytest.approx(sign * c * b[0] * (1 - b[0]), abs=1e-9)  # residual edge = cost
            assert sign * (b[0] - beta[0]) > 0 and sign * (q1 - b[0]) > 0  # between beta and Kelly


def test_information_threshold_implies_no_trade():
    """Cor. 2.7: I < c^2 pi_min p_min^2 / 2  =>  Gamma(c) = 0, and rho_bar <= sqrt(2 I / pi_min) / p_min."""
    rng = np.random.default_rng(5)
    hits = 0
    for _ in range(300):
        nx, ny = int(rng.integers(2, 4)), int(rng.integers(2, 4))
        base = rng.dirichlet(np.ones(ny) * 5)
        px = rng.dirichlet(np.ones(nx) * 5)
        P = px[:, None] * np.maximum(base[None, :] + rng.normal(0, 0.01, (nx, ny)), 1e-4)
        P /= P.sum()
        pxm, pym = P.sum(axis=1), P.sum(axis=0)
        info = D.mutual_information(P)
        assert D.no_trade_cost(P, pym) <= np.sqrt(2 * info / pxm.min()) / pym.min() + 1e-12
        c = 0.3
        if info < D.information_threshold(P, c):
            hits += 1
            assert D.ceiling(P, pym, c)["gamma"] == pytest.approx(0.0, abs=1e-13)
    assert hits > 20


def test_naive_bound_is_false_but_the_corrected_one_holds():
    """Oss. 2.6: Kelly's net growth is negative for eps < c/2 while not trading gives 0."""
    eps, c = 0.02, 0.1
    P = np.array([[0.25 + eps / 2, 0.25 - eps / 2], [0.25 - eps / 2, 0.25 + eps / 2]])
    r = D.ceiling(P, [0.5, 0.5], c)
    assert r["kelly_net"] < 0 <= r["gamma"]
    assert r["gamma"] <= r["kelly_net"] + c * c / 8 + 1e-15


def test_simulated_wealth_matches_the_formula_and_never_beats_the_ceiling():
    beta = EXAMPLE.sum(axis=0)
    odds = 1.0 / beta
    c = 0.3
    star = D.optimal_strategy(EXAMPLE, beta, c)
    top = D.baseline_growth(EXAMPLE, odds, beta) + D.ceiling(EXAMPLE, beta, c)["gamma"]
    sim = D.simulate_growth(EXAMPLE, odds, star, beta, c, 400_000, seed=3)
    assert sim["growth"] == pytest.approx(top, abs=4e-3)  # law of large numbers
    rng = np.random.default_rng(8)
    for _ in range(20):  # arbitrary strategies stay below the ceiling (exact expectations)
        b = rng.dirichlet(np.ones(3), size=2)
        assert D.growth_rate(EXAMPLE, odds, b, beta, c) <= top + 1e-12


def test_carried_bets_sandwich_and_huber_bound():
    """Thm 2.9: Lambda(c) <= optimal loss <= Lambda(2c) and H_c(T_2) <= optimal loss <= c T_2."""
    cases = {
        "sym2": np.array([[0.35, 0.15], [0.15, 0.35]]),
        "rare": np.array([[0.45, 0.45], [0.09, 0.01]]),
        "three": np.array([[0.25, 0.08], [0.17, 0.17], [0.08, 0.25]]),
    }
    for name, P in cases.items():
        t2 = D.pairwise_kelly_turnover(P)
        for c in (0.1, 0.3):
            dyn = D.dynamic_value_binary(P, c, grid=201)["loss"]
            lam1 = D.lambda_min(P, c, grid=201)["loss"]
            lam2 = D.lambda_min(P, 2 * c, grid=201)["loss"]
            assert lam1 <= dyn + 1e-6, name
            assert dyn <= lam2 + 2e-4, name  # the grid restricts the policy: small slack
            assert D.huber_dynamic(t2, c) <= dyn + 1e-6, name
            assert dyn <= c * t2 + 1e-6, name
            if name == "sym2":
                assert dyn == pytest.approx(lam1, abs=5e-5)  # the ceiling (a) is attained for symmetric binary signals


def test_document_table_of_carried_bets():
    """The table of §2.6."""
    P = np.array([[0.35, 0.15], [0.15, 0.35]])
    assert D.lambda_min(P, 0.1, grid=401)["loss"] == pytest.approx(0.018922, abs=2e-6)
    assert D.lambda_min(P, 0.2, grid=401)["loss"] == pytest.approx(0.035583, abs=2e-6)
    assert D.huber_dynamic(D.pairwise_kelly_turnover(P), 0.1) == pytest.approx(0.015, abs=1e-9)
    assert D.dynamic_value_binary(P, 0.1, grid=301)["loss"] == pytest.approx(0.018923, abs=3e-6)
    rare = np.array([[0.45, 0.45], [0.09, 0.01]])
    assert D.lambda_min(rare, 0.1, grid=401)["loss"] == pytest.approx(0.003939, abs=2e-6)
    assert D.dynamic_value_binary(rare, 0.1, grid=301)["loss"] == pytest.approx(0.006999, abs=5e-6)


def test_pathwise_huber_inequality():
    """The algebra of Thm 2.9 (d): sum_t [2 e_t^2 + l (tau_t − e_t − e_{t−1})] >= n (l Tbar − l^2/2), e_0 = 0."""
    rng = np.random.default_rng(2)
    for _ in range(500):
        n = int(rng.integers(1, 40))
        e = np.concatenate([[0.0], rng.uniform(0, 1, n)])
        tau = rng.uniform(0, 1, n)
        ell = float(rng.uniform(0, 2))
        lhs = np.sum(2 * e[1:] ** 2 + ell * (tau - e[1:] - e[:-1]))
        assert lhs >= n * (ell * tau.mean() - ell * ell / 2) - 1e-10
    for T, c in [(0.3, 0.1), (0.05, 0.1), (0.1, 0.1)]:
        best = max(ell * T - ell * ell / 2 for ell in np.linspace(0, c, 20001))
        assert D.huber_dynamic(T, c) == pytest.approx(best, abs=1e-9)
        best_s = min(2 * x * x + c * max(T - x, 0) for x in np.linspace(0, 1, 200001))
        assert D.huber_static(T, c) == pytest.approx(best_s, abs=1e-9)


def test_real_fees_are_bounded_by_the_exponential_cost_model():
    """Lemma 2.11: 1 − 2phi/(1−phi) TV <= kappa <= 1 − 2phi/(1+phi) TV <= exp(−2phi/(1+phi) TV)."""
    rng = np.random.default_rng(4)
    for _ in range(300):
        m = int(rng.integers(2, 6))
        beta, b = rng.dirichlet(np.ones(m)), rng.dirichlet(np.ones(m))
        phi = float(rng.uniform(0, 0.2))
        kappa = brentq(lambda k: k - 1 + phi * np.abs(k * b - beta).sum(), 0.0, 1.0, xtol=1e-15)
        t = D.tv(b, beta)
        assert 1 - 2 * phi / (1 - phi) * t - 1e-12 <= kappa <= 1 - 2 * phi / (1 + phi) * t + 1e-12
        assert kappa <= np.exp(-2 * phi / (1 + phi) * t) + 1e-12


def test_input_validation():
    with pytest.raises(D.CeilingInputError):
        D.joint([[0.5, 0.6]])
    with pytest.raises(D.CeilingInputError):
        D.joint([[0.5, 0.5], [0.0, 0.0]])  # a signal value with zero probability
    with pytest.raises(D.CeilingInputError):
        D.ceiling(EXAMPLE, [0.5, 0.5, 0.0], 0.1)  # the reference portfolio must be strictly positive
    with pytest.raises(D.CeilingInputError):
        D.optimal_bets_state([0.5, 0.5], [0.5, 0.5], -0.1)
    with pytest.raises(D.CeilingInputError):
        D.dynamic_value_binary(EXAMPLE, 0.1)
