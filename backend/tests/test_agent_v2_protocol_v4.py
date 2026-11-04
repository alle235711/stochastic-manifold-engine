"""
Elfo DSS v2 — protocol v4 hardening (docs/agent_v2/PROTOCOL_V4_DESIGN.md).

  V4-1  pin of the model fingerprint: `--v2 --repin-model` writes
        agent_config_v2.json and starts nothing; the daemon refuses to run
        unpinned under `hardening.require_pinned_fingerprint`;
  V4-2  the pulse refuses an EOD reference older than the previous session;
  V4-3  `noop_stale` is retried (cycle and 19:00 recovery), the same evening;
  V4-4  partial-coverage bars are discarded, not marked done.

Without `hardening` (null) every behaviour is the v3 one, bit for bit: the
configuration of v3 reproduces the v3 epoch hash.
"""

import json
import shutil
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from agent import daemon
from agent.config import (
    BACKEND_DIR, CONFIG_V2_PATH, epoch_config_hash, file_sha256,
    load_config_v2,
)
from agent.cycle_v2 import final_statuses, run_cycle_v2
from agent.data.market_cache import h60_bar_end
from agent.eval.mock_backend import RuleBasedBackendV2
from agent.nyse import NY
from agent.pulse import IntradayStore, PulseDeps, run_pulse
from agent_v2_helpers import make_deps_v2, synthetic_cache, v2_config

UTC = timezone.utc
FAKE = "agent.sim:FakeModels"
V3_CONFIG_HASH = ("4a1ace25692eee384d2db62c91838b7764ad33c78440b8d1bdedd6c0f715d629")
V3_PROTOCOL_SHA = ("0537a54422cb85cabd734f568eb9dc473fa3a7b0d57de218242c36d2c0718d0a")


def _ny(day, hh, mm, ss=0):
    d = pd.Timestamp(day)
    return datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=NY)


# ── configuration and the v3 semantics ─────────────────────────────────────
def test_v3_configuration_reproduces_the_v3_epoch_hash():
    cfg = load_config_v2()
    cfg = cfg.model_copy(update={"llm": cfg.llm.model_copy(
        update={"pinned_fingerprint": None})})      # the local pin is operational
    assert cfg.hardening is not None
    v3 = cfg.model_copy(update={
        "hardening": None,
        "protocol": cfg.protocol.model_copy(
            update={"file": "agent/protocol/elfo_protocol_v3.json"})})
    # the v4 amendment touches the protocol file and the hardening block only
    assert epoch_config_hash(v3) == V3_CONFIG_HASH
    assert epoch_config_hash(cfg) != V3_CONFIG_HASH
    only_h = cfg.model_copy(update={"hardening": None})
    assert epoch_config_hash(only_h) != epoch_config_hash(cfg)


def test_hardening_block_is_strict():
    from agent.config import HardeningV4
    with pytest.raises(ValueError):
        HardeningV4(require_pinned_fingerprint=True, noop_stale_retry=True,
                    pulse_reference_max_age_sessions=0,
                    pulse_min_bar_coverage=0.9)
    with pytest.raises(ValueError):
        HardeningV4(require_pinned_fingerprint=True, noop_stale_retry=True,
                    pulse_reference_max_age_sessions=1,
                    pulse_min_bar_coverage=0.0)
    with pytest.raises(ValueError):
        HardeningV4(require_pinned_fingerprint=True, noop_stale_retry=True,
                    pulse_reference_max_age_sessions=1,
                    pulse_min_bar_coverage=0.9, extra=1)


def test_final_statuses_depend_on_the_hardening_flag(tmp_path):
    v3 = v2_config(tmp_path)
    v4 = v2_config(tmp_path, updates={"hardening": {}})
    assert "noop_stale" in final_statuses(v3)
    assert "noop_stale" not in final_statuses(v4)
    assert {"done", "halted", "noop_data_gate"} <= final_statuses(v4)


# ── V4-1 the pin ───────────────────────────────────────────────────────────
class _Intro:
    def __init__(self, fp="sha256:abc|ollama-0.12.3", tags=None):
        self.fp, self.tags = fp, tags

    def fingerprint(self):
        return self.fp


def _setup_copy(tmp_path):
    dst = tmp_path / "agent_config_v2.json"
    shutil.copy(CONFIG_V2_PATH, dst)
    return dst


def test_pin_v2_writes_only_the_fingerprint_and_validates(tmp_path,
                                                          monkeypatch):
    """Runs on a copy of the config: the repository file is never touched."""
    from agent.llm import setup as llm_setup
    dst = _setup_copy(tmp_path)
    monkeypatch.setattr(llm_setup, "base_model_present",
                        lambda intro, base: True)
    before = json.loads(dst.read_text())
    before["llm"]["pinned_fingerprint"] = None
    dst.write_text(json.dumps(before, indent=2, ensure_ascii=False) + "\n")
    assert llm_setup.pin_v2(_Intro(), dst) == 0
    after = json.loads(dst.read_text())
    assert after["llm"]["pinned_fingerprint"] == "sha256:abc|ollama-0.12.3"
    after["llm"]["pinned_fingerprint"] = None
    assert after == before                         # nothing else changed
    cfg = load_config_v2(dst)
    assert cfg.llm.pinned_fingerprint == "sha256:abc|ollama-0.12.3"
    assert epoch_config_hash(cfg) != epoch_config_hash(
        cfg.model_copy(update={"llm": cfg.llm.model_copy(
            update={"pinned_fingerprint": None})}))


def test_pin_v2_layout_round_trip_is_byte_identical(tmp_path):
    from agent.llm.setup import pin_fingerprint_v2
    dst = _setup_copy(tmp_path)
    raw = json.loads(dst.read_text())
    raw["llm"]["pinned_fingerprint"] = None
    dst.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    orig = dst.read_bytes()
    pin_fingerprint_v2("x", dst)
    assert dst.read_bytes() != orig
    raw = json.loads(dst.read_text())
    assert raw["llm"]["pinned_fingerprint"] == "x"
    raw["llm"]["pinned_fingerprint"] = None
    dst.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    assert dst.read_bytes() == orig                # same JSON layout


def test_pin_v2_exit_codes_and_no_write_on_failure(tmp_path, monkeypatch):
    import httpx
    from agent.llm import setup as llm_setup
    from services.local_llm import LLMUnavailable
    dst = _setup_copy(tmp_path)
    before = dst.read_bytes()

    def down(intro, base):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(llm_setup, "base_model_present", down)
    assert llm_setup.pin_v2(_Intro(), dst) == 3
    monkeypatch.setattr(llm_setup, "base_model_present", lambda i, b: False)
    assert llm_setup.pin_v2(_Intro(), dst) == 2
    monkeypatch.setattr(llm_setup, "base_model_present", lambda i, b: True)

    class NoDerived(_Intro):
        def fingerprint(self):
            raise LLMUnavailable("model 'elfo-qwen2.5-14b' not found")
    assert llm_setup.pin_v2(NoDerived(), dst) == 2
    assert dst.read_bytes() == before


def test_repin_flag_is_handled_before_anything_starts(monkeypatch):
    """`--v2 --repin-model` must not fall through to serve_v2."""
    called = []
    monkeypatch.setattr(daemon, "repin_model_v2",
                        lambda: called.append("pin") or 0)
    monkeypatch.setattr(daemon, "serve_v2",
                        lambda cfg: called.append("serve") or 0)
    assert daemon.main(["--v2", "--repin-model"]) == 0
    assert called == ["pin"]


def test_daemon_refuses_to_run_unpinned_under_v4(tmp_path, monkeypatch):
    cfg = v2_config(tmp_path, updates={"hardening": {}})
    cfg = cfg.model_copy(update={"llm": cfg.llm.model_copy(
        update={"pinned_fingerprint": None})})
    assert cfg.enabled
    assert "pinned_fingerprint is null" in daemon.fingerprint_guard_v2(cfg)
    served = []
    monkeypatch.setattr("agent.config.load_config_v2", lambda *a, **k: cfg)
    monkeypatch.setattr(daemon, "serve_v2", lambda c: served.append(1) or 0)
    assert daemon.main(["--v2"]) == 2 and not served
    assert daemon.main(["--v2", "--once"]) == 2
    assert daemon.main(["--v2", "--pulse-once"]) == 2
    pinned = cfg.model_copy(update={"llm": cfg.llm.model_copy(
        update={"pinned_fingerprint": "sha256:abc|ollama-1"})})
    assert daemon.fingerprint_guard_v2(pinned) is None
    # v3 semantics: no hardening block, no guard
    assert daemon.fingerprint_guard_v2(v2_config(tmp_path)) is None


# ── V4-3 noop_stale retry ──────────────────────────────────────────────────
def _drop_bar(cache, ticker, day):
    df = cache.daily(ticker)
    row = df.loc[[pd.Timestamp(day)]]
    cache._conn.execute("DELETE FROM daily WHERE ticker = ? AND date = ?",
                        (ticker, day))
    cache._conn.commit()
    return row


def _reload(deps, cache):
    """CacheProvider reads the frames when it is built: build it again."""
    from agent.data.market_cache import CacheProvider
    deps.provider = CacheProvider(cache, list(deps.cfg.symbols))


def test_noop_stale_is_retried_under_v4_and_final_under_v3(tmp_path):
    for hard, name in (({}, "v4"), (None, "v3")):
        tmp = tmp_path / name
        tmp.mkdir()
        deps, sessions, cache = make_deps_v2(
            tmp, n_days=1000, cfg_updates={"hardening": hard})
        d = sessions[-3]
        row = _drop_bar(cache, "T03", d)
        _reload(deps, cache)
        first = run_cycle_v2(deps, d)
        assert first["status"] == "noop_stale" and first["stale"] == ["T03"]
        c = deps.ledger.cycle(d, "B")
        detail = json.loads(c["detail"])
        assert detail == ({"stale": ["T03"], "attempt": 1} if hard is not None
                          else {"stale": ["T03"]})
        again = run_cycle_v2(deps, d)                  # still late
        if hard is None:
            assert again == {"as_of": d, "status": "already_done"}
            continue
        assert again["status"] == "noop_stale"
        assert json.loads(deps.ledger.cycle(d, "B")["detail"])[
            "attempt"] == 2
        cache.put_daily("T03", row)                    # the bar arrives
        _reload(deps, cache)
        ok = run_cycle_v2(deps, d)
        assert ok["status"] == "done"
        for b in ("C", "A", "B", "A0", "X", "H"):
            cyc = deps.ledger.cycle(d, b)
            assert cyc["status"] == "done"
            assert json.loads(cyc["detail"])[
                "recovered_after_stale_attempts"] == 2
        assert run_cycle_v2(deps, d) == {"as_of": d,
                                         "status": "already_done"}


def _daemon_env(tmp_path, monkeypatch, hard):
    for env, name in (("AGENT_V2_LEDGER_DB", "ledger.db"),
                      ("AGENT_V2_FEATURES_DB", "features.db"),
                      ("AGENT_V2_INTRADAY_DB", "intraday.db"),
                      ("AGENT_V2_REVIEW_DB", "review.db"),
                      ("AGENT_V2_COMPUTE_CACHE_DB", "compute.db"),
                      ("AGENT_MARKET_CACHE_DB", "mc.db")):
        monkeypatch.setenv(env, str(tmp_path / name))
    cfg = v2_config(tmp_path, updates={"compute": {"max_workers": 1},
                                       "hardening": hard})
    cache, frames, _fx = synthetic_cache(tmp_path / "mc.db", n_days=1000)
    days = [str(d.date()) for d in frames["T00"].index]
    return cfg, days, cache


def test_recovery_reruns_a_noop_stale_session_only_under_v4(tmp_path,
                                                            monkeypatch):
    kw = {"refresh": False, "backend": RuleBasedBackendV2(), "suite": FAKE}
    for hard, name in (({}, "v4"), (None, "v3")):
        tmp = tmp_path / name
        tmp.mkdir()
        cfg, days, cache = _daemon_env(tmp, monkeypatch, hard)
        d = days[-2]
        row = _drop_bar(cache, "T03", d)
        out = daemon.run_eod_v2(d, cfg, now=_ny(d, 17, 30), **kw)
        assert out["status"] == "noop_stale"
        rec = daemon.run_eod_recovery_v2(cfg, now=_ny(d, 19, 0), **kw)
        if hard is None:
            assert rec["status"] == "recorded"
            assert set(rec["records"].values()) == {"noop_stale"}
            continue
        assert rec["status"] == "noop_stale" and rec["recovery"]  # still late
        cache.put_daily("T03", row)
        cache.close()
        rec = daemon.run_eod_recovery_v2(cfg, now=_ny(d, 19, 0), **kw)
        assert rec["status"] == "done" and rec["recovery"]
        led = daemon.open_ledger_v2(cfg)
        try:
            assert {r["status"] for r in led.cycles_on(d)} == {"done"}
        finally:
            led.close()
        # a done session is left alone by the next recovery
        again = daemon.run_eod_recovery_v2(cfg, now=_ny(d, 19, 0), **kw)
        assert again["status"] == "recorded"


def test_recovery_after_the_next_open_is_refused_even_for_noop_stale(
        tmp_path, monkeypatch):
    cfg, days, cache = _daemon_env(tmp_path, monkeypatch, {})
    d = days[-2]
    _drop_bar(cache, "T03", d)
    kw = {"refresh": False, "backend": RuleBasedBackendV2(), "suite": FAKE}
    daemon.run_eod_v2(d, cfg, now=_ny(d, 17, 30), **kw)
    nxt = pd.Timestamp(d) + pd.offsets.BDay(1)
    out = daemon.run_eod_recovery_v2(cfg, now=_ny(nxt.date(), 9, 45), **kw)
    # session_of at 09:45 next day is still d, but 17.75 h after its close
    assert out["status"] == "not_a_session"


# ── incident log ───────────────────────────────────────────────────────────
def test_guarded_jobs_record_incidents_only_under_v4(tmp_path, monkeypatch):
    import threading
    from agent.providers import LookAheadError
    for hard, name in (({}, "v4"), (None, "v3")):
        tmp = tmp_path / name
        tmp.mkdir()
        cfg, _days, cache = _daemon_env(tmp, monkeypatch, hard)
        cache.close()

        def boom():
            raise LookAheadError("look-ahead bar")
        monkeypatch.setattr(daemon, "run_pulse_v2", lambda: boom())
        sched = daemon.build_scheduler_v2(cfg, threading.Event())
        jobs = {j.id: j for j in sched.get_jobs()}
        jobs["elfo_v2_pulse"].func()                  # guarded: no raise
        log = daemon.incident_log_path(cfg)
        if hard is None:
            assert not log.exists()
            continue
        rows = [json.loads(x) for x in log.read_text().splitlines()]
        assert len(rows) == 1
        assert rows[0]["kind"] == "look_ahead_error"
        assert rows[0]["job"] == "pulse"
        assert rows[0]["type"] == "LookAheadError"
        assert log.name == "ledger.incidents.jsonl"


# ── pulse: V4-2 stale reference, V4-4 partial coverage ─────────────────────
def _intraday_bars(cache, symbols, day, skip=()):
    """7 hourly bars 09:30..15:30 starts; `skip` tickers have no bar >= the
    11:30 start (the late Yahoo bars)."""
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
        if t in skip:
            df = df.iloc[:2]
        cache.put_h60(t, df)


def _pulse(deps, tmp, name, now):
    intra = IntradayStore(tmp / f"{name}.db")
    intra.put_calibration({
        "version": "test-cal", "calibration_date": "2000-01-01",
        "profile_cum": list(np.cumsum([0.3, 0.11, 0.08, 0.07, 0.08, 0.12,
                                       0.24])),
        "z_star": 3.0, "b_star": 0.5}, datetime(2020, 1, 1, tzinfo=UTC))
    pdeps = PulseDeps(deps.cfg, deps.ledger, deps.store, deps.provider, intra,
                      None)
    return run_pulse(pdeps, now.astimezone(UTC)), intra


def _runs(intra):
    return {r[0]: r[1] for r in intra._conn.execute(
        "SELECT bar_end, status FROM pulse_runs ORDER BY bar_end")}


@pytest.fixture(scope="module")
def pulse_v4(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pulse_v4")
    deps, sessions, cache = make_deps_v2(
        tmp, n_days=1000, cfg_updates={"hardening": {}})
    d0, d = sessions[-3], sessions[-2]
    run_cycle_v2(deps, d0)                  # the EOD reference of d is d0
    _intraday_bars(cache, deps.cfg.symbols, d)
    return deps, sessions, tmp, cache


def test_pulse_with_a_fresh_reference_is_unchanged_by_v4(pulse_v4):
    deps, sessions, tmp, _cache = pulse_v4
    d = sessions[-2]
    res, intra = _pulse(deps, tmp, "fresh", _ny(d, 15, 33))
    assert res["status"] == "done" and len(res["bars"]) == 6
    assert res["partial_discarded"] == [] and res["reference_as_of"] == \
        sessions[-3]
    assert set(_runs(intra).values()) == {"done"}
    intra.close()


def test_stale_reference_run_writes_one_row_per_bar_and_nothing_else(tmp_path):
    deps, sessions, cache = make_deps_v2(
        tmp_path, n_days=1000, cfg_updates={"hardening": {}})
    d0, d = sessions[-6], sessions[-2]               # age = 4 sessions
    run_cycle_v2(deps, d0)
    _intraday_bars(cache, deps.cfg.symbols, d)
    x_before = deps.ledger.book_state_hash(["X"])
    res, intra = _pulse(deps, tmp_path, "stale", _ny(d, 15, 33))
    assert res["status"] == "stale_reference"
    assert res["reference_as_of"] == d0 and res["age_sessions"] == 4
    assert len(res["bars"]) == 6
    assert set(_runs(intra).values()) == {"stale_reference"}
    assert not intra.events()
    assert deps.ledger.book_state_hash(["X"]) == x_before
    # not "done": the bars are looked at again when the reference is fresh
    assert not any(intra.run_done(d, b) for b in res["bars"])
    detail = json.loads(intra._conn.execute(
        "SELECT detail FROM pulse_runs LIMIT 1").fetchone()[0])
    assert detail == {"age_sessions": 4, "max_age_sessions": 1}
    # the same pulse under v3 semantics has no such guard
    v3 = deps.cfg.model_copy(update={"hardening": None})
    pdeps = PulseDeps(v3, deps.ledger, deps.store, deps.provider,
                      IntradayStore(tmp_path / "v3.db"), None)
    pdeps.intraday.put_calibration({
        "version": "c", "calibration_date": "2000-01-01",
        "profile_cum": list(np.cumsum([0.3, 0.11, 0.08, 0.07, 0.08, 0.12,
                                       0.24])),
        "z_star": 3.0, "b_star": 0.5}, datetime(2020, 1, 1, tzinfo=UTC))
    out = run_pulse(pdeps, _ny(d, 15, 33).astimezone(UTC))
    assert out["status"] == "done" and "partial_discarded" not in out
    intra.close()
    pdeps.intraday.close()


def test_partial_bars_are_discarded_then_scored_when_the_data_arrive(
        tmp_path):
    deps, sessions, cache = make_deps_v2(
        tmp_path, n_days=1000, cfg_updates={"hardening": {}})
    d0, d = sessions[-3], sessions[-2]
    run_cycle_v2(deps, d0)
    syms = list(deps.cfg.symbols)
    late = syms[:3]                       # 3 of 12 tickers: coverage 0.75
    _intraday_bars(cache, syms, d, skip=late)
    res, intra = _pulse(deps, tmp_path, "partial", _ny(d, 15, 33))
    runs = _runs(intra)
    assert len(runs) == 6
    ends = sorted(runs)
    # the late tickers have the 10:30 and 11:30 bars only
    assert [runs[e] for e in ends[:2]] == ["done", "done"]
    assert all(runs[e] == "partial_discarded" for e in ends[2:])
    assert res["status"] == "done" and len(res["partial_discarded"]) == 4
    row = intra._conn.execute(
        "SELECT n_scored, n_events, detail FROM pulse_runs WHERE bar_end=?",
        (ends[2],)).fetchone()
    assert row[0] == 9 and row[1] == 0
    assert json.loads(row[2]) == {"coverage": 0.75, "min_coverage": 0.95,
                                  "n_universe": 12}
    # discarded bars produced no event and no run_done
    assert not any(e["bar_end"] in ends[2:] for e in intra.events())
    assert not any(intra.run_done(d, e) for e in ends[2:])
    # the late bars arrive: the next pulse scores them
    _intraday_bars(cache, syms, d)
    res2, _ = _pulse(deps, tmp_path, "partial", _ny(d, 15, 33))
    assert res2["status"] == "done" and res2["partial_discarded"] == []
    assert set(_runs(intra).values()) == {"done"}
    intra.close()


def test_partial_coverage_threshold_is_a_parameter(tmp_path):
    deps, sessions, cache = make_deps_v2(
        tmp_path, n_days=1000,
        cfg_updates={"hardening": {"pulse_min_bar_coverage": 0.70}})
    d0, d = sessions[-3], sessions[-2]
    run_cycle_v2(deps, d0)
    syms = list(deps.cfg.symbols)
    _intraday_bars(cache, syms, d, skip=syms[:3])         # coverage 0.75
    res, intra = _pulse(deps, tmp_path, "thr", _ny(d, 15, 33))
    assert res["partial_discarded"] == []
    assert set(_runs(intra).values()) == {"done"}
    intra.close()


def test_v3_pulse_marks_a_partial_bar_done(tmp_path):
    deps, sessions, cache = make_deps_v2(tmp_path, n_days=1000)
    assert deps.cfg.hardening is None
    d0, d = sessions[-3], sessions[-2]
    run_cycle_v2(deps, d0)
    syms = list(deps.cfg.symbols)
    _intraday_bars(cache, syms, d, skip=syms[:3])
    res, intra = _pulse(deps, tmp_path, "v3", _ny(d, 15, 33))
    assert set(_runs(intra).values()) == {"done"}        # the v3 weakness
    intra.close()


# ── frozen artefacts ───────────────────────────────────────────────────────
def test_protocol_v3_file_is_untouched():
    p = BACKEND_DIR / "agent/protocol/elfo_protocol_v3.json"
    assert file_sha256(p) == V3_PROTOCOL_SHA
