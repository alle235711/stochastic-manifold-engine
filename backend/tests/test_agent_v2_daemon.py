"""
Elfo DSS v2, Phase 7.1 — the v2 daemon: one scheduler with a
ThreadPoolExecutor(2) and four jobs (EOD 17:30, pulse 10:33..15:33,
calibration Saturday 10:00, heartbeat), each max_instances = 1; the EOD
under a filelock (a second concurrent EOD is refused); SQLite busy_timeout;
the CLI (disabled exit, re-arm) and one EOD end to end on a synthetic
cache with the mock Elfo and fake models.
"""

import threading
from datetime import datetime

import pytest
from filelock import FileLock, Timeout

from agent import daemon
from agent.eval.mock_backend import RuleBasedBackendV2
from agent.nyse import NY
from agent_v2_helpers import synthetic_cache, v2_config


@pytest.fixture
def v2env(tmp_path, monkeypatch):
    for env, name in (("AGENT_V2_LEDGER_DB", "ledger.db"),
                      ("AGENT_V2_FEATURES_DB", "features.db"),
                      ("AGENT_V2_INTRADAY_DB", "intraday.db"),
                      ("AGENT_V2_REVIEW_DB", "review.db"),
                      ("AGENT_V2_COMPUTE_CACHE_DB", "compute.db"),
                      ("AGENT_MARKET_CACHE_DB", "mc.db")):
        monkeypatch.setenv(env, str(tmp_path / name))
    cfg = v2_config(tmp_path, updates={"compute": {"max_workers": 1}})
    cache, frames, _fx = synthetic_cache(tmp_path / "mc.db", n_days=1000)
    days = [str(d.date()) for d in frames["T00"].index]
    cache.close()
    return cfg, days, tmp_path


def test_scheduler_jobs_executor_and_triggers(v2env):
    cfg, _d, _t = v2env
    sched = daemon.build_scheduler_v2(cfg, threading.Event())
    jobs = {j.id: j for j in sched.get_jobs()}
    assert set(jobs) == {"elfo_v2_eod", "elfo_v2_eod_recovery",
                         "elfo_v2_pulse", "elfo_v2_calibration",
                         "elfo_v2_heartbeat"}
    assert sched._job_defaults["max_instances"] == 1    # every job
    assert sched._job_defaults["coalesce"] is True
    assert sched._executors["default"]._pool._max_workers == 2

    def fires(job, start, n):
        out, t = [], start
        for _ in range(n):
            t = job.trigger.get_next_fire_time(None, t)
            out.append(t.astimezone(NY).strftime("%a %H:%M"))
            t = t.replace(second=1)
        return out
    mon = datetime(2026, 3, 9, 0, 0, tzinfo=NY)          # DST week
    assert fires(jobs["elfo_v2_eod"], mon, 2) == ["Mon 17:30", "Tue 17:30"]
    assert fires(jobs["elfo_v2_pulse"], mon, 7) == [
        "Mon 10:33", "Mon 11:33", "Mon 12:33", "Mon 13:33", "Mon 14:33",
        "Mon 15:33", "Tue 10:33"]
    assert fires(jobs["elfo_v2_calibration"], mon, 1) == ["Sat 10:00"]


def test_eod_end_to_end_and_filelock(v2env):
    cfg, days, tmp = v2env
    out = daemon.run_eod_v2(days[-2], cfg, refresh=False,
                            backend=RuleBasedBackendV2(),
                            suite="agent.sim:FakeModels")
    assert out["status"] == "done" and set(out["books"]) >= {"C", "A", "B"}
    assert out["engine"]["workers"] == 1
    led = daemon.open_ledger_v2(cfg)
    assert led._conn.execute("PRAGMA busy_timeout").fetchone()[0] == \
        cfg.storage.busy_timeout_ms
    lock_path = str(led.path) + ".eod.lock"
    led.close()
    with FileLock(lock_path):                         # an EOD is running
        with pytest.raises(Timeout):
            daemon.run_eod_v2(days[-1], cfg, refresh=False,
                              backend=RuleBasedBackendV2(),
                              suite="agent.sim:FakeModels")
        with pytest.raises(Timeout):
            with FileLock(lock_path).acquire(timeout=0.1):
                pass
    again = daemon.run_eod_v2(days[-2], cfg, refresh=False,
                              backend=RuleBasedBackendV2(),
                              suite="agent.sim:FakeModels")
    assert again["status"] == "already_done"


def test_cli_disabled_and_rearm(v2env, monkeypatch):
    cfg, _d, _t = v2env
    # explicit: the repository config may be enabled (it is since
    # 2026-09-30); this test is about the disabled path
    cfg = cfg.model_copy(update={"enabled": False})
    import agent.config as ac
    monkeypatch.setattr(ac, "load_config_v2", lambda path=None: cfg)
    assert daemon.main(["--v2"]) == 0                  # disabled: exit 0
    led = daemon.open_ledger_v2(cfg)
    led.create_book("B", 1_000_000.0, "2026-09-29")
    led.halt("B", "manual_halt_api", None)
    led.close()
    assert daemon.main(["--v2", "--rearm", "B"]) == 0
    led = daemon.open_ledger_v2(cfg)
    assert not led.is_halted("B")
    led.close()
    with pytest.raises(SystemExit):
        daemon.main(["--v2", "--rearm", "Q"])
