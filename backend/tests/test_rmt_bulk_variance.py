"""
Regression test for the extraction of the Marchenko–Pastur bulk-variance σ²
estimate out of models.quantum_graph_spectrum into models.rmt. The shared helper
must reproduce the original inline formula bit for bit, and
run_quantum_graph_spectrum's `bulk_variance` output must be unchanged.
"""

import numpy as np
import pandas as pd

import models.quantum_graph_spectrum as qgs
from models.rmt import estimate_bulk_variance


def _original_inline(evals_desc: np.ndarray) -> float:
    """The formula exactly as it was inline in quantum_graph_spectrum.py."""
    n = evals_desc.size
    skip = max(1, int(round(n * 0.08)))
    bulk_evals = evals_desc[skip:]
    sigma2 = float(np.mean(bulk_evals)) if len(bulk_evals) else 1.0
    return max(sigma2, 0.05)


def test_helper_matches_original_formula_on_synthetic_eigenvalues():
    rng = np.random.default_rng(0)
    for n in (5, 8, 20, 30, 64):
        ev = np.sort(rng.uniform(0.01, 6.0, n))[::-1]      # descending
        assert estimate_bulk_variance(ev) == _original_inline(ev)
        # order-independence: shuffled input gives the same value
        shuffled = ev.copy()
        rng.shuffle(shuffled)
        assert estimate_bulk_variance(shuffled) == _original_inline(ev)


def test_floor_applied_when_bulk_is_tiny():
    ev = np.array([10.0, 1e-6, 1e-6, 1e-6, 1e-6])
    assert estimate_bulk_variance(ev) == 0.05                # floored


def test_run_quantum_graph_spectrum_bulk_variance_unchanged(monkeypatch):
    rng = np.random.default_rng(42)
    n_assets, t_obs = 25, 200
    labels = ["SPY"] + [f"P{i}" for i in range(n_assets - 1)]
    # factor + idiosyncratic log-price paths
    factor = rng.normal(0, 0.01, t_obs)
    rets = 0.6 * factor[:, None] + rng.normal(0, 0.01, (t_obs, n_assets))
    closes = pd.DataFrame(100.0 * np.exp(np.cumsum(rets, axis=0)),
                          columns=labels,
                          index=pd.date_range("2023-01-01", periods=t_obs, freq="B"))

    def fake_resolve(sym, large=True, n_assets=30):
        return labels, None

    def fake_fetch(universe, lookback_days=180, buffer_days=60, min_rows=60, as_of_date=None):
        return closes, labels, t_obs

    monkeypatch.setattr(qgs, "resolve_peers_safe", fake_resolve)
    monkeypatch.setattr(qgs, "fetch_aligned_closes", fake_fetch)
    monkeypatch.setattr(qgs, "anchor_in_labels", lambda sym, labs: True)

    out = qgs.run_quantum_graph_spectrum("SPY", n_assets=n_assets)

    # independent recomputation with the ORIGINAL inline formula
    x = qgs.log_returns(closes[labels]).to_numpy(dtype=np.float64)
    corr = np.corrcoef(x.T)
    evals = np.sort(np.linalg.eigvalsh(corr))[::-1]
    expected = round(_original_inline(evals), 4)

    assert out["bulk_variance"] == expected
