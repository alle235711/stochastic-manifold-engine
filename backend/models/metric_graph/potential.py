"""
potential.py — Corwin–Schultz (2012) illiquidity → Schrödinger potential.
================================================================================
The high–low two-day spread estimator gives a per-asset illiquidity LEVEL D_i
(high spread = illiquid). The approved semantics: V ∝ 1/D digs potential wells on
the illiquid assets, so the ground state localises where liquidity evaporates.

Per-asset:
    D_ref = max(median(D), 1e-4)               # liquid names often give S = 0
    v_i   = D_ref / (D_i + ε·D_ref),  ε = 0.05
    ṽ_i   = v_i / max_j v_j  ∈ (0, 1]
    V_e(x) = Λ·(π/L̄)²·[ ṽ_u (1 − x/L_e) + ṽ_v x/L_e ]      (L̄ = mean edge length)

so each vertex carries p_i = Λ(π/L̄)² ṽ_i and every edge interpolates its two
endpoint values (edge_constant mode uses their mean). A fused vertex takes the
mean D of its members.
"""

from __future__ import annotations

from typing import Dict

import numpy as np

_CS_DEN = 3.0 - 2.0 * np.sqrt(2.0)      # 3 − 2√2


def corwin_schultz_daily(high, low, close) -> np.ndarray:
    """Per-consecutive-pair Corwin–Schultz spread S (invalid → nan, S<0 → 0)."""
    high = np.asarray(high, dtype=np.float64)
    low = np.asarray(low, dtype=np.float64)
    close = np.asarray(close, dtype=np.float64)
    if high.size < 2:
        return np.array([])

    Ht, Lt = high[:-1], low[:-1]
    Ct = close[:-1]
    Ht1, Lt1 = high[1:].copy(), low[1:].copy()

    # validity of BOTH days in the pair (checked on the raw bars)
    valid = (Ht > 0) & (Lt > 0) & (Ht >= Lt) & (Ht1 > 0) & (Lt1 > 0) & (Ht1 >= Lt1)

    # overnight adjustment (Corwin–Schultz): remove the gap vs the prior close
    gap_up = Lt1 > Ct
    gap_dn = Ht1 < Ct
    delta = np.where(gap_up, -(Lt1 - Ct), np.where(gap_dn, (Ct - Ht1), 0.0))
    Ht1 = Ht1 + delta
    Lt1 = Lt1 + delta

    with np.errstate(invalid="ignore", divide="ignore"):
        beta = np.log(Ht / Lt) ** 2 + np.log(Ht1 / Lt1) ** 2
        Hmax = np.maximum(Ht, Ht1)
        Lmin = np.minimum(Lt, Lt1)
        gamma = np.log(Hmax / Lmin) ** 2
        alpha = (np.sqrt(2.0 * beta) - np.sqrt(beta)) / _CS_DEN - np.sqrt(gamma / _CS_DEN)
        S = 2.0 * (np.exp(alpha) - 1.0) / (1.0 + np.exp(alpha))

    S = np.where(valid, S, np.nan)
    S = np.where(np.isfinite(S) & (S < 0), 0.0, S)
    return S


def corwin_schultz_illiquidity(high, low, close, use_median: bool = False) -> float:
    """Per-asset illiquidity level D = mean (or median) of the daily spreads."""
    S = corwin_schultz_daily(high, low, close)
    S = S[np.isfinite(S)]
    if S.size == 0:
        return 0.0
    return float(np.median(S) if use_median else np.mean(S))


def normalized_potential_weights(D: np.ndarray, eps: float = 0.05) -> Dict[str, np.ndarray]:
    """D → (ṽ ∈ (0,1], v, D_ref). V ∝ 1/D, so illiquid (high D) → large ṽ."""
    D = np.asarray(D, dtype=np.float64)
    D_ref = max(float(np.median(D)), 1e-4)
    v = D_ref / (D + eps * D_ref)
    vmax = float(np.max(v)) if v.size else 1.0
    v_tilde = v / vmax if vmax > 0 else np.ones_like(v)
    return {"v_tilde": v_tilde, "v": v, "D_ref": D_ref}


def vertex_potential_values(v_tilde: np.ndarray, Lambda: float, L_bar: float) -> np.ndarray:
    """p_i = Λ·(π/L̄)²·ṽ_i — the per-vertex potential level."""
    L_bar = max(float(L_bar), 1e-9)
    return Lambda * (np.pi / L_bar) ** 2 * np.asarray(v_tilde, dtype=np.float64)


def edge_potentials_from_vertices(u, v, p, mode: str):
    """Edge endpoint potentials from vertex levels p.

    linear        → (V0, V1) = (p_u, p_v)
    edge_constant → c_e = mean(p_u, p_v)
    """
    p = np.asarray(p, dtype=np.float64)
    pu, pv = p[np.asarray(u)], p[np.asarray(v)]
    if mode == "edge_constant":
        return 0.5 * (pu + pv)
    return pu, pv
