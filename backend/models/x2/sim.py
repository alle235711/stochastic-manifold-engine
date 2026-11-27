"""
models/x2/sim.py — one-year account paths under goal-reaching policies, with the frictions the closed forms of
goal.py ignore: discrete (per-bar) rebalancing, gaps, a leverage cap, proportional costs on turnover, a financing
spread on the notional, a ruin floor and an estimated (not known) volatility. Pure numpy/scipy, no I/O.

Policies (volatility units x = k * sigma_hat; k = notional / wealth):
  const        x fixed, never stops                          (the user's formula at x = x*, or Kelly at x = s0)
  const_lock   x fixed, cash once wealth net of the exit cost reaches the target
  browne       digital replication of b * 1{success}:  x = phi(eta) / (Phi(eta) sqrt(tau)),  eta = Phi^-1(W e^{r tau}/b)
  three_level  replication of b 1_A + h 1_B (+ 0 on C) with Q(C) = q_loss (goal.three_level)
All are feedback rules in (time left, wealth): none needs the Sharpe ratio, except const at the Kelly volatility.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

import math
import numpy as np
from scipy.special import log_ndtr, ndtr, ndtri

from .goal import three_level

_LOG_SQRT_2PI = 0.5 * math.log(2.0 * math.pi)


@dataclass(frozen=True)
class Policy:
    kind: str                     # const | const_lock | browne | three_level
    x: float = 0.0                # volatility units for const / const_lock
    b: float = 2.0                # target used by the policy (gross multiple)
    h: float = 0.5                # floor of three_level
    q_loss: float = 0.0           # Q-mass of total loss of three_level
    lock: bool = False            # stop in cash at the target (const only; always True for the other kinds)

    def label(self) -> str:
        if self.kind in ("const", "const_lock"):
            return f"{self.kind}(x={self.x:.3g})"
        if self.kind == "browne":
            return f"browne(b={self.b:.4g})"
        return f"three_level(b={self.b:.4g},h={self.h},qC={self.q_loss:.3g})"


def _browne_x(W: np.ndarray, tau: float, b: float, r: float) -> np.ndarray:
    u = np.clip(W * math.exp(r * tau) / b, 1e-300, 1.0 - 1e-15)
    eta = ndtri(u)
    log_ratio = (-0.5 * eta * eta - _LOG_SQRT_2PI) - log_ndtr(eta)  # log(phi/Phi), stable for eta -> -inf
    return np.exp(log_ratio) / math.sqrt(tau)


def _three_level_x(W: np.ndarray, tau: float, b: float, h: float, cA: float, cC: float, r: float) -> np.ndarray:
    """Volatility of the replicating wealth V(t, y) = e^{-r tau}[h Phi((y-cC)/sqrt tau) + (b-h) Phi((y-cA)/sqrt tau)],
    after solving V = W for the Q-Brownian state y (V is increasing in y; bisection)."""
    st = math.sqrt(tau)
    disc = math.exp(-r * tau)
    lo = np.full(W.shape, min(cA, cC) - 12.0 * st - 12.0)
    hi = np.full(W.shape, max(cA, cC) + 12.0 * st + 12.0)
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        v = disc * (h * ndtr((mid - cC) / st) + (b - h) * ndtr((mid - cA) / st))
        up = v < W
        lo = np.where(up, mid, lo)
        hi = np.where(up, hi, mid)
    y = 0.5 * (lo + hi)
    eC = (y - cC) / st
    eA = (y - cA) / st
    dens = disc * (h * np.exp(-0.5 * eC * eC) + (b - h) * np.exp(-0.5 * eA * eA)) / math.sqrt(2.0 * math.pi)
    return dens / (st * np.maximum(W, 1e-300))


def simulate(R: np.ndarray, policy: Policy, *, steps_per_year: float, b_eval: float, sigma0: float,
             r: float = 0.0, cost: float = 0.0, fin_spread: float = 0.0, lev_cap: float = np.inf,
             ruin: float = 0.01, h: float = 0.5, ewma_halflife: float = 20.0,
             sigma_known: Optional[float] = None, fixed_fee: float = 0.0, band: float = 0.0,
             floor: float = 0.0, floor_protected: bool = False, return_arrays: bool = False) -> Dict[str, float]:
    """Run `policy` on every row of R.

    R: (n_paths, n_steps) simple excess returns of ONE unit of notional per bar (funding etc. already inside).
    Wealth starts at 1. Per bar: choose notional N = k W (k = min(x / sigma_hat, lev_cap)); pay cost * |N - N_drift|;
    W <- (W - cost) (1 + r/P) + N (R - fin_spread/P); W >= 0 (no debt: knock-out / negative-balance protection).
    Stop in cash at the target (net of the exit cost) for the lock policies; account closed when W <= ruin.
    sigma_hat: causal EWMA of R^2 (half-life in bars) started at sigma0, unless sigma_known is given.
    fixed_fee: fee per order in units of the INITIAL capital (e.g. 2 EUR on 1000 EUR = 0.002), charged on every
    rebalance, stop and final close. band: rebalance only if |N_target - N_drift| > band * max(|N_target|,|N_drift|)
    (0 = every bar); a stop or a close is always executed.
    Returns probabilities and path statistics; b_eval is the success threshold on W_T.

    floor (X2_2027_GRID, added after X2_2027; floor = 0 reproduces the original numbers bit for bit): F in units of the
    initial capital. The part F of the capital is never put at risk: the policy runs on the cushion A = W - F
    (notional N = k A, Browne on the cushion with target b - F), the account is closed when A <= ruin, and the target
    and the stop keep their meaning on total wealth W. floor_protected = False: only W >= 0 is enforced (a gap can
    push W below F: CFD / constant-proportion rule); True: W >= F (a turbo certificate bought with the cushion only:
    the loss is limited to the premium). three_level is not defined with a floor (ValueError).
    return_arrays: also return per-path arrays (W_T, maxdd, dead, hit, k_max, W_path of shape (n_paths, n + 1)) under
    the key "arrays"; every scalar is unchanged.
    """
    R = np.asarray(R, dtype=float)
    n_paths, n = R.shape
    P = float(steps_per_year)
    rd = r / P
    fd = fin_spread / P
    lam = 1.0 - math.exp(-math.log(2.0) / ewma_halflife)
    var = np.full(n_paths, (sigma0 ** 2) / P)
    W = np.ones(n_paths)
    N_drift = np.zeros(n_paths)
    locked = np.zeros(n_paths, dtype=bool)
    dead = np.zeros(n_paths, dtype=bool)
    peak = np.ones(n_paths)
    maxdd = np.zeros(n_paths)
    hit = np.zeros(n_paths, dtype=bool)
    turnover = np.zeros(n_paths)
    lev_sum = np.zeros(n_paths)
    lev_bars = np.zeros(n_paths)
    capped = np.zeros(n_paths)
    n_orders = np.zeros(n_paths)

    lock = policy.lock if policy.kind == "const" else True
    if floor < 0.0:
        raise ValueError("floor must be >= 0")
    if floor > 0.0 and policy.kind == "three_level":
        raise ValueError("three_level is not defined with a floor")
    lower = floor if floor_protected else 0.0
    k_max = np.zeros(n_paths)
    lev_tot_sum = np.zeros(n_paths)
    Wpath = np.empty((n_paths, n + 1), dtype=np.float32) if return_arrays else None
    if return_arrays:
        Wpath[:, 0] = 1.0
    if policy.kind == "three_level":
        tl = three_level(0.0, policy.b, policy.h, policy.q_loss, r, n / P)
        cA, cC = tl["c_A"], tl["c_C"]

    for t in range(n):
        tau = (n - t) / P
        active = ~(locked | dead)
        Wc = np.maximum(W - floor, 0.0)  # the cushion above the floor (= W when floor = 0)
        sig_hat = (np.full(n_paths, sigma_known) if sigma_known is not None else np.sqrt(var * P))
        if policy.kind in ("const", "const_lock"):
            x = np.full(n_paths, policy.x)
        elif policy.kind == "browne":
            x = _browne_x(Wc, tau, policy.b - floor, r)
        elif policy.kind == "three_level":
            x = _three_level_x(W, tau, policy.b, policy.h, cA, cC, r)
        else:
            raise ValueError(policy.kind)
        k_raw = x / np.maximum(sig_hat, 1e-8)
        k = np.minimum(k_raw, lev_cap)
        capped += active & (k_raw > lev_cap)
        k = np.where(active, k, 0.0)
        k_max = np.maximum(k_max, k)
        N = k * Wc
        if band > 0.0:
            gap = np.abs(N - N_drift)
            trade = active & (gap > band * np.maximum(np.abs(N), np.abs(N_drift)))
            N = np.where(trade, N, np.where(active, N_drift, 0.0))
        else:
            trade = active & (np.abs(N - N_drift) > 0.0)
        tc = cost * np.abs(N - N_drift) + fixed_fee * trade
        n_orders += trade
        turnover += np.abs(N - N_drift)
        lev_sum += k
        lev_tot_sum += np.where(active & (W > 0.0), np.abs(N) / np.maximum(W, 1e-12), 0.0)
        lev_bars += active
        Rt = R[:, t]
        W_new = (W - tc) * (1.0 + rd) + N * (Rt - fd)
        W_new = np.maximum(W_new, lower)
        N_drift = N * (1.0 + Rt + rd)
        var = (1.0 - lam) * var + lam * Rt * Rt
        # stop at target, net of the exit cost
        if lock:
            exit_c = cost * np.abs(N_drift)
            exit_c = exit_c + fixed_fee * (np.abs(N_drift) > 0)
            reach = active & (W_new - exit_c >= b_eval)
            W_new = np.where(reach, W_new - exit_c, W_new)
            n_orders += reach & (np.abs(N_drift) > 0)
            turnover += np.where(reach, np.abs(N_drift), 0.0)
            N_drift = np.where(reach, 0.0, N_drift)
            locked |= reach
        # ruin floor: close what is left
        broke = active & ~locked & (W_new - floor <= ruin)
        exit_c = cost * np.abs(N_drift) + fixed_fee * (np.abs(N_drift) > 0)
        W_new = np.where(broke, np.maximum(W_new - exit_c, lower), W_new)
        N_drift = np.where(broke, 0.0, N_drift)
        dead |= broke
        W = W_new
        if return_arrays:
            Wpath[:, t + 1] = W
        hit |= W >= b_eval
        peak = np.maximum(peak, W)
        maxdd = np.maximum(maxdd, 1.0 - W / peak)

    # liquidate at T
    n_orders += np.abs(N_drift) > 0
    W = np.maximum(W - cost * np.abs(N_drift) - fixed_fee * (np.abs(N_drift) > 0), lower)
    turnover += np.abs(N_drift)
    if return_arrays:
        Wpath[:, n] = W
    out = {
        "policy": policy.label(),
        "n_paths": int(n_paths), "n_steps": int(n),
        "p_target": float(np.mean(W >= b_eval)),
        "p_hit_anytime": float(np.mean(hit)),
        "p_below_half": float(np.mean(W < h)),
        "p_ruin": float(np.mean(dead)),
        "p_below_10pct": float(np.mean(W < 0.10)),
        "median_W": float(np.median(W)),
        "mean_W": float(np.mean(W)),
        "q05_W": float(np.quantile(W, 0.05)), "q95_W": float(np.quantile(W, 0.95)),
        "mean_maxdd": float(np.mean(maxdd)),
        "median_maxdd": float(np.median(maxdd)),
        "mean_turnover": float(np.mean(turnover)),
        "mean_orders": float(np.mean(n_orders)),
        "mean_leverage_active": float(np.sum(lev_sum) / max(1.0, float(np.sum(lev_bars)))),
        "share_bars_capped": float(np.sum(capped) / max(1.0, float(np.sum(lev_bars)))),
        "se_p_target": float(math.sqrt(max(np.mean(W >= b_eval) * (1 - np.mean(W >= b_eval)), 1e-12) / n_paths)),
        "p_below_floor": float(np.mean(W < floor - 1e-9)),
        "max_k": float(np.max(k_max)),
        "mean_leverage_total": float(np.sum(lev_tot_sum) / max(1.0, float(np.sum(lev_bars)))),
    }
    if return_arrays:
        out["arrays"] = {"W_T": W.copy(), "maxdd": maxdd.copy(), "dead": dead.copy(), "hit": hit.copy(),
                         "k_max": k_max.copy(), "W_path": Wpath}
    return out


# ---------------------------------------------------------------------------------------------------------------
# path generators
# ---------------------------------------------------------------------------------------------------------------


def gbm_paths(s: float, sigma: float, n_paths: int, n_steps: int, steps_per_year: float,
              rng: np.random.Generator) -> np.ndarray:
    """Simple excess returns of a lognormal asset with arithmetic Sharpe s and volatility sigma (annual)."""
    dt = 1.0 / steps_per_year
    mu = s * sigma
    z = rng.standard_normal((n_paths, n_steps))
    return np.expm1((mu - 0.5 * sigma * sigma) * dt + sigma * math.sqrt(dt) * z)


def block_bootstrap_paths(x: np.ndarray, s: float, n_paths: int, n_steps: int, steps_per_year: float,
                          mean_block: float, rng: np.random.Generator) -> np.ndarray:
    """Stationary (Politis-Romano) block resamples of the per-bar excess returns x, re-centred so that the
    arithmetic annual Sharpe is exactly s in the population of x: x - mean(x) + s * sd(x) / sqrt(P).
    The shape (fat tails, gaps, volatility clustering inside blocks) comes from the data; the edge is a parameter."""
    v = np.asarray(x, dtype=float)
    v = v[np.isfinite(v)]
    m = v.size
    sd = v.std(ddof=1)
    shifted = v - v.mean() + s * sd / math.sqrt(steps_per_year)
    p = 1.0 / max(1.0, float(mean_block))
    idx = np.empty((n_paths, n_steps), dtype=np.int64)
    pos = rng.integers(0, m, size=n_paths)
    idx[:, 0] = pos
    for t in range(1, n_steps):
        new = rng.random(n_paths) < p
        jump = rng.integers(0, m, size=n_paths)
        pos = np.where(new, jump, (pos + 1) % m)
        idx[:, t] = pos
    return shifted[idx]
