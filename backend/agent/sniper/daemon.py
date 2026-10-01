"""
agent/sniper/daemon.py — the Intraday Sniper process (design S10).
================================================================================
A separate process with its own BlockingScheduler (New York time), one step
per closed bar at bar_end + grace (CronTrigger Mon-Fri 09-16, minutes on the
bar grid + grace; non-sessions and bars outside the session are no-ops),
its own filelock (<db>.<TICKER>.lock), its own log (.logs/agent_sniper.log).
It never touches the Elfo v2 daemon, its jobs or its databases, and never
calls the LLM after the session close.

    cd backend && ../venv/bin/python -m agent.daemon --sniper AAPL --no-llm
    cd backend && ../venv/bin/python -m agent.daemon --sniper AAPL
    cd backend && ../venv/bin/python -m agent.daemon --sniper AAPL --once \
        --at "2026-09-30 11:03" [--no-llm]

--no-llm: books BH, S0 (and the follower S0_opt) only; the LLM client is
never instantiated. Full mode: book S too, through services.local_llm on
127.0.0.1:11434 (in production an SSH tunnel to the GPU pod); when the model
does not answer, S keeps its position (llm_fallback) and is flattened at the
end of the session anyway.

First run for a ticker: 60 sessions of bars are downloaded and S0 is
calibrated on the sessions before today (agent.sniper.calibrate).

Live runs (serve and --once) require the frozen sniper protocol
(agent/protocol/sniper_protocol_v1.json): a configuration or prompt that
differs from the frozen hashes is refused (agent.sniper.protocol).
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd

from agent.data.market_cache import yf_fetcher
from agent.ledger import Ledger
from agent.nyse import NY, is_session, previous_session
from agent.sniper import data
from agent.sniper.books import SniperDeps, run_step
from agent.sniper.calibrate import calibrate
from agent.sniper.clock import utc
from agent.sniper.config import (
    backend_path, load_sniper_config, resolve_db_path,
)
from agent.sniper.protocol import require_protocol
from agent.sniper.store import SniperStore

log = logging.getLogger("agent.sniper")


def setup_logging(cfg) -> None:
    path = backend_path(cfg.storage.log_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(name)s %(levelname)s "
                            "%(message)s")
    root = logging.getLogger()
    if not any(isinstance(h, logging.FileHandler) and
               getattr(h, "baseFilename", None) == str(path)
               for h in root.handlers):
        fh = logging.FileHandler(path)
        fh.setFormatter(fmt)
        root.addHandler(fh)
    root.setLevel(logging.INFO)


def llm_backend():
    """The Ollama client (imported and built only in full mode)."""
    from services.local_llm import default_backend
    return default_backend()


def make_refresh(cfg, store: SniperStore, ticker: str, deps_ref: Dict,
                 fetcher: Callable = yf_fetcher) -> Callable:
    """Per-step download of the closed bars (target + frozen peers at the
    decision interval, target at the fill interval) and of EURUSD."""
    inst = cfg.instrument
    grace = timedelta(minutes=cfg.schedule.grace_minutes)
    peers_by_session: Dict[str, List[str]] = {}
    fx_done: Dict[str, bool] = {}

    def refresh(now, session: str) -> None:
        deps = deps_ref["deps"]
        if session not in peers_by_session:
            row = store.session(session, ticker)
            peers_by_session[session] = list(row["peers"]) if row else (
                list(inst.peers) if inst.peers is not None else
                deps.resolve_peers(ticker, inst.max_peers))
        deps.peers = peers_by_session[session]
        today = str(datetime.now(NY).date())
        have = len(store.bar_sessions(ticker, inst.interval))
        period = inst.step_period if (session == today and have >=
                                      inst.lookback_sessions + 1) \
            else inst.history_period
        out = [data.refresh_bars(store, [ticker] + deps.peers, inst.interval,
                                 inst.minutes, now, period, grace, fetcher),
               data.refresh_bars(store, [ticker], inst.fill_interval,
                                 inst.fill_minutes, now, period, grace,
                                 fetcher)]
        if session not in fx_done:
            out.append(data.refresh_fx(store, cfg.costs.fx_symbol, now,
                                       grace, fetcher=fetcher))
            fx_done[session] = True
        log.info("refresh %s: %s", session, out)
    return refresh


def build_deps(cfg, ticker: str, db: Optional[str], no_llm: bool,
               offline: bool = False, fetcher: Callable = yf_fetcher,
               backend: Any = None) -> Tuple[SniperDeps, Callable]:
    path = resolve_db_path(cfg, db)
    store = SniperStore(path, cfg.storage.busy_timeout_ms)
    ledger = Ledger(store.path)
    ledger._conn.execute(f"PRAGMA busy_timeout="
                         f"{cfg.storage.busy_timeout_ms}")
    grace = timedelta(minutes=cfg.schedule.grace_minutes)
    if not no_llm and backend is None:
        backend = llm_backend()
    deps_ref: Dict[str, Any] = {}
    deps = SniperDeps(cfg, ticker, store, ledger,
                      data.StoreBarProvider(store, grace),
                      backend=None if no_llm else backend)
    deps_ref["deps"] = deps
    if not offline:
        deps.refresh = make_refresh(cfg, store, ticker, deps_ref, fetcher)
        deps.status["fetcher"] = fetcher

    def close() -> None:
        ledger.close()
        store.close()
    return deps, close


def ensure_calibration(deps: SniperDeps, before: Optional[str] = None,
                       force: bool = False) -> Optional[Dict[str, Any]]:
    """Calibrate S0 on the sessions strictly before `before` (default:
    today) when no calibration exists for it."""
    cfg, st, tk = deps.cfg, deps.store, deps.ticker
    inst = cfg.instrument
    before = before or str(datetime.now(NY).date())
    cur = st.calibration(tk, inst.interval, before)
    if cur is not None and not force:
        return cur
    now = datetime.now(timezone.utc)
    if deps.refresh is not None:
        prev = str(previous_session(before)) if not is_session(before) \
            else before
        deps.refresh(now, prev)
    peers = deps.peers or (list(inst.peers) if inst.peers is not None else
                           deps.resolve_peers(tk, inst.max_peers))
    sess = [s for s in st.bar_sessions(tk, inst.interval) if s < before]
    need = cfg.s0.warmup_sessions + cfg.s0.calibration_sessions
    if len(sess) < need:
        raise RuntimeError(f"{tk}: {len(sess)} sessions of bars before "
                           f"{before}, calibration needs {need}")
    window = sess[-cfg.s0.calibration_sessions:]
    log.info("calibrating S0 for %s on %s .. %s", tk, window[0], window[-1])
    return calibrate(st, deps.provider, cfg, tk, peers, window)


def run_once(cfg, ticker: str, at: Optional[str], no_llm: bool,
             db: Optional[str] = None, offline: bool = False,
             fetcher: Callable = yf_fetcher, backend: Any = None
             ) -> Dict[str, Any]:
    """One step at `at` (New York "YYYY-MM-DD HH:MM", default now)."""
    from filelock import FileLock
    now = utc(pd.Timestamp(at).tz_localize(NY)) if at else \
        utc(datetime.now(timezone.utc))
    proto = require_protocol(cfg)
    deps, close = build_deps(cfg, ticker, db, no_llm, offline, fetcher,
                             backend)
    deps.protocol = proto
    lock = FileLock(f"{deps.store.path}.{ticker}.lock")
    try:
        with lock.acquire(timeout=5):
            sess = str(now.tz_convert(NY).date())
            ensure_calibration(deps, sess)
            return run_step(deps, now)
    finally:
        close()


def cron_minutes(cfg) -> str:
    m, g = cfg.instrument.minutes, cfg.schedule.grace_minutes
    return ",".join(str((k * m + g) % 60) for k in range(60 // m))


def serve(cfg, ticker: str, no_llm: bool, db: Optional[str] = None) -> int:
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger
    from filelock import FileLock
    proto = require_protocol(cfg)
    deps, close = build_deps(cfg, ticker, db, no_llm)
    deps.protocol = proto
    lock = FileLock(f"{deps.store.path}.{ticker}.lock")
    lock.acquire(timeout=5)
    stop = threading.Event()
    try:
        if deps.backend is not None:
            try:
                log.info("LLM fingerprint %s", deps.backend.fingerprint())
            except Exception as exc:              # tunnel down: fallbacks
                log.warning("LLM not reachable at start: %s", exc)
        ensure_calibration(deps)

        def job() -> None:
            if stop.is_set():
                return
            try:
                res = run_step(deps, datetime.now(timezone.utc))
                log.info("step %s: %s", ticker, json.dumps(res, default=str))
            except Exception:                     # never kill the daemon
                log.exception("sniper step failed")
        sched = BlockingScheduler(timezone=NY)
        sched.add_job(job, CronTrigger(day_of_week="mon-fri", hour="9-16",
                                       minute=cron_minutes(cfg),
                                       timezone=cfg.schedule.timezone),
                      id=f"sniper_{ticker}", coalesce=True, max_instances=1,
                      misfire_grace_time=cfg.schedule.misfire_grace_time_s)

        def on_term(signum, _frame) -> None:
            log.info("signal %s: finishing the current step, then exiting",
                     signum)
            stop.set()
            threading.Thread(target=lambda: sched.shutdown(wait=True),
                             daemon=True).start()
        signal.signal(signal.SIGTERM, on_term)
        signal.signal(signal.SIGINT, on_term)
        log.info("sniper %s started (%s, cron minutes %s)", ticker,
                 "no-llm" if no_llm else "full", cron_minutes(cfg))
        sched.start()
    finally:
        lock.release()
        close()
    return 0


def main_from_daemon(args) -> int:
    """Entry from `python -m agent.daemon --sniper TICKER ...`."""
    cfg = load_sniper_config()
    setup_logging(cfg)
    ticker = args.sniper.strip().upper()
    if args.once:
        print(json.dumps(run_once(cfg, ticker, args.at, args.no_llm,
                                  getattr(args, "db", None)),
                         default=str))
        return 0
    return serve(cfg, ticker, args.no_llm, getattr(args, "db", None))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Intraday Sniper (simulated)")
    ap.add_argument("--sniper", "--ticker", dest="sniper", required=True)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--at", default=None)
    ap.add_argument("--db", default=None)
    return main_from_daemon(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
