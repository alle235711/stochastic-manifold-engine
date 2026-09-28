"""
Elfo DSS v2, Phase 3 — the Fast-Pulse job (agent/pulse.py):
  N1  EOD cycles with and without pulse runs in between: books C, A, B, A0
      (ledger rows, waterfall, exits) and the feature store are
      byte-identical; only book X (intraday protective exits) may differ;
  events are idempotent (a second run at the same time is a no-op);
  the bar in progress is never scored; the calibration uses only sessions
  before its date;
  scoring one bar of 120 tickers with the references (no download) < 5 s.
"""

import math
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from agent.cycle_v2 import run_cycle_v2
from agent.data.market_cache import h60_bar_end
from agent.fast_loop import feature_key_v2
from agent.nyse import NY
from agent.pulse import (
    IntradayStore, PulseDeps, References, calibration_arrays,
    frozen_references, run_calibration, run_pulse, score_bar,
)
from agent.review import open_review
from models.allocation.compiler import COMPILER_VERSION
from agent_v2_helpers import make_deps_v2

N_DAYS = 1000
PROTOCOL = ["C", "A", "B", "A0"]


def _ny(day, hh, mm):
    d = pd.Timestamp(day)
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY).astimezone(
        timezone.utc)


def _intraday(cache, frames, day, crash=0.0):
    """7 bars for `day`: a straight path from C_{d-1} to C_d, with the
    closes of bars 2-6 pushed down by `crash` (a deep intraday dip)."""
    for t, f in frames.items():
        i = f.index.get_loc(pd.Timestamp(day))
        c0, c1 = float(f["Close"].iloc[i - 1]), float(f["Close"].iloc[i])
        path = c0 * (c1 / c0) ** (np.arange(1, 8) / 7.0)
        path[1:6] *= (1.0 - crash)
        start = pd.Timestamp(f"{day} 09:30", tz=NY)
        idx = pd.DatetimeIndex([(start + pd.Timedelta(hours=k)).tz_convert(
            "UTC") for k in range(7)])
        df = pd.DataFrame({"Open": path, "High": path, "Low": path,
                           "Close": path, "Volume": np.ones(7)}, index=idx)
        df["bar_end"] = [h60_bar_end(x) for x in df.index]
        cache.put_h60(t, df)


def _calibration(store, day):
    store.put_calibration({"version": "test-cal", "calibration_date": day,
                           "profile_cum": list(np.cumsum(
                               [0.3, 0.11, 0.08, 0.07, 0.08, 0.12, 0.24])),
                           "z_star": 3.0, "b_star": 0.5},
                          datetime(2020, 1, 1, tzinfo=timezone.utc))


def _env(tmp, with_pulse):
    deps, sessions, cache = make_deps_v2(tmp, n_days=N_DAYS)
    review = open_review(deps.cfg, path=tmp / "review.db")
    deps.review = review
    days = sessions[-12:-1]
    frames = {t: cache.daily(t) for t in deps.cfg.symbols}
    intra = IntradayStore(tmp / "intraday.db")
    _calibration(intra, days[0])
    pdeps = PulseDeps(deps.cfg, deps.ledger, deps.store, deps.provider,
                      intra, review)
    pulses = []
    for i, d in enumerate(days):
        if with_pulse and i > 0:
            _intraday(cache, frames, d, crash=0.35 if i in (4, 7) else 0.0)
            pulses.append(run_pulse(pdeps, _ny(d, 15, 33)))
        run_cycle_v2(deps, d)
    return deps, days, pulses, intra, review


@pytest.fixture(scope="module")
def envs(tmp_path_factory):
    a = _env(tmp_path_factory.mktemp("no_pulse"), False)
    b = _env(tmp_path_factory.mktemp("pulse"), True)
    return a, b


def test_n1_protocol_books_are_byte_identical(envs):
    (da, days, _p, _i, _r), (db, _d, pulses, intra, review) = envs
    assert any(p["events"] for p in pulses), "the dips must raise events"
    assert da.ledger.book_state_hash(PROTOCOL) == \
        db.ledger.book_state_hash(PROTOCOL)
    for d in days:
        for b in PROTOCOL:
            assert da.ledger.waterfall(d, b) == db.ledger.waterfall(d, b)
    key = feature_key_v2(da.cfg)
    assert key == feature_key_v2(db.cfg)
    for d in days:
        assert da.store.get_compiled(d, COMPILER_VERSION, key) == \
            db.store.get_compiled(d, COMPILER_VERSION, key)
    assert intra.events() and review.items()


def test_book_x_executes_intraday_protective_exits(envs):
    (da, days, _p, _i, _r), (db, _d, _pulses, _intra, _rv) = envs
    fills = [f for d in days for f in db.ledger.exit_fills("X", d)
             if f["intraday"]]
    assert fills, "the 35% dips must breach X's protective levels"
    f = fills[0]
    assert f["book"] == "X" and f["slippage_rel"] < 0
    assert da.ledger.book_state_hash(["X"]) != \
        db.ledger.book_state_hash(["X"])
    # the next EOD puts the position in cooldown
    lv = [r for r in db.ledger.exit_levels(f["session"], "X")
          if r["ticker"] == f["ticker"]]
    assert lv and lv[0]["state"]["status"] == "cooldown"


def test_events_are_idempotent(envs):
    _a, (db, days, _p, intra, review) = envs
    pdeps = PulseDeps(db.cfg, db.ledger, db.store, db.provider, intra,
                      review)
    h_i, h_r = intra.content_hash(), review.content_hash()
    h_x = db.ledger.book_state_hash(["X"])
    again = run_pulse(pdeps, _ny(days[7], 15, 33))
    assert again["status"] == "no_new_bar"
    assert intra.content_hash() == h_i and review.content_hash() == h_r
    assert db.ledger.book_state_hash(["X"]) == h_x


def test_bar_in_progress_is_not_scored(envs):
    _a, (db, days, _p, intra, review) = envs
    d = days[-1]                                    # EOD already ran
    frames = {t: db.provider.cache.daily(t) for t in db.cfg.symbols}
    tmp = IntradayStore(intra.path.parent / "fresh.db")
    _calibration(tmp, days[0])
    _intraday(db.provider.cache, frames, d)
    pdeps = PulseDeps(db.cfg, db.ledger, db.store, db.provider, tmp, None)
    res = run_pulse(pdeps, _ny(d, 12, 32))          # 11:30 bar ends 12:30
    ends = [pd.Timestamp(b, tz="UTC").tz_convert(NY).strftime("%H:%M")
            for b in res["bars"]]
    assert ends == ["10:30", "11:30"]
    res = run_pulse(pdeps, _ny(d, 12, 34))
    assert [pd.Timestamp(b, tz="UTC").tz_convert(NY).strftime("%H:%M")
            for b in res["bars"]] == ["12:30"]


def test_frozen_references_come_from_the_previous_eod(envs):
    _a, (db, days, _p, _i, _r) = envs
    refs = frozen_references(db.cfg, db.ledger, db.store, days[5])
    assert refs.as_of == days[4]
    c = db.provider.cache.daily(refs.tickers[0], days[4])
    assert refs.prev_close[refs.tickers[0]] == float(c["Close"].iloc[-1])


def test_calibration_uses_only_sessions_before_its_date(envs, tmp_path):
    _a, (db, days, _p, _i, _r) = envs
    store = IntradayStore(tmp_path / "cal.db")
    cfg = db.cfg.model_copy(update={"pulse": db.cfg.pulse.model_copy(
        update={"profile_sessions": 5, "calibration_sessions": 20})})
    cal = run_calibration(cfg, db.provider.cache, store, days[-1])
    assert cal["window"][1] < days[-1]
    assert store.calibration(days[-1])["version"] == cal["version"]
    assert store.calibration(days[-2]) is None
    closes, prev, s1 = calibration_arrays(db.provider.cache,
                                          list(cfg.symbols)[:2],
                                          days[1:3])
    assert closes.shape == (2, 2, 7) and np.isfinite(s1).all()


def test_scoring_120_tickers_with_references_is_fast():
    rng = np.random.default_rng(1)
    tick = [f"S{i:03d}" for i in range(120)]
    prev = {t: 100.0 for t in tick}
    refs = References("2026-09-25", tick, prev,
                      {t: 0.02 for t in tick}, {t: 5e-4 for t in tick},
                      {"B": {t: {"level_s": math.log(90.0),
                                 "level_t": math.log(115.0)}
                             for t in tick}},
                      {"B": {t: 10.0 for t in tick}})
    cal = {"version": "x", "profile_cum": list(np.linspace(0.3, 1, 7)),
           "z_star": 3.2, "b_star": 0.2}
    t0 = time.perf_counter()
    for k in range(7):
        prices = {t: float(100 * math.exp(rng.normal(0, 0.02)))
                  for t in tick}
        score_bar(refs, cal, prices, k, "2026-09-28",
                  f"2026-09-28 1{k}:30:00", "h",
                  datetime(2026, 9, 28, tzinfo=timezone.utc))
    assert time.perf_counter() - t0 < 5.0
