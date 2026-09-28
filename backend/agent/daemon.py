"""
agent/daemon.py — the Execution Agent daemon (a separate process, not a
scheduler of server.py).
================================================================================
    cd backend && ../venv/bin/python -m agent.daemon          # scheduler
    cd backend && ../venv/bin/python -m agent.daemon --once --as-of 2026-09-25
    cd backend && ../venv/bin/python -m agent.daemon --rearm B
    cd backend && ../venv/bin/python -m agent.daemon --repin-model

Scheduling: BlockingScheduler, CronTrigger(day_of_week="mon-fri", hour=17,
minute=30, timezone="America/New_York"), coalesce, misfire grace 6 h,
max_instances 1. With "enabled": false the daemon logs and exits 0. A
heartbeat is written every 60 s. On SIGTERM the running cycle finishes its
current (atomic, idempotent) step and the process exits.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from datetime import datetime, timezone
from typing import List, Optional

from agent.config import AgentConfig, load_config, resolve_storage_path
from agent.cycle import BOOKS, CycleDeps, run_cycle
from agent.feature_store import FeatureStore
from agent.ledger import Ledger
from agent.nyse import NY, is_session, next_session, session_of

log = logging.getLogger("agent.daemon")


def build_trigger(cfg: AgentConfig):
    from apscheduler.triggers.cron import CronTrigger
    s = cfg.schedule
    return CronTrigger(day_of_week=s.day_of_week, hour=s.hour,
                       minute=s.minute, timezone=s.timezone)


def open_stores(cfg: AgentConfig):
    ledger = Ledger(resolve_storage_path(cfg.storage.ledger_db,
                                         cfg.storage.ledger_db_env))
    store = FeatureStore(resolve_storage_path(cfg.storage.features_db,
                                              cfg.storage.features_db_env))
    return ledger, store


def live_deps(cfg: AgentConfig, ledger: Ledger, store: FeatureStore,
              stop: Optional[threading.Event] = None) -> CycleDeps:
    from agent.fast_loop import LiveModels
    from agent.providers import YahooProvider
    from services.local_llm import default_backend
    provider = YahooProvider()
    provider.refresh(list(cfg.universe.symbols), cfg.costs.fx_symbol)
    return CycleDeps(cfg, ledger, store, provider, LiveModels(),
                     default_backend(),
                     next_session=lambda d: str(next_session(d)), stop=stop)


def run_once(as_of: Optional[str] = None,
             cfg: Optional[AgentConfig] = None,
             stop: Optional[threading.Event] = None) -> dict:
    cfg = cfg or load_config()
    day = as_of or str(session_of(datetime.now(timezone.utc)))
    if not is_session(day):
        log.info("%s is not an NYSE session: nothing to do", day)
        return {"as_of": day, "status": "not_a_session"}
    ledger, store = open_stores(cfg)
    try:
        return run_cycle(live_deps(cfg, ledger, store, stop), day)
    finally:
        ledger.close()
        store.close()


def rearm(book: str, cfg: Optional[AgentConfig] = None) -> None:
    cfg = cfg or load_config()
    if book not in BOOKS:
        raise SystemExit(f"unknown book {book!r}; expected one of {BOOKS}")
    ledger, store = open_stores(cfg)
    try:
        ledger.rearm(book)
        log.info("book %s re-armed", book)
    finally:
        ledger.close()
        store.close()


def repin_model() -> int:
    from agent.llm import setup as llm_setup
    return llm_setup.main(["--pin"])


def serve(cfg: AgentConfig) -> int:
    from apscheduler.schedulers.blocking import BlockingScheduler
    stop = threading.Event()
    ledger, store = open_stores(cfg)
    ledger.heartbeat(os.getpid(), note="started")

    def beat() -> None:
        while not stop.wait(cfg.schedule.heartbeat_s):
            ledger.heartbeat(os.getpid(), note="alive")

    def job() -> None:
        try:
            res = run_once(cfg=load_config(), stop=stop)
            log.info("cycle: %s", res)
        except Exception:                          # never kill the daemon
            log.exception("cycle failed")

    sched = BlockingScheduler(timezone=NY)
    sched.add_job(job, build_trigger(cfg), id="elfo_cycle",
                  coalesce=cfg.schedule.coalesce,
                  misfire_grace_time=cfg.schedule.misfire_grace_time_s,
                  max_instances=cfg.schedule.max_instances)

    def on_term(signum, _frame) -> None:
        log.info("signal %s: finishing the current step, then exiting",
                 signum)
        stop.set()
        threading.Thread(target=lambda: sched.shutdown(wait=True),
                         daemon=True).start()

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    threading.Thread(target=beat, daemon=True).start()
    try:
        sched.start()
    finally:
        stop.set()
        ledger.heartbeat(os.getpid(), note="stopped")
        ledger.close()
        store.close()
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(message)s")
    ap = argparse.ArgumentParser(description="Execution Agent (Elfo)")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--as-of", default=None)
    ap.add_argument("--rearm", default=None, metavar="BOOK")
    ap.add_argument("--repin-model", action="store_true")
    args = ap.parse_args(argv)
    cfg = load_config()
    if args.rearm:
        rearm(args.rearm, cfg)
        return 0
    if args.repin_model:
        return repin_model()
    if not cfg.enabled:
        log.info("agent disabled (agent_config.json enabled=false): exit")
        return 0
    if args.once:
        log.info("cycle: %s", run_once(args.as_of, cfg))
        return 0
    return serve(cfg)


if __name__ == "__main__":
    sys.exit(main())
