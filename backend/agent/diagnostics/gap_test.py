"""
gap_test.py — Phase 0.3 PRE-REGISTERED test: metric-graph spectral gap vs
market integration.
================================================================================
    cd backend && ../venv/bin/python -m agent.diagnostics.gap_test

Criteria fixed before looking at the data (do not change):
  * universe: the 14 long-history basket symbols (no PLTR, SOFI), maximal
    common period; samples every 21 sessions, anchored at the last session
    and stepping back while a full 252-return window exists;
  * per sample: metric graph with the service defaults on the 252 returns
    ending at the sample date -> gap = E_1 - E_0; rho_bar = mean off-diagonal
    raw (unclipped) sample correlation of the same window;
  * statistic: Spearman rho_s(gap, rho_bar); 95% CI by moving-block
    bootstrap (block 12 samples = 252/21, 5000 replicas, seed 20260928);
  * decision: ENABLE GAP_Z if rho_s >= 0.3 and CI_low > 0; ESCALATE if
    rho_s <= -0.3 and CI_high < 0 (no automatic sign flip); else DISABLE.
Secondary (descriptive only): same analysis on the 16 symbols over their
common period; rho_bar on the last 63 sessions of each window. Plus edge
diagnostics (lengths, |rho| > 0.95 pairs, their weight in the low modes).
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List

import numpy as np
from scipy.stats import spearmanr

from agent.diagnostics._data import (
    AS_OF, DOCS_DIR, LONG_HISTORY, aligned, first_common_date, load_history,
    log_returns,
)
from models.metric_graph import run_metric_graph_spectrum
from services.screener.basket import DEFAULT_BASKET

WINDOW = 252
STEP = 21
BLOCK = 12
N_BOOT = 5000
SEED = 20260928
DUP_CORR = 0.95


def moving_block_bootstrap(x: np.ndarray, y: np.ndarray, block: int,
                           n_boot: int, seed: int) -> np.ndarray:
    """Spearman rho on n_boot moving-block resamples of the pairs (x, y)."""
    rng = np.random.default_rng(seed)
    n = x.size
    n_blocks = int(np.ceil(n / block))
    starts_max = n - block + 1
    out = np.empty(n_boot)
    for b in range(n_boot):
        starts = rng.integers(0, starts_max, size=n_blocks)
        idx = (starts[:, None] + np.arange(block)[None, :]).ravel()[:n]
        out[b] = spearmanr(x[idx], y[idx]).statistic
    return out


def decide(rho: float, lo: float, hi: float) -> str:
    if rho >= 0.3 and lo > 0:
        return "ENABLE"
    if rho <= -0.3 and hi < 0:
        return "ESCALATE"
    return "DISABLE"


def sample_panel(symbols: List[str], frames) -> List[Dict[str, Any]]:
    start = first_common_date(frames, symbols)
    pan = aligned(frames, symbols, start=str(start.date()))
    rets = log_returns(pan["Close"])
    n = len(rets)
    ends = list(range(n - 1, WINDOW - 2, -STEP))[::-1]
    samples = []
    for e in ends:
        win = rets.iloc[e - WINDOW + 1:e + 1]
        idx = win.index
        out = run_metric_graph_spectrum(
            win.to_numpy(), pan["High"].loc[idx].to_numpy(),
            pan["Low"].loc[idx].to_numpy(), pan["Close"].loc[idx].to_numpy(),
            labels=list(win.columns))
        if out.get("status") != "ok":
            samples.append({"date": str(idx[-1].date()), "status": "fail"})
            continue
        lam = out["spectrum"]["extrapolated"]
        c = np.corrcoef(win.to_numpy().T)
        c63 = np.corrcoef(win.to_numpy()[-63:].T)
        iu = np.triu_indices(c.shape[0], 1)
        dups = [f"{win.columns[i]}/{win.columns[j]}"
                for i, j in zip(*iu) if abs(c[i, j]) > DUP_CORR]
        vlabels = out["graph"]["vertex_labels"]
        dup_members = {s for d in dups for s in d.split("/")}
        low_mass = []
        for mode in out["modes"][:3]:
            mass = np.asarray(mode["mass_by_vertex"], dtype=float)
            share = sum(mass[k] for k, lab in enumerate(vlabels)
                        if set(lab.split("+")) & dup_members)
            low_mass.append(float(share / mass.sum()) if mass.sum() else 0.0)
        samples.append({
            "date": str(idx[-1].date()), "status": "ok",
            "E0": lam[0], "E1": lam[1], "gap": lam[1] - lam[0],
            "rho_bar": float(c[iu].mean()),
            "rho_bar_63": float(c63[iu].mean()),
            "edge_lengths": [e_["length"] for e_ in out["graph"]["edges"]],
            "dup_pairs": dups,
            "dup_mass_share_modes_0_2": low_mass,
            "contracted_pairs": out["graph"]["contracted_pairs"],
        })
    return samples


def analyse(samples: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
    ok = [s for s in samples if s["status"] == "ok"]
    gap = np.array([s["gap"] for s in ok])
    rb = np.array([s[key] for s in ok])
    rho = float(spearmanr(gap, rb).statistic)
    boot = moving_block_bootstrap(gap, rb, BLOCK, N_BOOT, SEED)
    lo, hi = (float(v) for v in np.percentile(boot, [2.5, 97.5]))
    return {"n_samples": len(ok), "n_failed": len(samples) - len(ok),
            "first": ok[0]["date"], "last": ok[-1]["date"],
            "rho_s": rho, "ci95": [lo, hi], "decision": decide(rho, lo, hi)}


def edge_summary(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    ok = [s for s in samples if s["status"] == "ok"]
    lengths = np.concatenate([s["edge_lengths"] for s in ok])
    pairs = Counter(p for s in ok for p in s["dup_pairs"])
    shares = np.array([s["dup_mass_share_modes_0_2"] for s in ok
                       if s["dup_pairs"]])
    return {
        "edge_length_quantiles": dict(zip(
            ["min", "p05", "p25", "p50", "p75", "p95", "max"],
            [float(v) for v in np.percentile(
                lengths, [0, 5, 25, 50, 75, 95, 100])])),
        "dup_pairs_frequency": {k: f"{v}/{len(ok)}"
                                for k, v in pairs.most_common()},
        "dup_mass_share_modes_0_2_median": (
            np.median(shares, axis=0).tolist() if shares.size else None),
        "dup_vertices_fraction_of_vertices": (
            2.0 / len(ok[0]["edge_lengths"]) if ok else None),
        "any_contraction": any(s["contracted_pairs"] for s in ok),
    }


def main() -> None:
    frames = load_history(DEFAULT_BASKET)
    prim = sample_panel(LONG_HISTORY, frames)
    sec16 = sample_panel(list(DEFAULT_BASKET), frames)
    result = {
        "pre_registration": {
            "universe": LONG_HISTORY, "window": WINDOW, "step": STEP,
            "block": BLOCK, "n_boot": N_BOOT, "seed": SEED,
            "metric_graph_params": "service defaults", "as_of": AS_OF,
            "rule": "ENABLE if rho>=0.3 & lo>0; ESCALATE if rho<=-0.3 & "
                    "hi<0; else DISABLE"},
        "primary": analyse(prim, "rho_bar"),
        "secondary_16_symbols": analyse(sec16, "rho_bar"),
        "secondary_rho_bar_63": analyse(prim, "rho_bar_63"),
        "edges_primary": edge_summary(prim),
        "edges_16": edge_summary(sec16),
        "samples_primary": [{k: s.get(k) for k in (
            "date", "gap", "E0", "E1", "rho_bar", "rho_bar_63")}
            for s in prim],
    }
    (DOCS_DIR / "gap_test.json").write_text(json.dumps(result, indent=1))
    print(json.dumps({k: result[k] for k in (
        "primary", "secondary_16_symbols", "secondary_rho_bar_63",
        "edges_primary", "edges_16")}, indent=1))


if __name__ == "__main__":
    main()
