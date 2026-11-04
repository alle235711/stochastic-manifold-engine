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

Elfo DSS v2 (--v2, agent_config_v2.json): one BlockingScheduler with a
ThreadPoolExecutor(2) and five jobs, each max_instances = 1:
    eod          Mon-Fri 17:30 New York: market-cache refresh, v2 cycle (a
                 filelock on the ledger makes two EOD runs impossible);
    eod_recovery Mon-Fri 19:00 New York: the EOD again, only for a session
                 that has no cycle record at all (the 17:30 run raised);
    pulse        Mon-Fri 10:33..15:33 New York: 60m refresh + Fast-Pulse
                 (misfire grace PULSE_MISFIRE_GRACE_S);
    calibration  Saturday 10:00 New York: weekly pulse calibration;
    heartbeat    every heartbeat_s seconds.
Every job opens its own SQLite connections (busy_timeout from the config),
so the EOD and the pulse can run concurrently on the two threads; every job
is guarded (an exception is logged, the daemon goes on). The EOD's session
is the latest one whose close + pulse.grace_minutes has passed; an explicit
--as-of before that point is refused (session_not_closed).
    cd backend && ../venv/bin/python -m agent.daemon --v2
    cd backend && ../venv/bin/python -m agent.daemon --v2 --once [--as-of D]
    cd backend && ../venv/bin/python -m agent.daemon --v2 --pulse-once
    cd backend && ../venv/bin/python -m agent.daemon --v2 --calibrate DATE
    cd backend && ../venv/bin/python -m agent.daemon --v2 --rearm B

Intraday Sniper (--sniper TICKER, sniper_config.json): a separate process
with its own scheduler, lock and database (agent/sniper/daemon.py); it is
dispatched before any v1/v2 code and never touches the v2 jobs.
    cd backend && ../venv/bin/python -m agent.daemon --sniper AAPL --no-llm
    cd backend && ../venv/bin/python -m agent.daemon --sniper AAPL --once \\
        --at "2026-09-30 11:03"
    cd backend && ../venv/bin/python -m agent.daemon --sniper AAPL \\
        --interval 5m --backend none        # + simulated signals (5m)
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from agent.config import AgentConfig, load_config, resolve_storage_path
from agent.cycle import BOOKS, CycleDeps, run_cycle
from agent.feature_store import FeatureStore
from agent.ledger import Ledger
from agent.nyse import (
    NY, is_session, next_session, session_close, session_of,
)

log = logging.getLogger("agent.daemon")

# v2 scheduling constants (agent_config_v2.json is frozen with the epoch)
PULSE_MISFIRE_GRACE_S = 3000    # < the 3600 s between two hh:33 pulses
RECOVERY_HOUR, RECOVERY_MINUTE = 19, 0      # New York, EOD days
RECOVERY_WINDOW = timedelta(hours=12)       # the close of this evening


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
    ap.add_argument("--v2", action="store_true",
                    help="Elfo DSS v2 (agent_config_v2.json)")
    ap.add_argument("--pulse-once", action="store_true")
    ap.add_argument("--calibrate", default=None, metavar="DATE")
    ap.add_argument("--sniper", default=None, metavar="TICKER",
                    help="Intraday Sniper (sniper_config.json), a separate "
                    "process")
    ap.add_argument("--no-llm", action="store_true",
                    help="sniper: deterministic books only (no LLM client)")
    ap.add_argument("--at", default=None, metavar="'YYYY-MM-DD HH:MM'",
                    help="sniper --once: New York time of the step")
    ap.add_argument("--db", default=None, help="sniper database")
    ap.add_argument("--interval", default=None, choices=("5m", "15m"),
                    help="sniper: interval of the simulated signals "
                    "(default: sniper_signals_config.json, 5m)")
    ap.add_argument("--backend", default=None, choices=("none", "ollama"),
                    help="sniper: book S backend (none = --no-llm)")
    args = ap.parse_args(argv)
    if args.sniper:
        from agent.sniper.daemon import main_from_daemon
        return main_from_daemon(args)
    if args.v2:
        return main_v2(args)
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


# ── Elfo DSS v2 ──────────────────────────────────────────────────────────
def _paths_v2(cfg):
    from agent.readonly_v2 import Paths
    return Paths.of(cfg)


def open_ledger_v2(cfg) -> Ledger:
    led = Ledger(_paths_v2(cfg).ledger)
    led._conn.execute(f"PRAGMA busy_timeout={cfg.storage.busy_timeout_ms}")
    return led


def open_features_v2(cfg) -> FeatureStore:
    st = FeatureStore(_paths_v2(cfg).features)
    st._conn.execute(f"PRAGMA busy_timeout={cfg.storage.busy_timeout_ms}")
    return st


def open_cache_v2(cfg, readonly: bool = False):
    from agent.data.market_cache import MarketCache
    return MarketCache(_paths_v2(cfg).market, cfg.storage.busy_timeout_ms,
                       readonly=readonly)


def _grace_v2(cfg) -> timedelta:
    return timedelta(minutes=cfg.pulse.grace_minutes)


def run_eod_v2(as_of: Optional[str] = None, cfg=None,
               stop: Optional[threading.Event] = None,
               refresh: bool = True, backend=None,
               suite: str = "agent.fast_loop:LiveModels",
               now: Optional[datetime] = None) -> dict:
    """One v2 EOD: cache refresh, then the cycle, both under the ledger
    lock. An `as_of` whose close + grace has not passed is refused before
    anything is opened or written (status session_not_closed)."""
    from filelock import FileLock
    from agent.compute.cache import ComputeCache
    from agent.compute.engine import ComputeEngine
    from agent.config import load_config_v2, resolve_storage_path
    from agent.cycle_v2 import CycleDepsV2, run_cycle_v2
    from agent.data.market_cache import (
        CacheProvider, refresh_daily, refresh_h60,
    )
    from agent.fast_loop import compiler_params, model_params
    from agent.governor import elfo_v2
    from agent.review import open_review
    cfg = cfg or load_config_v2()
    now = now or datetime.now(timezone.utc)
    g = _grace_v2(cfg)
    day = as_of or str(session_of(now, g))
    if not is_session(day):
        return {"as_of": day, "status": "not_a_session"}
    if now < session_close(day) + g:
        return {"as_of": day, "status": "session_not_closed"}
    syms = list(cfg.symbols)
    cache = open_cache_v2(cfg)
    ledger = store = review = engine = None
    try:
        ledger, store = open_ledger_v2(cfg), open_features_v2(cfg)
        review = open_review(cfg)
        s = cfg.storage
        engine = ComputeEngine(
            cache.path, model_params(cfg), compiler_params(cfg),
            ComputeCache(resolve_storage_path(s.compute_cache_db,
                                              s.compute_cache_db_env),
                         s.busy_timeout_ms),
            workers=cfg.compute.workers(), chunk_size=cfg.compute.chunk_size,
            task_timeout_s=cfg.compute.task_timeout_s, suite=suite)
        if backend is None:
            from services.local_llm import default_backend
            backend = default_backend()
        lock = FileLock(str(ledger.path) + ".eod.lock")
        with lock.acquire(timeout=5):
            if refresh:
                refresh_daily(cache, syms + [cfg.costs.fx_symbol], grace=g)
                refresh_h60(cache, syms, period=cfg.pulse.download_period,
                            grace=g)
            deps = CycleDepsV2(cfg, ledger, store,
                               CacheProvider(cache, syms), engine,
                               elfo_v2(backend, cfg, stop=stop),
                               lambda d: str(next_session(d)),
                               review=review, stop=stop)
            out = run_cycle_v2(deps, day)
            out["engine"] = engine.stats.as_dict()
            out["engine"].pop("data_quality", None)
            return out
    finally:
        if engine is not None:
            engine.close()
        for c in (ledger, store, review, cache):
            if c is not None:
                c.close()


def run_eod_recovery_v2(cfg=None, stop: Optional[threading.Event] = None,
                        now: Optional[datetime] = None, **eod_kw) -> dict:
    """The 19:00 New York recovery of a session day: the EOD of the session
    closed this evening is run again when it left no cycle record at all
    (the 17:30 job died on an exception, e.g. in the refresh, before
    recording anything). Any other record means the EOD ran and is left
    alone, with one exception under protocol v4
    (`hardening.noop_stale_retry`): a session whose records are all
    `noop_stale` is run again after a new cache refresh, the same evening
    only (RECOVERY_WINDOW: before the next Open)."""
    from filelock import Timeout
    from agent.config import load_config_v2
    cfg = cfg or load_config_v2()
    now = now or datetime.now(timezone.utc)
    day = session_of(now, _grace_v2(cfg))
    if now - session_close(day) > RECOVERY_WINDOW:      # e.g. a holiday
        return {"as_of": str(day), "status": "not_a_session"}
    led = open_ledger_v2(cfg)
    try:
        recs = led.cycles_on(str(day))
    finally:
        led.close()
    retry = cfg.hardening is not None and cfg.hardening.noop_stale_retry \
        and all(r["status"] == "noop_stale" for r in recs)
    if recs and not retry:
        return {"as_of": str(day), "status": "recorded",
                "records": {r["book"]: r["status"] for r in recs}}
    try:
        out = run_eod_v2(str(day), cfg, stop=stop, now=now, **eod_kw)
    except Timeout:                  # an EOD (17:30, --once) is running
        return {"as_of": str(day), "status": "eod_running"}
    return {**out, "recovery": True}


def run_pulse_v2(cfg=None, now: Optional[datetime] = None,
                 refresh: bool = True) -> dict:
    from agent.config import load_config_v2
    from agent.data.market_cache import CacheProvider, refresh_h60
    from agent.pulse import (
        IntradayStore, PulseDeps, email_notifier, run_pulse,
    )
    from agent.review import open_review
    cfg = cfg or load_config_v2()
    syms = list(cfg.symbols)
    cache = open_cache_v2(cfg)
    ledger, store = open_ledger_v2(cfg), open_features_v2(cfg)
    intra = IntradayStore(_paths_v2(cfg).intraday,
                          cfg.storage.busy_timeout_ms)
    review = open_review(cfg)
    g = _grace_v2(cfg)

    def do_refresh(t):
        refresh_h60(cache, syms, t, period=cfg.pulse.download_period,
                    grace=g)
    try:
        deps = PulseDeps(cfg, ledger, store,
                         CacheProvider(cache, syms, cfg.costs.fx_symbol, g),
                         intra, review,
                         refresh=do_refresh if refresh else None,
                         notify=email_notifier(cfg))
        return run_pulse(deps, now)
    finally:
        for c in (ledger, store, intra, review, cache):
            c.close()


def run_calibration_v2(cfg=None, day: Optional[str] = None) -> dict:
    from agent.config import load_config_v2
    from agent.pulse import IntradayStore, run_calibration
    cfg = cfg or load_config_v2()
    day = day or str(datetime.now(NY).date())
    cache = open_cache_v2(cfg, readonly=True)
    intra = IntradayStore(_paths_v2(cfg).intraday,
                          cfg.storage.busy_timeout_ms)
    try:
        cal = run_calibration(cfg, cache, intra, day)
        return {k: cal[k] for k in ("calibration_date", "window", "z_star",
                                    "b_star", "version")}
    finally:
        intra.close()
        cache.close()


def build_scheduler_v2(cfg, stop: threading.Event):
    """BlockingScheduler, ThreadPoolExecutor(2), the five v2 jobs. The
    pulse alone has a misfire grace below one pulse interval (a pulse
    coalesced after a suspension never reaches the EOD); the others keep
    schedule.misfire_grace_time_s."""
    from apscheduler.executors.pool import ThreadPoolExecutor
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger
    from filelock import Timeout
    s = cfg.schedule
    sched = BlockingScheduler(
        timezone=NY,
        executors={"default": ThreadPoolExecutor(s.executor_threads)},
        job_defaults={"coalesce": s.coalesce, "max_instances":
                      s.max_instances,
                      "misfire_grace_time": s.misfire_grace_time_s})

    def guarded(name, fn):
        def job():
            try:
                res = fn()
                if res is not None:
                    log.info("%s: %s", name, res)
            except Exception as exc:               # never kill the daemon
                log.exception("%s failed", name)
                if cfg.hardening is not None:
                    record_incident(cfg, name, exc)
        return job

    def heartbeat():
        led = open_ledger_v2(cfg)
        try:
            led.heartbeat(os.getpid(), note="alive")
        finally:
            led.close()

    def eod():
        try:
            return run_eod_v2(stop=stop)
        except Timeout:              # the recovery or a --once holds it
            return {"status": "eod_running"}
    sched.add_job(guarded("eod", eod),
                  CronTrigger(day_of_week=s.eod_day_of_week, hour=s.eod_hour,
                              minute=s.eod_minute, timezone=s.timezone),
                  id="elfo_v2_eod")
    sched.add_job(guarded("eod_recovery",
                          lambda: run_eod_recovery_v2(stop=stop)),
                  CronTrigger(day_of_week=s.eod_day_of_week,
                              hour=RECOVERY_HOUR, minute=RECOVERY_MINUTE,
                              timezone=s.timezone),
                  id="elfo_v2_eod_recovery")
    sched.add_job(guarded("pulse", lambda: run_pulse_v2()),
                  CronTrigger(day_of_week=s.pulse_day_of_week,
                              hour=s.pulse_hours, minute=s.pulse_minute,
                              timezone=s.timezone), id="elfo_v2_pulse",
                  misfire_grace_time=min(s.misfire_grace_time_s,
                                         PULSE_MISFIRE_GRACE_S))
    sched.add_job(guarded("calibration", lambda: run_calibration_v2()),
                  CronTrigger(day_of_week=s.calibration_day_of_week,
                              hour=s.calibration_hour,
                              minute=s.calibration_minute,
                              timezone=s.timezone), id="elfo_v2_calibration")
    sched.add_job(guarded("heartbeat", heartbeat), "interval",
                  seconds=s.heartbeat_s, id="elfo_v2_heartbeat")
    return sched


def serve_v2(cfg) -> int:
    stop = threading.Event()
    sched = build_scheduler_v2(cfg, stop)

    def on_term(signum, _frame) -> None:
        log.info("signal %s: finishing the current step, then exiting",
                 signum)
        stop.set()
        threading.Thread(target=lambda: sched.shutdown(wait=True),
                         daemon=True).start()
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    led = open_ledger_v2(cfg)
    led.heartbeat(os.getpid(), note="started")
    led.close()
    try:
        sched.start()
    finally:
        stop.set()
        led = open_ledger_v2(cfg)
        led.heartbeat(os.getpid(), note="stopped")
        led.close()
    return 0


def incident_log_path(cfg) -> Path:
    """Append-only JSONL of the daemon's job failures (protocol v4), next to
    the v2 ledger: the measurement layer (agent.measure_v4) counts it."""
    led = _paths_v2(cfg).ledger
    return Path(led).with_name(Path(led).stem + ".incidents.jsonl")


def record_incident(cfg, job: str, exc: BaseException,
                    now: Optional[datetime] = None) -> None:
    """One JSON line per failed job (LookAheadError is its own kind).
    Never raises: a logging failure must not hide the original one."""
    import json
    from agent.providers import LookAheadError
    try:
        now = now or datetime.now(timezone.utc)
        row = {"ts": now.isoformat(timespec="seconds"), "job": job,
               "kind": "look_ahead_error" if isinstance(exc, LookAheadError)
               else "job_exception", "type": type(exc).__name__,
               "message": str(exc)[:500]}
        path = incident_log_path(cfg)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    except Exception:                                  # noqa: BLE001
        log.exception("could not record the incident of %s", job)


def fingerprint_guard_v2(cfg) -> Optional[str]:
    """Protocol v4 (`hardening.require_pinned_fingerprint`): the reason why
    the v2 daemon must not run, or None. An unpinned model cannot detect a
    silent change of weights, and the epoch identity would carry
    `model_fingerprint: null`."""
    h = cfg.hardening
    if h is not None and h.require_pinned_fingerprint \
            and not cfg.llm.pinned_fingerprint:
        return ("llm.pinned_fingerprint is null: pin it first with "
                "`python -m agent.daemon --v2 --repin-model` (protocol v4; "
                "docs/agent_v2/EPOCH_V4_RUNBOOK.md)")
    return None


def repin_model_v2() -> int:
    """`--v2 --repin-model`: write the observed fingerprint of the local
    Ollama model into agent_config_v2.json (llm.pinned_fingerprint). It
    changes the epoch config hash, hence the epoch id: run it before the
    first cycle of the epoch. Nothing else is started."""
    from agent.llm import setup as llm_setup
    return llm_setup.pin_v2()


def main_v2(args) -> int:
    import json
    from agent.config import load_config_v2
    from agent.readonly_v2 import BOOKS_V2
    if args.repin_model:
        return repin_model_v2()
    cfg = load_config_v2()
    if args.rearm:
        if args.rearm not in BOOKS_V2:
            raise SystemExit(f"unknown book {args.rearm!r}; expected one "
                             f"of {BOOKS_V2}")
        led = open_ledger_v2(cfg)
        try:
            led.rearm(args.rearm)
        finally:
            led.close()
        log.info("v2 book %s re-armed", args.rearm)
        return 0
    if args.calibrate:
        print(json.dumps(run_calibration_v2(cfg, args.calibrate)))
        return 0
    if not cfg.enabled:
        log.info("agent v2 disabled (agent_config_v2.json enabled=false): "
                 "exit")
        return 0
    why = fingerprint_guard_v2(cfg)
    if why is not None:
        log.error("agent v2 refuses to run: %s", why)
        return 2
    if args.pulse_once:
        print(json.dumps(run_pulse_v2(cfg), default=str))
        return 0
    if args.once:
        print(json.dumps(run_eod_v2(args.as_of, cfg), default=str))
        return 0
    return serve_v2(cfg)


if __name__ == "__main__":
    sys.exit(main())
