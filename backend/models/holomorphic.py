"""
holomorphic.py — Module 4: Holomorphic Singularity Detector
================================================================================
Treats the market as a complex-valued function f(z) = log-price + i·log-volume
and detects structural singularities via discrete contour integration, winding
numbers, a Möbius map to the unit disk, and a spectral zeta function built from
the Quantum Graph eigenvalues.

  z_k = log(P_k / P_0) + i · log(V_k / V_mean)         (log-normalized series)

Per rolling window W (default 21 bars):
  I = Σ_j f[j+1] · (z[j+1] - z[j])      (discrete contour integral)
  residue   = |I| / (2π)
  winding   = round( Im(I) / (2π) )      (integer topological invariant)

Möbius conformal map (window-centered):
  w_k = (z_k - z_c) / (1 - conj(z_c)·z_k),   disk_radius = mean(|w_k|)

Spectral zeta (from quantum-graph eigenvalues λ_i):
  ζ(2) = Σ λ_i^{-2}, normalized by the ζ(2) of a random GOE matrix of equal size.
  ζ_score > 1.5 ⇒ more structured than random (trend regime)
  ζ_score < 0.7 ⇒ less structured than random (mean-reversion regime)

This module is pure-math: price/volume arrays and eigenvalues are passed in.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np

WINDOW = 21
HISTORY = 252
RESIDUE_THRESHOLD = 0.15
DISK_ESSENTIAL = 0.85
TWO_PI = 2.0 * np.pi


def _build_complex_series(prices: np.ndarray, volumes: np.ndarray) -> np.ndarray:
    """z_k = log(P_k/P_0) + i·log(V_k/V_mean) with robust positivity guards."""
    p = np.asarray(prices, dtype=np.float64).ravel()
    v = np.asarray(volumes, dtype=np.float64).ravel()
    n = min(p.size, v.size)
    p, v = p[:n], v[:n]

    p = np.where(np.isfinite(p) & (p > 0), p, np.nan)
    # forward/backward fill price
    if np.isnan(p).any():
        idx = np.where(~np.isnan(p))[0]
        if idx.size == 0:
            p = np.ones(n)
        else:
            p = np.interp(np.arange(n), idx, p[idx])
    p0 = p[0] if p[0] > 0 else (p[p > 0][0] if np.any(p > 0) else 1.0)

    v = np.where(np.isfinite(v) & (v > 0), v, np.nan)
    n_pos = int(np.count_nonzero(~np.isnan(v)))
    v_mean = float(np.nanmean(v)) if n_pos > 0 else 1.0
    v_mean = v_mean if (np.isfinite(v_mean) and v_mean > 0) else 1.0
    v_floor = max(v_mean * 1e-4, 1e-9)
    v = np.where(np.isnan(v), v_floor, np.maximum(v, v_floor))

    real = np.log(p / p0)
    imag = np.log(v / v_mean)
    return real + 1j * imag


def _contour_integral(zwin: np.ndarray) -> complex:
    """I = Σ_j f[j+1]·(z[j+1]-z[j])  with f ≡ z (trapezoid-free left Riemann)."""
    if zwin.size < 2:
        return 0.0 + 0.0j
    dz = np.diff(zwin)
    return complex(np.sum(zwin[1:] * dz))


def _mobius_disk_radius(zwin: np.ndarray) -> float:
    """Map window onto unit disk via window-centered Möbius transform; mean |w|."""
    if zwin.size == 0:
        return 0.0
    zc = complex(np.mean(zwin))
    # keep |zc| < 1 so the Möbius map sends the disk to the disk
    if abs(zc) >= 0.999:
        zc = zc / (abs(zc) + 1e-6) * 0.999
    denom = 1.0 - np.conj(zc) * zwin
    denom = np.where(np.abs(denom) < 1e-9, 1e-9, denom)
    w = (zwin - zc) / denom
    r = float(np.mean(np.abs(w)))
    return float(np.clip(r, 0.0, 5.0))


def _zeta_score(eigenvalues: Optional[Sequence[float]]) -> float:
    """
    Scale-invariant spectral zeta ratio.  Eigenvalues are normalized to unit mean
    (so the comparison reflects spectral *structure*, not overall scale), then

        ζ(2) = Σ (λ_i / mean)^{-2}

    is computed for the market spectrum and for a random GOE matrix of equal size
    (averaged over several samples).  ζ_score = ζ_market / ζ_GOE.
    """
    if not eigenvalues:
        return 1.0
    lam = np.asarray([float(v) for v in eigenvalues if np.isfinite(v)], dtype=np.float64)
    lam = lam[lam > 1e-9]
    if lam.size < 2:
        return 1.0

    def _zeta_unit_mean(vals: np.ndarray) -> float:
        vals = np.abs(vals)
        m = float(np.mean(vals))
        if m <= 1e-12:
            return float("nan")
        norm = vals / m
        floor = 1e-2  # relative floor to keep ζ finite for near-zero eigenvalues
        norm = np.maximum(norm, floor)
        return float(np.sum(norm ** -2.0))

    zeta_market = _zeta_unit_mean(lam)

    n = lam.size
    rng = np.random.default_rng(12345)
    refs = []
    for _ in range(6):
        A = rng.standard_normal((n, n))
        S = (A + A.T) / np.sqrt(2.0 * n)
        ev = np.linalg.eigvalsh(S)
        z = _zeta_unit_mean(ev)
        if np.isfinite(z) and z > 0:
            refs.append(z)
    zeta_ref = float(np.mean(refs)) if refs else zeta_market
    if not np.isfinite(zeta_market) or zeta_ref <= 1e-9:
        return 1.0
    return float(np.clip(zeta_market / zeta_ref, 0.0, 10.0))


def _classify(winding: int, residue: float, disk_radius: float) -> str:
    if winding != 0:
        return "TOPOLOGICAL_BREAK"
    if residue > RESIDUE_THRESHOLD:
        return "POLE"
    if disk_radius > DISK_ESSENTIAL:
        return "ESSENTIAL_SINGULARITY"
    return "REGULAR"


def _regime(zeta_score: float, sing_type: str, disk_radius: float) -> str:
    if sing_type == "ESSENTIAL_SINGULARITY" or disk_radius > DISK_ESSENTIAL:
        return "CHAOTIC"
    if zeta_score > 1.5:
        return "TRENDING"
    if zeta_score < 0.7:
        return "MEAN_REVERTING"
    return "TRENDING" if zeta_score >= 1.0 else "MEAN_REVERTING"


def detect_singularity(
    prices: np.ndarray,
    volumes: np.ndarray,
    *,
    eigenvalues: Optional[Sequence[float]] = None,
    window: int = WINDOW,
    degraded: bool = False,
) -> Dict[str, Any]:
    """Run the holomorphic singularity detector over the price/volume history."""
    z = _build_complex_series(prices, volumes)
    n = z.size
    window = int(max(5, min(window, max(5, n - 1))))

    residue_series: List[float] = []
    winding_last = 0
    last_window: Optional[np.ndarray] = None

    if n >= window + 1:
        for k in range(window, n):
            zwin = z[k - window:k + 1]
            I = _contour_integral(zwin)
            residue_series.append(round(abs(I) / TWO_PI, 6))
            last_window = zwin
        if last_window is not None:
            I_last = _contour_integral(last_window)
            winding_last = int(round(I_last.imag / TWO_PI))
    else:
        # too little data: single window over everything available
        last_window = z
        I = _contour_integral(z)
        residue_series.append(round(abs(I) / TWO_PI, 6))
        winding_last = int(round(I.imag / TWO_PI))

    current_residue = float(residue_series[-1]) if residue_series else 0.0
    disk_radius = _mobius_disk_radius(last_window if last_window is not None else z)
    zeta = _zeta_score(eigenvalues)

    sing_type = _classify(winding_last, current_residue, disk_radius)
    regime = _regime(zeta, sing_type, disk_radius)
    sing_prob = float(np.clip(np.tanh(current_residue / RESIDUE_THRESHOLD), 0.0, 1.0))
    structural_break = sing_type != "REGULAR"

    return {
        "residue_series": residue_series[-HISTORY:],
        "current_residue": round(current_residue, 6),
        "winding_number": int(winding_last),
        "singularity_type": sing_type,
        "singularity_probability": round(sing_prob, 6),
        "disk_radius": round(disk_radius, 6),
        "zeta_score": round(zeta, 6),
        "regime": regime,
        "structural_break_alert": bool(structural_break),
        "window": window,
        "n_observations": int(n),
        "degraded": bool(degraded),
    }
