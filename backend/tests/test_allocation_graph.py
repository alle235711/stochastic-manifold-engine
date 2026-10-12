"""
Phase 2.5 / 2.8 — metric graph -> clusters (log-ratio eigengap, GATE
decision after the Phase-2 stop: >= 18/20 exact partitions), GAP_Z,
Sigma_1, Corwin-Schultz / ILLIQ, vertex values.
"""

import copy

import numpy as np
import pytest

from models.allocation.features import DISABLED, FAILED, UNAVAILABLE
from models.allocation.graph_features import (
    clipped_correlation, cs_mean, daily_covariance, gap_z, illiq_feature,
    log_ratio_k, spectral_clusters, spectral_gap, vertex_values,
)
from models.metric_graph import run_metric_graph_spectrum

LABELS = [f"X{i:02d}" for i in range(15)]


def _blocks(seed, t=252):
    rng = np.random.default_rng(seed)
    c = np.full((15, 15), 0.1)
    for b in range(3):
        c[5 * b:5 * b + 5, 5 * b:5 * b + 5] = 0.7
    np.fill_diagonal(c, 1.0)
    r = rng.multivariate_normal(np.zeros(15), c * 0.02 ** 2, size=t)
    close = 100 * np.exp(np.cumsum(r, axis=0))
    return r, close * 1.01, close * 0.99, close


@pytest.fixture(scope="module")
def block_runs():
    return [run_metric_graph_spectrum(*_blocks(s), labels=LABELS,
                                      params={"Lambda": 0.0,
                                              "n_sample_modes": 6})
            for s in range(20)]


def test_three_blocks_partition_with_log_ratio_rule(block_runs):
    truth = {frozenset(LABELS[5 * b:5 * b + 5]) for b in range(3)}
    exact = 0
    for mg in block_runs:
        res = spectral_clusters(mg, LABELS)
        labs = res["labels"]
        part = {frozenset(t for t in labs if labs[t] == c)
                for c in set(labs.values())}
        exact += int(res["k"] == 3 and part == truth)
    assert exact >= 18, exact


def test_cluster_labels_are_canonical(block_runs):
    res = spectral_clusters(block_runs[1], LABELS)
    assert res["labels"]["X00"] == "C1"
    firsts = {}
    for t in LABELS:
        firsts.setdefault(res["labels"][t], LABELS.index(t))
    assert [firsts[c] for c in sorted(firsts)] == sorted(firsts.values())
    again = spectral_clusters(block_runs[1], LABELS)
    assert again["labels"] == res["labels"]           # deterministic


def test_log_ratio_rule_is_weyl_neutral():
    assert log_ratio_k([0.0, 0.15, 0.23, 1.34, 2.81, 3.10]) == 3
    assert log_ratio_k([0.0, 1.0, 1.1, 1.2, 8.0, 8.1]) == 4
    assert log_ratio_k([0.0, 0.0, 0.0, 0.0, 0.0, 0.0]) is None


def test_non_positive_ground_state_disables_clusters(block_runs):
    mg = copy.deepcopy(block_runs[0])
    target = mg["graph"]["edges"][0]["u"]          # phi_0 < 0 on one vertex
    for e, arc in zip(mg["graph"]["edges"],
                      mg["eigenfunction_samples"][0]["arcs"]):
        if e["u"] == target:
            arc[0] = -abs(arc[0]) - 1e-3
        if e["v"] == target:
            arc[-1] = -abs(arc[-1]) - 1e-3
    res = spectral_clusters(mg, LABELS)
    assert res["labels"] is None and res["reason"] == "phi0_not_positive"
    assert spectral_clusters(None, LABELS)["labels"] is None


def test_vertex_values_are_consistent(block_runs):
    mg = block_runs[0]
    vals = vertex_values(mg)
    assert vals.shape == (6, mg["graph"]["n_vertices"])
    assert np.all(np.isfinite(vals))
    phi0 = vals[0] if vals[0].sum() > 0 else -vals[0]
    assert np.all(phi0 > 0) and np.ptp(phi0) < 1e-6    # Lambda=0: constant


def test_gap_z():
    ref = list(np.linspace(1.0, 2.0, 36))
    f = gap_z(2.5, ref)
    assert f.value == pytest.approx((2.5 - np.mean(ref))
                                    / np.std(ref, ddof=1))
    assert f.label == "high" if f.value > 2 else f.label == "normal"
    assert gap_z(1.5, ref, enabled=False).status == DISABLED
    assert gap_z(None, ref).status == FAILED
    assert gap_z(1.5, ref[:35]).status == UNAVAILABLE
    assert gap_z(1.5, list(np.linspace(0, 1, 50))).value == pytest.approx(
        (1.5 - np.mean(np.linspace(0, 1, 50)[-36:]))
        / np.std(np.linspace(0, 1, 50)[-36:], ddof=1))


def test_spectral_gap_of_service_defaults():
    r, h, lo, c = _blocks(3)
    mg = run_metric_graph_spectrum(r, h, lo, c, labels=LABELS)
    lam = mg["spectrum"]["extrapolated"]
    assert spectral_gap(mg) == pytest.approx(lam[1] - lam[0])
    assert spectral_gap({"status": "degraded"}) is None


def test_daily_covariance_and_clipped_correlation():
    r, _h, _l, _c = _blocks(4)
    corr = clipped_correlation(r, LABELS)
    assert np.allclose(np.diag(corr), 1.0)
    assert np.min(np.linalg.eigvalsh(corr)) > -1e-10
    sig = np.linspace(0.01, 0.03, 15)
    cov = daily_covariance(sig, corr)
    assert np.allclose(np.sqrt(np.diag(cov)), sig)
    assert cov[0, 1] == pytest.approx(sig[0] * sig[1] * corr[0, 1])


def test_corwin_schultz_and_illiq():
    rng = np.random.default_rng(1)
    close = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal(60)))
    high, low = close * 1.004, close * 0.996
    cs = cs_mean(high, low, close, 21)
    assert cs is not None and cs >= 0
    f = illiq_feature(cs)
    assert f.unit == "bps" and f.value >= 5.0
    assert illiq_feature(0.0).value == pytest.approx(5.0)
    assert illiq_feature(0.0).label == "low"
    assert illiq_feature(0.002).label == "mid"            # 20 bps
    assert illiq_feature(0.003).label == "mid"            # 30 bps
    assert illiq_feature(0.0031).label == "high"
    assert illiq_feature(None).status == UNAVAILABLE
