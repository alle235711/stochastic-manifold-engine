"""
quantum_dynamics — unitary evolution i dψ/dτ = (H₀ + V(τ))ψ on the
correlation metric graph. Pure math (no I/O); the OHLCV plumbing lives in
services/quantum_dynamics_service.py.

hamiltonian (H₀ from the metric-graph topology), potential (causal
Corwin–Schultz V(t)), timegrid (ν, τ grid, H(τ) providers), propagators
(ZOH, Magnus-4), adiabatic (tracked levels, gap, A_n, near-crossings) and
observables (asset populations, PR, transitions, work, Feynman–Kac), tied
together by run_quantum_dynamics.

Descriptive model, not a trading signal: where the state's mass flows on
the graph under the illiquidity potential is a model hypothesis.
"""

from typing import Any, Dict, List, Optional

import numpy as np

from .adiabatic import (
    adiabatic_populations,
    adiabaticity,
    gap,
    near_crossings,
    near_crossings_by_pair,
    track_levels,
)
from .hamiltonian import H0_MODES, build_h0, h0_from_returns
from .observables import (
    asset_populations,
    dominance,
    expectation_dense,
    expectation_diagonal,
    feynman_kac,
    participation_ratio,
    transition_matrix,
    work_identity,
)
from .potential import (
    NORMALIZATIONS,
    build_potential_series,
    rolling_cs_illiquidity,
)
from .propagators import propagate
from .timegrid import LinearProvider, ZOHProvider, tau_grid, time_scale

__all__ = [
    "build_h0",
    "h0_from_returns",
    "build_potential_series",
    "rolling_cs_illiquidity",
    "LinearProvider",
    "ZOHProvider",
    "tau_grid",
    "time_scale",
    "propagate",
    "degraded_payload",
    "run_quantum_dynamics",
]

_DEFAULTS: Dict[str, Any] = {
    "calib_days": 252,
    "cs_window": 21,
    "Lambda_V": 1.0,
    "T_gap": 21,
    "h0_mode": "calibration",
    "normalization": "calibration",
    "sentiment": None,           # scalar or one value per dynamics day
    "beta_s": 0.5,               # used only when sentiment is given
    "initial_state": "ground",   # or an asset / vertex label
    "method": "zoh",
    "sensitivity": False,        # Magnus-4 on linear V vs ZOH
    "horizons": [5, 21],
    "n_track": 4,
    "a_threshold": 0.1,
    "return_crossing_vectors": False,  # u_k, u_{k+1} in near_crossings_by_pair
    "dominance_threshold": 0.3,
    "m": None,                   # None → ⌈N/5⌉ extra edges
    "delta": 0.02,
}
_MIN_ASSETS, _MIN_CALIB, _MIN_DYN = 5, 60, 63
_DECIMALS = 6                    # populations / transition probabilities
_SECTIONS = ("meta", "populations", "participation_ratio", "dominance",
             "adiabatic", "expectations", "work", "transition_matrices",
             "feynman_kac", "sensitivity", "diagnostics")


def _clean(obj: Any) -> Any:
    """JSON-safe copy: numpy → python, NaN/Inf → None, 10 significant
    digits (small diagnostics such as 1e-14 survive)."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _clean(obj.tolist())
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return float(f"{f:.10g}") if np.isfinite(f) else None
    return obj


def degraded_payload(reason: str,
                     warnings: Optional[List[str]] = None) -> Dict[str, Any]:
    """Explicit payload for unfit data/parameters: every section is None."""
    out: Dict[str, Any] = {"status": "degraded", "reason": reason,
                           "warnings": warnings or [reason], "caveats": []}
    out.update({k: None for k in _SECTIONS})
    return out


def _initial_state(spec, Phi0: np.ndarray, vlabels, members):
    if spec == "ground":
        g = Phi0[:, 0]
        return (g if g.sum() >= 0 else -g).astype(np.complex128)
    for v, (lab, mem) in enumerate(zip(vlabels, members)):
        if spec == lab or spec in mem:
            psi = np.zeros(len(vlabels), dtype=np.complex128)
            psi[v] = 1.0
            return psi
    return None


def _round(a) -> np.ndarray:
    return np.round(np.asarray(a, dtype=np.float64), _DECIMALS)


def run_quantum_dynamics(
    returns,
    high,
    low,
    close,
    labels: Optional[List[str]] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Unitary dynamics of the asset state under the causal potential.

    returns, high, low, close : (T × N) aligned rows (row t = same day).
    Rows [0, calib_days) calibrate H₀ (h0_mode="calibration"), the
    Marchenko–Pastur cleaning and the potential constants; the dynamics runs
    on rows t_start … T−1, t_start = max(calib_days, cs_window). Every
    per-day array is indexed by n = row − t_start; ``adiabatic.A[n]`` is the
    switch n → n+1 (known at t_{n+1}) and ``work.W[n]`` the switch into day
    n. Assets are processed in label-sorted order, so the result does not
    depend on the column order of the inputs.

    Returns a JSON-safe dict (json.dumps(allow_nan=False) works), or a
    degraded payload with ``reason`` when the data or parameters are unfit.
    """
    p = dict(_DEFAULTS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})

    try:
        R = np.asarray(returns, dtype=np.float64)
        Hi = np.asarray(high, dtype=np.float64)
        Lo = np.asarray(low, dtype=np.float64)
        Cl = np.asarray(close, dtype=np.float64)
    except (TypeError, ValueError):
        return degraded_payload("inputs must be numeric arrays")
    if R.ndim != 2:
        return degraded_payload("returns must be 2-D (T × N)")
    T, N = R.shape
    calib = int(p["calib_days"])
    cs_window = int(p["cs_window"])
    t_start = max(calib, cs_window)
    T_dyn = T - t_start
    labels = list(labels) if labels is not None else [
        f"A{i}" for i in range(N)]
    problem = None
    if any(a.shape != (T, N) for a in (Hi, Lo, Cl)):
        problem = "high/low/close must have the (T × N) shape of returns"
    elif not all(np.all(np.isfinite(a)) for a in (R, Hi, Lo, Cl)):
        problem = "non-finite inputs (NaN or Inf)"
    elif N < _MIN_ASSETS:
        problem = f"insufficient assets: need N >= {_MIN_ASSETS}, got {N}"
    elif calib < _MIN_CALIB:
        problem = (f"calibration window too short: need >= {_MIN_CALIB} "
                   f"days, got {calib}")
    elif T_dyn < _MIN_DYN:
        problem = (f"dynamics window too short: need >= {_MIN_DYN} days "
                   f"after the calibration, got {max(T_dyn, 0)}")
    elif len(labels) != N or len(set(labels)) != N:
        problem = "labels must be N unique strings"
    elif p["h0_mode"] not in H0_MODES:
        problem = f"h0_mode must be one of {H0_MODES}"
    elif p["normalization"] not in NORMALIZATIONS:
        problem = f"normalization must be one of {NORMALIZATIONS}"
    elif p["method"] != "zoh":
        problem = ("method must be 'zoh' (Magnus-4 runs through "
                   "sensitivity=True)")
    if problem is not None:
        return degraded_payload(problem)

    # canonical (label-sorted) asset order
    order = sorted(range(N), key=lambda i: labels[i])
    labels = [labels[i] for i in order]
    R, Hi, Lo, Cl = (a[:, order] for a in (R, Hi, Lo, Cl))

    warnings: List[str] = []
    try:
        topo, h0 = h0_from_returns(R, labels, calib_days=calib,
                                   h0_mode=p["h0_mode"], m=p["m"],
                                   delta=float(p["delta"]))
    except ValueError as exc:
        return degraded_payload(str(exc))
    nV = h0["n_vertices"]
    if nV < 2 or h0["n_components"] != 1 or not h0["lambda2"] > 0:
        return degraded_payload("graph must be connected, >= 2 vertices")
    vlabels, vmembers = h0["labels"], h0["member_labels"]
    nu = time_scale(h0["lambda2"], float(p["T_gap"]))

    try:
        V, pmeta = build_potential_series(
            Hi, Lo, Cl, topo["members"], calib_days=calib,
            eps_bar=h0["eps_bar"], Lambda_V=float(p["Lambda_V"]),
            cs_window=cs_window, normalization=p["normalization"],
            sentiment=p["sentiment"], beta_s=float(p["beta_s"]))
    except ValueError as exc:
        return degraded_payload(str(exc))
    warnings += pmeta["warnings"]

    # ── ZOH propagation (eigensystems shared with the diagnostics) ─────────
    tau = tau_grid(T_dyn, nu)
    zoh = ZOHProvider(h0["H0"], V, tau)
    E, Phi = zoh.eigensystems()
    psi0 = _initial_state(p["initial_state"], Phi[0], vlabels, vmembers)
    if psi0 is None:
        return degraded_payload(f"unknown initial_state "
                                f"{p['initial_state']!r}: use 'ground' or "
                                "an asset label")
    horizons = [int(h) for h in p["horizons"]]
    skipped = [h for h in horizons if not 0 < h < T_dyn]
    if skipped:
        warnings.append(f"horizons {skipped} outside the dynamics window "
                        "were skipped")
    horizons = [h for h in horizons if 0 < h < T_dyn]
    marks = sorted(set(horizons) | {T_dyn - 1})
    run = propagate(zoh, tau, psi0=psi0, method="zoh", checkpoints=marks)
    states = run["states"]

    # ── adiabatic diagnostics ──────────────────────────────────────────────
    tr = track_levels(E, Phi, int(p["n_track"]))
    gaps = gap(tr["energies"])
    A = adiabaticity(tr["vectors"], zoh.H, nu, gaps)
    c = adiabatic_populations(tr["vectors"], states)
    c_all = adiabatic_populations(Phi, states)
    crossings = near_crossings(gaps, A, c[:, 0], float(p["a_threshold"]))
    by_pair = near_crossings_by_pair(
        tr["energies"], tr["vectors"], zoh.H, E, Phi, nu, c,
        float(p["a_threshold"]), bool(p["return_crossing_vectors"]))
    off_ground = int(np.sum(tr["index"][:, 0] != 0))
    if off_ground:
        warnings.append(
            f"tracked level 0 is not the instantaneous ground state on "
            f"{off_ground} of {T_dyn} days (sudden switches followed "
            "diabatically): the tracked gap can be negative there; "
            "ground_fidelity and instantaneous_gap refer to the "
            "instantaneous ground state")

    # ── asset-basis observables ────────────────────────────────────────────
    pop = asset_populations(states)
    pr = participation_ratio(pop)
    dom = dominance(pop, vlabels, float(p["dominance_threshold"]))
    h0_mean, h0_var = expectation_dense(h0["H0"], states)
    v_mean, v_var = expectation_diagonal(V, states)
    d_mean, d_var = expectation_diagonal(pmeta["D_vertex"], states)
    h_psi = states @ h0["H0"].T + V * states
    h_mean = h0_mean + v_mean
    h_dev = h_psi - h_mean[:, None] * states
    h_var = np.real(np.einsum("ni,ni->n", h_dev.conj(), h_dev))
    work = work_identity(states, h0["H0"], V, h_norms=zoh.grid_norms())
    transitions = [
        {"horizon_days": k if k in horizons else "end", "index": k,
         "P": _round(transition_matrix(run["checkpoints"][k]))}
        for k in marks]
    fk = feynman_kac(E, Phi, psi0, nu)
    fk_pop = asset_populations(fk)
    fk_fid = np.abs(np.einsum("ni,ni->n", Phi[:, :, 0].conj(), fk)) ** 2

    sensitivity = None
    if p["sensitivity"]:
        lin = LinearProvider(h0["H0"], V, tau, grid_norms=zoh.grid_norms())
        r4 = propagate(lin, tau, psi0=psi0, method="magnus4",
                       track_unitary=False)
        p4 = asset_populations(r4["states"])
        c0_4 = adiabatic_populations(tr["vectors"][:, :, :1],
                                     r4["states"])[:, 0]
        d4 = r4["diagnostics"]
        sensitivity = {
            "method": "magnus4 on linearly interpolated V vs zoh",
            "max_abs_dp": float(np.max(np.abs(p4 - pop))),
            "max_abs_dc0": float(np.max(np.abs(c0_4 - c[:, 0]))),
            "max_abs_dPR": float(np.max(np.abs(participation_ratio(p4)
                                               - pr))),
            "substeps_per_day_mean": float(np.mean(d4["substeps"])),
            "substeps_total": d4["total_substeps"],
            "guard_max": d4["guard_max"],
            "theta": d4["theta"],
            "norm_drift": d4["norm_drift"],
        }

    d = run["diagnostics"]
    caveats = [
        "unitary evolution does not collapse onto the ground state: the "
        "populations oscillate (the Feynman-Kac chain is the dissipative "
        "comparison)",
        f"nu = 2*pi/(lambda2*T_gap) = {nu:.6g} is a scale choice; it sets "
        "the adiabatic regime (A_n scales as 1/nu)",
        "descriptive model hypothesis, not a trading signal",
    ]
    if p["h0_mode"] == "full":
        caveats.append("h0_mode='full': H0 and the Marchenko-Pastur "
                       "cleaning use the whole sample (in-sample, "
                       "look-ahead estimate)")
    if p["normalization"] == "cross_sectional":
        caveats.append("normalization='cross_sectional' renormalises V "
                       "every day and removes the common illiquidity level")
    if sensitivity is not None:
        caveats.append("sensitivity: the linear V uses V_{n+1} inside day n"
                       " (not causal within the day); the differences are "
                       "model uncertainty")

    fused = [[labels[i] for i in pair] for pair in topo["fused_pairs"]]
    result = {
        "status": "ok",
        "meta": {
            "nu": nu,
            "lambda2": h0["lambda2"],
            "eps_bar": h0["eps_bar"],
            "N": N,
            "N_v": nV,
            "T": T,
            "calib_days": calib,
            "t_start": t_start,
            "T_dyn": T_dyn,
            "cs_window": cs_window,
            "T_gap": float(p["T_gap"]),
            "h0_mode": p["h0_mode"],
            "normalization": p["normalization"],
            "Lambda_V": float(p["Lambda_V"]),
            "method": "zoh",
            "initial_state": p["initial_state"],
            "labels": vlabels,
            "vertex_members": vmembers,
            "asset_order": "label-sorted",
            "graph": {"n_edges": int(topo["u"].size),
                      "n_tree_edges": topo["n_tree"],
                      "n_extra_edges": topo["n_extra"],
                      "fused_pairs": fused, "L_tot": h0["L_tot"],
                      "norm_H0": h0["norm2"]},
            "potential": {"D_ref": pmeta["D_ref"], "v_max": pmeta["v_max"],
                          "epsilon": pmeta["epsilon"],
                          "sentiment": pmeta["sentiment"]},
        },
        "populations": _round(pop),
        "participation_ratio": pr,
        "dominance": {"threshold": dom["threshold"],
                      "dominant": dom["dominant"],
                      "changes": dom["changes"]},
        "adiabatic": {
            "n_track": tr["n_track"],
            "energies": tr["energies"],
            "gap": gaps,
            "A": A,
            "c": c,
            "ground_fidelity": c_all[:, 0],
            "instantaneous_gap": E[:, 1] - E[:, 0],
            "tracked_off_ground_days": off_ground,
            "continuity_min": float(np.min(tr["continuity"])),
            "a_threshold": float(p["a_threshold"]),
            "near_crossings": crossings,
            "near_crossings_by_pair": by_pair,
        },
        "expectations": {
            "H0": {"mean": h0_mean, "var": h0_var},
            "V": {"mean": v_mean, "var": v_var},
            "H": {"mean": h_mean, "var": h_var},
            "D": {"mean": d_mean, "var": d_var},
        },
        "work": {
            "W": work["work"],
            "cumulative": work["cumulative_work"],
            "energy": work["energy"],
            "relative_residual": work["relative_residual"],
            "step_conservation_max": work["step_conservation_max"],
        },
        "transition_matrices": transitions,
        "feynman_kac": {"populations": _round(fk_pop),
                        "ground_fidelity": fk_fid},
        "sensitivity": sensitivity,
        "diagnostics": {
            "cumulative_unitarity": d["cumulative_unitarity"],
            "max_step_unitarity": d["max_step_unitarity"],
            "norm_drift": d["norm_drift"],
            "final_norm_error": d["final_norm_error"],
            "substeps_per_day": 1,
            "substeps_total": d["total_substeps"],
            "population_sum_error": float(np.max(np.abs(pop.sum(axis=1)
                                                        - 1.0))),
            "level_sum_error": float(np.max(np.abs(c_all.sum(axis=1)
                                                   - 1.0))),
            "pr_range": [float(pr.min()), float(pr.max())],
        },
        "caveats": caveats,
        "warnings": warnings,
    }
    return _clean(result)
