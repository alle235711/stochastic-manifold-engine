"""
analysis.py — orchestration of the static M-SSA analysis (pure).
================================================================================
values (N_raw x M prices) -> transform -> analysis window -> standardize ->
block trajectory T -> thin SVD -> signal rank (Monte Carlo SSA or the
cumulative-energy heuristic) -> frequencies, pairs, classification ->
grouped reconstructions, w-correlation, channel shares -> optional causal
structural-break series on the full transformed history.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

import numpy as np

from .decomposition import decompose
from .embedding import dimensions, hankel_weights, trajectory_matrix
from .preprocessing import preprocess, transform_panel
from .reconstruction import (adjacent_wcorr, channel_signal_share,
                             elementary_reconstruction, group_reconstruction,
                             mode1_loading_rel, wcorr_matrix)
from .spectrum import (CAVEAT_H60, CAVEAT_HEURISTIC, CAVEATS_MC, classify,
                       close_signal_set, cumulative_energy_rank,
                       detect_pairs, dominant_frequencies, energy_split,
                       monte_carlo_ssa)
from .types import (COVARIANCE_ESTIMATOR, MSSA_VERSION, ComponentSpectrum,
                    MSSABreakParams, MSSAError, MSSAInputError, MSSAParams,
                    MSSAReconstruction, MSSAResult, coerce_break_params,
                    coerce_params)

CAVEAT_DESCRIPTIVE = (
    "M-SSA outputs are descriptive / advisory context, not trading signals: "
    "no pre-registered predictive validation exists and every other signal "
    "family of this engine tested so far was noise or non-alpha.")
CAVEAT_RESOLUTION = ("Frequency resolution is 1/L cycles per bar; periods "
                     "longer than L are classified as trend.")


def data_hash(values: np.ndarray) -> str:
    a = np.ascontiguousarray(values, dtype=np.float64)
    h = hashlib.sha256()
    h.update(str(a.shape).encode())
    h.update(a.tobytes())
    return h.hexdigest()


def analyze(values: np.ndarray,
            params: Union[MSSAParams, Mapping[str, Any], None] = None,
            channels: Optional[Sequence[str]] = None,
            break_params: Union[MSSABreakParams, Mapping[str, Any],
                                None] = None,
            index: Optional[np.ndarray] = None,
            signal_rank_override: Optional[int] = None) -> MSSAResult:
    """Static M-SSA (+ optional break series). Raises MSSAError subclasses.

    signal_rank_override: use this k* instead of testing (the intraday
    snapshot reads the EOD-frozen k*); the Monte Carlo test is skipped.
    """
    p = coerce_params(params)
    bp = coerce_break_params(break_params)
    vals = np.asarray(values, dtype=np.float64)
    if vals.ndim == 1:
        vals = vals[:, None]
    if vals.ndim != 2:
        raise MSSAInputError(f"expected (N, M) values, got {vals.shape}")
    M = vals.shape[1]
    chans = (tuple(str(c) for c in channels) if channels is not None
             else tuple(f"ch{i}" for i in range(M)))
    if len(chans) != M:
        raise MSSAInputError(f"{len(chans)} channel names for {M} columns")
    pre = preprocess(vals, p.transform, p.standardize, p.analysis_length,
                     chans, index)
    x = pre.x
    N = x.shape[0]
    L, K = dimensions(N, p.window_length)
    warnings: List[str] = []
    if L > N / 2:
        warnings.append(f"L = {L} > N/2 = {N / 2:g}: the roles of L and K "
                        "are swapped (rank <= K)")
    T = trajectory_matrix(x, L, p.max_bytes)
    dec = decompose(T, M, L)
    del T
    if dec.svd_driver != "gesdd":
        warnings.append("gesdd failed; thin SVD computed with gesvd")

    mc = None
    if signal_rank_override is not None:
        k_star = int(min(max(signal_rank_override, 0), dec.d))
        n_cls = min(dec.d, k_star + 1)
        method = "frozen"
    elif p.noise_method == "montecarlo":
        mc = monte_carlo_ssa(pre.y, dec, p)
        k_star = mc.k_signal
        n_cls = min(dec.d, p.mc_components + 1)
        method = "montecarlo"
    else:
        k_star = cumulative_energy_rank(dec.energy_share, p.energy_threshold)
        n_cls = min(dec.d, k_star + 1)
        method = "cumulative_energy"

    f, P = dominant_frequencies(dec, n_cls, p.fft_workers, p.max_bytes)
    rho_adj = adjacent_wcorr(dec, n_cls, p.fft_workers, p.max_bytes)
    pairs = detect_pairs(dec.eigenvalues[:n_cls], f, rho_adj, L,
                         p.pair_eig_rel_tol, p.pair_wcorr_min)
    S = close_signal_set(k_star, pairs, dec.d)
    f_full = np.full(dec.d, np.nan)
    P_full = np.full(dec.d, np.nan)
    f_full[:n_cls], P_full[:n_cls] = f, P
    kinds = classify(dec.d, P_full, pairs, S, L)
    spectrum = ComponentSpectrum(
        dominant_freq=f_full, period=P_full, kind=kinds, pairs=pairs,
        adjacent_wcorr=rho_adj, n_classified=int(n_cls),
        frequency_resolution=1.0 / L)
    energy = energy_split(dec.energy_share, kinds)

    groups = {kind: [k for k in S if kinds[k] == kind]
              for kind in ("trend", "oscillatory", "signal_other")}
    rec = {kind: group_reconstruction(dec, idx, p.fft_workers, p.max_bytes)
           for kind, idx in groups.items()}
    signal = rec["trend"] + rec["oscillatory"] + rec["signal_other"]
    recon = MSSAReconstruction(
        trend=rec["trend"], oscillatory=rec["oscillatory"],
        signal_other=rec["signal_other"], signal=signal,
        noise=x.T - signal, mu=pre.mu, scale=pre.scale)

    n_w = min(dec.d, p.n_wcorr)
    rc = elementary_reconstruction(dec, range(n_w), p.fft_workers,
                                   p.max_bytes)
    wc = wcorr_matrix(rc, hankel_weights(N, L))
    del rc

    breaks = None
    breaks_error: Optional[str] = None
    if bp is not None:
        from .breaks import break_series
        y_full = transform_panel(vals, p.transform)
        try:
            breaks = break_series(y_full, p, bp)
        except MSSAError as exc:
            breaks_error = str(exc)
            warnings.append(f"break series unavailable: {exc}")
        if breaks is not None and breaks.svd_fallback_idx.size:
            warnings.append(f"{breaks.svd_fallback_idx.size} break "
                            "evaluations used the SVD fallback "
                            "(ill-conditioned base Gram)")

    caveats: List[str] = [CAVEAT_DESCRIPTIVE, CAVEAT_RESOLUTION, CAVEAT_H60]
    if method == "montecarlo":
        caveats.extend(CAVEATS_MC)
    elif method == "cumulative_energy":
        caveats.append(CAVEAT_HEURISTIC)
    else:
        caveats.append("Signal rank frozen from the EOD reference (no test "
                       "on this window).")
    meta: Dict[str, Any] = {
        "version": MSSA_VERSION, "params_hash": p.params_hash(),
        "break_params_hash": bp.params_hash() if bp else None,
        "data_hash": data_hash(vals),
        "covariance_estimator": COVARIANCE_ESTIMATOR,
        "svd_driver": dec.svd_driver, "noise_method": method,
        "N_raw": int(vals.shape[0]), "N": int(N), "M": int(M), "L": int(L),
        "K": int(K), "n_classified": int(n_cls), "k_star": int(k_star),
        "calibration_status": "uncalibrated",
        "breaks_error": breaks_error,
    }
    return MSSAResult(
        params=p, break_params=bp, channels=chans, preprocessed=pre,
        decomposition=dec, spectrum=spectrum, monte_carlo=mc,
        signal_set=S, energy=energy, reconstruction=recon, wcorr=wc,
        channel_signal_share=channel_signal_share(dec, S, x),
        mode1_loading_rel=mode1_loading_rel(dec), breaks=breaks, meta=meta,
        warnings=tuple(warnings), caveats=tuple(caveats))


def run_mssa_analysis(values: np.ndarray,
                      params: Union[MSSAParams, Mapping[str, Any], None],
                      channel_names: Optional[Sequence[str]] = None,
                      break_params: Union[MSSABreakParams, Mapping[str, Any],
                                          None] = None,
                      index: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Repository ``run_*`` convention: the JSON-safe dict of analyze()."""
    return analyze(values, params, channel_names, break_params,
                   index).to_dict()
