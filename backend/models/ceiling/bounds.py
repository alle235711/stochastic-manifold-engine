"""
§4–§5 — ceilings for one risky asset with a proportional cost, and the operational corollary
(docs/research/CEILING_THEORY.md; statement numbers below refer to it).

Per period of length h: r = return, X = what the strategy observes, I = I(X; r) in nats, sigma = sd of r,
c = cost per unit of notional turned over in the period (round trip for the class S_h "open and close inside
the period"; one way for positions carried across periods with memoryless symmetric signals, §5),
rho^2 = Var(E[r|X]) / Var(r) the explained variance.

    Cor. 5.1   growth <= I                                   (Barron–Cover; no cost, no model)
    Thm 4.5    in state x:  growth <= D_x (1 − c / sqrt(2 v D_x))^+      (v = sub-Gaussian proxy of r)
    Cor. 5.5   information concentrated in events of frequency q:  growth <= I (1 − c sqrt(q / (2 v I)))^+
    Cor. 4.7   Gaussian signal shape (H-G):  growth <= (1+a) rho^2 / (2 (1 − rho^2)) Lambda(c / (rho sigma)),
               Lambda(k) = E(|Z| − k)^{+2} = 2[(1+k^2) Phi(−k) − k phi(k)] <= exp(−k^2/2)
    Prop. 4.8  leverage cap L:  growth <= L E(|mu_X| − c)^+ <= L (2 v I + mu_0^2) / (4 c)
Pure numpy/scipy: no I/O.
"""

from __future__ import annotations

import math
from typing import Dict, Optional

import numpy as np
from scipy.optimize import brentq
from scipy.special import erfcx

SECONDS_PER_DAY = 86400.0
TARGET_1PCT_PER_DAY = math.log(1.01)  # nats per day
RHO_CAP = 0.999

VERDICT_EXCLUDED = "ESCLUSO"
VERDICT_NOT_EXCLUDED = "NON ESCLUSO"
VERDICT_UNDETERMINED = "NON DETERMINABILE"


class BoundsInputError(ValueError):
    pass


def _phi(k: np.ndarray) -> np.ndarray:
    return np.exp(-0.5 * k * k) / math.sqrt(2.0 * math.pi)


def _mills(k: np.ndarray) -> np.ndarray:
    """Phi(−k)/phi(k) for k >= 0, without underflow."""
    return math.sqrt(0.5 * math.pi) * erfcx(k / math.sqrt(2.0))


def lambda_gauss(k) -> np.ndarray:
    """
    Lambda(k) = E(|Z| − k)^{+2} = 2[(1+k^2) Phi(−k) − k phi(k)], k >= 0 (Cor. 4.7): the fraction of the frictionless
    Gaussian growth that survives a cost-to-signal ratio k = c/(rho sigma). Lambda(0) = 1, decreasing,
    Lambda(k) <= exp(−k^2/2). For k > 30 the bracket is evaluated by its asymptotic series (cancellation).
    """
    kk = np.asarray(k, dtype=float)
    if np.any(kk < 0) or np.any(~np.isfinite(kk)):
        raise BoundsInputError("k must be finite and >= 0")
    small = np.minimum(kk, 30.0)
    out = 2.0 * _phi(small) * ((1.0 + small * small) * _mills(small) - small)
    big = kk > 30.0
    if np.any(big):
        b = kk[big]
        series = 2.0 / b**3 - 12.0 / b**5 + 90.0 / b**7 - 840.0 / b**9
        out = np.array(out, dtype=float, copy=True)
        out[big] = 2.0 * _phi(b) * series
    return np.clip(out, 0.0, 1.0)


def psi_gauss(k) -> np.ndarray:
    """E(|Z| − k)^+ = 2[phi(k) − k Phi(−k)], k >= 0: normalised turnover of the soft-threshold rule."""
    kk = np.asarray(k, dtype=float)
    if np.any(kk < 0) or np.any(~np.isfinite(kk)):
        raise BoundsInputError("k must be finite and >= 0")
    small = np.minimum(kk, 30.0)
    out = 2.0 * _phi(small) * (1.0 - small * _mills(small))
    big = kk > 30.0
    if np.any(big):
        b = kk[big]
        out = np.array(out, dtype=float, copy=True)
        out[big] = 2.0 * _phi(b) * (1.0 / b**2 - 3.0 / b**4 + 15.0 / b**6)
    return np.clip(out, 0.0, None)


def extracted_fraction_gauss(k) -> np.ndarray:
    """J/I on the Gaussian information–turnover curve: 2[k phi(k) + (1 − k^2) Phi(−k)] (gross growth kept)."""
    kk = np.asarray(k, dtype=float)
    return np.clip(lambda_gauss(kk) + 2.0 * kk * psi_gauss(kk), 0.0, 1.0)  # J = net + c T


def info_gauss(rho: float) -> float:
    """I = −(1/2) log(1 − rho^2) for a Gaussian pair."""
    if not 0.0 <= abs(rho) < 1.0:
        raise BoundsInputError("|rho| must be < 1")
    return -0.5 * math.log1p(-rho * rho)


def rho_from_info(info: float) -> float:
    """rho of the Gaussian pair with mutual information `info`: sqrt(1 − exp(−2 I))."""
    if info < 0 or not math.isfinite(info):
        raise BoundsInputError("information must be finite and >= 0")
    return math.sqrt(-math.expm1(-2.0 * info))


def rho_upper_from_info(info: float, kappa_v: float = 1.0) -> float:
    """
    Largest explained correlation compatible with information `info` when the return is sub-Gaussian with
    proxy v = kappa_v sigma^2 (Prop. 4.4: rho^2 <= 2 kappa_v I), capped at RHO_CAP.
    """
    if info < 0 or kappa_v < 1.0:
        raise BoundsInputError("information >= 0 and kappa_v >= 1 required")
    return min(RHO_CAP, math.sqrt(2.0 * kappa_v * info))


def periods_per_day(horizon_s: float) -> float:
    if horizon_s <= 0:
        raise BoundsInputError("horizon must be > 0")
    return SECONDS_PER_DAY / horizon_s


def gaussian_ceiling(rho: float, sigma: float, c: float, a: float = 0.0) -> float:
    """
    Per-period growth ceiling under H-G (Cor. 4.7): (1+a) rho^2/(2(1−rho^2)) Lambda(c/(rho sigma)).
    `a` = largest net gain per period the strategy may make (0 = leading order, the diffusive limit).
    """
    if not 0.0 <= rho < 1.0 or sigma <= 0 or c < 0 or a < 0:
        raise BoundsInputError("need 0 <= rho < 1, sigma > 0, c >= 0, a >= 0")
    if rho == 0.0:
        return 0.0
    base = (1.0 + a) * rho * rho / (2.0 * (1.0 - rho * rho))
    return base * float(lambda_gauss(c / (rho * sigma)))


def gaussian_turnover(rho: float, sigma: float, c: float) -> float:
    """E|pi*| of the soft-threshold rule under H-G: rho/(sigma(1−rho^2)) psi(c/(rho sigma)) (leverage per period)."""
    if not 0.0 < rho < 1.0 or sigma <= 0 or c < 0:
        raise BoundsInputError("need 0 < rho < 1, sigma > 0, c >= 0")
    return rho / (sigma * (1.0 - rho * rho)) * float(psi_gauss(c / (rho * sigma)))


def pointwise_information_threshold(c: float, v: float) -> float:
    """Thm 4.5: in a state x nothing can be earned unless D_x > c^2/(2v)."""
    if v <= 0 or c < 0:
        raise BoundsInputError("need v > 0, c >= 0")
    return c * c / (2.0 * v)


def concentrated_ceiling(info: float, q: float, c: float, v: float) -> float:
    """Cor. 5.5: information `info` per period carried by events of frequency q: I (1 − c sqrt(q/(2 v I)))^+."""
    if info < 0 or not 0.0 < q <= 1.0 or c < 0 or v <= 0:
        raise BoundsInputError("need info >= 0, 0 < q <= 1, c >= 0, v > 0")
    if info == 0.0:
        return 0.0
    return info * max(0.0, 1.0 - c * math.sqrt(q / (2.0 * v * info)))


def q_star(info: float, c: float, v: float, n_per_day: float, target: float = TARGET_1PCT_PER_DAY) -> float:
    """
    Largest event frequency for which a concentrated signal with per-period information `info` can still reach
    `target` per day (Cor. 5.5): (2 v I / c^2) (1 − target/(n I))^{+2}, capped at 1. 0 = excluded even at q -> 0.
    """
    if info <= 0 or n_per_day <= 0:
        return 0.0
    slack = 1.0 - target / (n_per_day * info)
    if slack <= 0:
        return 0.0
    if c <= 0:
        return 1.0
    return min(1.0, 2.0 * v * info / (c * c) * slack * slack)


def leverage_ceiling_gauss(rho: float, sigma: float, c: float, leverage: float) -> float:
    """Prop. 4.8 under H-G: L E(|mu_X| − c)^+ = L rho sigma psi(c/(rho sigma)) per period."""
    if leverage < 0:
        raise BoundsInputError("leverage must be >= 0")
    if rho == 0.0:
        return 0.0
    return leverage * rho * sigma * float(psi_gauss(c / (rho * sigma)))


def leverage_ceiling_info(info: float, sigma_day: float, c: float, leverage: float, kappa_v: float = 1.0) -> float:
    """Cor. 5.3, per DAY: L sigma_d^2 kappa_v I_h / (2 c) (mu_0 = 0); +inf when c = 0."""
    if c <= 0:
        return float("inf")
    return leverage * sigma_day * sigma_day * kappa_v * info / (2.0 * c)


def required_information_leverage(
    c: float, leverage: float, sigma_day: float, kappa_v: float = 1.0, target: float = TARGET_1PCT_PER_DAY
) -> float:
    """Cor. 5.3: the per-period information needed at EVERY horizon, 2 c target / (L kappa_v sigma_d^2)."""
    if leverage <= 0 or sigma_day <= 0:
        raise BoundsInputError("leverage and sigma_day must be > 0")
    return 2.0 * c * target / (leverage * kappa_v * sigma_day * sigma_day)


def required_rho(
    sigma_h: float, c: float, n_per_day: float, target: float = TARGET_1PCT_PER_DAY, a: float = 0.0
) -> Optional[float]:
    """
    Smallest correlation between signal and period return for which the Gaussian ceiling (Cor. 5.4) reaches
    `target` per day; None if not even rho = RHO_CAP does (the target is then excluded for every Gaussian signal).
    """

    def gap(rho: float) -> float:
        return n_per_day * gaussian_ceiling(rho, sigma_h, c, a) - target

    if gap(RHO_CAP) < 0:
        return None
    lo = 1e-9
    if gap(lo) >= 0:
        return lo
    return float(brentq(gap, lo, RHO_CAP, xtol=1e-12, rtol=1e-10))


def required_information(
    sigma_h: float, c: float, n_per_day: float, target: float = TARGET_1PCT_PER_DAY, a: float = 0.0
) -> Optional[float]:
    """Per-period information (nats, Gaussian pair) corresponding to `required_rho`; None if impossible."""
    rho = required_rho(sigma_h, c, n_per_day, target, a)
    return None if rho is None else info_gauss(rho)


def daily_ceilings(
    info: float,
    sigma_h: float,
    n_per_day: float,
    c: Optional[float],
    *,
    a: float = 0.0,
    kappa_v: float = 1.0,
    rho: Optional[float] = None,
) -> Dict[str, Optional[float]]:
    """
    Ceilings per DAY for a per-period information `info`:
      info       n I                                   (Cor. 5.1; valid for every strategy)
      gauss      min(n I, n (1+a) rho^2/(2(1−rho^2)) Lambda(c/(rho sigma)))   (Cor. 5.4; None if the cost is unknown)
    `rho` defaults to the largest correlation compatible with the information (Prop. 4.4).
    """
    if info < 0 or sigma_h <= 0 or n_per_day <= 0:
        raise BoundsInputError("need info >= 0, sigma_h > 0, n_per_day > 0")
    r = rho_upper_from_info(info, kappa_v) if rho is None else float(rho)
    out: Dict[str, Optional[float]] = {"info": n_per_day * info, "rho": r, "gauss": None, "k": None}
    if c is not None:
        out["k"] = float("inf") if r == 0.0 else c / (r * sigma_h)
        out["gauss"] = min(n_per_day * info, n_per_day * gaussian_ceiling(r, sigma_h, c, a))
    return out


def verdict(
    info_lo: float,
    info_hi: float,
    sigma_h: float,
    n_per_day: float,
    c: Optional[float],
    *,
    target: float = TARGET_1PCT_PER_DAY,
    baseline_growth_per_day: float = 0.0,
    p_independence: Optional[float] = None,
    alpha: float = 0.05,
    a: float = 1.0,
    kappa_v: float = 1.0,
    enough_data: bool = True,
) -> Dict[str, object]:
    """
    The verdict of §5 for one (asset, horizon, family) cell.

    info_lo, info_hi : confidence limits of the per-period information (nats)
    c                : cost per unit of notional turned over in a period (the caller says which class: one way for
                       carried positions — the weaker, safer exclusion — or round trip); None = fee unknown
    a, kappa_v       : slack parameters of the rigorous form (Prop. 4.6, Prop. 4.4); a = 1 means "no strategy more
                       than doubles the capital in one period"

    ESCLUSO            n I_hi < target (information), or the Gaussian ceiling at I_hi is < target (costs, H-G)
    NON ESCLUSO        independence rejected and the leading-order ceiling at I_lo is >= target
    NON DETERMINABILE  otherwise (interval straddles the threshold, too few data, or unknown fee)
    """
    if not (0.0 <= info_lo <= info_hi):
        raise BoundsInputError("need 0 <= info_lo <= info_hi")
    need = target - baseline_growth_per_day
    hi = daily_ceilings(info_hi, sigma_h, n_per_day, c, a=a, kappa_v=kappa_v)
    lo = daily_ceilings(info_lo, sigma_h, n_per_day, c, a=0.0, kappa_v=1.0, rho=min(RHO_CAP, rho_from_info(info_lo)))
    out: Dict[str, object] = {
        "target": need,
        "ceiling_info_hi": hi["info"],
        "ceiling_cost_hi": hi["gauss"],
        "ceiling_info_lo": lo["info"],
        "ceiling_cost_lo": lo["gauss"],
        "k_hi": hi["k"],
        "rho_hi": hi["rho"],
    }
    if not enough_data:
        out.update(verdict=VERDICT_UNDETERMINED, reason="dati insufficienti")
        return out
    if hi["info"] < need:
        out.update(verdict=VERDICT_EXCLUDED, reason="informazione (Cor. 5.1)")
        return out
    if c is None:
        out.update(verdict=VERDICT_UNDETERMINED, reason="commissione ignota: nessun tetto con costi")
        return out
    if hi["gauss"] is not None and hi["gauss"] < need:
        out.update(verdict=VERDICT_EXCLUDED, reason="costi, forma gaussiana (Cor. 5.4)")
        return out
    rejected = p_independence is not None and p_independence <= alpha
    if rejected and lo["gauss"] is not None and lo["gauss"] >= need:
        out.update(verdict=VERDICT_NOT_EXCLUDED, reason="condizione necessaria soddisfatta (non è una prova)")
        return out
    out.update(verdict=VERDICT_UNDETERMINED, reason="l'intervallo dell'informazione attraversa la soglia")
    return out


# ── Theorem 4.2 on a finite support: exact optimum and its dual certificate ─────────────────────────
def soft_threshold_growth(mu: float, var: float, c: float, a: float = 0.0) -> float:
    """Prop. 4.6: (1+a) (|mu| − c)^{+2} / (2 var), the growth ceiling of one state in the diffusive regime."""
    if var <= 0 or c < 0 or a < 0:
        raise BoundsInputError("need var > 0, c >= 0, a >= 0")
    e = max(abs(mu) - c, 0.0)
    return (1.0 + a) * e * e / (2.0 * var)


def optimal_position(p, r, c: float) -> Dict[str, object]:
    """
    sup_pi E_p log(1 + pi r − c |pi|) for a law p on finitely many returns r (Thm 4.2 (i)).

    Returns pi*, the growth, and the dual optimiser q* = p / W(pi*), which is a probability with |E_q r| = c
    (or q* = p and growth 0 when |E_p r| <= c: no trade). Growth is +inf if the cost-adjusted asset is an arbitrage.
    """
    pp = np.asarray(p, dtype=float)
    rr = np.asarray(r, dtype=float)
    if pp.shape != rr.shape or pp.ndim != 1 or np.any(pp < 0) or abs(float(pp.sum()) - 1.0) > 1e-9:
        raise BoundsInputError("p must be a law on the points r")
    if c < 0 or np.any(rr <= -1.0):
        raise BoundsInputError("need c >= 0 and returns > −1")
    keep = pp > 0
    pp, rr = pp[keep], rr[keep]
    mu = float(pp @ rr)
    if abs(mu) <= c:
        return {"pi": 0.0, "growth": 0.0, "q": pp.copy(), "mean_q": mu}
    sgn = 1.0 if mu > 0 else -1.0
    z = sgn * rr - c  # net payoff per unit of |pi|
    if z.min() >= 0:
        return {"pi": sgn * float("inf"), "growth": float("inf"), "q": None, "mean_q": None}
    pi_max = -1.0 / z.min()

    def foc(x: float) -> float:
        return float(pp @ (z / (1.0 + x * z)))

    x = brentq(foc, 0.0, pi_max * (1.0 - 1e-12), xtol=1e-15, rtol=1e-13, maxiter=500)
    w = 1.0 + x * z
    q = pp / w
    return {"pi": sgn * x, "growth": float(pp @ np.log(w)), "q": q, "mean_q": float(q @ rr / q.sum())}


def cost_adjusted_information(P, r, c: float) -> float:
    """
    I_c(X; r) = sum_x p_X(x) sup_pi E[log(1 + pi r − c|pi|) | x] for a joint law P[x, j] of the observation and
    the j-th return value (Thm 4.2): the exact growth ceiling of the round-trip class. I_0 <= I(X; r) + (growth
    available without side information).
    """
    a = np.asarray(P, dtype=float)
    if a.ndim != 2 or np.any(a < 0) or abs(float(a.sum()) - 1.0) > 1e-9:
        raise BoundsInputError("P must be a joint law (rows = observation, columns = return values)")
    px = a.sum(axis=1)
    total = 0.0
    for i in range(a.shape[0]):
        if px[i] > 0:
            total += px[i] * float(optimal_position(a[i] / px[i], r, c)["growth"])
    return total
