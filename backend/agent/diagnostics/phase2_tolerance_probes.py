"""
phase2_tolerance_probes.py — feasibility of the Phase 2 numerical tolerances
(§2.8) for the CWT signal (2.3), the rough-vol signal (2.2) and the spectral
clusters (2.5). Reproducible, fixed seeds.
================================================================================
    cd backend
    ../venv/bin/python -m agent.diagnostics.phase2_tolerance_probes

Writes docs/agent/phase2/tolerance_probes.json. Two CWT anchors are
compared: "spec" (t* = N - 1 - L_{j*}, as specified) and "band_coi"
(t* = N - 1 - L_{j*+8}, outside the COI of every band scale). Four k rules
are compared for the clusters: the specified absolute eigengap and three
Weyl-neutral variants.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Dict, List, Tuple

import numpy as np
from scipy.cluster.vq import kmeans2

from agent.diagnostics._data import DOCS_DIR
from models.allocation.cwt_signal import (
    band_z, candidate_scales, extrapolated_sum, p_min, p_star,
    ridge_estimates, scale_tests,
)
from models.allocation.rough import block_rho, block_rho_se
from models.metric_graph import run_metric_graph_spectrum
from models.rough_volatility.fgn import davies_harte

OUT = DOCS_DIR.parent / "phase2" / "tolerance_probes.json"
H = 21


# ── 2.3 CWT ──────────────────────────────────────────────────────────────────
def _anchored(x, anchor: str) -> Tuple[Dict[str, float], int, int, bool]:
    ts = scale_tests(x)
    n, sc = ts["n"], ts["scales"]
    pm = p_min(ts)
    j = min(ts["rows"], key=lambda r: (r[4], r[0]))[0]
    cand = candidate_scales(sc, n)
    big_m = int(cand["M"][j])
    j_l = j if anchor == "spec" else min(j + 8, len(sc) - 1)
    big_l = int(np.ceil(np.sqrt(2.0) * sc[j_l]))
    fits = big_l + big_m + 1 <= n
    rid = ridge_estimates(band_z(ts["W"], sc, j), n - 1 - big_l, big_m,
                          float(sc[j])) if fits else {}
    gated = pm is not None and pm <= p_star(n)
    return rid, n - 1 - big_l, big_l, gated and fits


def cwt_phase_amplitude() -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for anchor in ("spec", "band_coi"):
        for n in (252, 504, 756):
            for period in (25, 40, 63):
                ph, am = [], []
                for phi0 in np.linspace(0, 2 * np.pi, 12, endpoint=False):
                    x = np.cos(2 * np.pi * np.arange(n) / period + phi0)
                    rid, t_star, _l, _g = _anchored(x, anchor)
                    if not rid:
                        continue
                    true = 2 * np.pi * t_star / period + phi0
                    ph.append(abs(float(np.angle(np.exp(
                        1j * (rid["phi"] - true))))))
                    am.append(abs(rid["A"] - 1.0))
                out[f"{anchor}/N{n}/P{period}"] = {
                    "phase_err_max": max(ph) if ph else None,
                    "phase_err_mean": float(np.mean(ph)) if ph else None,
                    "amp_err_max": max(am) if am else None}
    return out


def _ar1(n: int, a: float, rng) -> np.ndarray:
    e = rng.standard_normal(n + 200)
    x = np.zeros_like(e)
    for t in range(1, e.size):
        x[t] = a * x[t - 1] + e[t]
    return x[200:]


def cwt_fpr() -> Dict[str, Any]:
    out = {}
    for n in (252, 504):
        for a in (-0.1, 0.0, 0.1, 0.2):
            fprs = []
            for seed in range(3):
                rng = np.random.default_rng(50_000 + 101 * seed + n
                                            + int(round(a * 100)))
                pm = np.array([p_min(scale_tests(_ar1(n, a, rng)))
                               for _ in range(600)])
                fprs.append(float(np.mean(pm <= p_star(n))))
            out[f"N{n}/alpha{a:+.1f}"] = {
                "fpr_3x600": fprs, "mean": float(np.mean(fprs))}
    return out


def cwt_power() -> Dict[str, Any]:
    rng = np.random.default_rng(777)
    n, period, amp = 504, 40, np.sqrt(2 * 0.25)
    res = {a: {"n": 0, "det": 0, "sign_ok": 0} for a in ("spec",
                                                         "band_coi")}
    for _ in range(300):
        phi0 = rng.uniform(0, 2 * np.pi)
        tone = amp * np.cos(2 * np.pi * np.arange(n + H) / period + phi0)
        x = tone[:n] + rng.standard_normal(n)
        truth = float(tone[n:].sum())
        for anchor, r in res.items():
            rid, _t, big_l, ok = _anchored(x, anchor)
            r["n"] += 1
            if not ok:
                continue
            s = rid["A"] * extrapolated_sum(rid["phi"], rid["omega"],
                                            rid["sigma_omega"], big_l, H)
            r["det"] += 1
            r["sign_ok"] += int(np.sign(s) == np.sign(truth))
    return {a: {"detection": r["det"] / r["n"],
                "sign_agreement": r["sign_ok"] / max(r["det"], 1)}
            for a, r in res.items()}


# ── 2.2 rough ────────────────────────────────────────────────────────────────
def rough_probes() -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for hurst in (0.3, 0.5, 0.55, 0.7):
        xs = davies_harte(2 ** 14, hurst, rng=int(hurst * 1000), size=50)
        past, nxt = [], []
        for x in xs:
            nb = x.size // (2 * H)
            b = x[:nb * 2 * H].reshape(nb, 2, H).sum(axis=2)
            past.append(b[:, 0])
            nxt.append(b[:, 1])
        p, q = np.concatenate(past), np.concatenate(nxt)
        true = float(block_rho(hurst))
        rho = float(np.corrcoef(p, q)[0, 1])
        slope = float(np.polyfit(p, q, 1)[0])
        res = q - slope * p
        se_b = float(np.sqrt(np.sum(res ** 2) / (p.size - 2)
                             / np.sum((p - p.mean()) ** 2)))
        out[f"H{hurst}"] = {
            "rho_hat": rho, "rho_true": true,
            "diff_over_se_mc": abs(rho - true) / ((1 - true ** 2)
                                                  / np.sqrt(p.size)),
            "slope_diff_over_se": abs(slope - true) / se_b}
    hs = np.linspace(0.1, 0.9, 9)
    eps = 1e-6
    num = (block_rho(hs + eps) - block_rho(hs - eps)) / (2 * eps)
    out["delta_method_max_rel_err"] = float(np.max(np.abs(
        num / block_rho_se(hs, np.ones_like(hs)) - 1)))
    rng = np.random.default_rng(11)
    for k in (0, 0.5, 1, 2, 5):
        fs, m_eb, m_raw = [], [], []
        for _ in range(4000):
            se = rng.uniform(0.05, 0.09, 16)
            tau = k * se.mean()
            rho = rng.normal(0, tau, 16) if tau > 0 else np.zeros(16)
            rh = rho + se * rng.standard_normal(16)
            tau2 = max(0.0, np.var(rh, ddof=1) - np.mean(se ** 2))
            f = tau2 / (tau2 + se ** 2)
            fs.append(f.mean())
            m_eb.append(np.mean((f * rh - rho) ** 2))
            m_raw.append(np.mean((rh - rho) ** 2))
        out[f"EB_tau_over_se_{k}"] = {"mean_f": float(np.mean(fs)),
                                      "mse_eb": float(np.mean(m_eb)),
                                      "mse_raw": float(np.mean(m_raw))}
    return out


# ── 2.5 clusters ─────────────────────────────────────────────────────────────
def _vertex_values(mg) -> np.ndarray:
    edges = mg["graph"]["edges"]
    vals = []
    for mode in mg["eigenfunction_samples"]:
        v = np.zeros(mg["graph"]["n_vertices"])
        for e, arc in zip(edges, mode["arcs"]):
            v[e["u"]], v[e["v"]] = arc[0], arc[-1]
        vals.append(v)
    return np.array(vals)


def _blocks(seed: int, t: int = 252):
    rng = np.random.default_rng(seed)
    c = np.full((15, 15), 0.1)
    for b in range(3):
        c[5 * b:5 * b + 5, 5 * b:5 * b + 5] = 0.7
    np.fill_diagonal(c, 1.0)
    r = rng.multivariate_normal(np.zeros(15), c * 0.02 ** 2, size=t)
    close = 100 * np.exp(np.cumsum(r, axis=0))
    return r, close * 1.01, close * 0.99, close


K_RULES: Dict[str, Callable[[np.ndarray], int]] = {
    "abs_gap_spec": lambda e: int(np.argmax(
        [e[k] - e[k - 1] for k in range(2, 6)])) + 2,
    "sqrt_gap": lambda e: int(np.argmax(
        [np.sqrt(max(e[k], 0)) - np.sqrt(max(e[k - 1], 0))
         for k in range(2, 6)])) + 2,
    "log_ratio": lambda e: int(np.argmax(
        [np.log(e[k] / e[k - 1]) for k in range(2, 6)])) + 2,
    "rel_gap": lambda e: int(np.argmax(
        [(e[k] - e[k - 1]) / e[k] for k in range(2, 6)])) + 2,
}


def cluster_probes() -> Dict[str, Any]:
    labels = [f"X{i:02d}" for i in range(15)]
    truth = {frozenset(labels[5 * b:5 * b + 5]) for b in range(3)}
    runs = []
    for seed in range(20):
        runs.append(run_metric_graph_spectrum(
            *_blocks(seed), labels=labels,
            params={"Lambda": 0.0, "n_sample_modes": 6}))
    out: Dict[str, Any] = {}
    for name, rule in K_RULES.items():
        exact, ks = 0, []
        for mg in runs:
            e = np.array(mg["spectrum"]["extrapolated"][:6])
            k = rule(e)
            ks.append(k)
            u = _vertex_values(mg)
            phi0 = u[0] if u[0].sum() > 0 else -u[0]
            y = (u[1:k] / phi0).T
            best = None
            for r in range(20):
                cent, lab = kmeans2(y, k, minit="++", seed=1000 + r)
                d = float(np.sum((y - cent[lab]) ** 2))
                if best is None or d < best[0]:
                    best = (d, lab)
            lab_t = {m: best[1][v] for v, mem in enumerate(
                mg["graph"]["vertex_members"]) for m in mem}
            part = {frozenset(t for t in lab_t if lab_t[t] == c)
                    for c in set(lab_t.values())}
            exact += int(part == truth)
        out[name] = {"exact_of_20": exact, "k": ks}
    out["spectra_E0_5"] = [np.round(mg["spectrum"]["extrapolated"][:6],
                                    3).tolist() for mg in runs]
    return out


def main() -> None:
    t0 = time.perf_counter()
    res: Dict[str, Any] = {
        "cwt_phase_amplitude": cwt_phase_amplitude(),
        "cwt_fpr": cwt_fpr(),
        "cwt_power_P40_snr025_N504": cwt_power(),
        "rough": rough_probes(),
        "clusters": cluster_probes(),
    }
    res["seconds"] = round(time.perf_counter() - t0, 1)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, default=float))
    summary: List[str] = []
    for k, v in res["cwt_phase_amplitude"].items():
        summary.append(f"{k}: {v}")
    print("\n".join(summary))
    print(json.dumps({k: res[k] for k in ("cwt_fpr",
                                          "cwt_power_P40_snr025_N504")},
                     indent=1))
    print(json.dumps({k: v for k, v in res["clusters"].items()
                      if k != "spectra_E0_5"}))
    print("seconds", res["seconds"])


if __name__ == "__main__":
    main()
