"""
§C2 — fair value of a TradFi perpetual from its external underlying (docs/crypto/C2_THEORY.md, sections cited).

Units: natural-log prices; event timestamps in integer ns; variance rates per SECOND (log^2 / s).

  §1  PiecewiseConstant (calendar-dependent rates), exact OU transition composed over regime pieces, and
      FairValueFilter: exact Kalman filter with irregular observation times for the state (X_u, B_{u+theta}) in
      "lead time" u, where X is the latent log fair value of the underlying (random walk, variance rate
      sigma^2(t)) and B the perpetual-minus-underlying basis (OU with regime-dependent kappa, eta^2, mu and a mean
      linear in the funding rate). Observations: underlying z = X_s + e (at u = s), perpetual mid
      y = X_{t-theta} + B_t + e' (at u = t - theta). F_t = E[X_t + B_{t+theta} | info] is the fair value of the
      perpetual mid theta seconds ahead. Causality: CausalClock (LookAheadError).
      offsession_steady_state: continuous-time Riccati limit when only the perpetual is observed (§1.4).
  §2  hy_contrast / lead_lag: Hayashi–Yoshida covariation with the time shift of Hoffmann–Rosenbaum–Yoshida (2013),
      Bernoulli 19(2), eq. (9): U(theta) = sum_{I,J} dX(I) dY(J) 1{I ∩ (J − theta) ≠ ∅}; argmax |U| (smallest on ties).
  §3  moment estimators: noise/variance regression E[dz^2 | dt] = 2r + sigma^2 dt; OU + white noise from the
      autocovariances (phi = gamma(2)/gamma(1)); funding slope by OLS.
  §4  informed-taker model: psi(x) = phi(x) − x Phi(−x), per-fill and per-time gains, sufficient no-quote bound.
  §5  MDE in units of the daily standard deviation.

Pure: stdlib maths, numpy and scipy only; no I/O.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Iterator, Optional, Sequence, Tuple

import numpy as np
from scipy import linalg as sla
from scipy import optimize as sopt
from scipy import stats as sps

from .causal import CausalClock

NS = 1_000_000_000


# ── §1 calendar-dependent piecewise constants ─────────────────────────────────────────────────────
class PiecewiseConstant:
    """
    f(t) = values[0] on (−inf, knots[0]), values[i] on [knots[i−1], knots[i]), values[-1] on [knots[-1], inf).
    knots: strictly increasing ns. `integral(t0, t1)` = int_{t0}^{t1} f(t) dt in SECONDS·value (exact).
    """

    __slots__ = ("knots", "values", "_cum")

    def __init__(self, knots: Sequence[int], values: Sequence[float]):
        k = [int(x) for x in knots]
        v = [float(x) for x in values]
        if len(v) != len(k) + 1:
            raise ValueError("values must have len(knots) + 1 entries")
        if any(b <= a for a, b in zip(k, k[1:])):
            raise ValueError("knots must be strictly increasing")
        self.knots, self.values = k, v
        cum = [0.0]
        for i in range(1, len(k)):
            cum.append(cum[-1] + v[i] * (k[i] - k[i - 1]) / NS)
        self._cum = cum

    @classmethod
    def constant(cls, value: float) -> "PiecewiseConstant":
        return cls([], [value])

    def index(self, t: int) -> int:
        return bisect_right(self.knots, t)

    def at(self, t: int) -> float:
        return self.values[bisect_right(self.knots, t)]

    def _G(self, t: int) -> float:
        k = self.knots
        if not k:
            return self.values[0] * t / NS
        i = bisect_right(k, t)
        if i == 0:
            return self.values[0] * (t - k[0]) / NS
        return self._cum[i - 1] + self.values[i] * (t - k[i - 1]) / NS

    def integral(self, t0: int, t1: int) -> float:
        return self._G(t1) - self._G(t0)

    def pieces(self, t0: int, t1: int) -> Iterator[Tuple[int, int, int]]:
        """(start, end, value index) covering [t0, t1) in order (nothing if t1 <= t0)."""
        if t1 <= t0:
            return
        k = self.knots
        i = bisect_right(k, t0)
        a = t0
        while i < len(k) and k[i] < t1:
            yield a, k[i], i
            a = k[i]
            i += 1
        yield a, t1, i


@dataclass(frozen=True)
class OUParams:
    """dB = −kappa (B − mu_eff) dt + sqrt(eta2) dW, mu_eff = mu + beta_funding · funding rate (§1.2)."""

    kappa: float  # 1/s
    eta2: float  # log^2 / s
    mu: float  # log

    @property
    def stationary_var(self) -> float:
        return self.eta2 / (2.0 * self.kappa) if self.kappa > 0 else math.inf


def ou_step(kappa: float, eta2: float, mu: float, dt_s: float) -> Tuple[float, float, float]:
    """Exact transition b' = phi b + c + w, Var w = q over dt_s seconds (kappa -> 0: random walk). DIMOSTRATO §1.2."""
    if dt_s <= 0:
        return 1.0, 0.0, 0.0
    a = kappa * dt_s
    if a < 1e-12:
        return 1.0, 0.0, eta2 * dt_s
    phi = math.exp(-a)
    return phi, mu * (-math.expm1(-a)), eta2 * (-math.expm1(-2.0 * a)) / (2.0 * kappa)


def compose(first: Tuple[float, float, float], second: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """Affine-Gaussian transitions composed (first then second): exact (Markov property)."""
    p1, c1, q1 = first
    p2, c2, q2 = second
    return p2 * p1, p2 * c1 + c2, p2 * p2 * q1 + q2


@dataclass(frozen=True)
class FVParams:
    """
    Parameters of the state-space model (§1.1). Regime index r(t) in {0 = market closed, 1 = regular session} is
    given by a PiecewiseConstant on the common clock (crypto/mm/session_calendar.py builds it).
    """

    theta_ns: int  # lag of the perpetual behind the underlying (>= 0)
    sigma2: Tuple[float, float]  # variance rate of X per second, (closed, session)
    ou: Tuple[OUParams, OUParams]  # basis, (closed, session)
    beta_funding: float = 0.0
    prior_var_x: float = 1e-2  # diffuse-ish prior for the first observation (10 % sd)

    def __post_init__(self):
        if self.theta_ns < 0:
            raise ValueError("theta_ns must be >= 0: a perpetual that LEADS its underlying has no external edge (§2.3)")
        if min(self.sigma2) < 0:
            raise ValueError("sigma2 must be >= 0")


@dataclass(slots=True)
class _State:
    u: int
    x: float
    b: float
    p11: float
    p12: float
    p22: float

    def copy(self) -> "_State":
        return _State(self.u, self.x, self.b, self.p11, self.p12, self.p22)


@dataclass(frozen=True)
class FVEstimate:
    t: int
    F: float  # E[X_t + B_{t+theta} | info]  (log)
    var_F: float
    x: float  # E[X_t | info]
    var_x: float
    b: float  # E[B_{t+theta} | info]
    var_b: float
    age_under_s: float  # seconds since the last underlying observation (inf if none)
    regime: int


class FairValueFilter:
    """
    Exact Kalman filter of (X_u, B_{u+theta}) with irregular times (§1.3). Observations arrive in timestamp order
    (the replay merge guarantees it; CausalClock refuses otherwise). An underlying observation at s is a
    measurement at u = s; a perpetual observation at t is a measurement at u = t − theta. Every perpetual
    observation that can still arrive has u >= (last timestamp seen) − theta, so underlying measurements with
    u <= that horizon are merged into the main state in u order (exact); later ones wait in a queue and are applied
    on a cached copy (`head`). estimate(t, L) predicts the head to u = t: X to t, B to t + theta.
    """

    def __init__(self, params: FVParams, regime: PiecewiseConstant, *, name: str = "fair value filter"):
        self.p = params
        self.regime = regime
        self.clock = CausalClock(name)
        self.main: Optional[_State] = None
        self.queue: Deque[Tuple[int, float, float]] = deque()
        self._head: Optional[_State] = None
        self.fr = 0.0
        self.last_under_ts: Optional[int] = None
        self.n_under = 0
        self.n_perp = 0

    # -- model pieces --
    def _mu(self, ou: OUParams) -> float:
        return ou.mu + self.p.beta_funding * self.fr

    def _advance(self, s: _State, u1: int) -> None:
        u0 = s.u
        if u1 <= u0:
            return
        th = self.p.theta_ns
        qx = 0.0
        for a, b, i in self.regime.pieces(u0, u1):
            qx += self.p.sigma2[_reg(self.regime, i)] * (b - a) / NS
        tr = (1.0, 0.0, 0.0)
        for a, b, i in self.regime.pieces(u0 + th, u1 + th):
            ou = self.p.ou[_reg(self.regime, i)]
            tr = compose(tr, ou_step(ou.kappa, ou.eta2, self._mu(ou), (b - a) / NS))
        phi, c, qb = tr
        s.b = phi * s.b + c
        s.p11 += qx
        s.p12 *= phi
        s.p22 = phi * phi * s.p22 + qb
        s.u = u1

    @staticmethod
    def _update(s: _State, h2: float, z: float, r: float) -> None:
        """Measurement z = x + h2·b + e, Var e = r (h2 = 0 underlying, 1 perpetual); Joseph form."""
        p11, p12, p22 = s.p11, s.p12, s.p22
        ph1 = p11 + h2 * p12
        ph2 = p12 + h2 * p22
        S = ph1 + h2 * ph2 + r
        if not S > 0:
            return
        k1, k2 = ph1 / S, ph2 / S
        innov = z - (s.x + h2 * s.b)
        s.x += k1 * innov
        s.b += k2 * innov
        # A = I − K h^T, h = (1, h2); P' = A P A^T + r K K^T
        a11, a12, a21, a22 = 1.0 - k1, -k1 * h2, -k2, 1.0 - k2 * h2
        t11 = a11 * p11 + a12 * p12
        t12 = a11 * p12 + a12 * p22
        t21 = a21 * p11 + a22 * p12
        t22 = a21 * p12 + a22 * p22
        s.p11 = t11 * a11 + t12 * a12 + r * k1 * k1
        s.p12 = t11 * a21 + t12 * a22 + r * k1 * k2
        s.p22 = t21 * a21 + t22 * a22 + r * k2 * k2

    def _init(self, u: int, x0: float) -> None:
        ou = self.p.ou[_reg(self.regime, self.regime.index(u + self.p.theta_ns))]
        var_b = ou.stationary_var if math.isfinite(ou.stationary_var) else self.p.prior_var_x
        self.main = _State(u, x0, self._mu(ou), self.p.prior_var_x, 0.0, var_b)
        self._head = None

    def _flush(self, horizon_u: int) -> None:
        q, m = self.queue, self.main
        while q and q[0][0] <= horizon_u:
            u, z, r = q.popleft()
            self._advance(m, u)
            self._update(m, 0.0, z, r)

    # -- inputs (timestamp order) --
    def set_funding(self, ts: int, fr: float) -> None:
        self.clock.ingest(ts)
        if math.isfinite(fr):
            self.fr = float(fr)
            self._head = None

    def observe_underlying(self, ts: int, z: float, r: float) -> None:
        self.clock.ingest(ts)
        if not (math.isfinite(z) and r >= 0):
            return
        th = self.p.theta_ns
        if self.main is None:
            self._init(ts - th, z)
        self.last_under_ts = ts
        self.n_under += 1
        self.queue.append((ts, z, r))
        self._flush(ts - th)
        h = self._head
        if h is not None:
            if self.queue:
                self._advance(h, ts)
                self._update(h, 0.0, z, r)
            else:
                self._head = None

    def observe_perp(self, ts: int, y: float, r: float) -> None:
        self.clock.ingest(ts)
        if not (math.isfinite(y) and r >= 0):
            return
        u = ts - self.p.theta_ns
        if self.main is None:
            ou = self.p.ou[_reg(self.regime, self.regime.index(ts))]
            self._init(u, y - self._mu(ou))
        self._flush(u)
        m = self.main
        if u > m.u:
            self._advance(m, u)
        self._update(m, 1.0, y, r)
        self.n_perp += 1
        self._head = None

    # -- output --
    def head(self) -> Optional[_State]:
        if self.main is None:
            return None
        if self._head is None:
            h = self.main.copy()
            for u, z, r in self.queue:
                self._advance(h, u)
                self._update(h, 0.0, z, r)
            self._head = h
        return self._head

    def estimate(self, t: int, latency: int = 0) -> Optional[FVEstimate]:
        self.clock.check(t, latency)
        h = self.head()
        if h is None:
            return None
        s = h.copy()
        self._advance(s, max(t, s.u))
        age = (t - self.last_under_ts) / NS if self.last_under_ts is not None else math.inf
        return FVEstimate(
            t=t,
            F=s.x + s.b,
            var_F=max(0.0, s.p11 + 2.0 * s.p12 + s.p22),
            x=s.x,
            var_x=max(0.0, s.p11),
            b=s.b,
            var_b=max(0.0, s.p22),
            age_under_s=age,
            regime=_reg(self.regime, self.regime.index(t)),
        )


def _reg(pc: PiecewiseConstant, i: int) -> int:
    return 1 if pc.values[i] >= 0.5 else 0


def posterior_var_since_close(var_at_close: float, sigma2_closed: float, dt_s: float) -> float:
    """§1.4, Prop. 1.2 (DIMOSTRATO): with no observation of X after the close, Var(X_t | info) grows linearly."""
    return var_at_close + sigma2_closed * max(0.0, dt_s)


def offsession_steady_state(sigma2: float, ou: OUParams, r_perp: float, obs_dt_s: float) -> np.ndarray:
    """
    §1.4, Prop. 1.3: stationary posterior covariance of (X, B) when ONLY the perpetual is observed, every obs_dt_s
    seconds with noise variance r_perp, in the continuous-observation limit (noise density R = r_perp·obs_dt_s):
    solution of 0 = A P + P A^T + Q − P H^T R^{-1} H P, A = diag(0, −kappa), Q = diag(sigma2, eta2), H = (1, 1).
    """
    A = np.array([[0.0, 0.0], [0.0, -ou.kappa]])
    Q = np.diag([sigma2, ou.eta2])
    H = np.array([[1.0, 1.0]])
    R = np.array([[max(r_perp * obs_dt_s, 1e-300)]])
    return sla.solve_continuous_are(A.T, H.T, Q, R)


# ── §2 Hayashi–Yoshida with a time shift (HRY 2013) ───────────────────────────────────────────────
def _strict(ts: np.ndarray, name: str) -> None:
    if ts.size and np.any(np.diff(ts) <= 0):
        raise ValueError(f"{name}: observation times must be strictly increasing (thin duplicates first)")


def hy_contrast(tx: Sequence[int], x: Sequence[float], ty: Sequence[int], y: Sequence[float], thetas: Sequence[int]):
    """
    U(theta) = sum_{I in I, J in J} dX(I) dY(J) 1{I ∩ (J − theta) ≠ ∅}, I = (tx_i, tx_{i+1}], J = (ty_j, ty_{j+1}]
    (HRY 2013 §3.2; the two indicator cases of the paper coincide with this one condition, the summation
    restrictions I_bar <= T / J_bar <= T are edge effects and are not applied). theta > 0 <=> Y lags X.
    Exact, O((n_x + n_y) log n_y) per theta.
    """
    tx = np.asarray(tx, dtype=np.int64)
    ty = np.asarray(ty, dtype=np.int64)
    _strict(tx, "tx")
    _strict(ty, "ty")
    dx = np.diff(np.asarray(x, dtype=float))
    dy = np.diff(np.asarray(y, dtype=float))
    a, b = tx[:-1], tx[1:]
    c, d = ty[:-1], ty[1:]
    cum = np.concatenate([[0.0], np.cumsum(dy)])
    out = np.empty(len(thetas))
    for k, th in enumerate(thetas):
        th = int(th)
        lo = np.searchsorted(d, a + th, side="right")  # first J with sup > a + theta
        hi = np.searchsorted(c, b + th, side="left")  # J with inf < b + theta
        hi = np.maximum(hi, lo)
        out[k] = float(dx @ (cum[hi] - cum[lo]))
    return out


def hy_brute(tx, x, ty, y, theta: int) -> float:
    """O(n_x n_y) reference of hy_contrast (tests)."""
    s = 0.0
    for i in range(len(tx) - 1):
        for j in range(len(ty) - 1):
            if tx[i] < ty[j + 1] - theta and ty[j] - theta < tx[i + 1]:
                s += (x[i + 1] - x[i]) * (y[j + 1] - y[j])
    return s


@dataclass(frozen=True)
class LeadLag:
    theta_ns: int
    U: np.ndarray
    grid: np.ndarray
    rho: np.ndarray  # U / sqrt(RV_x RV_y): HY correlation at each shift
    peak_ratio: float  # max |U| / median |U| over the grid (diagnostic of identifiability, §2.2)


def lead_lag(tx, x, ty, y, grid: Sequence[int]) -> LeadLag:
    """theta_hat = smallest maximiser of |U(theta)| on the grid (HRY 2013, eq. (9) and the tie rule of §3.3)."""
    g = np.asarray(grid, dtype=np.int64)
    U = hy_contrast(tx, x, ty, y, g)
    return lead_lag_from_contrast(g, U, float(np.sum(np.diff(x) ** 2)), float(np.sum(np.diff(y) ** 2)))


def lead_lag_from_contrast(grid: np.ndarray, U: np.ndarray, rv_x: float, rv_y: float) -> LeadLag:
    """Same, from contrasts summed over days (U is additive across disjoint windows)."""
    g = np.asarray(grid, dtype=np.int64)
    U = np.asarray(U, dtype=float)
    absU = np.abs(U)
    m = absU.max() if absU.size else 0.0
    cand = g[absU >= m] if m > 0 else g[:1]
    norm = math.sqrt(rv_x * rv_y) if rv_x > 0 and rv_y > 0 else math.nan
    med = float(np.median(absU)) if absU.size else math.nan
    return LeadLag(
        theta_ns=int(cand.min()),
        U=U,
        grid=g,
        rho=U / norm if norm == norm else np.full_like(U, np.nan),
        peak_ratio=float(m / med) if med and med > 0 else math.inf,
    )


def previous_tick(ts: Sequence[int], v: Sequence[float], step_ns: int) -> Tuple[np.ndarray, np.ndarray]:
    """Last value in each bucket [k step, (k+1) step) stamped at its own time: strictly increasing output."""
    ts = np.asarray(ts, dtype=np.int64)
    v = np.asarray(v, dtype=float)
    if ts.size == 0:
        return ts, v
    bucket = ts // int(step_ns)
    last = np.r_[bucket[1:] != bucket[:-1], True]
    out_t, out_v = ts[last], v[last]
    keep = np.r_[True, np.diff(out_t) > 0]
    return out_t[keep], out_v[keep]


# ── §3 moment estimators ─────────────────────────────────────────────────────────────────────────
def noise_variance_regression(dt_s: Sequence[float], dz: Sequence[float]) -> Dict[str, float]:
    """
    §3.1 (DIMOSTRATO): z_i = X_{s_i} + e_i, e i.i.d. (0, r) independent of X, X a martingale with variance rate
    sigma^2 => E[(z_{i+1} − z_i)^2 | s] = sigma^2 (s_{i+1} − s_i) + 2 r. OLS of dz^2 on (1, dt); also the
    Roll-type estimate r = −Cov(dz_i, dz_{i+1}) (valid for consecutive increments sharing an observation).
    """
    t = np.asarray(dt_s, dtype=float)
    z = np.asarray(dz, dtype=float)
    ok = np.isfinite(t) & np.isfinite(z) & (t > 0)
    t, z = t[ok], z[ok]
    out = {"n": int(t.size), "sigma2": math.nan, "r": math.nan, "r_roll": math.nan}
    if t.size < 3:
        return out
    X = np.column_stack([np.ones_like(t), t])
    coef, *_ = np.linalg.lstsq(X, z * z, rcond=None)
    out["sigma2"] = float(coef[1])
    out["r"] = float(coef[0] / 2.0)
    out["r_roll"] = float(-np.mean((z[1:] - z.mean()) * (z[:-1] - z.mean())))
    return out


def ou_from_autocov(segments, dt_s: float, lag: int = 1) -> Dict[str, float]:
    """
    §3.2 (DIMOSTRATO): b_k = B_{k dt} + nu_k with B stationary OU and nu white (Var nu) independent =>
    gamma(h) = V phi^h for h >= 1, gamma(0) = V + Var nu, phi = e^{−kappa dt}. Hence, for any lag m >= 1,
    phi^m = gamma(2m)/gamma(m), V = gamma(m)/phi^m, kappa = −ln(phi^m)/(m dt), eta^2 = 2 kappa V,
    Var nu = gamma(0) − V, mu = mean. A lag m with 1 − phi^m not tiny is far less noisy than m = 1 when
    kappa dt << 1 (VERIFICATO NUMERICAMENTE, tests). `segments`: one array or a list of arrays on the same grid
    (lag pairs never straddle two segments, e.g. two sessions). NaN when phi^m is not in (0, 1).
    """
    if isinstance(segments, np.ndarray) or (len(segments) and np.isscalar(segments[0])):
        segments = [segments]
    segs = [np.asarray(v, dtype=float) for v in segments]
    segs = [v[np.isfinite(v)] for v in segs]
    n = int(sum(v.size for v in segs))
    out = {"n": n, "mu": math.nan, "phi": math.nan, "kappa": math.nan, "eta2": math.nan, "V": math.nan,
           "noise_var": math.nan}
    if n < 10:
        return out
    mu = float(np.concatenate(segs).mean())
    m = max(1, int(lag))
    lags = (0, m, 2 * m)
    g = [0.0, 0.0, 0.0]
    c = [0, 0, 0]
    for v in segs:
        e = v - mu
        for j, h in enumerate(lags):
            if e.size > h:
                g[j] += float(e[h:] @ e[: e.size - h])
                c[j] += e.size - h
    g0, g1, g2 = (g[j] / c[j] if c[j] else math.nan for j in range(3))
    out["mu"] = mu
    if not (g1 > 0 and g2 > 0):
        return out
    phim = g2 / g1
    if not 0 < phim < 1:
        out["phi"] = phim ** (1.0 / m) if phim > 0 else phim
        return out
    V = g1 / phim
    kappa = -math.log(phim) / (m * dt_s)
    phi = math.exp(-kappa * dt_s)
    out.update(phi=phi, V=V, kappa=kappa, eta2=2.0 * kappa * V, noise_var=g0 - V)
    return out


def predictability(s: Sequence[float], dm: Sequence[float]) -> Dict[str, float]:
    """
    §3.2, Prop. 3.2: regression of the future relative mid change dm = (m_{t+tau} − m_t)/m_t on the mispricing
    s = (m_t − exp F_t)/exp F_t. Under the model beta -> −1 for tau >= theta (−Var(true gap)/Var(s) with noise in F);
    beta = 0 when the perpetual's mid is a martingale in our filtration (theta = 0: the negative control).
    """
    x = np.asarray(s, dtype=float)
    y = np.asarray(dm, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    out = {"n": int(x.size), "beta": math.nan, "se_iid": math.nan, "r2": math.nan}
    if x.size < 10 or np.var(x) <= 0:
        return out
    a, b = ols_slope(x, y)
    res = y - a - b * x
    out["beta"] = b
    out["se_iid"] = float(math.sqrt(np.var(res) / (x.size * np.var(x))))
    out["r2"] = float(1 - np.var(res) / np.var(y)) if np.var(y) > 0 else math.nan
    return out


def ols_slope(x: Sequence[float], y: Sequence[float]) -> Tuple[float, float]:
    """(intercept, slope) of y on x; slope 0 when x has no variance (e.g. constant funding)."""
    xv = np.asarray(x, dtype=float)
    yv = np.asarray(y, dtype=float)
    ok = np.isfinite(xv) & np.isfinite(yv)
    xv, yv = xv[ok], yv[ok]
    if xv.size == 0:
        return math.nan, 0.0
    vx = float(np.var(xv))
    if vx <= 1e-30:
        return float(yv.mean()), 0.0
    slope = float(np.mean((xv - xv.mean()) * (yv - yv.mean())) / vx)
    return float(yv.mean() - slope * xv.mean()), slope


# ── §4 informed takers and the no-quote bound ────────────────────────────────────────────────────
def psi(x: float) -> float:
    """psi(x) = phi(x) − x Phi(−x) = E[(Z − x)^+] for Z ~ N(0,1): positive, decreasing, psi(0) = 1/sqrt(2 pi)."""
    return float(sps.norm.pdf(x) - x * sps.norm.sf(x))


def informed_gain_per_fill(delta: float, Sigma: float) -> float:
    """
    §4.1, Prop. 4.1 (DIMOSTRATO): a taker knows V with V − F ~ N(0, Sigma) given our information and sells to our
    bid at F − delta iff V < F − delta. Expected gain per fill (gross) = delta − sqrt(Sigma) lambda(delta/sqrt(Sigma))
    with lambda(x) = phi(x)/Phi(−x) > x, hence < 0 for every delta.
    """
    if Sigma <= 0:
        return math.nan
    s = math.sqrt(Sigma)
    x = delta / s
    return float(delta - s * sps.norm.pdf(x) / sps.norm.sf(x))


def quote_value_rate(delta: float, Sigma: float, A: float, k: float, lam_informed: float, fee: float) -> float:
    """
    §4.2: expected gain per unit time of one side quoted at depth delta from F (all in the same units, e.g. bp):
    g = A e^{−k delta} (delta − f) + lam_i [ (delta − f) Phi(−delta/s) − s phi(delta/s) ],  s = sqrt(Sigma).
    """
    s = math.sqrt(Sigma) if Sigma > 0 else 0.0
    unin = A * math.exp(-k * delta) * (delta - fee)
    if s == 0:
        return unin
    x = delta / s
    return float(unin + lam_informed * ((delta - fee) * sps.norm.sf(x) - s * sps.norm.pdf(x)))


def no_quote_sigma_threshold(A: float, k: float, lam_informed: float, fee: float, rho: float) -> Dict[str, float]:
    """
    §4.3, Prop. 4.3 (DIMOSTRATO, fee >= 0): sup_delta g(delta, Sigma) < rho for every Sigma > Sigma_star with
      U* = A e^{−k f − 1}/k (sup of the uninformed term, at delta = f + 1/k),
      delta_max = sup{delta >= f + 1/k : A e^{−k delta}(delta − f) >= rho},
      sqrt(Sigma_star) = max(delta_max, (U* − rho) / (lam_i psi(1))).
    If U* <= rho no depth reaches rho even without informed takers (Sigma_star = 0).
    """
    if fee < 0:
        raise ValueError("the bound needs fee >= 0 (a rebate breaks (delta − f) <= delta)")
    if A <= 0 or k <= 0 or lam_informed <= 0 or rho <= 0:
        raise ValueError("A, k, lam_informed, rho must be > 0")
    u_star = A * math.exp(-k * fee - 1.0) / k
    out = {"U_star": u_star, "delta_max": math.nan, "Sigma_star": 0.0, "psi1": psi(1.0)}
    if u_star <= rho:
        return out
    d0 = fee + 1.0 / k

    def h(d):
        return A * math.exp(-k * d) * (d - fee) - rho

    hi = d0 + 1.0 / k
    while h(hi) > 0:
        hi = d0 + 2.0 * (hi - d0)
    dmax = float(sopt.brentq(h, d0, hi, xtol=1e-12))
    s_star = max(dmax, (u_star - rho) / (lam_informed * psi(1.0)))
    out.update(delta_max=dmax, Sigma_star=s_star * s_star)
    return out


def required_net_per_fill_bps(target_daily: float, fills_per_day: float, notional: float, capital: float) -> float:
    """§3.4: net per fill (bp of notional) needed for `target_daily` given turnover = fills·notional/capital."""
    turnover = fills_per_day * notional / capital
    return math.inf if turnover <= 0 else 1e4 * target_daily / turnover


# ── §5 protocol ──────────────────────────────────────────────────────────────────────────────────
def mde_in_sd(n_days: int, alpha: float = 0.05, power: float = 0.80, deff: float = 1.0) -> float:
    """MDE of a mean of n_days daily values, in units of their standard deviation: (z_{1−a/2} + z_pow) sqrt(deff/n)."""
    if n_days <= 0:
        return math.inf
    return float((sps.norm.ppf(1 - alpha / 2) + sps.norm.ppf(power)) * math.sqrt(deff / n_days))
