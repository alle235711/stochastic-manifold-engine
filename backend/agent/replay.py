"""
agent/replay.py — historical replay of the books C, A and B (Phase 5).
================================================================================
The SAME cycle as live (agent.cycle.run_cycle) over a frozen data snapshot
(providers.HistoricalProvider: no bar after as_of is ever served, asserted),
in two separable and resumable passes:

  pass 1 — features: models -> Compiler for every session of the window,
           stored once in the feature store (AGENT_FEATURES_DB, default
           backend/data/agent_features.db) under the namespace
           "replay:<snapshot>", so replay rows never mix with live ones;
           sessions already stored are skipped (resume);
  pass 2 — books: run_cycle per session on a ledger of its own
           (backend/data/replay/<run_id>.db) with the Elfo; the Fast Loop
           reads the pass-1 records only (cache-only: a missing record is an
           error, never a silent recomputation, and no model is ever called);
           cycles are idempotent on (as_of, book), so a restart resumes at
           the first unfinished one.

Rough volatility (GATE-0 D8): computed ONCE per ticker on the whole history
since the anchor; the payload of a session is the truncation of the per-day
series the Compiler reads (trailing H_ret and SE, trailing H_vol SNR and
identifiability, regime states). They are causal: trailing windows, the
H_vol reference period anchored at the start of the history, sequential
hysteresis; sigma_eps is a constant of the proxy. When the truncated history
would fail the entry point's data-sufficiency check the model is run
directly on it (degraded payload, exactly as a per-session run).

Window: from 2023-01-04 (common start + 252 + 252 sessions, Phase 0) to the
last session of the snapshot; sessions = dates with a bar for every symbol.

CLI (from backend/):
  python -m agent.replay snapshot [--start 2019-01-02] [--end DATE]  (network)
  python -m agent.replay features --snapshot ID [--from D] [--to D]
  python -m agent.replay books --snapshot ID [--backend ollama|mock]
                               [--run-id ID] [--from D] [--to D]
  python -m agent.replay smoke [--sessions 60] [--out DIR]
Report: python -m agent.report --ledger data/replay/<run_id>.db
"""

from __future__ import annotations

import argparse
import bisect
import json
import logging
import signal
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

import models.rough_volatility as rv
from agent.config import BACKEND_DIR, AgentConfig, config_hash, load_config
from agent.cycle import CycleDeps, run_cycle
from agent.fast_loop import feature_key, model_params, run_fast_loop
from agent.feature_store import FeatureStore
from agent.ledger import Ledger
from agent.nyse import next_session, session_of
from agent.providers import (
    FrameProvider, HistoricalProvider, fetch_history, save_snapshot,
)

log = logging.getLogger("agent.replay")

REPLAY_DIR = BACKEND_DIR / "data" / "replay"
SNAPSHOT_DIR = REPLAY_DIR / "snapshots"
DEFAULT_START = "2023-01-04"
SNAPSHOT_START = "2019-01-02"


# ── rough volatility once per ticker (D8) ────────────────────────────────
def truncate_rough(payload: Dict[str, Any], n: int) -> Dict[str, Any]:
    """The per-day series read by the Compiler, cut to the first n days."""
    tr, tv = payload["H_ret"]["trailing"], payload["H_vol"]["trailing"]
    reg = payload["regimes"]
    return {"status": payload["status"], "reason": payload.get("reason"),
            "n_days": n, "truncated_from": payload["n_days"],
            "H_ret": {"trailing": {"H": tr["H"][:n], "se": tr["se"][:n]}},
            "H_vol": {"trailing": {"snr": tv["snr"][:n],
                                   "identifiable": tv["identifiable"][:n]}},
            "diagnostics": {"sigma_eps": payload["diagnostics"]["sigma_eps"]},
            "regimes": {"H_vol": {"state": reg["H_vol"]["state"][:n]},
                        "H_ret": {"state": reg["H_ret"]["state"][:n]}}}


def rough_ready(df: pd.DataFrame, params: Dict[str, Any]) -> bool:
    """The data-sufficiency test of run_rough_volatility on df (exact)."""
    p = dict(rv._DEFAULTS)
    p.update({k: v for k, v in params.items() if v is not None})
    need = rv.MIN_EXTRA_DAYS + int(p["window"])
    arrays = [df[c].to_numpy(dtype=float) for c in ("Open", "High", "Low",
                                                    "Close")]
    pr = rv.log_vol_proxy(*arrays, proxy=p["proxy"])
    inc = rv.proxy_increments(pr["y"], pr["valid"])
    r_size = len(df) - 1 - (rv.EWMA_BURN_IN if p["standardize_returns"]
                            else 0)
    return (int(pr["valid"].sum()) >= need
            and min(r_size, int(inc["dy"].size)) >= need - 1)


class ReplayModels:
    """A model suite whose rough volatility is run once per ticker (D8)."""

    def __init__(self, base, provider: FrameProvider, anchor: str):
        self.base = base
        self.provider = provider
        self.anchor = pd.Timestamp(anchor)
        self._full: Dict[Any, Any] = {}
        self.stats = Counter()

    def _full_run(self, ticker: str, params: Dict[str, Any]):
        key = (ticker, json.dumps(params, sort_keys=True))
        if key not in self._full:
            f = self.provider.frames[ticker]
            hist = f.loc[f.index >= self.anchor]
            pay = self.base.rough(hist, params, ticker=ticker)
            trimmed = (truncate_rough(pay, len(hist))
                       if pay.get("status") == "ok" else None)
            self._full[key] = (hist.index, hist["Close"].to_numpy(), trimmed)
            self.stats["rough_full"] += 1
        return self._full[key]

    def rough(self, df: pd.DataFrame, params: Dict[str, Any],
              ticker: Optional[str] = None):
        if ticker in self.provider.frames:
            idx, close, full = self._full_run(ticker, params)
            n = len(df)
            if (full is not None and 0 < n <= len(idx)
                    and df.index.equals(idx[:n])
                    and float(df["Close"].iloc[-1]) == close[n - 1]
                    and rough_ready(df, params)):
                self.stats["rough_truncated"] += 1
                return truncate_rough(full, n)
        self.stats["rough_direct"] += 1
        return self.base.rough(df, params, ticker=ticker)

    def qd(self, *args, **kwargs):
        return self.base.qd(*args, **kwargs)

    def graph(self, *args, **kwargs):
        return self.base.graph(*args, **kwargs)


class NoModels:
    """Pass 2 guard: the books pass must never run a model."""

    def _refuse(self, *args, **kwargs):
        raise AssertionError("pass 2 called a model: features pass missing")

    rough = qd = graph = _refuse


# ── window, namespaces, run ids ──────────────────────────────────────────
def replay_sessions(provider: FrameProvider, symbols: List[str],
                    start: str = DEFAULT_START,
                    end: Optional[str] = None) -> List[str]:
    days = [str(d) for d in provider.sessions(symbols)]
    return [d for d in days if d >= start and (end is None or d <= end)]


def feature_namespace(snapshot: str) -> str:
    return f"replay:{snapshot}"


def default_run_id(snapshot: str, cfg: AgentConfig, backend: str) -> str:
    return f"{snapshot}-{config_hash(cfg)[:8]}-{backend}"


def session_stepper(sessions: List[str]) -> Callable[[str], str]:
    """Next session of the replay calendar (NYSE rules after the last)."""
    pos = {d: i for i, d in enumerate(sessions)}

    def nxt(as_of: str) -> str:
        i = pos.get(as_of)
        if i is not None and i + 1 < len(sessions):
            return sessions[i + 1]
        return str(next_session(as_of))
    return nxt


def _progress(tag: str, i: int, total: int, t0: float, every: int) -> None:
    if (i + 1) % every and i + 1 != total:
        return
    el = time.monotonic() - t0
    eta = el / (i + 1) * (total - i - 1)
    log.info("%s %d/%d  %.0fs elapsed  ~%.0fs left", tag, i + 1, total, el,
             eta)


# ── pass 1: features ─────────────────────────────────────────────────────
def run_features_pass(cfg: AgentConfig, provider: FrameProvider, models,
                      store: FeatureStore, sessions: List[str],
                      namespace: str,
                      stop: Optional[threading.Event] = None,
                      log_every: int = 25) -> Dict[str, Any]:
    from models.allocation.compiler import COMPILER_VERSION
    symbols = list(cfg.universe.symbols)
    key = feature_key(cfg, namespace)
    done = set(store.compiled_dates(COMPILER_VERSION, key))
    computed, skipped, t0 = 0, 0, time.monotonic()
    for i, d in enumerate(sessions):
        if stop is not None and stop.is_set():
            break
        if d in done:
            skipped += 1
            continue
        run_fast_loop(d, cfg, provider.bars(symbols, d), models, store,
                      namespace=namespace)
        computed += 1
        _progress("features", i, len(sessions), t0, log_every)
    return {"feature_key": key, "namespace": namespace,
            "sessions": len(sessions), "computed": computed,
            "skipped": skipped,
            "complete": computed + skipped == len(sessions),
            "elapsed_s": round(time.monotonic() - t0, 3)}


# ── pass 2: books ────────────────────────────────────────────────────────
def run_books_pass(cfg: AgentConfig, provider: FrameProvider,
                   store: FeatureStore, ledger: Ledger, backend,
                   sessions: List[str], namespace: str,
                   stop: Optional[threading.Event] = None,
                   log_every: int = 25) -> Dict[str, Any]:
    deps = CycleDeps(cfg, ledger, store, provider, NoModels(), backend,
                     next_session=session_stepper(sessions), stop=stop,
                     feature_namespace=namespace, features_cache_only=True)
    status, t0, last = Counter(), time.monotonic(), None
    for i, d in enumerate(sessions):
        if stop is not None and stop.is_set():
            break
        res = run_cycle(deps, d)
        status[res["status"]] += 1
        if res["status"] == "interrupted":
            break
        last = d
        _progress("books", i, len(sessions), t0, log_every)
    return {"sessions": len(sessions), "status": dict(status),
            "last_session": last,
            "complete": last == (sessions[-1] if sessions else None),
            "elapsed_s": round(time.monotonic() - t0, 3)}


def _write_manifest(path: Path, info: Dict[str, Any]) -> None:
    old = json.loads(path.read_text()) if path.exists() else {}
    runs = old.get("runs", []) + [info]
    path.write_text(json.dumps({**{k: v for k, v in info.items()
                                   if k != "result"}, "runs": runs},
                               indent=2) + "\n")


# ── CI smoke replay (synthetic market, fake models, rule-based LLM) ──────
def smoke(out_dir: Path, n_sessions: int = 60,
          cfg: Optional[AgentConfig] = None, seed: int = 7,
          write_report: bool = True) -> Dict[str, Any]:
    """Both passes + the report on n sessions straddling the LLM cutoff."""
    from agent.eval.mock_backend import RuleBasedBackend
    from agent.report import build_report, write_outputs
    from agent.sim import FakeModels, synthetic_frames
    cfg = cfg or load_config()
    out_dir = Path(out_dir)
    symbols = list(cfg.universe.symbols)
    frames, fx = synthetic_frames(symbols, n_days=1000, start="2021-01-04",
                                  seed=seed)
    sid = save_snapshot(frames, fx, out_dir / "snapshots",
                        {"source": "synthetic (agent.sim)", "seed": seed})
    provider = HistoricalProvider.load(out_dir / "snapshots" / sid)
    days = replay_sessions(provider, symbols, start=DEFAULT_START)
    cut = bisect.bisect_right(days, str(cfg.protocol.llm_training_cutoff))
    lo = max(0, cut - n_sessions // 2)
    sessions = days[lo:lo + n_sessions]
    ns = feature_namespace(sid)
    store = FeatureStore(out_dir / "features.db")
    ledger = Ledger(out_dir / "ledger.db")
    models = ReplayModels(FakeModels(), provider,
                          model_params(cfg)["rough_anchor"])
    try:
        p1 = run_features_pass(cfg, provider, models, store, sessions, ns)
        p2 = run_books_pass(cfg, provider, store, ledger, RuleBasedBackend(),
                            sessions, ns)
    finally:
        store.close()
        ledger.close()
    out = {"snapshot": sid, "sessions": [sessions[0], sessions[-1]],
           "n_sessions": len(sessions), "features": p1, "books": p2,
           "rough": dict(models.stats), "ledger": str(out_dir / "ledger.db")}
    if write_report:
        rep = build_report(out_dir / "ledger.db", cfg)
        out["report"] = write_outputs(rep, out_dir / "report")
    return out


# ── CLI ──────────────────────────────────────────────────────────────────
def _stop_on_signals():
    """SIGTERM/SIGINT finish the current session; returns (event, old)."""
    stop = threading.Event()

    def on_signal(signum, _frame) -> None:
        log.info("signal %s: finishing the current session", signum)
        stop.set()
    old = {s: signal.signal(s, on_signal)
           for s in (signal.SIGTERM, signal.SIGINT)}
    return stop, old


def _provider(snapshot: str) -> HistoricalProvider:
    d = SNAPSHOT_DIR / snapshot
    if not d.is_dir():
        raise SystemExit(f"unknown snapshot {snapshot!r} (in {SNAPSHOT_DIR})")
    return HistoricalProvider.load(d)


def _backend(name: str, cfg: AgentConfig):
    if name == "mock":
        from agent.eval.mock_backend import RuleBasedBackend
        return RuleBasedBackend()
    if not cfg.llm.pinned_fingerprint:
        raise SystemExit("no pinned model fingerprint in agent_config.json: "
                         "run `python -m agent.llm.setup --create --pin` "
                         "on the GPU host first")
    from services.local_llm import default_backend
    return default_backend()


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(message)s")
    ap = argparse.ArgumentParser(description="Elfo historical replay")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("snapshot", help="fetch and freeze the history")
    sp.add_argument("--start", default=SNAPSHOT_START)
    sp.add_argument("--end", default=None)
    for name in ("features", "books"):
        p = sub.add_parser(name)
        p.add_argument("--snapshot", required=True)
        p.add_argument("--from", dest="start", default=DEFAULT_START)
        p.add_argument("--to", dest="end", default=None)
        if name == "books":
            p.add_argument("--backend", choices=("ollama", "mock"),
                           default="ollama")
            p.add_argument("--run-id", default=None)
    sm = sub.add_parser("smoke", help="60-session CI smoke (synthetic)")
    sm.add_argument("--sessions", type=int, default=60)
    sm.add_argument("--out", default=str(REPLAY_DIR / "smoke"))
    args = ap.parse_args(argv)
    cfg = load_config()

    if args.cmd == "snapshot":
        end = args.end or str(session_of(datetime.now(timezone.utc)))
        frames, fx = fetch_history(cfg.universe.symbols, cfg.costs.fx_symbol,
                                   args.start, end)
        sid = save_snapshot(frames, fx, SNAPSHOT_DIR, {
            "source": "yfinance, auto_adjust=True", "start": args.start,
            "end": end, "fx_symbol": cfg.costs.fx_symbol})
        print(sid)
        return 0
    if args.cmd == "smoke":
        res = smoke(Path(args.out), args.sessions, cfg)
        print(json.dumps(res, indent=2, default=str))
        return 0

    provider = _provider(args.snapshot)
    symbols = list(cfg.universe.symbols)
    sessions = replay_sessions(provider, symbols, args.start, args.end)
    if not sessions:
        raise SystemExit("no session in the requested window")
    ns = feature_namespace(args.snapshot)
    store = FeatureStore()
    stop, old_handlers = _stop_on_signals()
    info = {"snapshot": args.snapshot, "namespace": ns,
            "window": [sessions[0], sessions[-1]],
            "n_sessions": len(sessions), "config_hash": config_hash(cfg),
            "features_db": str(store.path),
            "started_utc": datetime.now(timezone.utc).isoformat()}
    try:
        if args.cmd == "features":
            from agent.fast_loop import LiveModels
            models = ReplayModels(LiveModels(), provider,
                                  model_params(cfg)["rough_anchor"])
            res = run_features_pass(cfg, provider, models, store, sessions,
                                    ns, stop)
            res["rough"] = dict(models.stats)
            REPLAY_DIR.mkdir(parents=True, exist_ok=True)
            _write_manifest(REPLAY_DIR / f"features-{args.snapshot}.json",
                            {**info, "result": res})
        else:
            run_id = args.run_id or default_run_id(args.snapshot, cfg,
                                                   args.backend)
            backend = _backend(args.backend, cfg)
            ledger = Ledger(REPLAY_DIR / f"{run_id}.db")
            try:
                res = run_books_pass(cfg, provider, store, ledger, backend,
                                     sessions, ns, stop)
                res.update(run_id=run_id, ledger=str(ledger.path))
            finally:
                ledger.close()
            _write_manifest(REPLAY_DIR / f"{run_id}.json",
                            {**info, "run_id": run_id,
                             "backend": args.backend,
                             "ledger": str(REPLAY_DIR / f"{run_id}.db"),
                             "result": res})
    finally:
        store.close()
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
    print(json.dumps(res, indent=2, default=str))
    return 0 if res.get("complete") else 3


if __name__ == "__main__":
    sys.exit(main())
