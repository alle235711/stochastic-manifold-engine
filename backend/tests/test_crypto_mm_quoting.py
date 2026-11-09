"""
C1 §3: GLFT closed form, exact ODE vs theta-form finite differences (independent, numerical sup), impact model,
asymptotics, and the order of the adiabatic approximation (log-log slopes) for sigma(t)/A(t) and for k(t).
Units: ticks-like (GLFT's own example: sigma = 0.3, A = 0.9, k = 0.3, gamma = 0.01).
"""

import math

import numpy as np
import pytest
from scipy import linalg

from models.market_making import quoting as qt

P0 = qt.GLFTParams(A=0.9, k=0.3, sigma=0.3, gamma=0.01)
Q = 6


def _fd_params(p, numeric=False):
    if numeric:
        lam = lambda d: p.A * np.exp(-p.k * d)  # noqa: E731 — the FD solver only sees lambda(delta)
        H = qt.numeric_hamiltonian(lam, p.gamma, -60.0, 120.0)
    else:
        H = qt.exponential_hamiltonian(p.A, p.k, p.gamma)
    return lambda t: (p.sigma, p.gamma, p.mu, p.xi, H, H)


def test_matrix_structure_matches_glft_prop2():
    M = qt.glft_matrix(P0, Q)
    q = qt.qgrid(Q)
    assert np.allclose(np.diag(M), P0.alpha * q**2)
    assert np.allclose(np.diag(M, 1), -P0.eta()) and np.allclose(M, M.T)
    assert P0.alpha == pytest.approx(0.5 * 0.3 * 0.01 * 0.09)
    assert P0.eta() == pytest.approx(0.9 * (1 + 0.01 / 0.3) ** (-(1 + 30.0)))
    sp = qt.spectrum(P0, Q)
    assert np.all(np.diff(sp.E) > 0)  # Jacobi matrix: simple spectrum
    assert np.all(sp.f0 > 0)  # Perron–Frobenius ground state


def test_v_constant_equals_matrix_exponential():
    for tau in (0.0, 1.0, 37.0):
        v, _ = qt.v_constant(P0, Q, tau)
        ref = linalg.expm(-qt.glft_matrix(P0, Q) * tau) @ np.ones(2 * Q + 1)
        assert np.allclose(v, ref / ref.max(), rtol=1e-10, atol=1e-13)


def test_exact_ode_with_constant_parameters_recovers_the_closed_form():
    T = 600.0
    ts = [0.0, 300.0, 590.0]
    sol = qt.solve_v_ode(lambda t: P0, Q, T, ts)
    for t in ts:
        v, _ = qt.v_constant(P0, Q, T - t)
        b1, a1 = qt.quotes_from_v(sol[t], P0)
        b2, a2 = qt.quotes_from_v(v, P0)
        assert np.nanmax(np.abs(b1 - b2)) < 1e-8 and np.nanmax(np.abs(a1 - a2)) < 1e-8


@pytest.mark.parametrize("numeric", [False, True])
def test_theta_finite_differences_equal_the_exact_ode(numeric):
    """The FD solver never uses v = e^{k theta}: agreement validates the linearisation and both solvers."""
    T = 60.0
    ts = [0.0, 30.0]
    fd = qt.theta_fd(_fd_params(P0, numeric), Q, T, ts, dt_max=0.05)
    for t in ts:
        v, _ = qt.v_constant(P0, Q, T - t)
        b_ode, a_ode = qt.quotes_from_v(v, P0)
        b_fd, a_fd = qt.quotes_from_theta(fd[t], P0)
        tol = 1e-6 if numeric else 1e-8
        assert np.nanmax(np.abs(b_fd - b_ode)) < tol and np.nanmax(np.abs(a_fd - a_ode)) < tol


def test_impact_model_matches_glft_prop5():
    """xi > 0: theta-form with the jump at our fills == linear system with eta e^{-k xi/2}, v(T) = e^{-k xi q²/2}."""
    p = qt.GLFTParams(A=0.9, k=0.3, sigma=0.3, gamma=0.01, xi=0.7)
    T, t = 40.0, 0.0
    fd = qt.theta_fd(_fd_params(p), Q, T, [t], dt_max=0.02)
    v, _ = qt.v_constant(p, Q, T - t)
    b_ode, a_ode = qt.quotes_from_v(v, p)
    b_fd, a_fd = qt.quotes_from_theta(fd[t], p)
    assert np.nanmax(np.abs(b_fd - b_ode)) < 1e-7 and np.nanmax(np.abs(a_fd - a_ode)) < 1e-7
    b0, _ = qt.asymptotic_quotes(P0, Q)
    bx, _ = qt.asymptotic_quotes(p, Q)
    assert np.all(bx[:-1] > b0[:-1])  # adverse selection widens the quotes


def test_drift_matches_glft_prop4_and_shifts_inventory_target():
    p = qt.GLFTParams(A=0.9, k=0.3, sigma=0.3, gamma=0.01, mu=0.0005)
    M = qt.glft_matrix(p, Q)
    q = qt.qgrid(Q)
    assert np.allclose(np.diag(M), p.alpha * q**2 - p.k * p.mu * q)
    f0 = qt.spectrum(p, Q).f0
    assert np.all(f0[Q + 1 :] > f0[:Q][::-1])  # positive drift: long inventory is preferred to the mirror short one
    b, a = qt.asymptotic_quotes(p, Q)
    b0, a0 = qt.asymptotic_quotes(P0, Q)
    assert b[Q] < b0[Q] and a[Q] > a0[Q]  # bids tighter, asks wider at q = 0


def _decay_slope(p, taus):
    b_inf, a_inf = qt.asymptotic_quotes(p, Q)
    errs = []
    for tau in taus:
        v, _ = qt.v_constant(p, Q, tau)
        b, a = qt.quotes_from_v(v, p)
        errs.append(max(np.nanmax(np.abs(b - b_inf)), np.nanmax(np.abs(a - a_inf))))
    return np.polyfit(taus, np.log(errs), 1)[0]


def test_long_horizon_converges_to_the_ground_state_at_the_gap_rate():
    """
    Prop. 3.4: the quotes converge at the rate of the first excited mode PRESENT in v(T). With symmetric data
    (A_bid = A_ask, mu = 0, v(T) even) parity is conserved and the odd mode phi_1 is never excited, so the rate is
    E2 − E0, not E1 − E0; breaking parity (drift) restores E1 − E0.
    """
    sp = qt.spectrum(P0, Q)
    assert _decay_slope(P0, np.array([20.0, 40.0, 60.0, 80.0])) == pytest.approx(-(sp.E[2] - sp.E[0]), rel=0.05)
    p = qt.GLFTParams(A=0.9, k=0.3, sigma=0.3, gamma=0.01, mu=0.002)
    sq = qt.spectrum(p, Q)
    assert _decay_slope(p, np.array([150.0, 200.0, 250.0, 300.0])) == pytest.approx(-(sq.E[1] - sq.E[0]), rel=0.05)


def test_gaussian_closed_form_is_the_continuum_limit():
    """GLFT Prop. 3 approximation: error at q = 0 shrinks as omega = sqrt(alpha/eta) -> 0 (with Q*sqrt(omega) large)."""
    errs = []
    for sigma in (0.6, 0.3, 0.15, 0.075):
        p = qt.GLFTParams(A=0.9, k=0.3, sigma=sigma, gamma=0.01)
        QQ = 40
        b, a = qt.asymptotic_quotes(p, QQ)
        bb, aa = qt.glft_approx_quotes(p, qt.qgrid(QQ))
        i = QQ  # q = 0
        errs.append(abs(b[i] - bb[i]) / abs(b[i] - p.base_spread))
    assert errs[-1] < errs[0] and errs[-1] < 0.05


def _sinusoid(P, amp_s=0.3, amp_a=0.3, base=P0):
    def params_at(t):
        return qt.GLFTParams(
            A=base.A * (1 + amp_a * math.cos(2 * math.pi * t / P)),
            k=base.k,
            sigma=base.sigma * (1 + amp_s * math.sin(2 * math.pi * t / P)),
            gamma=base.gamma,
        )

    return params_at


def _slope(x, y):
    return float(np.polyfit(np.log(x), np.log(y), 1)[0])


def test_adiabatic_approximation_is_first_order_and_the_correction_second_order():
    """sigma(t), A(t) slowly varying with period P: eps ~ 1/P. Exact = non-autonomous ODE (oracle on the future)."""
    gap = qt.spectrum(P0, Q).gap
    Ps = np.array([3200.0, 6400.0, 12800.0, 25600.0])  # eps_lin = 0.17 ... 0.02 (asymptotic regime)
    e0, e1 = [], []
    for P in Ps:
        f = _sinusoid(P)
        t = 0.3 * P
        T = t + 40.0 / gap  # terminal transient e^{-40}: negligible
        v = qt.solve_v_ode(f, Q, T, [t], max_segment=5.0 / gap)[t]
        b_ex, a_ex = qt.quotes_from_v(v, f(t))
        b0, a0 = qt.adiabatic_quotes(f(t), Q)
        b1, a1, _ = qt.first_order_correction(f, t, Q, dt=P * 1e-4)
        sl = slice(1, -1)
        e0.append(max(np.nanmax(np.abs(b_ex - b0)[sl]), np.nanmax(np.abs(a_ex - a0)[sl])))
        e1.append(max(np.nanmax(np.abs(b_ex - b1)[sl]), np.nanmax(np.abs(a_ex - a1)[sl])))
    s0, s1 = _slope(Ps, e0), _slope(Ps, e1)
    assert -1.1 <= s0 <= -0.9, (s0, e0)
    assert -2.2 <= s1 <= -1.8, (s1, e1)
    assert all(b < a for a, b in zip(e0, e1))


def test_adiabatic_with_varying_k_first_and_second_order():
    """k(t) varies: the linear system breaks; exact = theta-form FD with the exact (k(t)) Hamiltonian."""
    gap = qt.spectrum(P0, Q).gap
    Ps = np.array([3200.0, 6400.0, 12800.0, 25600.0])
    e0, e1 = [], []
    for P in Ps:

        def p_at(t, P=P):
            return qt.GLFTParams(
                A=P0.A, k=P0.k * (1 + 0.3 * math.sin(2 * math.pi * t / P)), sigma=P0.sigma, gamma=P0.gamma
            )

        def fd_at(t, p_at=p_at):
            p = p_at(t)
            H = qt.exponential_hamiltonian(p.A, p.k, p.gamma)
            return (p.sigma, p.gamma, 0.0, 0.0, H, H)

        t = 0.3 * P
        T = t + 40.0 / gap
        th = qt.theta_fd(fd_at, Q, T, [t], dt_max=0.25)[t]
        b_ex, a_ex = qt.quotes_from_theta(th, p_at(t))
        b0, a0 = qt.adiabatic_quotes(p_at(t), Q)
        b1, a1, _ = qt.first_order_correction(p_at, t, Q, dt=P * 1e-4)
        sl = slice(1, -1)
        e0.append(max(np.nanmax(np.abs(b_ex - b0)[sl]), np.nanmax(np.abs(a_ex - a0)[sl])))
        e1.append(max(np.nanmax(np.abs(b_ex - b1)[sl]), np.nanmax(np.abs(a_ex - a1)[sl])))
    s0, s1 = _slope(Ps, e0), _slope(Ps, e1)
    assert -1.1 <= s0 <= -0.9, (s0, e0)
    assert -2.2 <= s1 <= -1.8, (s1, e1)


def test_epsilon_scales_inversely_with_the_period():
    e1 = qt.adiabatic_epsilon(_sinusoid(500.0), 100.0, Q, 0.05)
    e2 = qt.adiabatic_epsilon(_sinusoid(1000.0), 200.0, Q, 0.1)
    assert e2["epsilon_lin"] == pytest.approx(e1["epsilon_lin"] / 2, rel=1e-3)
    assert e2["epsilon_h"] == pytest.approx(e1["epsilon_h"] / 2, rel=1e-2)


def test_asymmetric_intensities_are_symmetrised_correctly():
    p = qt.GLFTParams(A=0.9, k=0.3, sigma=0.3, gamma=0.01, A_ask=0.5)
    for tau in (5.0, 50.0):
        v, _ = qt.v_constant(p, Q, tau)
        ref = linalg.expm(-qt.glft_matrix(p, Q) * tau) @ np.ones(2 * Q + 1)
        assert np.allclose(v, ref / ref.max(), rtol=1e-9)
    b, a = qt.asymptotic_quotes(p, Q)
    assert b[Q] > a[Q]  # fewer ask fills => inventory drifts long => the bid is quoted wider than the ask at q = 0


def test_gaussian_approximation_with_overflowing_impact_is_nan_not_an_exception():
    p = qt.GLFTParams(A=0.9, k=300.0, sigma=0.3, gamma=0.01, xi=20.0)  # k xi / 4 = 1500 > 709
    b, a = qt.glft_approx_quotes(p, qt.qgrid(3))
    assert np.all(np.isnan(b)) and np.all(np.isnan(a))
