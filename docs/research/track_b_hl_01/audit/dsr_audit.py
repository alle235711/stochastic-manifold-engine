"""
audit/dsr_audit.py — point 2 of the audit: deflated Sharpe ratio of the H5 candidates, written from scratch.

Inputs (derived, from quantdesk-data track_b_hl_01_v1/, PR #8): daily_discovery.parquet, cells_discovery.csv, and the study's
results/discovery_line2.json (the registered cross-trial variance). Choices registered in audit/registry_audit.jsonl line 0 (A0).

    python dsr_audit.py --derived DIR --out audit/results/dsr_audit.json
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps
from scipy.special import ndtri

EULER = 0.5772156649015329
ANN = 365.0
CAND = {"C1": "7c4c23cf9923", "C2": "cc60bef4e2c2", "C3": "5edeb4c12ef4"}
COMMON = (19983, 20454)  # day numbers [lo, hi): 2024-09-17 .. 2025-12-31, the window of the 4h trials


def emax(n: float) -> float:
    """Bailey-Lopez de Prado expected maximum of n standard normals (their closed-form approximation)."""
    if n <= 1:
        return 0.0
    return (1 - EULER) * ndtri(1 - 1 / n) + EULER * ndtri(1 - 1 / (n * math.e))


def nw_lag(T: int) -> int:
    return int(math.floor(4 * (T / 100.0) ** (2.0 / 9.0)))


def nw_lrv(u: np.ndarray, lag: int) -> float:
    """Bartlett long-run variance of the (mean-removed) series u (divides by T, as the usual NW estimator)."""
    u = np.asarray(u, float)
    u = u - u.mean()
    T = u.size
    g0 = float(u @ u) / T
    s = g0
    for k in range(1, lag + 1):
        s += 2.0 * (1 - k / (lag + 1.0)) * float(u[k:] @ u[:-k]) / T
    return s


def moments(x: np.ndarray):
    return float(sps.skew(x)), float(sps.kurtosis(x, fisher=False))


def sr_of(x: np.ndarray) -> float:
    return float(x.mean() / x.std(ddof=1))


def dsr_registered(x: np.ndarray, n: float, v: float) -> dict:
    T = x.size
    sr = sr_of(x)
    g3, g4 = moments(x)
    sr0 = math.sqrt(v) * emax(n)
    den = math.sqrt(max(1 - g3 * sr + (g4 - 1) / 4 * sr * sr, 1e-12))
    z = (sr - sr0) * math.sqrt(T - 1) / den
    return dict(sr=sr, sr_ann=sr * math.sqrt(ANN), sr0=sr0, sr0_ann=sr0 * math.sqrt(ANN), z=z, dsr=float(sps.norm.cdf(z)),
                g3=g3, g4=g4, T=T, N=n, V=v)


def dsr_a(x: np.ndarray, n: float) -> dict:
    return dsr_registered(x, n, 1.0 / (x.size - 1))


def dsr_b(x: np.ndarray, n: float) -> dict:
    T = x.size
    mu, sd = x.mean(), x.std(ddof=1)
    sr = mu / sd
    z = (x - mu) / sd
    psi = z - 0.5 * sr * (z * z - 1.0)
    lag = nw_lag(T)
    se = math.sqrt(nw_lrv(psi, lag) / T)
    vb = nw_lrv(z, lag) / T
    sr0 = math.sqrt(vb) * emax(n)
    stat = (sr - sr0) / se
    rho = [float(np.corrcoef(x[k:], x[:-k])[0, 1]) for k in (1, 2, 3)]
    return dict(sr=sr, sr_ann=sr * math.sqrt(ANN), se=se, se_iid_1_over_sqrtTm1=1 / math.sqrt(T - 1), se_ratio=se * math.sqrt(T - 1),
                v_null=vb, v_null_ratio_to_iid=vb * (T - 1), sr0=sr0, sr0_ann=sr0 * math.sqrt(ANN), z=stat, dsr=float(sps.norm.cdf(stat)),
                lag=lag, N=n, T=T, acf123=rho)


def lo_factor(x: np.ndarray, q: int | None = None) -> float:
    """Lo (2002): Var(SR_hat) is inflated by 1 + 2 sum_{k=1}^{q-1} (1 - k/q) rho_k (Bartlett weights); returns the SE inflation factor."""
    T = x.size
    q = q or nw_lag(T) + 1
    xc = x - x.mean()
    rho = [float(xc[k:] @ xc[:-k] / (xc @ xc)) for k in range(1, q)]
    return math.sqrt(max(1 + 2 * sum((1 - k / q) * r for k, r in enumerate(rho, start=1)), 1e-9))


def dsr_gaussian_den(x: np.ndarray, n: float) -> float:
    """variant (a) with the Gaussian denominator (den = 1): what the PSR would be if skewness and kurtosis were ignored."""
    T = x.size
    sr = sr_of(x)
    return float(sps.norm.cdf((sr * math.sqrt(T - 1) - emax(n))))


def load(derived: Path):
    cells = pd.read_csv(derived / "cells_discovery.csv").drop_duplicates("cell_id").set_index("cell_id")
    daily = pd.read_parquet(derived / "daily_discovery.parquet").drop_duplicates(["cell_id", "day"])  # the 2 re-evaluated H5 cells appear twice, identical
    series = {cid: g.sort_values("day").set_index("day")["net"] for cid, g in daily.groupby("cell_id")}
    return cells, series


def n_eff_pr(mat: np.ndarray):
    """Participation ratio of the correlation-matrix eigenvalues of the non-constant rows; constants add 1 each."""
    sd = mat.std(axis=1)
    keep = sd > 1e-15
    c = np.corrcoef(mat[keep])
    lam = np.clip(np.linalg.eigvalsh(c), 0, None)
    pr = float(lam.sum() ** 2 / (lam ** 2).sum())
    return pr + int((~keep).sum()), int((~keep).sum()), lam[::-1]


def n_onc(mat: np.ndarray, seed: int = 20261202):
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_samples

    sd = mat.std(axis=1)
    keep = sd > 1e-15
    c = np.corrcoef(mat[keep])
    n = c.shape[0]
    best = (-np.inf, None)
    table = []
    for k in range(2, n // 2 + 1):
        km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(c)
        s = silhouette_samples(c, km.labels_)
        q = s.mean() / s.std() if s.std() > 0 else -np.inf
        table.append((k, float(q)))
        if q > best[0]:
            best = (q, k)
    return best[1] + int((~keep).sum()), table


def main(derived: Path, study_results: Path, out: Path) -> dict:
    cells, series = load(derived)
    j2 = json.loads((study_results / "discovery_line2.json").read_text())
    v_reg = j2["var_sr_daily"]
    res: dict = dict(n_cells=len(series), v_registered=v_reg)

    # ---- the registered rule, reproduced ------------------------------------------------------------------
    rep = {}
    for name, cid in CAND.items():
        x = series[cid].to_numpy()
        n_reg = 127 if name == "C3" else 122
        rep[name] = dict(cell=cid, registered=dsr_registered(x, n_reg, v_reg),
                         report_086=dict(zip(("N", "V"), (n_reg, "1/T"))), )
        # the report's 0.86 / 0.72: V = 1/T (not 1/(T-1)), N = 122 (C1, C2) or 127 (C3)
        T = x.size
        rep[name]["V_1_over_T"] = dsr_registered(x, n_reg, 1.0 / T)
        rep[name]["V_1_over_Tm1"] = dsr_registered(x, n_reg, 1.0 / (T - 1))
    res["reproduction"] = rep

    # ---- decomposition of the registered cross-trial variance ----------------------------------------------
    srs, Ts = [], []
    for cid, s in series.items():
        if cells.loc[cid, "interval"] == "4h":
            x = s.to_numpy()
            if x.std() > 0:
                srs.append(sr_of(x))
                Ts.append(x.size)
    # the 68 cells of line 2 are the first 68 4h cells (H1 54, H1T 6, H2 8)
    line2 = [cid for cid in cells.index if json.loads(cells.loc[cid, "spec"]).get("hyp") in ("H1", "H1T", "H2")
             and cells.loc[cid, "interval"] == "4h"]
    srl = np.array([sr_of(series[c].to_numpy()) for c in line2 if series[c].std() > 0])
    Tl = np.array([series[c].size for c in line2 if series[c].std() > 0])
    samp = float(np.mean((1 + 0.5 * srl ** 2) / (Tl - 1)))
    res["variance_decomposition"] = dict(
        n_line2_cells=int(srl.size), var_sr_cross_trial=float(np.var(srl, ddof=1)), stored=v_reg,
        mean_sampling_variance_iid=samp, true_dispersion_residual=float(np.var(srl, ddof=1) - samp),
        share_sampling=float(samp / np.var(srl, ddof=1)),
        sr_ann_quantiles=dict(zip(("min", "q25", "median", "q75", "max"), (np.quantile(srl, [0, .25, .5, .75, 1]) * math.sqrt(ANN)).tolist())),
        T_line2=int(Tl[0]), sampling_sd_ann_iid=float(math.sqrt(1 / (Tl[0] - 1)) * math.sqrt(ANN)),
        registered_sd_ann=float(math.sqrt(v_reg) * math.sqrt(ANN)),
        n_cells_negative_sr_ann_below_minus2=int((srl * math.sqrt(ANN) < -2).sum()))

    # ---- variants (a), (b) at N = 127 -------------------------------------------------------------------
    res["variant_a"] = {k: dsr_a(series[c].to_numpy(), 127) for k, c in CAND.items()}
    res["variant_b"] = {k: dsr_b(series[c].to_numpy(), 127) for k, c in CAND.items()}

    res["variant_b_lo2002_factor"] = {k: lo_factor(series[c].to_numpy()) for k, c in CAND.items()}
    res["variant_a_gaussian_denominator"] = {k: dsr_gaussian_den(series[c].to_numpy(), 127) for k, c in CAND.items()}
    # influence of the single best day on skew / kurtosis / PSR denominator
    infl = {}
    for k, c in CAND.items():
        x = series[c].to_numpy()
        j = int(np.argmax(x))
        xr = np.delete(x, j)
        infl[k] = dict(best_day_value=float(x[j]), g3=moments(x)[0], g4=moments(x)[1], g3_without_best=moments(xr)[0], g4_without_best=moments(xr)[1],
                       dsr_a_127=dsr_a(x, 127)["dsr"], dsr_a_127_without_best_day=dsr_a(xr, 127)["dsr"],
                       sr_ann_without_best_day=float(sr_of(xr) * math.sqrt(ANN)))
    res["single_day_influence"] = infl

    # ---- (c) N effective ------------------------------------------------------------------------------------
    lo, hi = COMMON
    ids = list(series)
    mat = np.vstack([series[c].reindex(range(lo, hi)).fillna(0.0).to_numpy() for c in ids])
    n_pr, n_const, lam = n_eff_pr(mat)
    n_o, onc_table = n_onc(mat)
    res["n_eff"] = dict(window_days=int(hi - lo), n_series=len(ids), n_constant_excluded=n_const,
                        participation_ratio=n_pr, onc=n_o, onc_quality_by_k=onc_table[:12],
                        top_eigenvalues=lam[:8].tolist(), share_first_eig=float(lam[0] / lam.sum()))
    # post-hoc cross-check (NOT registered before computing; declared in the audit): Monte-Carlo null of the maximum of the 127
    # standardised Sharpe estimates under the observed correlation matrix (sign-symmetric dependence is not redundancy for a max)
    sd_ = mat.std(axis=1)
    cc = np.corrcoef(mat[sd_ > 1e-15])
    w_, v_ = np.linalg.eigh(cc)
    root = v_ * np.sqrt(np.clip(w_, 0, None))
    rng = np.random.default_rng(20261202)
    mx = (rng.standard_normal((20000, root.shape[1])) @ root.T).max(axis=1)
    mc_mean = float(mx.mean())
    n_impl = next(n for n in range(1, 3000) if emax(n) >= mc_mean)
    res["mc_null_max"] = dict(mean_max=mc_mean, q95=float(np.quantile(mx, 0.95)), implied_N=n_impl, emax_127=emax(127), emax_PR=emax(round(n_pr)))
    grid = sorted({1, 5, 10, 20, 40, 60, 127, round(n_pr), n_o, n_impl})
    res["dsr_vs_N"] = {k: {int(n): dict(a=dsr_a(series[c].to_numpy(), n)["dsr"], b=dsr_b(series[c].to_numpy(), n)["dsr"],
                                          registered=dsr_registered(series[c].to_numpy(), n, v_reg)["dsr"])
                           for n in grid} for k, c in CAND.items()}
    # smallest N at which each candidate fails 0.95 under (a) and (b)
    thr = {}
    for k, c in CAND.items():
        x = series[c].to_numpy()
        for tag, f in (("a", dsr_a), ("b", dsr_b)):
            n_fail = next((n for n in range(1, 2001) if f(x, n)["dsr"] < 0.95), None)
            thr[f"{k}_{tag}"] = n_fail
    res["n_at_which_dsr_drops_below_095"] = thr

    # ---- (d) breadth cell vs the registered gate ----------------------------------------------------------
    x3 = series[CAND["C3"]].to_numpy()
    half = x3.size // 2
    best5 = np.sort(x3)[::-1][:5].sum()
    h = dsr_b(x3, 127)
    res["variant_d"] = dict(
        net_t_hac_from_csv=float(cells.loc[CAND["C3"], "net_t"]),
        dsr_registered_rule=dsr_registered(x3, 127, v_reg)["dsr"],
        net_mean_halves=[float(x3[:half].mean()), float(x3[half:].mean())],
        net_mean_without_best5=float((x3.sum() - best5) / x3.size),
        deep_through_evaluated_for_C3=False,
        note="deep-through (delta=0.5) variants exist only for the h=0 and h=2 LARGE-tier cells (registry line 12/13: 4 cells); none for the breadth cell",
        dsr_b_127=h["dsr"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1, default=float))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--derived", type=Path, required=True)
    ap.add_argument("--study-results", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    r = main(a.derived, a.study_results, a.out)
    print(json.dumps({k: r[k] for k in ("reproduction",)}, indent=1, default=float)[:3000])
