"""
agent/replay_v2.py — historical replay of the v2 books (C, A, B, A0, X, H)
with the intraday layer.
================================================================================
The SAME code as live (agent.cycle_v2.run_cycle_v2, agent.pulse.run_pulse)
over a frozen, content-addressed copy of the market cache
(HistoricalCacheProvider: nothing after the replay horizon, nothing after
the requested time, asserted). Per session d:
  1. intraday layer (--intraday, where 60m bars exist): the weekly
     calibration of the last Saturday <= d (sessions strictly before it),
     then the Fast-Pulse at 15:33 New York on the bars of d with the frozen
     references of the EOD of d-1 (book X executes its intraday exits);
  2. the EOD cycle of d.
Both are idempotent, so a run resumes at the first unfinished session by
running the same command again (SIGINT/SIGTERM finish the current session).

Cost control, bit-identical to per-session runs:
  * rough volatility is run ONCE per ticker on the whole history since the
    anchor and truncated per session (GATE-0 D8 of v1, agent.replay.
    ReplayModels); the full runs are prefilled in a spawn process pool;
  * the GAP_Z reference points (the metric-graph gap every 21 sessions over
    the previous 756) are prefilled in the pool: a date's gap depends only
    on the window ending at that date.
Everything of one run lives in data/replay_v2/<run_id>/ (ledger, features,
compute cache, review queue, intraday store, report). The live archives are
never touched. Without Ollama the Elfo is the rule-based mock
(--backend mock): such a run exercises the machinery, it does not measure
the Elfo.

CLI (from backend/):
  python -m agent.replay_v2 snapshot                     # freeze the cache
  python -m agent.replay_v2 run --snapshot SHA [--from D] [--to D]
         [--backend ollama|mock] [--intraday] [--workers P] [--run-id ID]
  python -m agent.replay_v2 trial [--sessions 60] [--snapshot SHA]
Report: python -m agent.report_v2 --ledger data/replay_v2/<run_id>/ledger.db
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import logging
import multiprocessing as mp
import signal
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from agent.config import (
    BACKEND_DIR, AgentConfigV2, epoch_config_hash, load_config_v2,
    resolve_storage_path,
)

log = logging.getLogger("agent.replay_v2")
REPLAY_V2_DIR = BACKEND_DIR / "data" / "replay_v2"
SNAPSHOTS = REPLAY_V2_DIR / "snapshots"
FULL_START = "2023-01-04"


# ── pool workers (module level for spawn) ────────────────────────────────
def _rough_full(task: Dict[str, Any]):
    from agent.data.market_cache import read_daily
    from agent.fast_loop import LiveModels
    from agent.replay import truncate_rough
    df = read_daily(task["db"], task["ticker"], task["horizon"])
    hist = df.loc[df.index >= pd.Timestamp(task["anchor"])]
    pay = LiveModels().rough(hist, task["params"], ticker=task["ticker"])
    trimmed = truncate_rough(pay, len(hist)) if pay.get("status") == "ok" \
        else None
    return (task["ticker"], [str(d.date()) for d in hist.index],
            hist["Close"].to_numpy().tolist(), trimmed)


_PANEL: Dict[str, Any] = {}


def _panel_init(db: str, tickers: List[str], horizon: str) -> None:
    from agent.data.market_cache import read_daily
    from agent.fast_loop import aligned
    frames = {t: read_daily(db, t, horizon) for t in tickers}
    _PANEL["panel"] = aligned(frames, tickers)
    _PANEL["tickers"] = tickers


def _gap_task(task: Dict[str, Any]) -> Dict[str, Optional[float]]:
    from agent.fast_loop import LiveModels, _window
    from models.allocation.graph_features import spectral_gap
    ret, hi, lo, cl = _PANEL["panel"]
    models = LiveModels()
    out = {}
    for d in task["dates"]:
        end = ret.index.get_loc(pd.Timestamp(d))
        pay = models.graph(*_window(ret, hi, lo, cl, end, task["rows"]),
                           _PANEL["tickers"], task["params"])
        out[d] = spectral_gap(pay)
    return out


# ── the run ──────────────────────────────────────────────────────────────
@dataclass
class RunPaths:
    root: Path

    def __post_init__(self):
        self.root.mkdir(parents=True, exist_ok=True)

    def __getattr__(self, name):
        files = {"ledger": "ledger.db", "features": "features.db",
                 "compute": "compute.db", "review": "review.db",
                 "intraday": "intraday.db", "report": "report",
                 "manifest": "manifest.json"}
        if name in files:
            return self.root / files[name]
        raise AttributeError(name)


def prefill_rough(suite, cfg: AgentConfigV2, db: Path, horizon: str,
                  workers: int, params: Dict[str, Any]) -> int:
    """Full-history rough runs of every ticker into the replay suite."""
    from agent.compute.engine import single_thread_blas
    key_p = json.dumps(params["rough"], sort_keys=True)
    todo = [t for t in cfg.symbols if (t, key_p) not in suite._full]
    tasks = [{"db": str(db), "ticker": t, "horizon": horizon,
              "anchor": params["rough_anchor"], "params": params["rough"]}
             for t in todo]
    single_thread_blas()
    with cf.ProcessPoolExecutor(max_workers=workers,
                                mp_context=mp.get_context("spawn")) as ex:
        for t, idx, close, trimmed in ex.map(_rough_full, tasks):
            suite._full[(t, key_p)] = (pd.DatetimeIndex(idx),
                                       np.asarray(close), trimmed)
            suite.stats["rough_full"] += 1
    return len(tasks)


def gap_dates(ret_index, sessions: List[str], p: Dict[str, Any]
              ) -> List[str]:
    need = set()
    for d in sessions:
        pos = ret_index.get_loc(pd.Timestamp(d))
        for k in range(1, p["gap_ref_points"] + 1):
            end = pos - k * p["gap_ref_step"]
            if end >= p["graph_rows"] - 1:
                need.add(str(ret_index[end].date()))
    return sorted(need)


def prefill_gaps(cfg: AgentConfigV2, store, db: Path, horizon: str,
                 sessions: List[str], key: str, workers: int,
                 params: Dict[str, Any]) -> int:
    from agent.data.market_cache import read_daily
    from agent.fast_loop import aligned
    from agent.compute.engine import single_thread_blas
    from models.allocation.compiler import COMPILER_VERSION
    tick = list(cfg.symbols)
    ret, _h, _l, _c = aligned({t: read_daily(db, t, horizon) for t in tick},
                              tick)
    todo = [d for d in gap_dates(ret.index, sessions, params)
            if not store.scalar(d, "gap", COMPILER_VERSION, key)[0]]
    if not todo:
        return 0
    size = max(1, len(todo) // (4 * workers) + 1)
    chunks = [todo[i:i + size] for i in range(0, len(todo), size)]
    single_thread_blas()
    with cf.ProcessPoolExecutor(
            max_workers=workers, mp_context=mp.get_context("spawn"),
            initializer=_panel_init, initargs=(str(db), tick, horizon)) as ex:
        for res in ex.map(_gap_task, [{"dates": c, "rows":
                                       params["graph_rows"],
                                       "params": params["graph"]}
                                      for c in chunks]):
            for d, v in res.items():
                store.put_scalar(d, "gap", v, COMPILER_VERSION, key)
    return len(todo)


def run_replay(cfg: AgentConfigV2, snapshot_db: Path, run_id: str,
               start: Optional[str] = None, end: Optional[str] = None,
               backend=None, intraday: bool = True, workers: int = 2,
               stop: Optional[threading.Event] = None,
               suite_base=None, prefill: bool = True) -> Dict[str, Any]:
    """Replay the sessions of [start, end] of a frozen cache (resumable)."""
    from agent.compute.cache import ComputeCache
    from agent.compute.engine import ComputeEngine
    from agent.cycle_v2 import CycleDepsV2, run_cycle_v2
    from agent.data.market_cache import HistoricalCacheProvider, MarketCache
    from agent.fast_loop import (
        LiveModels, compiler_params, feature_key_v2, model_params,
    )
    from agent.feature_store import FeatureStore
    from agent.governor import elfo_v2
    from agent.ledger import Ledger
    from agent.nyse import NY, session_close
    from agent.pulse import (
        IntradayStore, PulseDeps, last_saturday, run_calibration, run_pulse,
    )
    from agent.replay import ReplayModels
    from agent.review import open_review
    t0 = time.monotonic()
    rp = RunPaths(REPLAY_V2_DIR / run_id)
    cache = MarketCache(snapshot_db, readonly=True)
    symbols = list(cfg.symbols)
    all_days = sorted({str(d.date()) for d in cache.daily(symbols[0]).index})
    horizon = end or all_days[-1]
    provider = HistoricalCacheProvider(cache, symbols, horizon)
    sessions = [str(d) for d in provider.sessions(symbols)]
    sessions = [d for d in sessions if (start is None or d >= start)
                and d <= horizon]
    ns = f"replay:{Path(snapshot_db).stem}"
    params = model_params(cfg)
    store = FeatureStore(rp.features)
    suite = ReplayModels(suite_base or LiveModels(), provider,
                         params["rough_anchor"])
    pre = {"rough": 0, "gaps": 0}
    if prefill:
        pre["rough"] = prefill_rough(suite, cfg, snapshot_db, horizon,
                                     workers, params)
        pre["gaps"] = prefill_gaps(cfg, store, snapshot_db, horizon,
                                   sessions, feature_key_v2(cfg, ns),
                                   workers, params)
    log.info("prefill: %s (%.0f s)", pre, time.monotonic() - t0)
    engine = ComputeEngine(snapshot_db, params, compiler_params(cfg),
                           ComputeCache(rp.compute), workers=0, suite=suite)
    ledger = Ledger(rp.ledger)
    review = open_review(cfg, path=rp.review)
    intra = IntradayStore(rp.intraday)
    if backend is None:
        from agent.eval.mock_backend import RuleBasedBackendV2
        backend = RuleBasedBackendV2()
    pos = {d: i for i, d in enumerate(sessions)}

    def nxt(d):
        i = pos[d]
        return sessions[i + 1] if i + 1 < len(sessions) else \
            str(pd.Timestamp(d) + pd.offsets.BDay(1))[:10]
    deps = CycleDepsV2(cfg, ledger, store, provider, engine,
                       elfo_v2(backend, cfg), nxt, review=review, stop=stop,
                       namespace=ns)
    pdeps = PulseDeps(cfg, ledger, store, provider, intra, review,
                      namespace=ns)
    h60_days = {str(pd.Timestamp(x).tz_convert(NY).date())
                for x in cache.h60(symbols[0]).index}
    status: Dict[str, int] = {}
    pulses = cals = 0
    try:
        for i, d in enumerate(sessions):
            if stop is not None and stop.is_set():
                break
            if intraday and d in h60_days:
                sat = last_saturday(d)
                cur = intra.calibration(d)
                if cur is None or cur["calibration_date"] < sat:
                    try:
                        run_calibration(cfg, cache, intra, sat)
                        cals += 1
                    except ValueError as exc:
                        log.info("no calibration for %s: %s", sat, exc)
                # the live 15:33 run, or close + grace on a half day
                # (the pulse refuses a later time, as live)
                ts = min(pd.Timestamp(f"{d} 15:33", tz=NY),
                         pd.Timestamp(session_close(d)) + pd.Timedelta(
                             minutes=cfg.pulse.grace_minutes)
                         ).to_pydatetime()
                res = run_pulse(pdeps, ts)
                pulses += int(res.get("status") == "done")
            out = run_cycle_v2(deps, d)
            status[out["status"]] = status.get(out["status"], 0) + 1
            if (i + 1) % 10 == 0 or i + 1 == len(sessions):
                log.info("session %d/%d %s: %s (%.0f s)", i + 1,
                         len(sessions), d, out["status"],
                         time.monotonic() - t0)
    finally:
        engine.close()
        for c in (ledger, store, review, intra, cache):
            c.close()
    info = {"run_id": run_id, "snapshot": str(snapshot_db),
            "window": [sessions[0], sessions[-1]] if sessions else None,
            "n_sessions": len(sessions), "status": status,
            "intraday": intraday, "pulse_runs": pulses,
            "calibrations": cals, "prefill": pre,
            "rough": dict(suite.stats),
            "backend": getattr(backend, "fingerprint", lambda: "?")(),
            "config_hash": epoch_config_hash(cfg),
            "seconds": round(time.monotonic() - t0, 1),
            "finished_utc": datetime.now(timezone.utc).isoformat(),
            "paths": {k: str(getattr(rp, k)) for k in (
                "ledger", "features", "review", "intraday")}}
    rp.manifest.write_text(json.dumps(info, indent=2) + "\n")
    return info


def freeze_snapshot(cfg: AgentConfigV2) -> str:
    from agent.data.market_cache import MarketCache, frozen_copy
    cache = MarketCache(resolve_storage_path(
        cfg.storage.market_cache_db, cfg.storage.market_cache_db_env),
        readonly=True)
    try:
        sha, _path = frozen_copy(cache, SNAPSHOTS)
    finally:
        cache.close()
    return sha


def _stop_on_signals() -> threading.Event:
    stop = threading.Event()

    def on_signal(signum, _frame):
        log.info("signal %s: finishing the current session", signum)
        stop.set()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, on_signal)
    return stop


def _backend(name: str, cfg: AgentConfigV2):
    if name == "mock":
        from agent.eval.mock_backend import RuleBasedBackendV2
        return RuleBasedBackendV2()
    if not cfg.llm.pinned_fingerprint:
        raise SystemExit("no pinned model fingerprint: run `python -m "
                         "agent.llm.setup --create --pin` on the GPU host")
    from services.local_llm import default_backend
    return default_backend()


def main(argv: Optional[List[str]] = None) -> int:
    from agent.report_v2 import build_report_v2, write_outputs
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(message)s")
    ap = argparse.ArgumentParser(description="Elfo v2 replay")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("snapshot", help="freeze the market cache")
    for name in ("run", "trial"):
        p = sub.add_parser(name)
        p.add_argument("--snapshot", required=(name == "run"))
        p.add_argument("--workers", type=int, default=None)
        if name == "run":
            p.add_argument("--from", dest="start", default=FULL_START)
            p.add_argument("--to", dest="end", default=None)
            p.add_argument("--backend", choices=("ollama", "mock"),
                           default="ollama")
            p.add_argument("--intraday", action="store_true")
            p.add_argument("--run-id", default=None)
        else:
            p.add_argument("--sessions", type=int, default=60)
    args = ap.parse_args(argv)
    cfg = load_config_v2()
    if args.cmd == "snapshot":
        print(freeze_snapshot(cfg))
        return 0
    sha = args.snapshot or freeze_snapshot(cfg)
    db = SNAPSHOTS / f"{sha}.db"
    if not db.exists():
        raise SystemExit(f"unknown snapshot {sha!r} (in {SNAPSHOTS})")
    workers = args.workers or cfg.compute.workers()
    stop = _stop_on_signals()
    if args.cmd == "trial":
        from agent.data.market_cache import MarketCache
        c = MarketCache(db, readonly=True)
        days = sorted({str(d.date()) for d in c.daily(cfg.symbols[0]).index})
        c.close()
        start, end, backend, intr = days[-args.sessions], days[-1], "mock", \
            True
        run_id = f"trial-{sha[:12]}-{args.sessions}"
    else:
        start, end, backend, intr = args.start, args.end, args.backend, \
            args.intraday
        run_id = args.run_id or \
            f"{sha[:12]}-{epoch_config_hash(cfg)[:8]}-{backend}"
    info = run_replay(cfg, db, run_id, start, end, _backend(backend, cfg),
                      intr, workers, stop)
    rep = build_report_v2(Path(info["paths"]["ledger"]), cfg)
    info["report"] = write_outputs(rep, REPLAY_V2_DIR / run_id / "report")
    print(json.dumps(info, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
