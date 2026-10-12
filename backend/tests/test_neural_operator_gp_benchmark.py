r"""
Benchmarks of nogp.v1 (``slow``: run with RUN_SLOW=1), spec §6.

All on a **synthetic** universe of the production size (107 assets),
clearly labelled as such: the real panel cannot be downloaded from the
build environment. The generator is a 3-factor + 11-sector model with
GARCH(1,1) volatilities and Student-t(5) innovations, so the EWMA
standardisation and the coverage rule see realistic inputs.

* training of one seed: the production configuration (1260 trading days,
  566 training dates — more than the 500 days of the target) with the
  §3.8 budget, in a subprocess that reports its own peak RSS
  (``resource.getrusage(RUSAGE_SELF).ru_maxrss``) and uses the CLI thread
  policy (``NOGP_THREADS`` / physical cores - 2);
* analysis from a 5-seed checkpoint (``NeuralOperatorGPService.analyze``,
  local closes, no network);
* intraday snapshot on the EOD reference (N = 107).

Targets: <= 15 min, <= 3 GB, <= 5 s, <= 0.2 s.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BACKEND = Path(__file__).resolve().parents[1]
N_ASSETS = 107


def synthetic_universe(T, N=N_ASSETS, seed=20261008):
    """SYNTHETIC closes (dates x tickers): factors + sectors + GARCH + t5."""
    r = np.random.default_rng(seed)
    n_f, n_s = 3, 11
    B = r.uniform(0.2, 1.0, (n_f, N)) * np.array([[1.0], [0.4], [0.3]])
    sector = r.integers(0, n_s, N)
    s_load = r.uniform(0.3, 0.8, N)
    omega, alpha, beta = 2e-6, 0.08, 0.90
    h = np.full(N, omega / (1 - alpha - beta))
    ret = np.empty((T, N))
    for t in range(T):
        f = r.standard_normal(n_f) * 0.008
        s = r.standard_normal(n_s) * 0.006
        e = r.standard_t(5, N) * np.sqrt(3.0 / 5.0) * np.sqrt(h)
        ret[t] = f @ B + s_load * s[sector] + e
        h = omega + alpha * e ** 2 + beta * h
    cols = [f"SYN{i:03d}" for i in range(N)]
    idx = pd.bdate_range(end="2026-09-30", periods=T + 1)
    px = 100 * np.exp(np.vstack([np.zeros((1, N)), np.cumsum(ret, axis=0)]))
    return pd.DataFrame(px, index=idx, columns=cols)


TRAIN_ONE_SEED = r"""
import json, resource, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, sys.argv[2])
import torch
from services.neural_operator_gp_service import cli_threads
torch.set_num_threads(cli_threads())
from models.neural_operator_gp.preprocessing import build_dataset
from models.neural_operator_gp.training import fit_ensemble
from models.neural_operator_gp.types import NOGPParams
df = pd.read_csv(sys.argv[1], index_col=0, parse_dates=True)
P = NOGPParams()
ds = build_dataset(df.to_numpy(np.float64), P, list(df.columns))
t0 = time.perf_counter()
fit = fit_ensemble(ds, P, seeds=[P.seeds()[0]])
dt = time.perf_counter() - t0
h = fit.histories[0]
print('RESULT ' + json.dumps({
    'seconds': dt, 'epochs': h.epochs_run, 'best_epoch': h.best_epoch,
    'n_train': int(fit.split.train.size), 'n_val': int(fit.split.val.size),
    'n_assets': ds.n_assets, 'n_params': fit.n_params(),
    'threads': torch.get_num_threads(),
    'peak_rss_mb': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024}))
"""


@pytest.mark.slow
def test_benchmark_train_one_seed_time_and_peak_rss(tmp_path):
    pytest.importorskip("torch")                      # guard only
    csv = tmp_path / "synthetic_closes.csv"
    synthetic_universe(1260).to_csv(csv)
    out = subprocess.run([sys.executable, "-c", TRAIN_ONE_SEED, str(csv),
                          str(BACKEND)], cwd=BACKEND, capture_output=True,
                         text=True, timeout=3600,
                         env={**os.environ, "PYTHONPATH": str(BACKEND)})
    assert out.returncode == 0, out.stderr[-4000:]
    line = [ln for ln in out.stdout.splitlines() if ln.startswith("RESULT ")]
    res = json.loads(line[-1][len("RESULT "):])
    print(f"\n[benchmark train, SYNTHETIC 107 x 1260] {res}")
    assert res["n_assets"] == N_ASSETS and res["n_train"] >= 500
    assert res["seconds"] <= 15 * 60
    assert res["peak_rss_mb"] <= 3 * 1024


@pytest.fixture(scope="module")
def checkpoint(tmp_path_factory):
    pytest.importorskip("torch")                      # guard only
    import services.neural_operator_gp_service as svc_mod
    root = tmp_path_factory.mktemp("nogp_bench")
    closes = synthetic_universe(800)
    # 5 seeds, one epoch each: the analysis cost does not depend on the
    # number of epochs (max_epochs is part of the params and of the key)
    svc = svc_mod.NeuralOperatorGPService(root=root,
                                          params={"max_epochs": 1})
    syms = list(closes.columns)
    out = svc.train(syms, str(closes.index[-1].date()), lookback_days=800,
                    closes=closes)
    assert out["status"] == "ok" and len(out["seeds"]) == 5
    return svc, syms, closes


@pytest.mark.slow
def test_benchmark_analysis_from_checkpoint(checkpoint):
    svc, syms, closes = checkpoint
    svc.analyze(syms, lookback_days=504, closes=closes)        # warm-up
    times = []
    for _ in range(3):
        t0 = time.perf_counter()
        res = svc.analyze(syms, lookback_days=504, closes=closes)
        times.append(time.perf_counter() - t0)
    assert res["status"] == "ok", res.get("reason")
    print(f"\n[benchmark analysis, SYNTHETIC 107, 5 seeds] seconds="
          f"{[round(t, 3) for t in times]}")
    assert max(times) <= 5.0


@pytest.mark.slow
def test_benchmark_intraday_snapshot(checkpoint):
    import torch
    from models.neural_operator_gp.features import (eod_reference,
                                                    intraday_snapshot)
    from models.neural_operator_gp.preprocessing import build_dataset
    from models.neural_operator_gp.training import predict
    svc, syms, closes = checkpoint
    ck = svc.checkpoint_dir(syms, svc.params)
    models, graph = svc.load_models(ck, svc.params)
    ds = build_dataset(closes.to_numpy(np.float64), svc.params, syms)
    X = torch.tensor(np.array(ds.X[-1:]))
    A = torch.tensor(np.array(graph.adjacency))
    out = predict(models, X, A, with_graph=True)
    t_last = int(ds.sample_index[-1])
    ref = eod_reference(out["K"][0], out["psi"][0], ds.scale[-1],
                        out["A"][0], ds.y[t_last], syms)
    rng = np.random.default_rng(0)
    prev = closes.to_numpy()[-1]
    omega = rng.uniform(0.05, 0.35, N_ASSETS)
    times = []
    for k in range(20):
        bar = prev * np.exp(0.004 * rng.standard_normal(N_ASSETS))
        t0 = time.perf_counter()
        snap = intraday_snapshot(ref, bar, prev, 0.4, omega, k)
        times.append(time.perf_counter() - t0)
        assert 0.0 <= snap.p_value <= 1.0
    print(f"\n[benchmark snapshot, N=107] max={max(times):.4f}s "
          f"median={float(np.median(times)):.4f}s")
    assert max(times) <= 0.2
