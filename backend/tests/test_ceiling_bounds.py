"""
CEILING_THEORY §4–§5 — one risky asset with a proportional cost: duality, thresholds, Gaussian form, leverage cap,
carried positions, verdicts. Numerical checks with fixed seeds.
"""

import math

import numpy as np
import pytest
from scipy import integrate
from scipy import stats as sps

from models.ceiling import bounds as B


def _law(rng, m, scale=0.02):
    r = rng.normal(0.0, scale, m)
    r[0] = -abs(r[0]) - 0.6 * scale
    r[-1] = abs(r[-1]) + 0.6 * scale
    return rng.dirichlet(np.ones(m)), r


def _joint(rng, nx, m, scale=0.02, centre=True):
    """Joint law of (X, r) on nx x m points; returns re-centred so that E r = 0 when `centre`."""
    P = rng.dirichlet(np.ones(nx * m) * rng.uniform(0.5, 3.0)).reshape(nx, m)
    r = np.sort(rng.normal(0.0, scale, m))
    if centre:
        r = r - float(P.sum(axis=0) @ r)
    return P, r


def _kl(p, q):
    m = p > 0
    return float(np.sum(p[m] * np.log(p[m] / q[m])))


# ── Lambda, psi (Cor. 4.7) ──────────────────────────────────────────────────────────────────────────
def test_lambda_and_psi_match_numerical_integration():
    for k in [0.0, 0.25, 0.5, 1.0, 2.0, 3.0, 5.0]:
        lam = 2 * integrate.quad(lambda z: (z - k) ** 2 * sps.norm.pdf(z), k, k + 40, epsabs=0, epsrel=1e-11)[0]
        psi = 2 * integrate.quad(lambda z: (z - k) * sps.norm.pdf(z), k, k + 40, epsabs=0, epsrel=1e-11)[0]
        assert float(B.lambda_gauss(k)) == pytest.approx(lam, rel=1e-8)
        assert float(B.psi_gauss(k)) == pytest.approx(psi, rel=1e-8)
    assert float(B.lambda_gauss(0.0)) == pytest.approx(1.0)
    assert float(B.psi_gauss(0.0)) == pytest.approx(math.sqrt(2 / math.pi))
    # the values quoted in the document
    for k, v in [(0.5, 0.42), (1.0, 0.15), (2.0, 0.012), (3.0, 4.1e-4)]:
        assert float(B.lambda_gauss(k)) == pytest.approx(v, rel=0.04)


def test_lambda_is_decreasing_bounded_and_continuous_across_the_series_switch():
    ks = np.linspace(0, 37, 3701)
    lam = B.lambda_gauss(ks)
    assert np.all(np.diff(lam) <= 0)
    assert np.all(lam <= np.exp(-0.5 * ks * ks) + 1e-300)
    # asymptotic series 2 phi(k) [2/k^3 − 12/k^5 + 90/k^7 − 840/k^9] agrees with the closed form at k = 12, and the
    # two branches agree at the switch k = 30
    k = 12.0
    series = 2 * sps.norm.pdf(k) * (2 / k**3 - 12 / k**5 + 90 / k**7 - 840 / k**9)
    assert float(B.lambda_gauss(k)) == pytest.approx(series, rel=1e-4)
    a, b = float(B.lambda_gauss(30.0)), float(B.lambda_gauss(30.0 + 1e-9))
    assert a > 0 and b == pytest.approx(a, rel=1e-5)
    assert float(B.lambda_gauss(40.0)) == 0.0 or float(B.lambda_gauss(40.0)) < 1e-300  # underflow, never negative


def test_gaussian_information_turnover_curve_has_slope_equal_to_the_cost():
    """Cor. 4.7 / Thm 2.5 (i): along the soft-threshold family dJ/dT = c (cost = Lagrange multiplier)."""
    rho, sigma = 0.1, 0.01
    cs = np.linspace(1e-5, 3e-3, 400)
    k = cs / (rho * sigma)
    base = rho**2 / (2 * (1 - rho**2))
    J = base * B.extracted_fraction_gauss(k)
    T = np.array([B.gaussian_turnover(rho, sigma, c) for c in cs])
    net = np.array([B.gaussian_ceiling(rho, sigma, c) for c in cs])
    assert np.allclose(net, J - cs * T, rtol=1e-10, atol=1e-15)  # net = J − c T
    slope = np.diff(J) / np.diff(T)
    mid = 0.5 * (cs[1:] + cs[:-1])
    assert np.max(np.abs(slope / mid - 1)) < 5e-3


def test_gaussian_ceiling_matches_monte_carlo_of_the_soft_threshold_rule():
    rng = np.random.default_rng(0)
    rho, sigma, c = 0.2, 0.01, 0.0015
    z = rng.standard_normal(2_000_000)
    mu = rho * sigma * z
    var_c = sigma**2 * (1 - rho**2)
    mc = np.mean(np.maximum(np.abs(mu) - c, 0) ** 2) / (2 * var_c)
    assert B.gaussian_ceiling(rho, sigma, c) == pytest.approx(mc, rel=0.01)
    turn = np.mean(np.maximum(np.abs(mu) - c, 0)) / var_c
    assert B.gaussian_turnover(rho, sigma, c) == pytest.approx(turn, rel=0.01)
    capped = 3 * np.mean(np.maximum(np.abs(mu) - c, 0))
    assert B.leverage_ceiling_gauss(rho, sigma, c, 3.0) == pytest.approx(capped, rel=0.01)
    assert B.gaussian_ceiling(rho, sigma, 0.0) == pytest.approx(rho**2 / (2 * (1 - rho**2)))
    assert B.gaussian_ceiling(0.0, sigma, c) == 0.0


def test_required_rho_table():
    """The table of §5 (sigma_day = 4 %, target 1 %/day, leading order a = 0)."""
    sd = 0.04
    expected = {
        1: (None, 0.639, 0.0005, None),
        10: (0.573, 0.256, 0.0015, 0.02),
        60: (0.291, 0.134, 0.0037, 0.09),
        600: (0.139, 0.071, 0.0118, 0.46),
        3600: (0.098, 0.060, 0.0288, 1.23),
        14400: (0.099, 0.076, 0.0575, 2.01),
        86400: (0.159, 0.147, 0.1397, 2.64),
    }
    for h, (r10, r4, r0, lev) in expected.items():
        n = B.periods_per_day(h)
        sh = sd / math.sqrt(n)
        got10 = B.required_rho(sh, 10e-4, n)
        if r10 is None:
            assert got10 is None and B.required_information(sh, 10e-4, n) is None
        else:
            assert got10 == pytest.approx(r10, abs=6e-4)
            assert B.gaussian_turnover(got10, sh, 10e-4) == pytest.approx(lev, abs=6e-3)
            assert n * B.gaussian_ceiling(got10, sh, 10e-4) == pytest.approx(B.TARGET_1PCT_PER_DAY, rel=1e-6)
        assert B.required_rho(sh, 4e-4, n) == pytest.approx(r4, abs=6e-4)
        assert B.required_rho(sh, 0.0, n) == pytest.approx(r0, abs=6e-5)
    # the ceiling is increasing in rho, so "required" is a threshold
    vals = [B.gaussian_ceiling(r, 0.008, 0.001) for r in np.linspace(0.01, 0.9, 60)]
    assert np.all(np.diff(vals) > 0)
    # Cor. 5.3: L = 5, sigma_d = 4 %, c = 10 bp  =>  I_h >= 0.0025 nats per period
    assert B.required_information_leverage(10e-4, 5, sd) == pytest.approx(0.0025, abs=2e-5)


# ── Theorem 4.2: exact optimum, dual certificate, no trade ──────────────────────────────────────────
def test_cost_duality_certificate_weak_duality_and_no_trade():
    rng = np.random.default_rng(1)
    traded = 0
    for _ in range(300):
        p, r = _law(rng, int(rng.integers(3, 9)))
        c = float(rng.choice([0.0, 0.002, 0.01]))
        res = B.optimal_position(p, r, c)
        mu = float(p @ r)
        if abs(mu) <= c:  # Thm 4.2 (iii)
            assert res["pi"] == 0.0 and res["growth"] == 0.0
            for pi in np.linspace(-5, 5, 41):  # no position has positive growth
                w = 1 + pi * r - c * abs(pi)
                if np.all(w > 0):
                    assert p @ np.log(w) <= 1e-12
            continue
        traded += 1
        q = res["q"]
        assert q.sum() == pytest.approx(1.0, abs=1e-9)  # the dual optimiser is a probability ...
        assert abs(res["mean_q"]) == pytest.approx(c, abs=1e-9)  # ... on the boundary of M_c ...
        assert _kl(p, q) == pytest.approx(res["growth"], abs=1e-10)  # ... whose KL equals the optimal growth
        assert res["growth"] > 0 and np.sign(res["pi"]) == np.sign(mu)
        for _ in range(20):  # Lemma 4.1 against random members of M_c
            qq = rng.dirichlet(np.ones(len(p)))
            if abs(qq @ r) <= c:
                assert res["growth"] <= _kl(p, qq) + 1e-10
        for pi in res["pi"] * np.array([0.5, 0.9, 1.1, 1.5]):  # optimality of pi*
            w = 1 + pi * r - c * abs(pi)
            if np.all(w > 0):
                assert p @ np.log(w) <= res["growth"] + 1e-12
    assert traded > 100


def test_arbitrage_is_reported_as_infinite_growth():
    res = B.optimal_position([0.5, 0.5], [0.01, 0.03], 0.005)  # every return exceeds the cost
    assert res["growth"] == float("inf")


def test_cost_adjusted_information_is_monotone_in_the_cost_and_below_mutual_information():
    rng = np.random.default_rng(2)
    for _ in range(60):
        P, r = _joint(rng, int(rng.integers(2, 5)), int(rng.integers(3, 7)))
        px, pr = P.sum(axis=1), P.sum(axis=0)
        mi = sum(px[i] * _kl(P[i] / px[i], pr) for i in range(P.shape[0]))
        vals = [B.cost_adjusted_information(P, r, c) for c in (0.0, 0.001, 0.003, 0.01, 0.05)]
        assert np.all(np.diff(vals) <= 1e-12)  # Thm 4.2 (ii)
        assert vals[0] <= mi + 1e-10  # E r = 0: the unconditional law is in M_0 (Barron–Cover)
        assert vals[-1] == pytest.approx(0.0, abs=1e-12)  # cost above every conditional mean


def test_scale_information_cannot_be_monetised():
    """Prop. 4.3: X predicts the volatility, not the sign: I(X; r) > 0 but the ceiling is 0."""
    r = np.array([-0.03, -0.01, 0.01, 0.03])
    P = 0.5 * np.array([[0.05, 0.45, 0.45, 0.05], [0.45, 0.05, 0.05, 0.45]])
    px, pr = P.sum(axis=1), P.sum(axis=0)
    mi = sum(px[i] * _kl(P[i] / px[i], pr) for i in range(2))
    assert mi > 0.3
    assert B.cost_adjusted_information(P, r, 0.0) == pytest.approx(0.0, abs=1e-14)


def test_pointwise_bounds_thm_4_2_iv_prop_4_4_thm_4_5():
    rng = np.random.default_rng(3)
    checked = 0
    for _ in range(200):
        P, r = _joint(rng, int(rng.integers(2, 5)), int(rng.integers(3, 7)))
        px, pr = P.sum(axis=1), P.sum(axis=0)
        v = (r.max() - r.min()) ** 2 / 4  # Hoeffding: a bounded variable is sub-Gaussian with this proxy
        c = float(rng.choice([0.0005, 0.002, 0.006]))
        var_mu, info = 0.0, 0.0
        for i in range(P.shape[0]):
            p = P[i] / px[i]
            mu, d = float(p @ r), _kl(p, pr)
            var_mu += px[i] * mu * mu
            info += px[i] * d
            assert mu * mu <= 2 * v * d + 1e-15  # Prop. 4.4 (mu_0 = 0)
            g = B.optimal_position(p, r, c)["growth"]
            if abs(mu) > c:
                checked += 1
                assert g <= d * (abs(mu) - c) / abs(mu) + 1e-12  # Thm 4.2 (iv)
                assert g <= d * max(0.0, 1 - c / math.sqrt(2 * v * d)) + 1e-12  # Thm 4.5
            if d <= B.pointwise_information_threshold(c, v):
                assert g == 0.0  # below the pointwise threshold nothing can be earned
        assert var_mu <= 2 * v * info + 1e-15
    assert checked > 100


def test_diffusive_bound_and_soft_threshold():
    """Prop. 4.6: growth <= (1+a)(|mu|−c)^{+2}/(2 var), a = largest net gain; nearly attained for small returns."""
    rng = np.random.default_rng(4)
    ratios = []
    for _ in range(200):
        p, r = _law(rng, int(rng.integers(4, 9)), scale=0.002)
        c = float(rng.choice([0.0, 2e-4]))
        mu, var = float(p @ r), float(p @ r**2 - (p @ r) ** 2)
        res = B.optimal_position(p, r, c)
        if res["pi"] == 0.0:
            assert B.soft_threshold_growth(mu, var, c) == 0.0
            continue
        a = float(np.max(res["pi"] * r - c * abs(res["pi"])))
        assert res["growth"] <= B.soft_threshold_growth(mu, var, c, a=max(a, 0.0)) + 1e-14
        if a < 0.2:
            ratios.append(res["growth"] / B.soft_threshold_growth(mu, var, c))
    assert len(ratios) > 20 and 0.7 < min(ratios) and max(ratios) < 1.2


def test_leverage_cap_prop_4_8():
    rng = np.random.default_rng(5)
    for _ in range(100):
        P, r = _joint(rng, int(rng.integers(2, 5)), int(rng.integers(3, 7)))
        px = P.sum(axis=1)
        c, L = 0.002, float(rng.choice([1.0, 3.0, 10.0]))
        growth, lin, quad = 0.0, 0.0, 0.0
        for i in range(P.shape[0]):
            p = P[i] / px[i]
            mu = float(p @ r)
            best = max(
                (float(p @ np.log(1 + pi * r - c * abs(pi))) for pi in np.linspace(-L, L, 401)
                 if np.all(1 + pi * r - c * abs(pi) > 0)),
                default=0.0,
            )
            growth += px[i] * best
            lin += px[i] * max(abs(mu) - c, 0.0)
            quad += px[i] * mu * mu
        assert growth <= L * lin + 1e-12 <= L * quad / (4 * c) + 2e-12


def test_concentrated_signals_and_q_star():
    info, c, v, n = 2e-4, 1e-3, 1e-4, 1440.0
    assert B.concentrated_ceiling(info, 1.0, c, v) == 0.0  # diffuse: below the pointwise threshold
    rare = B.concentrated_ceiling(info, 1e-4, c, v)
    assert 0.9 * info < rare < info  # rare and strong: the cost is almost irrelevant
    qs = B.q_star(info, c, v, n)
    assert 0 < qs < 1
    assert n * B.concentrated_ceiling(info, qs, c, v) == pytest.approx(B.TARGET_1PCT_PER_DAY, rel=1e-9)
    assert n * B.concentrated_ceiling(info, 2 * qs, c, v) < B.TARGET_1PCT_PER_DAY
    assert B.q_star(1e-7, c, v, n) == 0.0  # n I below the target: excluded even for q -> 0
    assert B.q_star(info, 0.0, v, n) == 1.0


def test_carried_positions_value_is_maximal_at_a_flat_start():
    """Prop. 5.6: V(beta) = E max_pi [pi mu − pi^2 s2/2 − c1 |pi − beta|] is concave, even, maximal at 0."""
    rho, sigma, c1 = 0.15, 0.01, 0.001
    s2 = sigma**2 * (1 - rho**2)
    z, w = np.polynomial.hermite_e.hermegauss(120)
    w = w / w.sum()
    mu = rho * sigma * z

    def value(beta):
        # maximiser: soft threshold of the unconstrained optimum mu/s2 towards beta
        target = mu / s2
        pi = beta + np.sign(target - beta) * np.maximum(np.abs(target - beta) - c1 / s2, 0.0)
        return float(w @ (pi * mu - 0.5 * pi**2 * s2 - c1 * np.abs(pi - beta)))

    betas = np.linspace(-30, 30, 61)
    vals = np.array([value(b) for b in betas])
    assert vals.argmax() == 30 and np.allclose(vals, vals[::-1], atol=1e-12)
    assert np.all(np.diff(vals, 2) <= 1e-12)
    assert value(0.0) == pytest.approx(B.gaussian_ceiling(rho, sigma, c1), rel=2e-3)  # = static formula, one-way cost
    assert B.gaussian_ceiling(rho, sigma, c1) > B.gaussian_ceiling(rho, sigma, 2 * c1)


# ── verdicts (§5) ───────────────────────────────────────────────────────────────────────────────────
def test_verdicts():
    n1s, s1s = 86400.0, 0.04 / math.sqrt(86400.0)
    # 1 s, tiny information: n I_hi = 0.0086 < 0.00995  ->  excluded by information alone
    v = B.verdict(0.0, 1e-7, s1s, n1s, 5e-4)
    assert v["verdict"] == B.VERDICT_EXCLUDED and "informazione" in v["reason"]
    # 1 s, plenty of information by the zero-cost bound, but the cost kills it
    v = B.verdict(1e-4, 1e-3, s1s, n1s, 5e-4, p_independence=0.001)
    assert v["verdict"] == B.VERDICT_EXCLUDED and "costi" in v["reason"]
    assert v["ceiling_info_hi"] > 1.0 and v["ceiling_cost_hi"] < 1e-12
    # unknown fee: the information bound does not exclude, nothing else can be said
    v = B.verdict(1e-4, 1e-3, s1s, n1s, None, p_independence=0.001)
    assert v["verdict"] == B.VERDICT_UNDETERMINED and "commissione" in v["reason"]
    # 1 h, strong significant signal: not excluded
    n1h, s1h = 24.0, 0.04 / math.sqrt(24.0)
    v = B.verdict(0.02, 0.03, s1h, n1h, 5e-4, p_independence=0.001)
    assert v["verdict"] == B.VERDICT_NOT_EXCLUDED
    # same interval without a significant test: undetermined
    assert B.verdict(0.02, 0.03, s1h, n1h, 5e-4, p_independence=0.4)["verdict"] == B.VERDICT_UNDETERMINED
    # interval straddling the requirement: undetermined
    assert B.verdict(1e-4, 0.03, s1h, n1h, 5e-4, p_independence=0.001)["verdict"] == B.VERDICT_UNDETERMINED
    assert B.verdict(0.02, 0.03, s1h, n1h, 5e-4, enough_data=False)["verdict"] == B.VERDICT_UNDETERMINED
    # the exclusion uses the rigorous slack a = 1 and rho^2 <= 2 I: it is weaker than the leading-order ceiling
    hi = B.daily_ceilings(0.004, s1h, n1h, 5e-4, a=1.0)
    lead = B.daily_ceilings(0.004, s1h, n1h, 5e-4, a=0.0, rho=B.rho_from_info(0.004))
    assert hi["gauss"] >= lead["gauss"]
    assert hi["gauss"] <= hi["info"]  # never above the information ceiling


def test_input_validation():
    with pytest.raises(B.BoundsInputError):
        B.lambda_gauss(-1.0)
    with pytest.raises(B.BoundsInputError):
        B.gaussian_ceiling(1.0, 0.01, 0.001)
    with pytest.raises(B.BoundsInputError):
        B.verdict(0.2, 0.1, 0.01, 24.0, 0.001)
    with pytest.raises(B.BoundsInputError):
        B.optimal_position([0.5, 0.6], [0.01, -0.01], 0.0)
