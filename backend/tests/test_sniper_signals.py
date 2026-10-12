"""Intraday Sniper signals inside the loop (agent/sniper/signals.py):
causality at the engine level, no signal on an unclosed bar or on a half
day, eligibility, fill and resolution, runner states, the --once path with
an injected bar source, and the books' grid of the extended loop. No
network: every bar comes from synthetic frames."""

import json
import math

import pandas as pd
import pytest

from agent.nyse import NY
from agent.sniper import signals as sg
from agent.sniper.daemon import on_books_grid, signal_cron_minutes
from agent.sniper.signal_config import load_signal_config
from agent.sniper.signal_store import SignalStore
from agent.sniper.store import SniperStore
from services.intraday_bars import empty_frame
from sniper_helpers import sessions_after, sniper_cfg, synthetic_5m

TK = "TGT"
# 45 sessions up to 2025-12-02, with Thanksgiving (11-27) and the half day
# 2025-11-28
SESSIONS = sessions_after("2025-09-29", 45)
HALF_DAY = "2025-11-28"
DAY = "2025-12-01"


def scfg(**over):
    base = dict(profile_sessions=10, ewma_init_sessions=5,
                ewma_max_sessions=15, z_star=0.3)
    base.update(over)
    return load_signal_config().model_copy(update=base)


def to_source_schema(df5, source="yahoo"):
    return pd.DataFrame({"open": df5["Open"], "high": df5["High"],
                         "low": df5["Low"], "close": df5["Close"],
                         "volume": df5["Volume"], "bar_end": df5["bar_end"],
                         "source": source,
                         "fetched_utc": pd.Timestamp("2025-01-01",
                                                     tz="UTC")},
                        index=df5.index)


def ny(day, hhmm):
    return pd.Timestamp(f"{day} {hhmm}").tz_localize(NY).tz_convert("UTC")


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "sniper.db"
    books = SniperStore(db)                      # creates fx etc.
    d0 = pd.Timestamp(SESSIONS[0]) - pd.Timedelta(days=10)
    books.put_fx({str((d0 + pd.Timedelta(days=i)).date()): 1.1
                  for i in range(120)})
    books.close()
    frames = synthetic_5m([TK], SESSIONS, seed=21)
    st = SignalStore(db)
    st.put_bars(TK, "5m", to_source_schema(frames[TK]))
    yield db, st, frames[TK]
    st.close()


def engine(st, **over):
    return sg.SignalEngine(sniper_cfg(), scfg(**over), st, TK, "5m")


def by_id(st, sid):
    return next(s for s in st.signals(TK) if s["signal_id"] == sid)


def prior_calibration(eng, session=DAY):
    before = [s for s in SESSIONS if s < session]
    return eng.calibrate(before[-3:], ny(session, "09:00"))


# ── causality ────────────────────────────────────────────────────────────
def test_vol_state_and_z_ignore_the_future_bit_for_bit(env, tmp_path):
    db, st, df5 = env
    e1 = engine(st)
    v1 = e1.vol(DAY)
    # a second database where every bar at or after DAY 10:00 NY is changed
    db2 = tmp_path / "pert.db"
    SniperStore(db2).close()
    st2 = SignalStore(db2)
    cut = ny(DAY, "10:00")
    pert = df5.copy()
    late = pert.index >= cut
    for c in ("Open", "High", "Low", "Close"):
        pert.loc[late, c] = pert.loc[late, c] * 1.37
    st2.put_bars(TK, "5m", to_source_schema(pert))
    e2 = engine(st2)
    assert e2.vol(DAY) == v1 and e2.vol(DAY).sigma2 == v1.sigma2
    # z of the 10:00 bar (slot 6) uses bars <= 10:00 only
    k = 6
    now = ny(DAY, "10:03")
    for e in (e1, e2):
        prior_calibration(e)
    z1 = e1.evaluate(now, DAY)["z"]
    z2 = e2.evaluate(now, DAY)["z"]
    assert z1 is not None and z1 == z2
    o1 = df5.loc[df5.index == ny(DAY, "09:30"), "Open"].iloc[0]
    c6 = df5.loc[df5["bar_end"] == ny(DAY, "10:00"), "Close"].iloc[0]
    assert z1 == pytest.approx(math.log(c6 / o1) /
                               math.sqrt(v1.sigma2 * v1.V[k - 1]),
                               rel=1e-12)
    st2.close()


def test_no_signal_on_the_bar_in_progress(env):
    _db, st, _df = env
    e = engine(st, z_star=1e-6)
    prior_calibration(e)
    # 10:07:59 NY: the bar 10:00-10:05 is not closed yet (grace 3 min)
    ev = e.evaluate(ny(DAY, "10:07") + pd.Timedelta(seconds=59), DAY)
    assert ev["bar_end"] == "2025-12-01 15:00:00"           # 10:00 NY
    assert e.closed_bars("5m", ny(DAY, "10:07"))["bar_end"].max() <= \
        ny(DAY, "10:04")
    with pytest.raises(AssertionError, match="look-ahead"):
        class Leaky(SignalStore):
            def bars(self, *a, **k):
                return SignalStore.bars(self, a[0], a[1], a[2], None)
        leaky = Leaky.__new__(Leaky)
        leaky.__dict__.update(st.__dict__)
        sg.SignalEngine(sniper_cfg(), scfg(), leaky, TK, "5m") \
            .closed_bars("5m", ny(DAY, "10:07"), "2025-12-01 14:00:00")


def test_no_signal_on_a_half_day(env):
    _db, st, _df = env
    e = engine(st, z_star=1e-6)
    prior_calibration(e, HALF_DAY)
    for hhmm in ("10:03", "11:03", "12:03"):
        ev = e.evaluate(ny(HALF_DAY, hhmm), HALF_DAY)
        assert "half_day" in ev["reasons"] and "signal_id" not in ev
    assert st.signals(TK) == []


# ── eligibility, fill, resolution ────────────────────────────────────────
def test_lifecycle_pending_open_resolved(env):
    _db, st, df5 = env
    e = engine(st, z_star=1e-6)
    prior_calibration(e)
    ev = e.step(ny(DAY, "10:03"))["evaluation"]
    sid = ev["signal_id"]
    sig = st.signals(TK)[0]
    assert sig["status"] == "pending_fill" and sig["entry"] is None
    assert sig["fill_bar_start"] == "2025-12-01 15:00:00"   # bar k+1
    c_k = df5.loc[df5["bar_end"] == ny(DAY, "10:00"), "Close"].iloc[0]
    assert sig["e_ref"] == c_k
    # a new signal is blocked while this one is live
    ev2 = e.step(ny(DAY, "10:08"))["evaluation"]
    assert "open_signal" in ev2["reasons"]
    sig = st.signals(TK, status=["open", "resolved"])[0]
    o_next = df5.loc[df5.index == ny(DAY, "10:00"), "Open"].iloc[0]
    side = sig["side"]
    half = 0.5 * sig["spread"]
    assert sig["entry"] == pytest.approx(o_next * (1 + half if side == "LONG"
                                                   else 1 - half))
    a, b = sig["a"], sig["b"]
    tp = sig["entry"] * math.exp(a if side == "LONG" else -a)
    assert sig["tp"] == pytest.approx(tp)
    for hhmm in ("10:13", "10:18", "10:23", "10:28", "10:33", "10:38"):
        e.step(ny(DAY, hhmm))
    sig = [s for s in st.signals(TK) if s["signal_id"] == sid][0]
    assert sig["status"] == "resolved" and sig["out_reason"] in (
        "tp", "sl", "expiry")
    assert sig["exit_bar_start"] <= sig["expiry_bar_end"]
    assert sig["bars_used"] == "5m"
    assert sig["r_multiple"] == pytest.approx(sig["ret_net_log"] / b)


def test_resolution_prefers_1m_bars(env):
    _db, st, df5 = env
    e = engine(st, z_star=1e-6)
    prior_calibration(e)
    e.step(ny(DAY, "10:03"))
    sig = st.signals(TK)[0]
    # 1m bars that walk flat inside the window (no touch) -> time exit on
    # the last 1m bar, at its close
    start = pd.Timestamp(sig["fill_bar_start"], tz="UTC")
    end = pd.Timestamp(sig["expiry_bar_end"], tz="UTC")
    o = df5.loc[df5.index == start, "Open"].iloc[0]
    idx = pd.date_range(start, end - pd.Timedelta(minutes=1), freq="1min")
    fine = pd.DataFrame({"open": o, "high": o, "low": o, "close": o,
                         "volume": 1.0, "bar_end": idx + pd.Timedelta(
                             minutes=1), "source": "ibkr",
                         "fetched_utc": pd.Timestamp("2025-01-01",
                                                     tz="UTC")},
                        index=idx)
    st.put_bars(TK, "1m", fine)
    e.step(end + pd.Timedelta(minutes=3))
    sig = by_id(st, sig["signal_id"])
    assert sig["status"] == "resolved" and sig["bars_used"] == "1m"
    assert sig["out_reason"] == "expiry" and sig["exit_price"] == o
    assert sig["out_source"] == "ibkr"


def test_unresolved_signal_is_void_after_the_close(env):
    db, st, _df = env
    e = engine(st, z_star=1e-6)
    prior_calibration(e)
    e.step(ny(DAY, "15:03"))
    sig = st.signals(TK)[0]
    with st._conn:                                # the feed stops
        st._conn.execute("DELETE FROM signal_bars WHERE bar_start >= ?",
                         (sig["fill_bar_start"],))
    e.step(ny(DAY, "16:03"))
    assert by_id(st, sig["signal_id"])["status"] == "pending_fill"
    e.step(ny(DAY, "16:34"))
    s = by_id(st, sig["signal_id"])
    assert s["status"] == "void" and s["void_reason"] == "missing_fill_bar"


def test_eligibility_reasons(env, tmp_path):
    _db, st, _df = env
    e = engine(st, z_star=1e-6)
    prior_calibration(e)
    ev = e.evaluate(ny(DAY, "15:53"), DAY)          # slot 76: H = 2 bars
    assert ev["slot"] == 76 and "too_close_to_close" not in ev["reasons"]
    ev = e.evaluate(ny(DAY, "15:58"), DAY)          # slot 77: H = 1 < 2
    assert ev["slot"] == 77 and "too_close_to_close" in ev["reasons"]
    assert "signal_id" not in ev
    # no EURUSD before the session -> no commission -> no signal
    db2 = tmp_path / "nofx.db"
    SniperStore(db2).close()
    st2 = SignalStore(db2)
    st2.put_bars(TK, "5m", to_source_schema(_df))
    e2 = engine(st2, z_star=1e-6)
    prior_calibration(e2)
    assert "no_fx" in e2.evaluate(ny(DAY, "10:03"), DAY)["reasons"]
    st2.close()


# ── runner states ────────────────────────────────────────────────────────
def test_runner_states(env, tmp_path):
    _db, st, df5 = env
    e = engine(st)
    out = e.step(ny(DAY, "10:03"))          # no frozen spread yet: it is
    assert out["state"] == "running"        # calibrated on the Sniper's
    cal = st.calibration(TK, "5m", DAY)     # calibration sessions before
    n_cal = sniper_cfg().s0.calibration_sessions
    before = [x for x in SESSIONS if x < DAY]
    assert cal["n_sessions"] == n_cal and cal["window_to"] == before[-1]
    assert cal["window_from"] == before[-n_cal]
    # weekend
    sat = pd.Timestamp("2025-12-06 15:00", tz="UTC")
    out = e.step(sat)
    rs = st.runner_state(TK, "5m")
    assert out["state"] == "waiting_market"
    assert rs["detail"]["next_open_utc"] == "2025-12-08 14:30:00"
    # stale feed: no bar after 10:00 while the clock says 11:03
    db2 = tmp_path / "stale.db"
    SniperStore(db2).close()
    st2 = SignalStore(db2)
    st2.put_bars(TK, "5m", to_source_schema(
        df5.loc[df5.index < ny(DAY, "10:00")]))
    out = engine(st2).step(ny(DAY, "11:03"))
    assert out["state"] == "stale_data"
    # too little history -> uncalibrated
    db3 = tmp_path / "short.db"
    SniperStore(db3).close()
    st3 = SignalStore(db3)
    st3.put_bars(TK, "5m", to_source_schema(
        df5.loc[df5.index >= ny(SESSIONS[-6], "09:30")]))
    out = engine(st3).step(ny(DAY, "10:03"))
    assert out["state"] == "uncalibrated"
    assert st3.runner_state(TK, "5m")["signals_state"] == "uncalibrated"
    st2.close()
    st3.close()


class FrameSource:
    """BarSource over a prepared frame (closed bars only)."""
    name = "yahoo"

    def __init__(self, df5):
        self.df = to_source_schema(df5)
        self.calls = []
        self.last = {"source": "yahoo", "fallback_reason": "disabled"}

    def bars(self, ticker, interval, lookback_days, now=None):
        self.calls.append((ticker, interval, lookback_days))
        if interval != "5m":
            return empty_frame()
        lim = pd.Timestamp(now) - pd.Timedelta(minutes=3)
        return self.df.loc[self.df["bar_end"] <= lim]


def test_refresh_backfills_then_records_the_fallback(tmp_path, env):
    _db, _st, df5 = env
    db = tmp_path / "live.db"
    SniperStore(db).close()
    st = SignalStore(db)
    src = FrameSource(df5)
    e = sg.SignalEngine(sniper_cfg(), scfg(), st, TK, "5m", source=src)
    e.step(ny(DAY, "10:03"))
    assert src.calls[0] == (TK, "5m", 60)                 # backfill
    e.step(ny(DAY, "10:08"))
    assert src.calls[-1][2] == 5                          # then short
    rs = st.runner_state(TK, "5m")
    assert rs["data_source"] == "yahoo"
    assert rs["fallback_reason"] == "disabled"
    assert rs["last_bar_end"] == "2025-12-01 15:05:00"
    st.close()


# ── the extended loop ────────────────────────────────────────────────────
def test_books_grid_of_the_extended_loop():
    cfg = sniper_cfg()                                    # books at 15m
    assert signal_cron_minutes(cfg, 5) == ",".join(
        str(m) for m in range(3, 60, 5))
    assert on_books_grid(cfg, ny(DAY, "10:03"), 5)
    assert on_books_grid(cfg, ny(DAY, "10:03") + pd.Timedelta(seconds=50),
                         5)
    assert not on_books_grid(cfg, ny(DAY, "10:08"), 5)
    assert not on_books_grid(cfg, ny(DAY, "10:13"), 5)
    assert on_books_grid(cfg, ny(DAY, "10:18"), 5)
    assert all(on_books_grid(cfg, ny(DAY, f"10:{m:02d}"), 15)
               for m in (3, 18, 33, 48))


def test_once_with_interval_runs_books_then_signals(tmp_path, monkeypatch,
                                                    env):
    import agent.sniper.daemon as sd
    from sniper_helpers import PEERS, populate, put_calibration
    from sniper_helpers import SESSIONS as BOOK_SESSIONS
    from sniper_helpers import TARGET
    _db, _st, df5 = env
    db = tmp_path / "once.db"
    books = SniperStore(db)
    populate(books, BOOK_SESSIONS)
    put_calibration(books, sniper_cfg(), BOOK_SESSIONS[5])
    books.close()
    monkeypatch.setattr(sd, "require_protocol",
                        lambda cfg: {"version": 0, "sha256": "test"})

    def make_refresh(cfg, store, ticker, deps_ref, fetcher=None):
        def refresh(now, session):
            deps_ref["deps"].peers = list(PEERS)
        return refresh
    monkeypatch.setattr(sd, "make_refresh", make_refresh)
    day = BOOK_SESSIONS[7]
    out = sd.run_once(sniper_cfg(), TARGET, f"{day} 10:03", True, str(db),
                      interval="5m", signal_source=FrameSource(df5),
                      scfg=scfg())
    assert out["status"] == "done"
    assert out["signals"]["state"] in ("running", "uncalibrated")
    st = SignalStore(db, readonly=True)
    assert st.runner_state(TARGET, "5m") is not None
    st.close()
    json.dumps(out, default=str)


def test_replay_cli_with_signals_writes_the_statistics_report(tmp_path):
    """The Phase-6 command, offline on synthetic data: books + signals
    replay and the markdown report of the §3.6 statistics."""
    from agent.sniper import replay
    from sniper_helpers import PEERS, populate
    from sniper_helpers import SESSIONS as BOOK_SESSIONS
    from sniper_helpers import TARGET
    cfg_path = tmp_path / "sniper_config.json"
    cfg_path.write_text(json.dumps(sniper_cfg().model_dump(mode="json")))
    sig_path = tmp_path / "signals.json"
    sig_path.write_text(json.dumps(scfg(
        profile_sessions=5, ewma_init_sessions=3, ewma_max_sessions=6,
        z_star=0.5, stats_min_n=5).model_dump(mode="json")))
    db = tmp_path / "replay.db"
    st = SniperStore(db)
    populate(st, BOOK_SESSIONS)
    st.close()
    rc = replay.main(["--ticker", TARGET, "--from", BOOK_SESSIONS[0],
                      "--to", BOOK_SESSIONS[-1], "--db", str(db),
                      "--offline", "--peers", ",".join(PEERS), "--config",
                      str(cfg_path), "--signals", "5m", "--signal-config",
                      str(sig_path)])
    assert rc == 0
    md = (tmp_path / "replay_signals.md").read_text()
    assert "Frequenza di TP contro il nullo" in md
    assert "Rendimento netto medio" in md and "SE HAC" in md
    meta = SniperStore(db).meta("replay_result")
    assert meta["signals"]["stats"]["status"] == "ok"
    assert meta["signals"]["stats"]["n"] >= 5
