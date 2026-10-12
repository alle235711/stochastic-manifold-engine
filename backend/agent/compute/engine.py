"""
agent/compute/engine.py — staged compute engine of the v2 EOD loop (ADR-01).
================================================================================
Stages (the parent process orchestrates; only T1 runs in workers):
  T0  vectorised preparation on the whole universe: aligned panel of
      log-returns, sigma_hat_1, data quality per ticker (bars, last bar,
      non-finite values);
  T1  per-ticker models (rough volatility; CWT cycle with a unit sigma_h;
      HF energy) in a concurrent.futures.ProcessPoolExecutor:
        * start method "spawn" (safe with APScheduler threads and BLAS);
        * OMP/OPENBLAS/MKL_NUM_THREADS = 1 set in the parent environment
          before the pool is created (the spawned workers inherit it);
        * tasks of `chunk_size` tickers, at most P in flight, each with its
          own deadline (task_timeout_s from submission): an expired task
          gives its tickers None features with reason "timeout" and the pool
          is rebuilt (a running task cannot be cancelled otherwise);
        * BrokenProcessPool: the pool is rebuilt and the affected chunks are
          re-run one ticker at a time in fresh single-worker pools, so the
          ticker that kills its worker is isolated ("worker_crash") and the
          others are recovered;
        * workers read the OHLCV of their tickers from the market cache by
          ticker key (read-only), not from pickled arrays, and check the
          SHA-256 of what they read against the parent's input hash;
  T2  cross-sectional models in the parent (quantum dynamics, metric graph
      for GAP_Z and for the clusters, GAP_Z reference);
  T3  the Compiler on the per-ticker parts (compile_from_parts).

Determinism: T1 results are collected in a dict keyed by ticker and pass
through the same JSON round trip whether they come from a worker, the
in-process path (workers = 0) or the content-addressed cache; every
cross-sectional reduction (empirical-Bayes shrinkage, normalisations) runs
in the parent in ticker order. P = 1 and P = 4 therefore give the same
feature-store hash (test N4).
"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import importlib
import json
import multiprocessing as mp
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from agent.compute.cache import ComputeCache, dumps, input_sha
from agent.fast_loop import _window, aligned, gap_reference
from models.allocation.compiler import (
    COMPILER_VERSION, CompilerParams, MarketSlice, compile_from_parts,
    sigma1, ticker_parts,
)
from models.allocation.graph_features import spectral_gap
from models.allocation.rough import RoughInputs

T1_VERSION = "t1-v2.0"
BLAS_ENV = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
DEFAULT_SUITE = "agent.fast_loop:LiveModels"
TIMEOUT = "timeout"
CRASH = "worker_crash"


def single_thread_blas() -> None:
    for k in BLAS_ENV:
        os.environ[k] = "1"


def load_suite(spec: str):
    mod, _, name = spec.partition(":")
    return getattr(importlib.import_module(mod), name)()


# ── T1: the per-ticker task (module level: importable by spawn workers) ──
def t1_inputs(df: pd.DataFrame, anchor: pd.Timestamp,
              p: CompilerParams) -> Dict[str, np.ndarray]:
    """The exact arrays a T1 task reads (hashed for the cache key)."""
    hist = df.loc[df.index >= anchor]
    return {"rough": hist[["Open", "High", "Low", "Close"]].to_numpy(
        dtype=float), "close": df["Close"].to_numpy(dtype=float)[
        -(p.cwt_n + 1):]}


def t1_key(df: pd.DataFrame, anchor: pd.Timestamp, p: CompilerParams,
           model_params: Dict[str, Any]) -> str:
    x = t1_inputs(df, anchor, p)
    return input_sha([x["rough"], x["close"]],
                     {"model": model_params, "compiler": _cp_dict(p),
                      "version": T1_VERSION,
                      "index": [str(df.index[0].date()),
                                str(df.index[-1].date())]})


def _cp_dict(p: CompilerParams) -> Dict[str, Any]:
    from dataclasses import asdict
    return asdict(p)


def _part_json(part: Dict[str, Any]) -> Dict[str, Any]:
    ri: RoughInputs = part["rough"]
    return {"rough": {"h_ret": ri.h_ret, "se_ret": ri.se_ret,
                      "rv_alarm": ri.rv_alarm, "nu_now": ri.nu_now,
                      "nu_history": list(ri.nu_history),
                      "status": ri.status},
            "cycle": part["cycle"], "hf": part["hf"]}


def part_from_json(d: Dict[str, Any]) -> Dict[str, Any]:
    r = d["rough"]
    return {"rough": RoughInputs(r["h_ret"], r["se_ret"], r["rv_alarm"],
                                 r["nu_now"], list(r["nu_history"]),
                                 r["status"]),
            "cycle": d["cycle"], "hf": d["hf"]}


def compute_t1(df: pd.DataFrame, ticker: str, suite, model_params,
               p: CompilerParams) -> Dict[str, Any]:
    """One ticker: rough volatility + CWT parts, as JSON-ready data."""
    anchor = pd.Timestamp(model_params["rough_anchor"])
    hist = df.loc[df.index >= anchor]
    try:
        pay = suite.rough(hist, model_params["rough"], ticker=ticker) \
            if len(hist) else None
    except Exception as exc:                  # a failed model is a None
        pay = None
        err = repr(exc)
    else:
        err = None
    part = _part_json(ticker_parts(df["Close"].to_numpy(dtype=float), pay,
                                   p))
    if err:
        part["error"] = err
    return json.loads(dumps(part))


def t1_chunk(task: Dict[str, Any]) -> Dict[str, Any]:
    """Worker entry: read each ticker from the cache, check its hash, run."""
    from agent.data.market_cache import read_daily
    suite = load_suite(task["suite"])
    p = CompilerParams(**{k: (tuple(v) if isinstance(v, list) else v)
                          for k, v in task["compiler"].items()})
    anchor = pd.Timestamp(task["model_params"]["rough_anchor"])
    out = {}
    for t in task["tickers"]:
        df = read_daily(task["db"], t, task["as_of"])
        if t1_key(df, anchor, p, task["model_params"]) != task["sha"][t]:
            out[t] = {"reason": "input_changed"}
            continue
        out[t] = compute_t1(df, t, suite, task["model_params"], p)
    return out


# ── the engine ───────────────────────────────────────────────────────────
@dataclass
class EngineStats:
    t0_s: float = 0.0
    t1_s: float = 0.0
    t2_s: float = 0.0
    t3_s: float = 0.0
    workers: int = 0
    tasks: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    timeouts: List[str] = field(default_factory=list)
    crashes: List[str] = field(default_factory=list)
    pool_rebuilds: int = 0
    data_quality: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        from dataclasses import asdict
        d = asdict(self)
        d["total_s"] = self.t0_s + self.t1_s + self.t2_s + self.t3_s
        return d


class ComputeEngine:
    """T0-T3 for one session; `workers` = 0 runs T1 in-process (then
    `suite` may be a model-suite object instead of an import path)."""

    def __init__(self, db_path: Path, model_params: Dict[str, Any],
                 compiler: CompilerParams, cache: Optional[ComputeCache],
                 workers: int = 0, chunk_size: int = 5,
                 task_timeout_s: float = 300.0,
                 suite: str = DEFAULT_SUITE, cross_models=None):
        self.db_path = Path(db_path)
        self.model_params = model_params
        self.p = compiler
        self.cache = cache
        self.workers = int(workers)
        self.chunk_size = int(chunk_size)
        self.task_timeout_s = float(task_timeout_s)
        if not isinstance(suite, str) and self.workers > 0:
            raise ValueError("worker processes need a suite import path")
        self.suite = suite
        self.cross = cross_models or self._suite()
        self._pool: Optional[cf.ProcessPoolExecutor] = None
        self.stats = EngineStats(workers=self.workers)

    def _suite(self):
        """The model suite object (import path, or an object in-process,
        e.g. the replay's rough-once-per-ticker suite)."""
        return load_suite(self.suite) if isinstance(self.suite, str) \
            else self.suite

    # pool management ------------------------------------------------------
    def _new_pool(self, n: int) -> cf.ProcessPoolExecutor:
        single_thread_blas()
        return cf.ProcessPoolExecutor(max_workers=n,
                                      mp_context=mp.get_context("spawn"))

    def _kill_pool(self) -> None:
        pool, self._pool = self._pool, None
        if pool is None:
            return
        for proc in list(getattr(pool, "_processes", {}).values()):
            if proc.is_alive():
                proc.terminate()
        pool.shutdown(wait=True, cancel_futures=True)

    def close(self) -> None:
        self._kill_pool()

    def _task(self, as_of: str, tickers: List[str],
              sha: Dict[str, str]) -> Dict[str, Any]:
        from dataclasses import asdict
        return {"db": str(self.db_path), "as_of": as_of,
                "tickers": list(tickers), "sha": {t: sha[t]
                                                  for t in tickers},
                "suite": self.suite, "model_params": self.model_params,
                "compiler": asdict(self.p)}

    # T1 ---------------------------------------------------------------
    def run_t1(self, as_of: str, frames: Dict[str, pd.DataFrame],
               tickers: Sequence[str]) -> Dict[str, Dict[str, Any]]:
        anchor = pd.Timestamp(self.model_params["rough_anchor"])
        sha = {t: t1_key(frames[t], anchor, self.p, self.model_params)
               for t in tickers}
        results: Dict[str, Dict[str, Any]] = {}
        todo = []
        for t in tickers:
            hit = self.cache.get(t, as_of, T1_VERSION, sha[t]) \
                if self.cache is not None else None
            if hit is not None:
                results[t] = hit
                self.stats.cache_hits += 1
            else:
                todo.append(t)
                self.stats.cache_misses += 1
        if self.workers <= 0:
            suite = self._suite()
            for t in todo:
                results[t] = compute_t1(frames[t], t, suite,
                                        self.model_params, self.p)
        else:
            results.update(self._pooled(as_of, todo, sha))
        if self.cache is not None:
            for t in todo:
                r = results.get(t)
                if r is not None and "rough" in r and "error" not in r:
                    self.cache.put(t, as_of, T1_VERSION, sha[t], r)
        return {t: results[t] for t in tickers}

    def _pooled(self, as_of: str, todo: List[str],
                sha: Dict[str, str]) -> Dict[str, Dict[str, Any]]:
        chunks = [todo[i:i + self.chunk_size]
                  for i in range(0, len(todo), self.chunk_size)]
        out: Dict[str, Dict[str, Any]] = {}
        broken: List[List[str]] = []
        pending = list(chunks)
        running: Dict[cf.Future, tuple] = {}
        while pending or running:
            if self._pool is None:
                self._pool = self._new_pool(self.workers)
            while pending and len(running) < self.workers:
                ch = pending.pop(0)
                fut = self._pool.submit(t1_chunk, self._task(as_of, ch, sha))
                running[fut] = (ch, time.monotonic() + self.task_timeout_s)
                self.stats.tasks += 1
            wait_s = max(0.0, min(d for _c, d in running.values())
                         - time.monotonic())
            done, _nd = cf.wait(list(running), timeout=wait_s,
                                return_when=cf.FIRST_COMPLETED)
            pool_broken = False
            for fut in done:
                ch, _d = running.pop(fut)
                try:
                    out.update(fut.result())
                except cf.process.BrokenProcessPool:
                    broken.append(ch)
                    pool_broken = True
            if pool_broken:
                # every other running task died with the pool as well
                broken.extend(ch for ch, _d in running.values())
                running.clear()
                self._kill_pool()
                self.stats.pool_rebuilds += 1
                continue
            now = time.monotonic()
            expired = [f for f, (_c, d) in running.items() if d <= now]
            if expired:
                for f in expired:
                    ch, _d = running.pop(f)
                    for t in ch:
                        out[t] = {"reason": TIMEOUT}
                        self.stats.timeouts.append(t)
                for f, (ch, _d) in list(running.items()):
                    pending.insert(0, ch)     # innocent: resubmit
                running.clear()
                self._kill_pool()
                self.stats.pool_rebuilds += 1
        for ch in broken:
            out.update(self._isolate(as_of, ch, sha))
        return out

    def _isolate(self, as_of: str, chunk: List[str],
                 sha: Dict[str, str]) -> Dict[str, Dict[str, Any]]:
        """Re-run a broken chunk one ticker at a time, one worker each."""
        out = {}
        for t in chunk:
            pool = self._new_pool(1)
            try:
                fut = pool.submit(t1_chunk, self._task(as_of, [t], sha))
                out.update(fut.result(timeout=self.task_timeout_s))
            except cf.process.BrokenProcessPool:
                out[t] = {"reason": CRASH}
                self.stats.crashes.append(t)
            except cf.TimeoutError:
                out[t] = {"reason": TIMEOUT}
                self.stats.timeouts.append(t)
            finally:
                for proc in list(getattr(pool, "_processes", {}).values()):
                    if proc.is_alive():
                        proc.terminate()
                pool.shutdown(wait=True, cancel_futures=True)
                self.stats.pool_rebuilds += 1
        return out

    # T0 ---------------------------------------------------------------
    def run_t0(self, as_of: str, frames: Dict[str, pd.DataFrame],
               tickers: Sequence[str]) -> Dict[str, Any]:
        ts = pd.Timestamp(as_of)
        quality = {}
        for t in tickers:
            f = frames.get(t)
            if f is None or f.empty:
                quality[t] = {"bars": 0, "last": None, "fresh": False,
                              "non_finite": 0}
                continue
            vals = f[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
            quality[t] = {"bars": int(len(f)),
                          "last": str(f.index[-1].date()),
                          "fresh": bool(f.index[-1] == ts),
                          "non_finite": int((~np.isfinite(vals)).sum())}
        ret, hi, lo, cl = aligned(frames, list(tickers))
        s1 = {t: sigma1(frames[t]["Close"].to_numpy(dtype=float),
                        self.p.sigma1_window) for t in tickers}
        return {"panel": (ret, hi, lo, cl), "sigma1": s1,
                "quality": quality}

    # T2 ---------------------------------------------------------------
    def run_t2(self, as_of: str, panel, tickers: List[str], store,
               gap_key: str, gap_enabled: bool) -> Dict[str, Any]:
        ret, hi, lo, cl = panel
        mp_ = self.model_params
        n = len(ret)
        qd = self.cross.qd(*_window(ret, hi, lo, cl, n - 1, mp_["qd_rows"]),
                           tickers, mp_["qd"])
        win = _window(ret, hi, lo, cl, n - 1, mp_["graph_rows"])
        g_now = self.cross.graph(*win, tickers, mp_["graph"])
        g_cl = self.cross.graph(*win, tickers, mp_["cluster_graph"])
        store.put_scalar(as_of, "gap", spectral_gap(g_now), COMPILER_VERSION,
                         gap_key)
        ref = gap_reference(store, self.cross, ret, hi, lo, cl, tickers,
                            mp_, gap_key) if gap_enabled else None
        return {"qd": qd, "graph": g_now, "cluster_graph": g_cl, "ref": ref}

    # all stages -------------------------------------------------------
    def run(self, as_of: str, frames: Dict[str, pd.DataFrame],
            tickers: Sequence[str], store, gap_key: str,
            gap_enabled: bool = True) -> Dict[str, Any]:
        tickers = list(tickers)
        t0 = time.perf_counter()
        prep = self.run_t0(as_of, frames, tickers)
        self.stats.data_quality = prep["quality"]
        t1 = time.perf_counter()
        parts_json = self.run_t1(as_of, frames, tickers)
        t2 = time.perf_counter()
        cross = self.run_t2(as_of, prep["panel"], tickers, store, gap_key,
                            gap_enabled)
        t3 = time.perf_counter()
        parts = {t: (part_from_json(v) if "rough" in v else v)
                 for t, v in parts_json.items()}
        market = {t: MarketSlice(frames[t]["Open"].to_numpy(),
                                 frames[t]["High"].to_numpy(),
                                 frames[t]["Low"].to_numpy(),
                                 frames[t]["Close"].to_numpy(),
                                 frames[t]["Volume"].to_numpy(),
                                 str(frames[t].index[-1].date()))
                  for t in tickers}
        compiled = compile_from_parts(
            as_of, tickers, market, parts, cross["qd"], cross["graph"],
            cross["cluster_graph"], cross["ref"],
            aligned_returns=prep["panel"][0].to_numpy(), p=self.p)
        t4 = time.perf_counter()
        s = self.stats
        s.t0_s, s.t1_s, s.t2_s, s.t3_s = t1 - t0, t2 - t1, t3 - t2, t4 - t3
        compiled["diagnostics"]["engine"] = {
            "failed_tickers": {t: v.get("reason") for t, v in
                               parts_json.items() if "rough" not in v},
            "model_errors": {t: v["error"] for t, v in parts_json.items()
                             if "error" in v}}
        return compiled


def records_hash(records: Sequence[Dict[str, Any]]) -> str:
    """SHA-256 of canonical JSON records (feature-store digest, N4)."""
    h = hashlib.sha256()
    for r in records:
        h.update(dumps(r).encode())
    return h.hexdigest()
