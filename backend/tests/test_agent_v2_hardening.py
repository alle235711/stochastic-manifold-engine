"""
Elfo DSS v2 — compatible hardening of the live path (triage 2026-10-08,
findings 1, 5, 6, 8, 9, 10). None of these changes may alter a decision in
the nominal run (EOD at 17:30 New York on complete data):
  1  session_of(now) is the latest session whose close + grace has passed
     (half days included); run_eod_v2 refuses an as_of not yet closed and
     writes nothing;
  5  the pulse refuses now > close + grace and never scores the bar ending
     at the close; its misfire grace is below one pulse interval;
  6  the 19:00 recovery re-runs the EOD only for a session without any
     cycle record (noop_stale is left alone: protocol v4);
  8  stop is checked before every Elfo call (chunks and repair included);
     an interrupted step 7 records nothing and its resumption equals the
     uninterrupted run;
  9  fetch_with_retry reports the type and message of every failed attempt
     to fetch_log;
 10  the anti look-ahead guards raise LookAheadError (also under python -O)
     and the heartbeat job is guarded.
"""

import json
import logging
import sqlite3
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from filelock import FileLock, Timeout

from agent import daemon
from agent.anonymize import id_mapping
from agent.config import BACKEND_DIR
from agent.cycle_v2 import run_cycle_v2
from agent.data.market_cache import (
    HistoricalCacheProvider, MarketCache, fetch_with_retry, h60_bar_end,
    refresh_daily,
)
from agent.eval.generator_v2 import generate_chunks, generate_global
from agent.eval.mock_backend import RuleBasedBackendV2
from agent.governor import (
    ElfoRequest, GovernorInputs, elfo_v2, run_governor_v2,
)
from agent.nyse import NY, session_close, session_of
from agent.providers import LookAheadError
from agent.pulse import IntradayStore, PulseDeps, run_pulse
from services.local_llm import LLMResult
from agent_v2_helpers import make_deps_v2, synthetic_cache, v2_config

UTC = timezone.utc
FAKE = "agent.sim:FakeModels"


def _ny(day, hh, mm, ss=0):
    d = pd.Timestamp(day)
    return datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=NY)


def _dump(path) -> str:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return "\n".join(con.iterdump())
    finally:
        con.close()


# ── 1: session_of ───────────────────────────────────────────────────────────
def test_session_of_before_the_close_is_the_previous_session():
    tue, mon = date(2026, 10, 6), date(2026, 10, 5)
    assert session_of(_ny(tue, 8, 0)) == mon
    assert session_of(_ny(tue, 15, 59)) == mon
    assert session_of(_ny(tue, 16, 2, 59)) == mon            # inside grace
    assert session_of(_ny(tue, 16, 3)) == tue                 # close + 3 min
    assert session_of(_ny(tue, 16, 5)) == tue
    assert session_of(_ny(tue, 23, 59)) == tue
    # aware UTC input (EDT: 12:00 UTC = 08:00 New York)
    assert session_of(datetime(2026, 10, 6, 12, 0, tzinfo=UTC)) == mon
    assert session_of(datetime(2026, 10, 6, 20, 5, tzinfo=UTC)) == tue
    # explicit grace
    assert session_of(_ny(tue, 16, 0), grace=timedelta(0)) == tue
    assert session_of(_ny(tue, 16, 9), grace=timedelta(minutes=10)) == mon


def test_session_of_on_half_days():
    fri = date(2026, 11, 27)                  # day after Thanksgiving, 13:00
    assert session_close(fri).hour == 13
    assert session_of(_ny(fri, 13, 5)) == fri
    assert session_of(_ny(fri, 13, 1)) == date(2026, 11, 25)
    assert session_of(_ny(fri, 9, 0)) == date(2026, 11, 25)
    eve = date(2026, 12, 24)                  # Christmas Eve, 13:00
    assert session_of(_ny(eve, 13, 5)) == eve
    assert session_of(_ny(eve, 12, 59)) == date(2026, 12, 23)


def test_session_of_weekends_and_holidays_unchanged():
    fri = date(2026, 10, 9)
    assert session_of(_ny("2026-10-10", 12, 0)) == fri         # Saturday
    assert session_of(_ny("2026-10-11", 8, 0)) == fri          # Sunday
    assert session_of(_ny("2026-10-12", 8, 0)) == fri          # Monday a.m.
    assert session_of(_ny("2026-11-26", 18, 0)) == date(2026, 11, 25)
    assert session_of(_ny("2026-09-07", 18, 0)) == date(2026, 9, 4)  # Labor
    assert session_of(_ny("2026-09-08", 8, 0)) == date(2026, 9, 4)


# ── the daemon environment (as test_agent_v2_daemon) ─────────────────────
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


def _eod(cfg, day, **kw):
    return daemon.run_eod_v2(day, cfg, refresh=kw.pop("refresh", False),
                             backend=RuleBasedBackendV2(), suite=FAKE, **kw)


def test_eod_refuses_an_as_of_whose_close_has_not_passed(v2env,
                                                         monkeypatch):
    cfg, days, tmp = v2env
    import agent.data.market_cache as mc
    refreshed = []
    monkeypatch.setattr(mc, "refresh_daily",
                        lambda *a, **k: refreshed.append("1d"))
    monkeypatch.setattr(mc, "refresh_h60",
                        lambda *a, **k: refreshed.append("60m"))
    d = days[-2]
    for now in (_ny(d, 8, 0), _ny(d, 16, 2)):
        out = _eod(cfg, d, now=now, refresh=True)
        assert out == {"as_of": d, "status": "session_not_closed"}
    assert not (tmp / "ledger.db").exists() and not refreshed
    # a populated ledger is left byte-identical
    assert _eod(cfg, days[-3])["status"] == "done"
    before = _dump(tmp / "ledger.db")
    assert _eod(cfg, d, now=_ny(d, 15, 0), refresh=True)["status"] == \
        "session_not_closed"
    assert _dump(tmp / "ledger.db") == before and not refreshed


def test_eod_without_as_of_before_the_close_runs_the_previous_session(
        v2env):
    cfg, days, _t = v2env
    # the triage scenario: --once at 08:00 New York on Friday 2024-11-01
    out = _eod(cfg, None, now=_ny(days[-1], 8, 0))
    assert out["as_of"] == days[-2] == "2024-10-31"
    assert out["status"] == "done"


# ── 6: the 19:00 recovery ─────────────────────────────────────────────────
def test_recovery_runs_the_eod_only_without_any_cycle_record(v2env):
    cfg, days, tmp = v2env
    d = days[-2]
    kw = {"refresh": False, "backend": RuleBasedBackendV2(), "suite": FAKE}
    out = daemon.run_eod_recovery_v2(cfg, now=_ny(d, 19, 0), **kw)
    assert out["as_of"] == d and out["status"] == "done" and out["recovery"]
    before = _dump(tmp / "ledger.db")
    again = daemon.run_eod_recovery_v2(cfg, now=_ny(d, 19, 0), **kw)
    assert again["status"] == "recorded"
    assert set(again["records"].values()) == {"done"}
    assert _dump(tmp / "ledger.db") == before


def test_recovery_leaves_a_noop_stale_session_alone(v2env):
    cfg, days, tmp = v2env
    d = days[-2]
    led = daemon.open_ledger_v2(cfg)
    led.create_book("B", cfg.costs.initial_nav_usd, d)
    led.record_cycle(d, "B", "noop_stale", detail={"stale": ["T00"]})
    led.close()
    before = _dump(tmp / "ledger.db")
    out = daemon.run_eod_recovery_v2(cfg, now=_ny(d, 19, 0), refresh=False,
                                     backend=RuleBasedBackendV2(),
                                     suite=FAKE)
    assert out == {"as_of": d, "status": "recorded",
                   "records": {"B": "noop_stale"}}
    assert _dump(tmp / "ledger.db") == before


def test_recovery_on_a_holiday_and_while_an_eod_runs(v2env):
    cfg, days, tmp = v2env
    out = daemon.run_eod_recovery_v2(cfg, now=_ny("2024-11-28", 19, 0))
    assert out == {"as_of": "2024-11-27", "status": "not_a_session"}
    assert not (tmp / "ledger.db").exists()
    led = daemon.open_ledger_v2(cfg)
    lock_path = str(led.path) + ".eod.lock"
    led.close()
    with FileLock(lock_path):                         # the 17:30 EOD runs
        out = daemon.run_eod_recovery_v2(cfg, now=_ny(days[-2], 19, 0),
                                         refresh=False,
                                         backend=RuleBasedBackendV2(),
                                         suite=FAKE)
    assert out == {"as_of": days[-2], "status": "eod_running"}


# ── scheduler: recovery job, pulse misfire grace, guarded heartbeat ──────
def test_scheduler_recovery_job_and_pulse_misfire_grace(v2env):
    cfg, _d, _t = v2env
    sched = daemon.build_scheduler_v2(cfg, threading.Event())
    jobs = {j.id: j for j in sched.get_jobs()}
    assert set(jobs) == {"elfo_v2_eod", "elfo_v2_eod_recovery",
                         "elfo_v2_pulse", "elfo_v2_calibration",
                         "elfo_v2_heartbeat"}
    assert sched._job_defaults["misfire_grace_time"] == \
        cfg.schedule.misfire_grace_time_s == 21600
    assert jobs["elfo_v2_pulse"].misfire_grace_time <= 3000
    for j in ("elfo_v2_eod", "elfo_v2_eod_recovery"):
        assert not hasattr(jobs[j], "misfire_grace_time")   # the default
    t, out = datetime(2026, 3, 9, 0, 0, tzinfo=NY), []
    for _ in range(3):
        t = jobs["elfo_v2_eod_recovery"].trigger.get_next_fire_time(None, t)
        out.append(t.astimezone(NY).strftime("%a %H:%M"))
        t = t.replace(second=1)
    assert out == ["Mon 19:00", "Tue 19:00", "Wed 19:00"]


def test_heartbeat_and_eod_jobs_are_guarded(v2env, monkeypatch, caplog):
    cfg, _d, _t = v2env
    sched = daemon.build_scheduler_v2(cfg, threading.Event())
    jobs = {j.id: j for j in sched.get_jobs()}

    def locked(_cfg):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(daemon, "open_ledger_v2", locked)

    def busy(**_kw):
        raise Timeout("ledger.eod.lock")
    monkeypatch.setattr(daemon, "run_eod_v2", busy)
    with caplog.at_level(logging.INFO, logger="agent.daemon"):
        jobs["elfo_v2_heartbeat"].func()               # must not raise
        jobs["elfo_v2_eod"].func()
    assert "heartbeat failed" in caplog.text
    assert "eod: {'status': 'eod_running'}" in caplog.text


# ── 5: the pulse after the close ──────────────────────────────────────────
def _intraday_bars(cache, symbols, day):
    """7 bars 09:30..15:30 starts; the last one ends at the 16:00 close."""
    for t in symbols:
        f = cache.daily(t)
        i = f.index.get_loc(pd.Timestamp(day))
        c0, c1 = float(f["Close"].iloc[i - 1]), float(f["Close"].iloc[i])
        path = c0 * (c1 / c0) ** (np.arange(1, 8) / 7.0)
        start = pd.Timestamp(f"{day} 09:30", tz=NY)
        idx = pd.DatetimeIndex([(start + pd.Timedelta(hours=k)).tz_convert(
            "UTC") for k in range(7)])
        df = pd.DataFrame({"Open": path, "High": path, "Low": path,
                           "Close": path, "Volume": np.ones(7)}, index=idx)
        df["bar_end"] = [h60_bar_end(x) for x in df.index]
        cache.put_h60(t, df)


@pytest.fixture(scope="module")
def pulse_env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pulse_close")
    deps, sessions, cache = make_deps_v2(tmp, n_days=1000)
    d0, d = sessions[-3], sessions[-2]
    run_cycle_v2(deps, d0)                         # the EOD references
    _intraday_bars(cache, deps.cfg.symbols, d)
    return deps, d, tmp


def _pulse(pulse_env, name, now, refreshed=None):
    deps, _d, tmp = pulse_env
    intra = IntradayStore(tmp / f"{name}.db")
    intra.put_calibration({
        "version": "test-cal", "calibration_date": "2000-01-01",
        "profile_cum": list(np.cumsum([0.3, 0.11, 0.08, 0.07, 0.08, 0.12,
                                       0.24])),
        "z_star": 3.0, "b_star": 0.5}, datetime(2020, 1, 1, tzinfo=UTC))
    hook = None if refreshed is None else refreshed.append
    pdeps = PulseDeps(deps.cfg, deps.ledger, deps.store, deps.provider,
                      intra, None, refresh=hook)
    return run_pulse(pdeps, now.astimezone(UTC)), intra


def _hhmm(bars):
    return [pd.Timestamp(b, tz="UTC").tz_convert(NY).strftime("%H:%M")
            for b in bars]


def test_pulse_at_nominal_hours_is_unchanged(pulse_env):
    _deps, d, _t = pulse_env
    res, intra = _pulse(pulse_env, "nominal", _ny(d, 15, 33))
    assert res["status"] == "done"
    assert _hhmm(res["bars"]) == ["10:30", "11:30", "12:30", "13:30",
                                  "14:30", "15:30"]
    res2, _i = _pulse(pulse_env, "nominal_1233", _ny(d, 12, 33))
    assert _hhmm(res2["bars"]) == ["10:30", "11:30", "12:30"]
    intra.close()


def test_pulse_never_scores_the_bar_ending_at_the_close(pulse_env):
    _deps, d, _t = pulse_env
    res, intra = _pulse(pulse_env, "at_grace", _ny(d, 16, 3))
    assert _hhmm(res["bars"]) == ["10:30", "11:30", "12:30", "13:30",
                                  "14:30", "15:30"]       # no 16:00 bar
    intra.close()


def test_pulse_after_close_plus_grace_is_refused_without_writes(pulse_env):
    deps, d, _t = pulse_env
    x_before = deps.ledger.book_state_hash(["X"])
    refreshed = []
    res, intra = _pulse(pulse_env, "late", _ny(d, 16, 3, 1), refreshed)
    assert res == {"session": d, "status": "session_closed"}
    assert not refreshed and not intra.events()
    assert intra._conn.execute("SELECT COUNT(*) FROM pulse_runs"
                               ).fetchone()[0] == 0
    assert deps.ledger.book_state_hash(["X"]) == x_before
    intra.close()
    # half day (13:00 close): 12:33 runs, 13:33 is refused
    half = "2024-11-29"
    late, _i = _pulse(pulse_env, "half_late", _ny(half, 13, 33), [])
    assert late == {"session": half, "status": "session_closed"}
    early, _i = _pulse(pulse_env, "half_early", _ny(half, 12, 33), [])
    assert early["status"] != "session_closed"


# ── 8: stop before every Elfo call ────────────────────────────────────────
def _inputs(n=45, seed=3):
    chunks = list(generate_chunks())[:-(-n // 20)]
    names, feats, cur, wa, cl = [], {}, {}, {}, {}
    for c in chunks:
        names += c.names
        feats.update(c.features)
        cur.update(c.w_cur)
        wa.update(c.w_a)
        cl.update(c.clusters)
    names = names[:n]
    g = generate_global()[0]
    return GovernorInputs("t", names, id_mapping(names, seed, "A", 3),
                          feats, g.mode_stress, g.gap_z, cl, cur, wa, g.book,
                          58.0, 0.10)


class StopAfter(RuleBasedBackendV2):
    """Mock that sets `stop` after its k-th call (k = None: never)."""

    def __init__(self, stop, k=None, invalid_first=False):
        super().__init__()
        self.stop, self.k, self.n = stop, k, 0
        self.invalid_first = invalid_first

    def generate_structured(self, messages, json_schema, **kw):
        res = super().generate_structured(messages, json_schema, **kw)
        self.n += 1
        if self.k is not None and self.n >= self.k:
            self.stop.set()
        if self.invalid_first and self.n == 1:
            return LLMResult("{}", {}, res.telemetry)
        return res


def test_governor_checks_stop_before_every_llm_call():
    inp = _inputs(45)                     # global + 3 chunks
    ref = run_governor_v2(ElfoRequest(inp, {}), RuleBasedBackendV2(),
                          seed=1)
    never = threading.Event()
    same = run_governor_v2(ElfoRequest(inp, {}), StopAfter(never), seed=1,
                           stop=never)
    assert not same.interrupted and len(same.calls) == 4
    assert (same.ok, same.fallback, same.g, same.stances,
            same.global_decision, same.summary) == \
        (ref.ok, ref.fallback, ref.g, ref.stances, ref.global_decision,
         ref.summary)
    assert [c["raw_text"] for c in same.calls] == \
        [c["raw_text"] for c in ref.calls]
    for k in (1, 2, 3):                   # after the global, c01, c02
        stop = threading.Event()
        be = StopAfter(stop, k)
        out = run_governor_v2(ElfoRequest(inp, {}), be, seed=1, stop=stop)
        assert out.interrupted and out.fallback == "interrupted"
        assert be.n == k == len(out.calls)
    stop = threading.Event()              # before the repair attempt
    be = StopAfter(stop, 1, invalid_first=True)
    out = run_governor_v2(ElfoRequest(inp, {}), be, seed=1, stop=stop)
    assert out.interrupted and be.n == 1


def test_interrupted_step_7_records_nothing_and_resumes_identically(
        tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a, sessions, _ca = make_deps_v2(tmp_path / "a", n_days=1000)
    b, _s, _cb = make_deps_v2(tmp_path / "b", n_days=1000)
    d0, d = sessions[-3], sessions[-2]
    for deps in (a, b):
        deps.elfo = elfo_v2(RuleBasedBackendV2(), deps.cfg)
        assert run_cycle_v2(deps, d0)["status"] == "done"
    assert run_cycle_v2(a, d)["status"] == "done"
    stop = threading.Event()
    b.stop = stop
    b.elfo = elfo_v2(StopAfter(stop, 1), b.cfg, stop=stop)
    out = run_cycle_v2(b, d)
    assert out == {"as_of": d, "status": "interrupted", "step": 7}
    assert b.ledger.cycles_on(d) == []
    assert not [r for r in b.ledger._all(
        "SELECT * FROM llm_calls WHERE as_of = ?", (d,))]
    b.stop = None
    b.elfo = elfo_v2(RuleBasedBackendV2(), b.cfg)
    assert run_cycle_v2(b, d)["status"] == "done"
    assert _dump(a.ledger.path) == _dump(b.ledger.path)


# ── 9: fetch errors in fetch_log ──────────────────────────────────────────
def test_fetch_errors_are_recorded_in_fetch_log(tmp_path):
    def down(symbols, **kw):
        raise RuntimeError("HTTP Error 429: Too Many Requests")
    errors = []
    got, lost = fetch_with_retry(down, ["AAA"], sleep=lambda s: None,
                                 errors=errors)
    assert not got and lost == ["AAA"]
    assert errors == [f"attempt {k}: RuntimeError: HTTP Error 429: Too "
                      "Many Requests" for k in (1, 2, 3)]
    cache = MarketCache(tmp_path / "mc.db")
    now = datetime(2026, 10, 6, 22, 0, tzinfo=UTC)
    refresh_daily(cache, ["AAA"], now=now, fetcher=down,
                  sleep=lambda s: None)
    detail = json.loads(cache.fetch_log()[0]["detail"])
    assert detail["missing"] == ["AAA"] and len(detail["errors"]) == 3
    assert detail["errors"][0].startswith("attempt 1: RuntimeError: HTTP")

    days = pd.bdate_range("2026-09-01", "2026-10-06")

    def up(symbols, **kw):
        c = np.linspace(100, 110, len(days))
        return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c,
                             "Volume": np.ones(len(days))}, index=days)
    refresh_daily(cache, ["BBB"], now=now, fetcher=up, sleep=lambda s: None)
    detail = json.loads(cache.fetch_log()[0]["detail"])
    assert "errors" not in detail                  # nominal row unchanged
    cache.close()


# ── 10: LookAheadError ────────────────────────────────────────────────────
def test_lookahead_guards_raise_also_under_python_O(tmp_path):
    cache, _f, _fx = synthetic_cache(tmp_path / "mc.db", ["T00", "T01"],
                                     n_days=60)
    hp = HistoricalCacheProvider(cache, ["T00", "T01"], "2021-02-01")
    with pytest.raises(LookAheadError, match="horizon"):
        hp.bars(["T00"], "2021-02-02")
    with pytest.raises(AssertionError, match="horizon"):   # same class
        hp.intraday(["T00"], datetime(2021, 2, 3, 15, 0, tzinfo=UTC))
    cache.close()
    code = (
        "from agent.data.market_cache import HistoricalCacheProvider, "
        "MarketCache\n"
        f"c = MarketCache({str(tmp_path / 'mc.db')!r})\n"
        "hp = HistoricalCacheProvider(c, ['T00'], '2021-02-01')\n"
        "try:\n"
        "    hp.bars(['T00'], '2021-02-02')\n"
        "except AssertionError as exc:\n"
        "    print(type(exc).__name__)\n")
    run = subprocess.run([sys.executable, "-O", "-c", code],
                         cwd=str(BACKEND_DIR), capture_output=True,
                         text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "LookAheadError"
