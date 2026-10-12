"""
potential.py — causal, diagonal illiquidity potential V(t).
================================================================================
D_i(t_n) is the mean Corwin–Schultz spread over the ``cs_window`` daily
estimates dated t_n − cs_window + 1 … t_n (the estimate dated t uses the bars
of t − 1 and t only), so V(t_n) sees no data after t_n. Fused vertices take
the mean D of their members.

normalization = "calibration" (default): D_ref and v_max are fixed once on
the calibration window with the rule of normalized_potential_weights
(ε = 0.05, D_ref ≥ 1e-4), then

    v_i(t) = D_ref / (D_i(t) + ε D_ref),   ṽ_i(t) = v_i(t) / v_max,
    V(t)   = Λ_V · ε̄ · diag(ṽ(t))

so V follows the real changes of illiquidity over time.
normalization = "cross_sectional" re-applies normalized_potential_weights
every day: a variant that removes the common (market-wide) level.

Optional sentiment ψ(t) (scalar or one value per dynamics day):
ṽ_i ← ṽ_i · max(0, 1 + β_s ψ(t) z_i(t)), z_i(t) the cross-sectional z-score
of D_i(t). A day whose D has zero dispersion would give a modulation ∝ I
(global phase only): it is rejected with a warning. Clipping at 0 keeps
V ≥ 0 and is reported.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from models.metric_graph.potential import (
    corwin_schultz_daily,
    corwin_schultz_illiquidity,
    normalized_potential_weights,
)

NORMALIZATIONS = ("calibration", "cross_sectional")
_ZERO_DISPERSION = 1e-12


def rolling_cs_illiquidity(high, low, close, window: int = 21) -> np.ndarray:
    """(T × N) causal rolling Corwin–Schultz level; NaN until the window fills.

    Row t averages the valid daily spreads dated t − window + 1 … t; a window
    without any valid spread gives 0, as corwin_schultz_illiquidity does.
    """
    high = np.asarray(high, dtype=np.float64)
    low = np.asarray(low, dtype=np.float64)
    close = np.asarray(close, dtype=np.float64)
    T, N = close.shape
    w = int(window)
    if w < 1:
        raise ValueError("window must be >= 1")
    out = np.full((T, N), np.nan)
    if T <= w:
        return out
    for i in range(N):
        s = corwin_schultz_daily(high[:, i], low[:, i], close[:, i])
        dated = np.concatenate(([np.nan], s))         # dated[t]: bars t−1, t
        win = np.lib.stride_tricks.sliding_window_view(dated, w)[1:]
        ok = np.isfinite(win)
        cnt = ok.sum(axis=1)
        tot = np.where(ok, win, 0.0).sum(axis=1)
        out[w:, i] = np.where(cnt > 0, tot / np.maximum(cnt, 1), 0.0)
    return out


def vertex_average(D_asset: np.ndarray, members: Sequence[Sequence[int]]):
    """Average asset columns into vertex columns (fused vertex = mean)."""
    D_asset = np.asarray(D_asset, dtype=np.float64)
    cols = [D_asset[..., list(mem)].mean(axis=-1) for mem in members]
    return np.stack(cols, axis=-1)


def calibration_constants(high, low, close, members, calib_days: int,
                          eps: float = 0.05) -> Dict[str, Any]:
    """D_ref and v_max fixed on the calibration rows [0, calib_days)."""
    c = int(calib_days)
    high = np.asarray(high, dtype=np.float64)[:c]
    low = np.asarray(low, dtype=np.float64)[:c]
    close = np.asarray(close, dtype=np.float64)[:c]
    D_asset = np.array([
        corwin_schultz_illiquidity(high[:, i], low[:, i], close[:, i])
        for i in range(close.shape[1])
    ])
    D_vertex = vertex_average(D_asset, members)
    w = normalized_potential_weights(D_vertex, eps=eps)
    return {
        "D_asset": D_asset,
        "D_vertex": D_vertex,
        "D_ref": float(w["D_ref"]),
        "v_max": float(np.max(w["v"])),
        "v_tilde": w["v_tilde"],
    }


def _sentiment_series(sentiment, n: int) -> np.ndarray:
    s = np.asarray(sentiment, dtype=np.float64)
    if s.ndim == 0:
        s = np.full(n, float(s))
    if s.shape != (n,):
        raise ValueError(f"sentiment must be a scalar or have length {n} "
                         f"(one value per dynamics day), got {s.shape}")
    if not np.all(np.isfinite(s)):
        raise ValueError("sentiment must be finite")
    return s


def modulate_sentiment(v_tilde: np.ndarray, D: np.ndarray, sentiment,
                       beta_s: float):
    """ṽ ← ṽ · max(0, 1 + β_s ψ z). Returns (ṽ', info, warnings)."""
    v_tilde = np.asarray(v_tilde, dtype=np.float64)
    T_dyn = v_tilde.shape[0]
    psi = _sentiment_series(sentiment, T_dyn)
    warnings: List[str] = []
    info = {"enabled": True, "beta_s": float(beta_s),
            "rejected_days": 0, "truncated_entries": 0}

    mean = D.mean(axis=1, keepdims=True)
    std = D.std(axis=1, keepdims=True)
    flat = std[:, 0] <= _ZERO_DISPERSION * np.maximum(np.abs(mean[:, 0]),
                                                      1e-300)
    z = np.zeros_like(D)
    live = ~flat
    z[live] = (D[live] - mean[live]) / std[live]
    amp = float(beta_s) * psi
    rejected = flat & (amp != 0.0)
    if np.any(rejected):
        info["rejected_days"] = int(rejected.sum())
        warnings.append(
            f"sentiment modulation rejected on {int(rejected.sum())} of "
            f"{T_dyn} days: D has zero cross-sectional dispersion there, so "
            "the modulation would be proportional to I (global phase only, "
            "no observable effect)")

    factor = 1.0 + amp[:, None] * z
    neg = factor < 0.0
    if np.any(neg):
        info["truncated_entries"] = int(neg.sum())
        factor = np.where(neg, 0.0, factor)
        warnings.append(
            f"sentiment factor 1 + beta_s*psi*z truncated at 0 on "
            f"{int(neg.sum())} (day, vertex) entries to keep V >= 0")
    return v_tilde * factor, info, warnings


def build_potential_series(
    high,
    low,
    close,
    members: Sequence[Sequence[int]],
    *,
    calib_days: int,
    eps_bar: float,
    Lambda_V: float = 1.0,
    cs_window: int = 21,
    normalization: str = "calibration",
    eps: float = 0.05,
    sentiment: Optional[Any] = None,
    beta_s: float = 0.0,
):
    """Diagonal V on the dynamics days → (V[T_dyn, N_v], meta).

    The dynamics starts at t_start = max(calib_days, cs_window), the first
    row after the calibration whose rolling window is complete.
    """
    if normalization not in NORMALIZATIONS:
        raise ValueError(f"normalization must be one of {NORMALIZATIONS}")
    close = np.asarray(close, dtype=np.float64)
    T = close.shape[0]
    t_start = max(int(calib_days), int(cs_window))
    if t_start >= T:
        raise ValueError("no dynamics rows after the calibration window")

    D_asset = rolling_cs_illiquidity(high, low, close, cs_window)[t_start:]
    D = vertex_average(D_asset, members)                 # (T_dyn, N_v)
    warnings: List[str] = []
    meta: Dict[str, Any] = {"normalization": normalization,
                            "t_start": t_start, "cs_window": int(cs_window),
                            "epsilon": float(eps), "Lambda_V": float(Lambda_V),
                            "eps_bar": float(eps_bar)}

    if normalization == "calibration":
        cal = calibration_constants(high, low, close, members, calib_days,
                                    eps)
        D_ref, v_max = cal["D_ref"], cal["v_max"]
        v_tilde = D_ref / (D + eps * D_ref) / v_max
        meta.update(D_ref=D_ref, v_max=v_max,
                    D_calib_vertex=cal["D_vertex"])
    else:
        D_ref = np.empty(D.shape[0])
        v_max = np.empty(D.shape[0])
        v_tilde = np.empty_like(D)
        for n in range(D.shape[0]):
            w = normalized_potential_weights(D[n], eps=eps)
            D_ref[n], v_max[n] = w["D_ref"], float(np.max(w["v"]))
            v_tilde[n] = w["v_tilde"]
        meta.update(D_ref=D_ref, v_max=v_max)

    if sentiment is not None:
        v_tilde, info, warn = modulate_sentiment(v_tilde, D, sentiment,
                                                 beta_s)
        warnings += warn
    else:
        info = {"enabled": False, "beta_s": float(beta_s),
                "rejected_days": 0, "truncated_entries": 0}

    V = float(Lambda_V) * float(eps_bar) * v_tilde
    meta.update(D_vertex=D, v_tilde=v_tilde, sentiment=info,
                warnings=warnings)
    return V, meta
