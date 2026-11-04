r"""
Service, route, adapter and isolation tests for nogp.v1 (tests 28-32).
================================================================================
* 28 — intraday snapshot (approved model, NOTES §2.2): heterogeneous
  per-asset overnight shares $\omega_i$, reference = previous close; the
  $\chi^2_N$ p-values of the partial-return Mahalanobis distance are
  uniform when $\hat\omega_i$ and $V_k$ are estimated on past sessions
  only; at $k=K$, $D_K=I$ exactly and $d^2$ is the daily Mahalanobis
  distance.
* 29 — the LLM payload is anonymous (``A[0-9]{3}``, fullmatch), finite
  (strict JSON) and carries no ticker, date or price; ``Feature`` contract.
* 30 — the route is degraded (no download): without a checkpoint when the
  ML extra is installed, with the documented ML reason when it is not. In a
  subprocess without torch / gpytorch (the real environment when the extra
  is absent, an import hook that blocks them when it is installed)
  ``import server`` works and the route is degraded with that reason.
* 31 — nothing under ``backend/agent`` references the package, and the
  agent modules load neither torch nor ``models.neural_operator_gp``.
* 32 — the frozen files of the Elfo v2 epoch are identical to
  ``origin/claude/elfo-dss-v2``.

Plus the service and CLI round trip (train -> one-shot evaluate ->
analyze -> route) on a small synthetic panel.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from scipy.stats import chi2, kstest

import routes.neural_operator_gp as nogp_route
import services.neural_operator_gp_service as svc_mod
from models.allocation.features import (NOT_IDENTIFIABLE, NOT_SIGNIFICANT,
                                        OK, UNAVAILABLE)
from models.neural_operator_gp.features import (ANON_ID_RE,
                                                NOGP_ASSET_SCHEMA,
                                                NOGP_FEATURE_TAG,
                                                NOGP_GLOBAL_SCHEMA,
                                                check_calibration_window,
                                                eod_feature_vector,
                                                eod_reference,
                                                intraday_profile,
                                                intraday_snapshot,
                                                overnight_share)
from models.neural_operator_gp.types import (ML_MISSING_REASON, NOGPError,
                                             NOGPInputError, NOGPParamError)

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
# Frozen files of the Elfo v2 epoch: they must never change. The protocol v4
# amendment (docs/agent_v2/PROTOCOL_V4_DESIGN.md) changed agent_config_v2.json
# (protocol.file and the hardening block, nothing else: checked by
# tests/test_agent_v2_protocol_v4.py through the v3 epoch hash) and added
# elfo_protocol_v4.json; the v3 protocol file stays byte-identical.
FROZEN_V2 = ("backend/agent/protocol/elfo_protocol_v3.json",
             "backend/agent/prompts/elfo_global_v2.md",
             "backend/agent/prompts/elfo_assets_v2.md",
             "backend/models/allocation", "backend/models/pulse")


# ----------------------------------------------------- intraday model 28 --

def ring_adjacency(n):
    A = np.zeros((n, n))
    idx = np.arange(n)
    A[idx, (idx + 1) % n] = 1.0
    A[(idx + 1) % n, idx] = 1.0
    return A


def block_model(n_blocks=3, size=4, rho=0.5, omegas=(0.05, 0.15, 0.35)):
    """Block-diagonal correlation, one overnight share per block.

    Within a block every asset has the same $\\omega$, so the overnight and
    intraday pieces have proportional variances and the partial return
    $r_{t,k}$ has exactly the close-to-close correlation: the model
    $\\mathrm{Var}(r_{t,k})=D_k^{1/2}\\Sigma D_k^{1/2}$ holds while
    $\\omega_i$ is heterogeneous across assets.
    """
    N = n_blocks * size
    R = np.zeros((N, N))
    for b in range(n_blocks):
        sl = slice(b * size, (b + 1) * size)
        R[sl, sl] = rho
    np.fill_diagonal(R, 1.0)
    omega = np.repeat(np.asarray(omegas, dtype=float), size)
    sigma = np.linspace(0.01, 0.03, N)
    return R, omega, sigma


def simulate_sessions(R, omega, sigma, w_bars, n_sessions, rng):
    """Overnight gap + K open-anchored bars per session (closed-form)."""
    N = R.shape[0]
    K = len(w_bars)
    Lr = np.linalg.cholesky(R)
    z_ov = rng.standard_normal((n_sessions, N)) @ Lr.T
    z_b = rng.standard_normal((n_sessions, K, N)) @ Lr.T
    ov = z_ov * sigma * np.sqrt(omega)
    inc = z_b * (sigma * np.sqrt(1.0 - omega))[None, None, :] \
        * np.sqrt(np.asarray(w_bars))[None, :, None]
    prev_close = 100.0 * np.exp(rng.normal(0, 0.1, (n_sessions, N)))
    session_open = prev_close * np.exp(ov)
    bars = session_open[:, None, :] * np.exp(np.cumsum(inc, axis=1))
    return prev_close, session_open, np.swapaxes(bars, 1, 2)   # (D, N, K)


def reference_for(R, sigma, psi=0.3, tickers=None):
    N = R.shape[0]
    K = R - psi * np.eye(N)
    tickers = tickers or [f"T{i:02d}" for i in range(N)]
    return eod_reference(K, np.full(N, psi), sigma, ring_adjacency(N),
                         np.linspace(-1, 1, N), tickers)


W_BARS = np.array([0.24, 0.14, 0.11, 0.10, 0.11, 0.13, 0.17])  # U-shape


def test_28_intraday_pvalues_uniform_with_heterogeneous_omega():
    rng = np.random.default_rng(20261008)
    R, omega, sigma = block_model()
    N, Kb = R.shape[0], W_BARS.size
    ref = reference_for(R, sigma)
    assert np.allclose(ref.Sigma_raw, R * np.outer(sigma, sigma),
                       rtol=0, atol=1e-15)
    # calibration on past sessions only
    cal_dates = [f"2026-0{1 + d // 200}-{1 + d % 28:02d}" for d in range(600)]
    check_calibration_window(cal_dates, "2026-10-08")
    with pytest.raises(NOGPInputError):
        check_calibration_window(cal_dates + ["2026-10-08"], "2026-10-08")
    pc, so, bars = simulate_sessions(R, omega, sigma, W_BARS, 600, rng)
    s1 = np.broadcast_to(sigma, (600, N))
    om_hat = overnight_share(pc, so, bars, s1)
    V_hat = intraday_profile(bars, so, s1)
    V_true = np.cumsum(W_BARS)
    by_block = [round(float(om_hat[4 * b:4 * b + 4].mean()), 4)
                for b in range(3)]
    print(f"\n[test 28] omega_hat by block = {by_block} (true 0.05/0.15/"
          f"0.35); V_hat = {np.round(V_hat, 4).tolist()}")
    assert V_hat[-1] == 1.0
    assert np.max(np.abs(V_hat - V_true)) < 0.02
    assert np.max(np.abs(om_hat - omega)) < 0.04
    # fresh sessions: p-values at partial bars and at the close, with the
    # true (omega, V) — the model claim — and with the past-session
    # estimates plugged in
    pc2, so2, bars2 = simulate_sessions(R, omega, sigma, W_BARS, 3000, rng)
    ks, ks_oracle = {}, {}
    for k in (0, 2, Kb - 1):
        p = np.array([intraday_snapshot(ref, bars2[d, :, k], pc2[d],
                                        float(V_hat[k]), om_hat, k).p_value
                      for d in range(3000)])
        ks[k] = kstest(p, "uniform").pvalue
        p = np.array([intraday_snapshot(ref, bars2[d, :, k], pc2[d],
                                        float(V_true[k]), omega, k).p_value
                      for d in range(3000)])
        ks_oracle[k] = kstest(p, "uniform").pvalue
    # power check: ignoring the overnight share (omega = 0) is rejected
    p0 = np.array([intraday_snapshot(ref, bars2[d, :, 0], pc2[d],
                                     float(V_hat[0]), np.zeros(N)).p_value
                   for d in range(3000)])
    ks_wrong = kstest(p0, "uniform").pvalue
    print(f"[test 28] KS p plug-in {ks}; oracle {ks_oracle}; omega=0 "
          f"control KS p = {ks_wrong:.2e}")
    assert all(v > 0.01 for v in ks_oracle.values())
    assert all(v > 0.01 for v in ks.values())
    assert ks_wrong < 1e-6


def test_28_bar_K_is_daily_mahalanobis():
    rng = np.random.default_rng(7)
    R, omega, sigma = block_model()
    ref = reference_for(R, sigma)
    pc, so, bars = simulate_sessions(R, omega, sigma, W_BARS, 50, rng)
    Sig = ref.Sigma_raw
    for d in range(50):
        snap = intraday_snapshot(ref, bars[d, :, -1], pc[d], 1.0, omega)
        assert np.array_equal(snap.D, np.ones(R.shape[0]))
        r = np.log(bars[d, :, -1] / pc[d])
        d2 = float(r @ np.linalg.solve(Sig, r))
        assert snap.d2 == pytest.approx(d2, rel=1e-12, abs=0)
        assert snap.p_value == pytest.approx(chi2.sf(d2, R.shape[0]),
                                             rel=1e-10, abs=0)
    with pytest.raises(NOGPInputError):
        intraday_snapshot(ref, bars[0, :, 0], pc[0], 0.0, omega)
    with pytest.raises(NOGPInputError):
        intraday_snapshot(ref, bars[0, :, 0], pc[0], 0.5, omega + 1.0)


# ------------------------------------------------------- LLM payload 29 --

def big_reference(N=45, granger=True):
    rng = np.random.default_rng(29)
    B = rng.normal(size=(N, 3))
    C = B @ B.T / 3 + np.eye(N)
    d = np.sqrt(np.diag(C))
    Rm = C / np.outer(d, d)
    psi = np.full(N, 0.2)
    rej = None
    if granger:
        rej = rng.random((N, N)) < 0.05
        np.fill_diagonal(rej, False)
    tickers = [f"TK{i}X" for i in range(N)]
    A = ring_adjacency(N) + 0.1 * (rng.random((N, N)) < 0.1)
    A = 0.5 * (A + A.T)
    np.fill_diagonal(A, 0.0)
    return eod_reference(Rm - np.diag(psi), psi, rng.uniform(0.01, 0.03, N),
                         A, rng.normal(size=N), tickers, rej)


def test_29_llm_payload_is_anonymous_and_finite():
    ref = big_reference()
    fv = eod_feature_vector(ref)
    ids = {t: f"A{i:03d}" for i, t in enumerate(ref.tickers)}
    chunks = fv.llm_payload_chunks(ids, size=20)
    assert [len(c["assets"]) for c in chunks] == [20, 20, 5]
    for c in chunks:
        text = json.dumps(c, allow_nan=False)            # strict JSON
        for t in ref.tickers:
            assert t not in text
        assert set(c) == {"schema", "family", "global", "assets"}
        assert c["schema"] == "nogp.v1"
        assert tuple(c["global"]) == NOGP_GLOBAL_SCHEMA
        for a in c["assets"]:
            assert ANON_ID_RE.fullmatch(a["id"])
            assert set(a) == {"id", *NOGP_ASSET_SCHEMA}
            for n in NOGP_ASSET_SCHEMA:
                v = a[n]
                assert v is None or (0.0 <= v <= 1.0)
        for n, v in c["global"].items():
            assert v is None or np.isfinite(v)
    for bad in ("AAPL", "A01", "A0001", "a001", "A00١",
                "Ａ001", "A001\n"):
        with pytest.raises(NOGPParamError):
            fv.to_llm_payload({**ids, ref.tickers[0]: bad})
    with pytest.raises(NOGPParamError):
        fv.to_llm_payload({**ids, ref.tickers[1]: ids[ref.tickers[0]]})
    # Feature contract: None iff status is not ok; one non-directional tag
    feats = fv.to_features()
    assert [f.name for f in feats] == list(NOGP_GLOBAL_SCHEMA)
    for f in feats:
        assert f.tag == NOGP_FEATURE_TAG
        assert (f.value is None) == (f.status != OK)
        assert f.name not in ("S_H", "S_C")
    assert fv.status("nogp_intraday_mahalanobis_p") == UNAVAILABLE
    af = fv.asset_features(ref.tickers[3])
    assert [f.name for f in af] == list(NOGP_ASSET_SCHEMA)
    # deterministic content hash, sensitive to values
    assert fv.content_hash() == eod_feature_vector(ref).content_hash()
    R, omega, sigma = block_model()
    small = reference_for(R, sigma)
    rng = np.random.default_rng(3)
    pc, so, bars = simulate_sessions(R, omega, sigma, W_BARS, 2, rng)
    snap = intraday_snapshot(small, bars[0, :, 2], pc[0], 0.5, omega)
    v_eod = eod_feature_vector(small)
    assert snap.feature_vector.content_hash() != v_eod.content_hash()
    assert snap.feature_vector.status("nogp_intraday_mahalanobis_p") == OK
    json.dumps(snap.feature_vector.to_dict(), allow_nan=False)


def test_29_granger_status_is_explicit():
    no_eval = eod_feature_vector(big_reference(granger=False))
    st = {f.name: f.status for f in no_eval.asset_features("TK0X")}
    assert st["nogp_granger_out_share_i"] == UNAVAILABLE
    ref = big_reference(granger=True)
    ref_none = eod_reference(ref.K, ref.psi, ref.sigma, ring_adjacency(45),
                             np.ones(45), ref.tickers,
                             np.zeros((45, 45), dtype=bool))
    st = {f.name: f.status
          for f in eod_feature_vector(ref_none).asset_features("TK0X")}
    assert st["nogp_granger_out_share_i"] == NOT_SIGNIFICANT
    fv = eod_feature_vector(ref)
    shares = fv.asset_matrix()[:, 3]
    assert shares.sum() == pytest.approx(1.0, abs=1e-12)
    st = {f.name: f.status for f in fv.to_features()}
    assert [st[n] for n in NOGP_GLOBAL_SCHEMA[:4]] == [OK] * 4
    assert st["nogp_intraday_mahalanobis_p"] == UNAVAILABLE
    assert st["nogp_intraday_low_freq_share"] == UNAVAILABLE
    zero = eod_feature_vector(eod_reference(        # zero signal: 0/0
        ref.K, ref.psi, ref.sigma, ring_adjacency(45), np.zeros(45),
        ref.tickers))
    assert zero.get("nogp_low_freq_share") is None
    assert zero.status("nogp_low_freq_share") == NOT_IDENTIFIABLE


# ---------------------------------------------------------------- route 30 --

class CountingFetch:
    def __init__(self, frame):
        self.frame = frame
        self.n = 0

    def __call__(self, sym, lookback_days, as_of_date=None):
        self.n += 1
        if sym not in self.frame.columns:
            raise ValueError(f"no data for {sym}")
        s = self.frame[sym]
        if as_of_date is not None:
            s = s.loc[:pd.Timestamp(as_of_date)]
        return s.iloc[-lookback_days:]


def synthetic_frame(T=700, N=8, seed=30):
    r = np.random.default_rng(seed)
    f = r.standard_normal((T, 2)) * 0.01
    B = r.uniform(0.3, 1.0, (2, N))
    ret = f @ B + 0.008 * r.standard_normal((T, N))
    cols = [f"S{i}" for i in range(N)]
    return pd.DataFrame(100 * np.exp(np.cumsum(ret, axis=0)), columns=cols,
                        index=pd.bdate_range("2023-01-02", periods=T))


def route_client(monkeypatch, service):
    monkeypatch.setattr(nogp_route, "_SERVICE", service)
    nogp_route._RESULT_CACHE.clear()
    nogp_route._DATA_CACHE.clear()
    app = FastAPI()
    app.include_router(nogp_route.router, prefix="/api")
    return TestClient(app)


def test_30_route_degraded_without_checkpoint(monkeypatch, tmp_path):
    frame = synthetic_frame()
    fetch = CountingFetch(frame)
    client = route_client(monkeypatch, svc_mod.NeuralOperatorGPService(
        fetcher=fetch, root=tmp_path))
    syms = ",".join(frame.columns)
    r = client.get(f"/api/neural-operator-gp/analysis?symbols={syms}")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["module"] == "neural_operator_gp"
    assert body["ticker"] == "SPY"
    res = body["result"]
    assert res["status"] == "degraded"
    if svc_mod.ml_available():
        assert "no trained checkpoint" in res["reason"]
        assert svc_mod.cli_hint(list(frame.columns)) in res["reason"]
    else:                                   # the ML extra is not installed
        assert res["reason"] == ML_MISSING_REASON
    assert res["features"] is None and res["caveats"]
    assert fetch.n == 0                                 # nothing downloaded
    assert client.get("/api/neural-operator-gp/analysis?symbols=A,B,C"
                      ).status_code == 422
    assert client.get("/api/neural-operator-gp/analysis?symbols="
                      "S0,S1,S2,S3,S$").status_code == 422
    assert client.get("/api/neural-operator-gp/analysis?lookback_days=10"
                      ).status_code == 422


BLOCK_TORCH = r"""
import importlib.abc, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split('.')[0] in ('torch', 'gpytorch', 'linear_operator'):
            raise ModuleNotFoundError('blocked ' + name)
        return None
sys.meta_path.insert(0, Block())
"""

NO_TORCH = r"""
import json, sys
import server
import models.neural_operator_gp as pkg
import models.neural_operator_gp.features
import services.neural_operator_gp_service as svc
from fastapi.testclient import TestClient
r = TestClient(server.app).get('/api/neural-operator-gp/analysis')
try:
    pkg.HybridGraphLaplacian
    lazy = 'loaded'
except ImportError as exc:
    lazy = type(exc).__name__ + ': ' + str(exc)
print('RESULT ' + json.dumps({
    'code': r.status_code, 'body': r.json(), 'ml': svc.ml_available(),
    'pkg_ml': pkg.ml_available(), 'lazy': lazy,
    'torch_loaded': sorted(m for m in sys.modules
                           if m.split('.')[0] in ('torch', 'gpytorch'))}))
"""


def run_python(code, timeout=300):
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=timeout)
    assert out.returncode == 0, out.stderr[-4000:]
    line = [ln for ln in out.stdout.splitlines() if ln.startswith("RESULT ")]
    assert line, out.stdout[-2000:] + out.stderr[-2000:]
    return json.loads(line[-1][len("RESULT "):])


def test_30_app_starts_and_route_degrades_without_torch():
    """``import server`` and the route in a process where torch is absent.

    Without the ML extra the subprocess runs as is: torch is really absent.
    With the extra installed, the import hook makes ``import torch`` / ``import gpytorch`` raise
    ModuleNotFoundError and leaves no ``torch`` key in ``sys.modules`` —
    the state of an installation without the ML extra. The literal
    ``sys.modules['torch'] = None`` of the spec cannot be used: with it
    scipy's array-API helpers fail on ``from scipy.stats import chi2``
    (scipy evaluates distributions at import time and reads
    ``sys.modules['torch'].Tensor``), so no module of the backend that
    imports scipy.stats can be loaded, with or without nogp (NOTES §8).
    """
    code = NO_TORCH if not svc_mod.ml_available() else BLOCK_TORCH + NO_TORCH
    res = run_python(code)
    assert res["code"] == 200
    assert res["body"]["module"] == "neural_operator_gp"
    assert res["body"]["result"]["status"] == "degraded"
    assert res["body"]["result"]["reason"] == ML_MISSING_REASON
    assert ML_MISSING_REASON == ("torch/gpytorch not installed "
                                 "(backend/requirements-ml.txt)")
    assert res["ml"] is False and res["pkg_ml"] is False
    assert res["lazy"].startswith("NOGPDependencyError")
    assert ML_MISSING_REASON in res["lazy"]
    assert res["torch_loaded"] == []


# ------------------------------------------------------------ isolation 31 --

AGENT_IMPORTS = r"""
import importlib, json, sys
mods = ['agent.daemon', 'agent.cycle', 'agent.cycle_v2', 'agent.pulse',
        'agent.governor', 'agent.compute.engine', 'agent.epoch_v2',
        'agent.replay_v2', 'agent.report_v2', 'routes.agent',
        'services.elfo_context', 'models.allocation.features',
        'models.pulse.profile']
for m in mods:
    importlib.import_module(m)
print('RESULT ' + json.dumps({
    'torch': sorted(m for m in sys.modules
                    if m.split('.')[0] in ('torch', 'gpytorch')),
    'nogp': sorted(m for m in sys.modules if 'neural_operator_gp' in m)}))
"""


def test_31_agent_is_isolated_from_nogp():
    hits = []
    for path in (BACKEND / "agent").rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            text = path.read_bytes().decode("utf-8", errors="ignore")
            if "neural_operator_gp" in text or "nogp" in text.lower():
                hits.append(str(path.relative_to(REPO)))
    assert hits == []
    res = run_python(AGENT_IMPORTS)
    assert res == {"torch": [], "nogp": []}


# ---------------------------------------------------- forbidden paths 32 --

def git(*args):
    out = subprocess.run(["git", *args], cwd=REPO, capture_output=True,
                         text=True, timeout=60)
    return out


def test_32_frozen_elfo_v2_files_are_unchanged():
    """Repository invariant, not a scope check of one branch: only the files
    frozen by the Elfo v2 epoch are compared with origin/claude/elfo-dss-v2
    (working tree included); every other path may change."""
    base_ref = git("rev-parse", "--verify", "-q", "origin/claude/elfo-dss-v2")
    base = "origin/claude/elfo-dss-v2" if base_ref.returncode == 0 \
        else "4a7403a"                      # shallow clone without the ref
    assert git("cat-file", "-e", base + "^{commit}").returncode == 0
    diff = git("diff", "--name-only", base, "--", *FROZEN_V2)
    assert diff.returncode == 0, diff.stderr
    untracked = git("ls-files", "--others", "--exclude-standard", "--",
                    *FROZEN_V2)
    assert untracked.returncode == 0, untracked.stderr
    assert diff.stdout.strip() == ""
    assert untracked.stdout.strip() == ""


# ----------------------------------------------- service and CLI round trip --

TINY = dict(window=5, graph_window=40, ewma_burn_in=10, logvol_window=40,
            latent_dim=3, channels=8, n_layers=2, cheb_order=3, embed_dim=4,
            embed_hidden=8, lift_hidden=8, kernel_hidden=8, psi_hidden=8,
            n_seeds=2, batch_dates=16, granger_lags=2, baseline_window=60,
            max_epochs=3)
TRAIN_LOOKBACK = 420


def write_protocol(path, svc, syms, as_of, **extra):
    body = {"protocol": "test", "params_hash": svc.params.params_hash(),
            "data": {"as_of": as_of, "lookback_trading_days": TRAIN_LOOKBACK,
                     "symbols_sha256": svc_mod.symbols_sha256(syms)}}
    body.update(extra)
    path.write_text(json.dumps(body) + "\n")
    return path


def train_tiny(root, seed=31, params=None):
    frame = synthetic_frame(T=700, N=8, seed=seed)
    fetch = CountingFetch(frame)
    svc = svc_mod.NeuralOperatorGPService(fetcher=fetch, root=root,
                                          params=params or TINY)
    syms = list(frame.columns)
    as_of = str(frame.index[-21].date())      # the last 20 days stay unseen
    out = svc.train(syms, as_of, lookback_days=TRAIN_LOOKBACK)
    return {"svc": svc, "syms": syms, "frame": frame, "fetch": fetch,
            "train": out, "as_of": as_of, "root": root}


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    pytest.importorskip("torch")                      # guard only
    pytest.importorskip("gpytorch")
    return train_tiny(tmp_path_factory.mktemp("nogp_ck"))


@pytest.fixture(scope="module")
def evaluated(trained):
    """The one-shot evaluation of the shared checkpoint, run once."""
    proto = write_protocol(trained["root"] / "protocol.json",
                           trained["svc"], trained["syms"], trained["as_of"])
    rep = trained["svc"].evaluate(trained["syms"], protocol_path=proto)
    return {**trained, "report": rep, "proto": proto}


def test_service_train_writes_checkpoint(trained):
    out = trained["train"]
    svc = trained["svc"]
    assert out["status"] == "ok"
    ck = Path(out["checkpoint"])
    assert ck == svc.checkpoint_dir(trained["syms"], svc.params)
    names = {p.name for p in ck.iterdir()}
    for s in out["seeds"]:
        assert {f"seed_{s}.pt", f"linear_seed_{s}.pt",
                f"rbf_seed_{s}.pt"} <= names
    assert {"params.json", "graph.npz", "panel.npz", "data_sha256"} <= names
    assert out["requested_symbols"] == sorted(trained["syms"])
    assert 0 < out["params_per_observation"]
    assert out["params"]["max_epochs"] == 3
    panel = svc.load_panel(ck)
    assert svc_mod.panel_sha256(panel) == out["data_sha256"]
    assert panel.index[-1] == pd.Timestamp(trained["as_of"])
    assert len(panel) == TRAIN_LOOKBACK
    assert out["split"]["embargo"] == 5
    # the static graph uses rows strictly before the first training sample
    gw = out["graph"]["window"]
    assert gw[1] < out["split_dates"]["train"][0]


def test_max_epochs_override_is_part_of_the_params(tmp_path):
    pytest.importorskip("torch")                      # guard only
    frame = synthetic_frame(T=300, N=8, seed=36)
    svc = svc_mod.NeuralOperatorGPService(fetcher=CountingFetch(frame),
                                          root=tmp_path, params=TINY)
    syms = list(frame.columns)
    out = svc.train(syms, None, lookback_days=300, max_epochs=1)
    assert out["params"]["max_epochs"] == 1
    assert out["params_hash"] != svc.params.params_hash()
    assert Path(out["checkpoint"]) != svc.checkpoint_dir(syms, svc.params)
    assert all(len(h["val_ll"]) == 1 for h in out["histories"]["main"])


def test_service_evaluate_is_one_shot(evaluated):
    rep = evaluated["report"]
    svc = evaluated["svc"]
    assert rep["version"] == "nogp.v1"
    assert rep["protocol_sha256"] is not None
    assert set(rep["best_baseline_on_validation"]) == {"loglik", "gmv_sq"}
    for name in ("model", "ablation_rbf", "ablation_linear", "ledoit_wolf",
                 "marchenko_pastur", "identity"):
        assert np.isfinite(rep["means"][name]["loglik"])
        assert np.isfinite(rep["means"][name]["gmv_sq"])
    t = rep["tests"]["model_vs_best_baseline"]["loglik"]
    assert 0.0 <= t["p_one_sided"] <= 1.0 and np.isfinite(t["t"])
    assert t["lag"] == 5 and t["n"] == rep["n_test"]
    d = rep["directions"]
    assert d["label"] == "granger_predictive_direction"
    assert d["n_tests"] == 8 * 7
    for e in d["edges"]:
        assert e["kind"] == "granger_predictive_direction"
        assert e["q_value"] <= 0.10
    assert d["null_calibration"] == "wild_bootstrap_pooled"
    json.dumps(rep, allow_nan=False)
    with pytest.raises(NOGPError):
        svc.evaluate(evaluated["syms"], protocol_path=evaluated["proto"])
    with pytest.raises(NOGPError):
        svc.train(evaluated["syms"], None, closes=evaluated["frame"])


def test_evaluate_guards_and_registry(tmp_path):
    pytest.importorskip("torch")                      # guard only
    tr = train_tiny(tmp_path, seed=37)
    svc, syms, as_of = tr["svc"], tr["syms"], tr["as_of"]
    ck = Path(tr["train"]["checkpoint"])
    with pytest.raises(NOGPError, match="pre-registered"):
        svc.evaluate(syms, protocol_path=tmp_path / "none.json")
    cases = (("params_hash", {"params_hash": "0" * 64}),
             ("as_of", {"data": {"as_of": "2099-01-01"}}),
             ("lookback", {"data": {"as_of": as_of,
                                    "lookback_trading_days": 999}}),
             ("symbols_sha256", {"data": {"as_of": as_of,
                                          "symbols_sha256": "f" * 64}}))
    for i, (what, extra) in enumerate(cases):
        bad = write_protocol(tmp_path / f"bad{i}.json", svc, syms, as_of,
                             **extra)
        with pytest.raises(NOGPError, match=what):
            svc.evaluate(syms, protocol_path=bad)
    assert not (ck / "eval_report.json").exists()   # nothing was spent
    proto = write_protocol(tmp_path / "p.json", svc, syms, as_of)
    svc.evaluate(syms, protocol_path=proto)
    reg = [json.loads(x) for x in
           (tmp_path / svc_mod.EVAL_REGISTRY).read_text().splitlines()]
    assert len(reg) == 1 and reg[0]["checkpoint"] == ck.name
    # an evaluation-only change gives a new key, the same model and data:
    # refused by (data_sha256, model_hash)
    alt = svc_mod.NeuralOperatorGPService(
        fetcher=tr["fetch"], root=tmp_path, params={**TINY, "hac_lag": 6})
    assert alt.checkpoint_dir(syms, alt.params) != ck
    out = alt.train(syms, as_of, lookback_days=TRAIN_LOOKBACK)
    assert out["model_hash"] == tr["train"]["model_hash"]
    assert out["data_sha256"] == tr["train"]["data_sha256"]
    p2 = write_protocol(tmp_path / "p2.json", alt, syms, as_of)
    with pytest.raises(NOGPError, match="already evaluated"):
        alt.evaluate(syms, protocol_path=p2)
    # one evaluation per protocol file, whatever the checkpoint: two other
    # panels (other lookbacks; an unfetchable extra symbol gives new keys)
    loose = tmp_path / "loose.json"
    loose.write_text(json.dumps({"params_hash": svc.params.params_hash(),
                                 "data": {"as_of": as_of}}))
    a2 = svc.train(syms + ["ZZ1"], as_of, lookback_days=400)
    a3 = svc.train(syms + ["ZZ2"], as_of, lookback_days=380)
    assert len({a2["checkpoint"], a3["checkpoint"], str(ck)}) == 3
    assert a2["data_sha256"] != a3["data_sha256"]
    svc.evaluate(syms + ["ZZ1"], protocol_path=loose)
    with pytest.raises(NOGPError, match="protocol was already used"):
        svc.evaluate(syms + ["ZZ2"], protocol_path=loose)


def test_service_analyze_and_route_ok(evaluated, monkeypatch):
    svc = evaluated["svc"]
    syms = evaluated["syms"]
    # in-sample: a date inside the training panel withholds the directions
    ins = svc.analyze(syms, as_of=evaluated["as_of"], lookback_days=504)
    assert ins["status"] == "ok" and ins["meta"]["in_sample"] is True
    assert ins["directions"] is None
    assert any("in-sample" in w for w in ins["warnings"])
    assert ins["features"]["granger_status"] == "unavailable"
    res = svc.analyze(syms, lookback_days=504, focus="S3")
    assert res["status"] == "ok", res.get("reason")
    assert res["meta"]["in_sample"] is False
    json.dumps(res, allow_nan=False)
    assert res["tickers"] == syms
    assert res["focus_asset"]["ticker"] == "S3"
    lam = np.array(res["spectrum"]["lambda"])
    assert lam[0] == pytest.approx(0.0, abs=1e-10) and lam[-1] <= 2 + 1e-10
    sh = res["spectrum"]["band_shares"]
    assert sh["low"] + sh["mid"] + sh["high"] == pytest.approx(1, abs=1e-12)
    assert res["meta"]["evaluated"] is True
    assert res["directions"]["label"] == "granger_predictive_direction"
    assert set(res["features"]["global"]) == set(NOGP_GLOBAL_SCHEMA)
    short = svc.analyze(syms, lookback_days=300)
    assert short["status"] == "degraded" and "504" in short["reason"]
    # route: ok envelope, then data cache hit on a different ticker
    client = route_client(monkeypatch, svc)
    q = "symbols=" + ",".join(syms) + "&lookback_days=504"
    n0 = evaluated["fetch"].n
    b1 = client.get(f"/api/neural-operator-gp/analysis?{q}&ticker=S1").json()
    n1 = evaluated["fetch"].n
    b2 = client.get(f"/api/neural-operator-gp/analysis?{q}&ticker=S2").json()
    assert b1["result"]["status"] == "ok"
    assert b1["result"]["focus_asset"]["ticker"] == "S1"
    assert b2["result"]["focus_asset"]["ticker"] == "S2"
    assert n1 - n0 == len(syms) and evaluated["fetch"].n == n1
    assert b1["result"]["features"]["content_hash"] == \
        b2["result"]["features"]["content_hash"]
    assert client.get("/api/neural-operator-gp/analysis?" + q.replace(
        "504", "300")).status_code == 422


def test_route_does_not_cache_a_partial_download(trained, monkeypatch):
    svc0 = trained["svc"]

    class Flaky(CountingFetch):
        def __call__(self, sym, lookback_days, as_of_date=None):
            if sym == "S3" and self.n < 8:
                self.n += 1
                raise ValueError("Too Many Requests")
            return super().__call__(sym, lookback_days, as_of_date)

    fetch = Flaky(trained["frame"])
    svc = svc_mod.NeuralOperatorGPService(fetcher=fetch, root=svc0.root,
                                          params=TINY)
    client = route_client(monkeypatch, svc)
    q = "symbols=" + ",".join(trained["syms"]) + "&lookback_days=504"
    r1 = client.get(f"/api/neural-operator-gp/analysis?{q}").json()
    assert r1["result"]["status"] == "degraded"
    assert "S3" in r1["result"]["reason"]
    nogp_route._RESULT_CACHE.clear()
    r2 = client.get(f"/api/neural-operator-gp/analysis?{q}").json()
    assert fetch.n == 16                            # downloaded again
    assert r2["result"]["status"] == "ok"


def test_cli_hint_and_symbols_option(trained, tmp_path, capsys,
                                     monkeypatch):
    custom = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    hint = svc_mod.cli_hint(custom)
    assert "--symbols AAA,BBB,CCC,DDD,EEE,FFF" in hint
    uni = svc_mod.read_symbols_file(svc_mod.DEFAULT_UNIVERSE)
    assert svc_mod.cli_hint(uni) == svc_mod.CLI_HINT
    res = svc_mod.NeuralOperatorGPService(root=tmp_path).analyze(custom)
    assert res["status"] == "degraded" and "--symbols AAA," in res["reason"]
    frame = trained["frame"]
    csv = tmp_path / "closes.csv"
    frame.to_csv(csv)
    orig = svc_mod.NeuralOperatorGPService

    def factory(*a, **k):
        return orig(root=trained["svc"].root, params=TINY)

    monkeypatch.setattr(svc_mod, "NeuralOperatorGPService", factory)
    monkeypatch.setenv("NOGP_THREADS", "1")
    import torch
    n_threads = torch.get_num_threads()
    try:
        rc = svc_mod._cli(["analyze", "--symbols", ",".join(frame.columns),
                           "--closes-csv", str(csv), "--lookback-days",
                           "504"])
    finally:
        torch.set_num_threads(n_threads)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["status"] == "ok"


def test_cli_analyze_and_errors(trained, tmp_path, capsys, monkeypatch):
    frame = trained["frame"].copy()
    frame["XTRA"] = frame["S0"] * 1.1
    frame.loc[frame.index[600:605], "XTRA"] = np.nan   # untrained, gappy
    csv = tmp_path / "closes.csv"
    frame.to_csv(csv)
    syms_file = tmp_path / "u.csv"
    pd.DataFrame({"ticker": trained["frame"].columns}).to_csv(
        syms_file, index=False)
    orig = svc_mod.NeuralOperatorGPService

    def factory(*a, **k):
        return orig(root=trained["svc"].root, params=TINY)

    monkeypatch.setattr(svc_mod, "NeuralOperatorGPService", factory)
    monkeypatch.setenv("NOGP_THREADS", "1")
    import torch
    n_threads = torch.get_num_threads()
    try:
        rc = svc_mod._cli(["analyze", "--symbols-file", str(syms_file),
                           "--closes-csv", str(csv), "--lookback-days",
                           "504"])
    finally:
        torch.set_num_threads(n_threads)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["status"] == "ok"
    with pytest.raises(SystemExit):
        svc_mod._cli(["train", "--symbols-file", str(syms_file)])
    assert svc_mod.cli_threads() == 1
    assert svc_mod.read_symbols_file(syms_file) == list(
        trained["frame"].columns)
    # an untrained, gappy column in the analysis frame removes no date
    svc = factory()
    full = svc.analyze(list(trained["frame"].columns), lookback_days=504,
                       closes=frame)
    ref = svc.analyze(list(trained["frame"].columns), lookback_days=504,
                      closes=trained["frame"])
    assert full["meta"]["last_date"] == ref["meta"]["last_date"]
    assert full["meta"]["first_date"] == ref["meta"]["first_date"]
    assert full["features"]["content_hash"] == \
        ref["features"]["content_hash"]


# ------------------------------------------- point-in-time data handling --

def test_prepare_is_point_in_time(tmp_path):
    """No row after as_of decides the symbols or dates of the panel."""
    frame = synthetic_frame(T=700, N=8, seed=33)
    as_of = frame.index[599]
    raw = frame.copy()
    raw.loc[:frame.index[159], "S5"] = np.nan       # lists at row 160
    svc = svc_mod.NeuralOperatorGPService(root=tmp_path)
    base = svc.prepare(raw.loc[:as_of], str(as_of.date()), 500)
    future = raw.copy()
    future.loc[frame.index[600]:, "S3"] = np.nan    # dies after as_of
    future.loc[frame.index[600]:, "S1"] *= 3.0
    future["S9"] = np.nan
    future.loc[frame.index[650]:, "S9"] = 50.0      # lists after as_of
    got = svc.prepare(future, str(as_of.date()), 500)
    pd.testing.assert_frame_equal(got, base)
    assert got.index[-1] == as_of and "S5" not in got.columns
    assert "S3" in got.columns and "S9" not in got.columns
    csv = tmp_path / "c.csv"
    future.to_csv(csv)
    raw_csv = svc.load_closes_csv(csv)               # not cleaned yet
    assert raw_csv.isna().any().any()
    pd.testing.assert_frame_equal(
        svc.prepare(raw_csv, str(as_of.date()), 500), base, check_freq=False)


def test_unclosed_session_is_dropped():
    from datetime import datetime
    idx = pd.bdate_range(end="2026-10-08", periods=5)
    df = pd.DataFrame({"A": np.arange(5.0) + 1}, index=idx)
    ny = svc_mod.NY
    during = datetime(2026, 10, 8, 11, 0, tzinfo=ny)
    after = datetime(2026, 10, 8, 16, 30, tzinfo=ny)
    before_open_next = datetime(2026, 10, 9, 8, 0, tzinfo=ny)
    assert svc_mod.drop_unclosed_session(df, during).index[-1] == idx[-2]
    assert svc_mod.drop_unclosed_session(df, after).index[-1] == idx[-1]
    assert svc_mod.drop_unclosed_session(df, before_open_next
                                         ).index[-1] == idx[-1]
    future = df.copy()
    future.loc[pd.Timestamp("2026-10-09")] = 9.0
    assert svc_mod.drop_unclosed_session(future, after).index[-1] == idx[-1]
    frame = synthetic_frame(T=40, N=8, seed=34)
    frame.index = pd.bdate_range(end="2026-10-08", periods=40)
    svc = svc_mod.NeuralOperatorGPService(clock=lambda: during)
    assert svc.prepare(frame, None, 30).index[-1] == frame.index[-2]


def test_minimum_universe_is_knn_plus_one(monkeypatch, tmp_path):
    frame = synthetic_frame(T=300, N=5, seed=35)
    svc = svc_mod.NeuralOperatorGPService(root=tmp_path)
    with pytest.raises(NOGPInputError, match="knn_k"):
        svc.prepare(frame, None, 300)
    assert svc_mod.MIN_SYMBOLS == 6
    client = route_client(monkeypatch, svc)
    q = ",".join(frame.columns)
    assert client.get(f"/api/neural-operator-gp/analysis?symbols={q}"
                      ).status_code == 422


def test_calibration_guard_uses_calendar_days():
    from datetime import date
    for snap in ("2026-10-08 10:33", pd.Timestamp("2026-10-08 10:33"),
                 "2026-10-08T10:33:00"):
        for sess in ("2026-10-08", date(2026, 10, 8),
                     np.datetime64("2026-10-08")):
            with pytest.raises(NOGPInputError):
                check_calibration_window([sess], snap)
    check_calibration_window(["2026-10-07", date(2026, 10, 6)],
                             "2026-10-08 10:33")
    R, omega, sigma = block_model()
    N = R.shape[0]
    ref = eod_reference(R - 0.3 * np.eye(N), np.full(N, 0.3), sigma,
                        ring_adjacency(N), np.ones(N),
                        [f"T{i}" for i in range(N)], as_of="2026-10-07")
    prev = np.full(N, 100.0)
    bar = prev * 1.001
    snap = intraday_snapshot(ref, bar, prev, 0.5, omega,
                             snapshot_time="2026-10-08 10:33")
    assert 0 <= snap.p_value <= 1
    with pytest.raises(NOGPInputError, match="frozen before"):
        intraday_snapshot(ref, bar, prev, 0.5, omega,
                          snapshot_time="2026-10-07 15:33")
    no_date = reference_for(R, sigma)
    with pytest.raises(NOGPInputError, match="as_of"):
        intraday_snapshot(no_date, bar, prev, 0.5, omega,
                          snapshot_time="2026-10-08 10:33")
