"""
§3 — optimal quoting (C1_THEORY.md §3). Units are the caller's (crypto/mm uses basis points of the mid and
seconds): delta, sigma*sqrt(t), xi, 1/k in the same price unit; A per time unit; gamma per price unit of P&L of
one order. Inventory q in {−Q, ..., Q} (units of one order), vector index i = q + Q.

Model (GLFT 2013, verified on arXiv:1105.3115v5, Prop. 1–5): dS = mu dt + sigma dW (+ xi jumps at OUR fills),
bid/ask fills Poisson with lambda(delta) = A e^{−k delta}, CARA(gamma) utility of X_T + q_T S_T.
theta-form (Prop. 3.1, DIMOSTRATO, any intensity): u = −exp(−gamma (x + q s + theta_q(t))),
    theta_q' = ½ gamma sigma² q² − mu q − H^b(theta_{q+1} − theta_q − (q+1) xi) − H^a(theta_{q−1} − theta_q − (1−q) xi),
    H(p) = sup_delta (lambda(delta)/gamma) (1 − e^{−gamma (delta + p)}),    delta* = argmax,   theta_q(T) = −ell q².
Exponential intensities and constant k: v = e^{k theta~}, theta~ = theta − ½ xi q², gives the LINEAR system
    v' = M(t) v,  M = diag(alpha q² − beta q) − eta_b' S_+ − eta_a' S_−,
    alpha = k gamma sigma²/2, beta = k mu, eta = A (1 + gamma/k)^{−(1 + k/gamma)}, eta' = eta e^{−k xi/2},
    delta^b(q) = (1/k) ln(v_q / v_{q+1}) + (1/gamma) ln(1 + gamma/k) + xi/2   (ask: v_{q−1}).
With sigma(t), A(t), mu(t) time-dependent (k, gamma, xi constant) the same holds pointwise (Prop. 3.2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Callable, Dict, Optional, Sequence, Tuple

import numpy as np
from scipy import linalg
from scipy.integrate import solve_ivp


@dataclass(frozen=True)
class GLFTParams:
    A: float  # bid-side intensity scale (and ask side unless A_ask is given)
    k: float
    sigma: float
    gamma: float
    mu: float = 0.0
    xi: float = 0.0  # permanent mid jump at each of our fills (GLFT §5.2): adverse selection
    A_ask: Optional[float] = None

    @property
    def alpha(self) -> float:
        return 0.5 * self.k * self.gamma * self.sigma**2

    @property
    def beta(self) -> float:
        return self.k * self.mu

    def eta(self, side: str = "bid") -> float:
        A = self.A if side == "bid" or self.A_ask is None else self.A_ask
        return A * (1.0 + self.gamma / self.k) ** (-(1.0 + self.k / self.gamma)) * math.exp(-0.5 * self.k * self.xi)

    @property
    def base_spread(self) -> float:
        """(1/gamma) ln(1 + gamma/k) + xi/2: the inventory-independent part of each quote."""
        return math.log1p(self.gamma / self.k) / self.gamma + 0.5 * self.xi


def qgrid(Q: int) -> np.ndarray:
    return np.arange(-Q, Q + 1, dtype=float)


def glft_matrix(p: GLFTParams, Q: int) -> np.ndarray:
    """M with (M v)_q = (alpha q² − beta q) v_q − eta_b' v_{q+1} − eta_a' v_{q−1} (absent beyond ±Q)."""
    q = qgrid(Q)
    n = q.size
    M = np.diag(p.alpha * q**2 - p.beta * q)
    eb, ea = p.eta("bid"), p.eta("ask")
    idx = np.arange(n - 1)
    M[idx, idx + 1] = -eb
    M[idx + 1, idx] = -ea
    return M


def _symmetrizer(p: GLFTParams, Q: int) -> np.ndarray:
    """Lambda = diag(rho^i), rho = sqrt(eta_b/eta_a): Lambda M Lambda^{-1} symmetric (off-diag −sqrt(eta_a eta_b))"""
    rho = math.sqrt(p.eta("bid") / p.eta("ask"))
    return rho ** np.arange(2 * Q + 1, dtype=float)


def v_terminal(p: GLFTParams, Q: int, ell: float = 0.0) -> np.ndarray:
    """v(T) = exp(−k (ell + xi/2) q²) (ell: terminal inventory penalty; xi/2 from theta~ = theta − ½ xi q²)."""
    return np.exp(-p.k * (ell + 0.5 * p.xi) * qgrid(Q) ** 2)


@dataclass(frozen=True)
class Spectrum:
    E: np.ndarray  # eigenvalues of M, ascending
    f0: np.ndarray  # positive ground state in v-coordinates, max-normalised
    gap: float  # E1 − E0
    S: np.ndarray  # symmetrised matrix
    phi: np.ndarray  # orthonormal eigenvectors of S (columns)
    lam: np.ndarray  # symmetriser diagonal


def spectrum(p: GLFTParams, Q: int) -> Spectrum:
    M = glft_matrix(p, Q)
    lam = _symmetrizer(p, Q)
    S = (lam[:, None] * M) / lam[None, :]
    S = 0.5 * (S + S.T)
    E, phi = linalg.eigh(S)
    g0 = phi[:, 0] / lam
    g0 = np.abs(g0)  # Perron–Frobenius: the ground state has one sign
    return Spectrum(E, g0 / g0.max(), float(E[1] - E[0]), S, phi, lam)


def v_constant(p: GLFTParams, Q: int, tau: float, ell: float = 0.0) -> Tuple[np.ndarray, float]:
    """
    Exact v(T − tau) = exp(−M tau) v(T) for constant parameters, returned as (v / max v, log max v)
    so that long horizons neither overflow nor underflow (quotes use ratios only).
    """
    sp = spectrum(p, Q)
    c = sp.phi.T @ (sp.lam * v_terminal(p, Q, ell))
    w = np.exp(-(sp.E - sp.E[0]) * tau) * c
    v = (sp.phi @ w) / sp.lam
    m = float(np.max(np.abs(v)))
    return v / m, math.log(m) - sp.E[0] * tau


def quotes_from_v(v: np.ndarray, p: GLFTParams) -> Tuple[np.ndarray, np.ndarray]:
    """(delta_bid(q), delta_ask(q)) for q = −Q..Q; NaN where the side is not quoted (q = Q bid, q = −Q ask)."""
    lv = np.log(v)
    n = v.size
    bid = np.full(n, np.nan)
    ask = np.full(n, np.nan)
    bid[:-1] = (lv[:-1] - lv[1:]) / p.k + p.base_spread
    ask[1:] = (lv[1:] - lv[:-1]) / p.k + p.base_spread
    return bid, ask


def quotes_from_theta(theta: np.ndarray, p: GLFTParams) -> Tuple[np.ndarray, np.ndarray]:
    """Quotes from the untransformed theta (any xi): delta^b = c0 + theta_q − theta_{q+1} + (q+1) xi."""
    Q = (theta.size - 1) // 2
    q = qgrid(Q)
    c0 = math.log1p(p.gamma / p.k) / p.gamma
    bid = np.full(theta.size, np.nan)
    ask = np.full(theta.size, np.nan)
    bid[:-1] = c0 + theta[:-1] - theta[1:] + (q[:-1] + 1) * p.xi
    ask[1:] = c0 + theta[1:] - theta[:-1] + (1 - q[1:]) * p.xi
    return bid, ask


def asymptotic_quotes(p: GLFTParams, Q: int) -> Tuple[np.ndarray, np.ndarray]:
    """GLFT Theorem 2: T − t -> infinity limit, from the ground state f0 of M."""
    return quotes_from_v(spectrum(p, Q).f0, p)


def glft_approx_quotes(p: GLFTParams, q: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    GLFT closed-form approximation (Prop. 3 + drift, §5.1), Gaussian ground state of the continuum problem:
      delta^b ≈ c + [−mu/(gamma sigma²) + (2q+1)/2] w,   delta^a ≈ c + [mu/(gamma sigma²) − (2q−1)/2] w,
      w = sqrt(sigma² gamma / (2 k A) (1 + gamma/k)^{1 + k/gamma}),  c = (1/gamma) ln(1 + gamma/k) (+ xi/2).
    Symmetric A only.
    """
    q = np.asarray(q, dtype=float)
    if p.xi and 0.25 * p.k * p.xi > 700.0:  # e^{k xi/4} would overflow float64: explicit NaN, never an exception
        return np.full(q.shape, np.nan), np.full(q.shape, np.nan)
    w = math.sqrt(p.sigma**2 * p.gamma / (2 * p.k * p.A) * (1 + p.gamma / p.k) ** (1 + p.k / p.gamma))
    if p.xi:
        w *= math.exp(0.25 * p.k * p.xi)  # eta' = eta e^{−k xi/2} enters as 1/sqrt(eta')
    drift = p.mu / (p.gamma * p.sigma**2) if p.sigma > 0 else 0.0
    c = p.base_spread
    return c + (-drift + (2 * q + 1) / 2) * w, c + (drift - (2 * q - 1) / 2) * w


# ── exact non-autonomous linear ODE (sigma(t), A(t), mu(t); k, gamma, xi constant) ───────────────
def solve_v_ode(
    params_at: Callable[[float], GLFTParams],
    Q: int,
    T: float,
    t_eval: Sequence[float],
    *,
    ell: float = 0.0,
    rtol: float = 1e-11,
    atol: float = 1e-13,
    max_segment: Optional[float] = None,
) -> Dict[float, np.ndarray]:
    """
    Integrates v' = M(t) v backwards from v(T) (Prop. 3.2) with DOP853, renormalising between segments
    (the system is linear, quotes depend on ratios). Returns {t: v(t)/max v(t)}. Raises if k, gamma or xi
    change with t (then the problem is no longer linear: use theta_fd).
    """
    p_T = params_at(T)
    ts = sorted({float(t) for t in t_eval if t <= T}, reverse=True)
    out: Dict[float, np.ndarray] = {}
    y = v_terminal(p_T, Q, ell)
    y = y / np.max(y)
    cur = float(T)

    def rhs(t: float, v: np.ndarray) -> np.ndarray:
        p = params_at(t)
        if p.k != p_T.k or p.gamma != p_T.gamma or p.xi != p_T.xi:
            raise ValueError("solve_v_ode: k, gamma and xi must be constant (use theta_fd otherwise)")
        return glft_matrix(p, Q) @ v

    for t in ts:
        while cur > t:
            nxt = t if max_segment is None else max(t, cur - max_segment)
            if nxt < cur:
                sol = solve_ivp(rhs, (cur, nxt), y, method="DOP853", rtol=rtol, atol=atol)
                if not sol.success:
                    raise RuntimeError(sol.message)
                y = sol.y[:, -1]
                y = y / np.max(np.abs(y))
            cur = nxt
        out[t] = y.copy()
    return out


# ── theta-form HJB by finite differences (reference solver, any intensity, any k(t)) ────────────
Hamiltonian = Callable[[np.ndarray], Tuple[np.ndarray, np.ndarray, np.ndarray]]  # p -> (H, dH/dp, delta*)


def exponential_hamiltonian(A: float, k: float, gamma: float) -> Hamiltonian:
    """Closed form: H(p) = (eta/k) e^{k p}, H' = eta e^{k p}, delta* = (1/gamma) ln(1 + gamma/k) − p (no xi here)."""
    eta = A * (1.0 + gamma / k) ** (-(1.0 + k / gamma))
    c0 = math.log1p(gamma / k) / gamma

    def H(p: np.ndarray):
        e = eta * np.exp(k * p)
        return e / k, e, c0 - p

    return H


def numeric_hamiltonian(
    lam: Callable[[np.ndarray], np.ndarray],
    gamma: float,
    delta_lo: float,
    delta_hi: float,
    *,
    n_grid: int = 401,
    n_golden: int = 80,
) -> Hamiltonian:
    """
    H(p) = sup_{delta in [lo, hi]} (lambda(delta)/gamma)(1 − e^{−gamma (delta + p)}), computed WITHOUT any
    closed form: grid scan, then vectorised golden-section refinement around the best grid point.
    dH/dp by the envelope theorem: lambda(delta*) e^{−gamma (delta* + p)}.
    """
    grid = np.linspace(delta_lo, delta_hi, n_grid)
    gr = (math.sqrt(5.0) - 1.0) / 2.0

    def f(d: np.ndarray, p: np.ndarray) -> np.ndarray:
        return lam(d) / gamma * (1.0 - np.exp(-gamma * (d + p)))

    def H(p: np.ndarray):
        p = np.asarray(p, dtype=float)
        vals = f(grid[:, None], p[None, :])
        j = np.argmax(vals, axis=0)
        a = grid[np.maximum(j - 1, 0)]
        b = grid[np.minimum(j + 1, n_grid - 1)]
        for _ in range(n_golden):
            c = b - gr * (b - a)
            d = a + gr * (b - a)
            left = f(c, p) > f(d, p)  # the maximum lies in [a, d]
            b = np.where(left, d, b)
            a = np.where(left, a, c)
        ds = 0.5 * (a + b)
        Hv = np.maximum(f(ds, p), 0.0)
        dH = lam(ds) * np.exp(-gamma * (ds + p))
        return Hv, np.where(Hv > 0, dH, 0.0), ds

    return H


def theta_rhs(
    theta: np.ndarray, sigma: float, gamma: float, mu: float, xi: float, Hb: Hamiltonian, Ha: Hamiltonian
) -> Tuple[np.ndarray, float]:
    """d theta / dt and the largest linearised rate (for the explicit step-size bound)."""
    n = theta.size
    Q = (n - 1) // 2
    q = qgrid(Q)
    out = 0.5 * gamma * sigma**2 * q**2 - mu * q
    pb = theta[1:] - theta[:-1] - (q[:-1] + 1) * xi
    pa = theta[:-1] - theta[1:] - (1 - q[1:]) * xi
    hb, db, _ = Hb(pb)
    ha, da, _ = Ha(pa)
    out[:-1] -= hb
    out[1:] -= ha
    rate = float(np.max(np.concatenate([db, da, [0.0]])))
    return out, rate


def theta_fd(
    params_at: Callable[[float], Tuple[float, float, float, float, Hamiltonian, Hamiltonian]],
    Q: int,
    T: float,
    t_eval: Sequence[float],
    *,
    ell: float = 0.0,
    dt_max: float = 0.05,
    cfl: float = 0.25,
) -> Dict[float, np.ndarray]:
    """
    Explicit RK4 finite differences in time for the theta-form HJB, backwards from theta(T) = −ell q².
    params_at(t) -> (sigma, gamma, mu, xi, H_bid, H_ask). Step = min(dt_max, cfl / max rate, distance to the
    next output time). This solver never uses the linearisation v = e^{k theta}: it is the independent
    reference for the ODE (constant k) and the only exact solver when k varies with t.
    """
    q = qgrid(Q)
    th = -ell * q**2
    ts = sorted({float(t) for t in t_eval if t <= T}, reverse=True)
    out: Dict[float, np.ndarray] = {}
    cur = float(T)

    def F(t: float, x: np.ndarray) -> Tuple[np.ndarray, float]:
        s, g, m, xi, Hb, Ha = params_at(t)
        return theta_rhs(x, s, g, m, xi, Hb, Ha)

    for target in ts:
        while cur > target + 1e-15:
            k1, r = F(cur, th)
            h = min(dt_max, cfl / max(r, 1e-12), cur - target)
            # backwards in t: theta(t − h) = theta(t) − h * dtheta/dt
            k2, _ = F(cur - h / 2, th - h / 2 * k1)
            k3, _ = F(cur - h / 2, th - h / 2 * k2)
            k4, _ = F(cur - h, th - h * k3)
            th = th - h / 6.0 * (k1 + 2 * k2 + 2 * k3 + k4)
            th = th - th[Q]  # constants do not matter; keeps numbers bounded
            cur -= h
        out[target] = th.copy()
    return out


# ── adiabatic approximation (§3.3–3.4) ───────────────────────────────────────────────────────────
def ergodic_relative_value(p: GLFTParams, Q: int) -> Tuple[np.ndarray, Spectrum]:
    """h*(q) = (1/k) ln f0(q) (theta~ coordinates): stationary relative value of the instantaneous problem."""
    sp = spectrum(p, Q)
    return np.log(sp.f0) / p.k, sp


def adiabatic_quotes(p: GLFTParams, Q: int) -> Tuple[np.ndarray, np.ndarray]:
    """Zero-order adiabatic quotes: the asymptotic GLFT quotes of the CURRENT parameters (causal)."""
    return asymptotic_quotes(p, Q)


def generator(p: GLFTParams, Q: int, f0: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    Doob transform of E0 − M by the ground state: Markov generator G with rates
    pi(q -> q+1) = eta_b' f0(q+1)/f0(q), pi(q -> q−1) = eta_a' f0(q−1)/f0(q); returns (G, stationary mu).
    """
    n = f0.size
    G = np.zeros((n, n))
    idx = np.arange(n - 1)
    G[idx, idx + 1] = p.eta("bid") * f0[1:] / f0[:-1]
    G[idx + 1, idx] = p.eta("ask") * f0[:-1] / f0[1:]
    G[np.arange(n), np.arange(n)] = -G.sum(axis=1)
    # stationary distribution: left null vector
    w, vl = linalg.eig(G.T)
    i = int(np.argmin(np.abs(w)))
    mu = np.real(vl[:, i])
    mu = np.abs(mu) / np.sum(np.abs(mu))
    return G, mu


def first_order_correction(
    params_at: Callable[[float], GLFTParams], t: float, Q: int, dt: float
) -> Tuple[np.ndarray, np.ndarray, Dict[str, float]]:
    """
    First-order adiabatic quotes (Prop. 3.6, DERIVATO FORMALMENTE): h = h*(t) + zeta,
        G zeta = −Pi_mu dh*/dt,   <mu, zeta> = 0,
    with dh*/dt by a central difference of the instantaneous relative value. Valid for k(t), sigma(t), A(t)
    alike (the theta~-form is used). Requires the derivative of the parameters, i.e. a forecast.
    Returns (bid, ask, diagnostics with epsilon = k ||zeta||_inf and the gap).
    """
    p0 = params_at(t)
    h0, sp = ergodic_relative_value(p0, Q)
    hp, _ = ergodic_relative_value(params_at(t + dt), Q)
    hm, _ = ergodic_relative_value(params_at(t - dt), Q)
    dh = (hp - hm) / (2 * dt)
    G, mu = generator(p0, Q, sp.f0)
    rhs = -(dh - np.dot(mu, dh))
    A_ = np.vstack([G, mu[None, :]])
    b_ = np.concatenate([rhs, [0.0]])
    zeta = np.linalg.lstsq(A_, b_, rcond=None)[0]
    h = h0 + zeta
    bid = np.full(h.size, np.nan)
    ask = np.full(h.size, np.nan)
    bid[:-1] = h[:-1] - h[1:] + p0.base_spread
    ask[1:] = h[1:] - h[:-1] + p0.base_spread
    return bid, ask, {"epsilon_h": float(p0.k * np.max(np.abs(zeta))), "gap": sp.gap}


def adiabatic_epsilon(params_at: Callable[[float], GLFTParams], t: float, Q: int, dt: float) -> Dict[str, float]:
    """eps_lin = ||dS/dt||_2 / gap² (Theorem 3.5 for the linear case) and the first-order size eps_h."""
    S0 = spectrum(params_at(t), Q)
    dS = (spectrum(params_at(t + dt), Q).S - spectrum(params_at(t - dt), Q).S) / (2 * dt)
    _, _, d = first_order_correction(params_at, t, Q, dt)
    return {"epsilon_lin": float(np.linalg.norm(dS, 2) / S0.gap**2), "gap": S0.gap, "epsilon_h": d["epsilon_h"]}


def with_k(p: GLFTParams, k: float) -> GLFTParams:
    return replace(p, k=k)
