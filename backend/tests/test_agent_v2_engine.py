"""
Elfo DSS v2, Phase 1.4-1.5 — staged compute engine (ADR-01):
  N4  P = 1 and P = 4 give the same feature-store hash (and so does the
      in-process path);
  a task past its deadline gives None features with reason "timeout";
  a worker that dies is isolated ("worker_crash"), the pool is rebuilt and
  every other ticker is computed;
  content-addressed cache: identical inputs are hits and give identical
  records, a changed history is a miss for that ticker only;
  benchmark (slow): T_EOD on the real universe from the market cache.
"""

import json
import os
import time

import pytest

from agent.compute.cache import ComputeCache
from agent.compute.engine import ComputeEngine, records_hash
from agent.fast_loop import (
    compiler_params, feature_key_v2, model_params, run_fast_loop_v2,
)
from agent.feature_store import FeatureStore
from models.allocation.compiler import COMPILER_VERSION
from agent_v2_helpers import SYMBOLS, synthetic_cache, v2_config

FAKE = "agent.sim:FakeModels"


def _engine(cfg, db, cache, workers, suite=FAKE, timeout=300.0):
    return ComputeEngine(db, model_params(cfg), compiler_params(cfg), cache,
                         workers=workers, chunk_size=5,
                         task_timeout_s=timeout, suite=suite)


def _sessions(frames, n):
    idx = frames[SYMBOLS[0]].index
    return [str(d.date()) for d in idx[-n:]]


def _store_hash(store, key, days):
    return records_hash([store.get_compiled(d, COMPILER_VERSION, key)
                         for d in days])


def test_n4_parallelism_does_not_change_the_feature_store(tmp_path):
    cfg = v2_config(tmp_path)
    mc, frames, _fx = synthetic_cache(tmp_path / "mc.db")
    days = _sessions(frames, 3)
    key = feature_key_v2(cfg)
    hashes = {}
    for workers in (0, 1, 4):
        store = FeatureStore(tmp_path / f"fs{workers}.db")
        eng = _engine(cfg, mc.path, ComputeCache(tmp_path / f"c{workers}.db"),
                      workers)
        try:
            for d in days:
                bars = {s: mc.daily(s, d) for s in SYMBOLS}
                res = run_fast_loop_v2(d, cfg, bars, eng, store)
                assert res.gate["ok"]
        finally:
            eng.close()
        hashes[workers] = _store_hash(store, key, days)
        store.close()
    assert hashes[1] == hashes[4] == hashes[0]


def test_timeout_gives_none_features_and_rebuilds_the_pool(tmp_path):
    syms = SYMBOLS[:6] + ["SLOW"]
    mc, frames, _fx = synthetic_cache(tmp_path / "mc.db", syms)
    d = str(frames["SLOW"].index[-1].date())
    cfg = v2_config(tmp_path, syms)
    eng = _engine(cfg, mc.path, None, 2, "agent_v2_helpers:"
                  "SleepyModels", timeout=4.0)
    try:
        t0 = time.monotonic()
        comp = eng.run(d, {s: mc.daily(s, d) for s in syms}, syms,
                       FeatureStore(tmp_path / "fs.db"), "k")
        elapsed = time.monotonic() - t0
    finally:
        eng.close()
    f = comp["features"]
    # SLOW shares its chunk of 5 with T05: both time out, the others do not
    assert f["SLOW"]["S_H"].value is None
    assert f["SLOW"]["S_H"].status == "timeout"
    assert f["SLOW"]["S_C"].status == "timeout"
    assert f["SLOW"]["VOL_H"].value is not None   # market-derived
    assert set(eng.stats.timeouts) == {"T05", "SLOW"}
    assert all(f[s]["S_H"].value is not None for s in syms[:5])
    assert eng.stats.pool_rebuilds >= 1
    assert elapsed < 30


def test_worker_crash_is_isolated_and_the_pool_rebuilt(tmp_path):
    syms = SYMBOLS[:8] + ["BOOM"]
    mc, frames, _fx = synthetic_cache(tmp_path / "mc.db", syms)
    d = str(frames["BOOM"].index[-1].date())
    cfg = v2_config(tmp_path, syms)
    eng = _engine(cfg, mc.path, None, 2, "agent_v2_helpers:"
                  "CrashModels")
    try:
        comp = eng.run(d, {s: mc.daily(s, d) for s in syms}, syms,
                       FeatureStore(tmp_path / "fs.db"), "k")
    finally:
        eng.close()
    f = comp["features"]
    assert eng.stats.crashes == ["BOOM"]
    assert f["BOOM"]["S_H"].status == "worker_crash"
    assert all(f[s]["S_H"].value is not None for s in syms if s != "BOOM")
    assert eng.stats.pool_rebuilds >= 2
    assert comp["diagnostics"]["engine"]["failed_tickers"] == {
        "BOOM": "worker_crash"}


def test_cache_hits_and_misses(tmp_path):
    cfg = v2_config(tmp_path)
    mc, frames, _fx = synthetic_cache(tmp_path / "mc.db")
    d = _sessions(frames, 1)[0]
    cache = ComputeCache(tmp_path / "cc.db")
    bars = {s: mc.daily(s, d) for s in SYMBOLS}

    def run(b):
        eng = _engine(cfg, mc.path, cache, 0)
        comp = eng.run(d, b, SYMBOLS, FeatureStore(tmp_path / "fs.db"), "k")
        return eng.stats, json.dumps(
            {t: {n: f.to_dict() for n, f in fs.items()}
             for t, fs in comp["features"].items()}, sort_keys=True)

    s1, r1 = run(bars)
    assert (s1.cache_hits, s1.cache_misses) == (0, len(SYMBOLS))
    s2, r2 = run(bars)
    assert (s2.cache_hits, s2.cache_misses) == (len(SYMBOLS), 0)
    assert r1 == r2
    changed = dict(bars)
    f = changed["T03"].copy()
    f.iloc[-300, f.columns.get_loc("Close")] *= 1.01
    changed["T03"] = f
    s3, _r3 = run(changed)
    assert (s3.cache_hits, s3.cache_misses) == (len(SYMBOLS) - 1, 1)
    assert cache.stats()["rows"] == len(SYMBOLS) + 1


def test_worker_rejects_a_history_changed_after_hashing(tmp_path):
    syms = SYMBOLS[:5]
    mc, frames, _fx = synthetic_cache(tmp_path / "mc.db", syms)
    d = str(frames[syms[0]].index[-1].date())
    cfg = v2_config(tmp_path, syms)
    bars = {s: mc.daily(s, d) for s in syms}
    f = bars["T01"].copy()
    f.iloc[-10, f.columns.get_loc("Close")] *= 1.05   # parent's view
    bars["T01"] = f
    eng = _engine(cfg, mc.path, None, 1)
    try:
        out = eng.run_t1(d, bars, syms)
    finally:
        eng.close()
    assert out["T01"] == {"reason": "input_changed"}
    assert "rough" in out["T00"]


@pytest.mark.slow
def test_benchmark_t_eod_on_the_real_universe(tmp_path):
    """RUN_SLOW=1: needs backend/data/market_cache.db filled by
    `python -m agent.data.market_cache refresh --h60`."""
    from agent.config import load_config_v2, resolve_storage_path
    from agent.data.market_cache import MarketCache
    cfg = load_config_v2()
    path = resolve_storage_path(cfg.storage.market_cache_db,
                                cfg.storage.market_cache_db_env)
    if not path.exists():
        pytest.skip("no market cache")
    mc = MarketCache(path, readonly=True)
    syms = list(cfg.symbols)
    d = min(mc.last_daily(s) for s in syms)
    bars = {s: mc.daily(s, d) for s in syms}
    workers = int(os.environ.get("BENCH_WORKERS", cfg.compute.workers()))
    eng = ComputeEngine(path, model_params(cfg), compiler_params(cfg),
                        ComputeCache(tmp_path / "cc.db"), workers=workers,
                        chunk_size=cfg.compute.chunk_size,
                        task_timeout_s=cfg.compute.task_timeout_s)
    try:
        comp = eng.run(d, bars, syms, FeatureStore(tmp_path / "fs.db"),
                       "bench")
    finally:
        eng.close()
    import resource
    st = eng.stats.as_dict()
    out = {"as_of": d, "workers": workers, **{k: st[k] for k in (
        "t0_s", "t1_s", "t2_s", "t3_s", "total_s", "timeouts", "crashes")},
        "worker_peak_rss_mib": resource.getrusage(
            resource.RUSAGE_CHILDREN).ru_maxrss / 1024}
    print(json.dumps(out))
    assert not comp["diagnostics"]["engine"]["failed_tickers"]
    assert st["total_s"] < cfg.compute.tier_threshold_s
    dest = os.environ.get("BENCH_OUT")
    if dest:
        with open(dest, "a") as fh:
            fh.write(json.dumps(out) + "\n")
