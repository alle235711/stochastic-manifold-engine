"""Intraday Sniper: configuration, session clock, bars and providers (no
network)."""

from datetime import timedelta

import pandas as pd
import pytest
from pydantic import ValidationError

from agent.sniper.clock import SessionClock, fmt, utc
from agent.sniper.config import load_sniper_config, sniper_config_hash
from agent.sniper.data import (
    FrozenBarProvider, StoreBarProvider, closed, refresh_bars, refresh_fx,
    to_bars,
)
from agent.sniper.store import SniperStore
from sniper_helpers import (
    PEERS, SESSIONS, TARGET, fake_fetcher, fx_frame, populate, sniper_cfg,
    synthetic_5m,
)

GRACE = timedelta(minutes=3)


def ny(s):
    return utc(pd.Timestamp(s).tz_localize("America/New_York"))


# ── configuration ────────────────────────────────────────────────────────
def test_default_config_validates_and_hash_is_stable():
    a, b = load_sniper_config(), load_sniper_config()
    assert sniper_config_hash(a) == sniper_config_hash(b)
    assert a.instrument.window_bars == 260
    assert a.book.allow_short is False and a.llm.retries == 0
    assert a.costs.spread_bps is None and a.instrument.fill_interval == "5m"


@pytest.mark.parametrize("path,value", [
    ("book.allow_short", True), ("llm.retries", 1),
    ("schedule.flat_at", "15:50"), ("instrument.interval", "1m"),
    ("llm.temperature", 0.2)])
def test_invalid_configs_are_rejected(path, value):
    with pytest.raises(ValidationError):
        sniper_cfg(**{path: value})


def test_extra_keys_are_rejected():
    import json
    from agent.sniper.config import SNIPER_CONFIG_PATH, SniperConfig
    raw = json.loads(SNIPER_CONFIG_PATH.read_text())
    raw["book"]["leverage"] = 2
    with pytest.raises(ValidationError):
        SniperConfig.model_validate(raw)


# ── clock ────────────────────────────────────────────────────────────────
def test_regular_session_grid_and_schedule():
    c = SessionClock.of("2025-11-25", sniper_cfg())
    ends = c.bar_ends()
    assert len(ends) == 26
    assert ends[0] == ny("2025-11-25 09:45") and \
        ends[-1] == ny("2025-11-25 16:00")
    assert c.first_decision_end == ny("2025-11-25 09:45")
    assert c.last_decision_end == ny("2025-11-25 15:30")
    assert c.flat_at == ny("2025-11-25 15:45")
    assert sum(c.is_decision_bar(e) for e in ends) == 24
    assert c.bars_to_flat(ny("2025-11-25 15:30")) == 1


def test_early_close_shifts_the_schedule():
    c = SessionClock.of("2025-11-28", sniper_cfg())
    assert c.close_utc == ny("2025-11-28 13:00")
    assert len(c.bar_ends()) == 14
    assert c.last_decision_end == ny("2025-11-28 12:30")
    assert c.flat_at == ny("2025-11-28 12:45")


def test_causal_fill_bar_is_the_first_5m_bar_after_the_decision():
    c = SessionClock.of("2025-11-25", sniper_cfg())
    assert c.fill_bar_start(ny("2025-11-25 10:03")) == \
        ny("2025-11-25 10:05")
    assert c.fill_bar_start(ny("2025-11-25 10:05")) == \
        ny("2025-11-25 10:05")
    assert c.fill_bar_start(ny("2025-11-25 10:05:01")) == \
        ny("2025-11-25 10:10")
    assert c.latest_bar_end(ny("2025-11-25 10:02"), pd.Timedelta(GRACE)) \
        == ny("2025-11-25 09:45")
    assert c.latest_bar_end(ny("2025-11-25 10:03"), pd.Timedelta(GRACE)) \
        == ny("2025-11-25 10:00")


# ── bars ─────────────────────────────────────────────────────────────────
def _raw_15m():
    b5 = synthetic_5m([TARGET], SESSIONS[:2])[TARGET]
    from sniper_helpers import aggregate
    df = aggregate(b5).drop(columns="bar_end")
    pre = pd.DataFrame(df.iloc[:1].values, columns=df.columns,
                       index=[df.index[0] - pd.Timedelta(hours=1)])
    return pd.concat([pre, df]).tz_convert("America/New_York")


def test_to_bars_keeps_regular_session_bars_in_utc():
    out = to_bars(_raw_15m(), 15)
    assert str(out.index.tz) == "UTC"
    assert len(out) == 52                      # pre-market bar dropped
    assert (out["bar_end"] - out.index == pd.Timedelta(minutes=15)).all()


def test_closed_drops_the_bar_in_progress():
    out = to_bars(_raw_15m(), 15)
    now = ny(f"{SESSIONS[1]} 10:17")
    kept = closed(out, now, GRACE)
    assert kept["bar_end"].max() == ny(f"{SESSIONS[1]} 10:00")


def test_refresh_bars_stores_closed_bars_idempotently(tmp_path):
    st = SniperStore(tmp_path / "s.db")
    fetch = fake_fetcher({TARGET: _raw_15m()})
    now = ny(f"{SESSIONS[1]} 12:05")
    a = refresh_bars(st, [TARGET], "15m", 15, now, "60d", GRACE, fetch,
                     sleep=lambda s: None)
    b = refresh_bars(st, [TARGET], "15m", 15, now, "60d", GRACE, fetch,
                     sleep=lambda s: None)
    df = st.bars(TARGET, "15m")
    assert a["rows"] == b["rows"] == len(df) == 26 + 10   # 09:45..12:00
    assert df["bar_end"].max() == ny(f"{SESSIONS[1]} 12:00")
    assert fetch.calls[0]["interval"] == "15m" and \
        fetch.calls[0]["period"] == "60d"


def test_refresh_reports_missing_tickers(tmp_path):
    st = SniperStore(tmp_path / "s.db")
    out = refresh_bars(st, [TARGET, "NOPE"], "15m", 15,
                       ny(f"{SESSIONS[1]} 16:10"), "60d", GRACE,
                       fake_fetcher({TARGET: _raw_15m()}),
                       sleep=lambda s: None)
    assert out["missing"] == ["NOPE"]


def test_refresh_fx_keeps_closed_days_only(tmp_path):
    st = SniperStore(tmp_path / "s.db")
    fetch = fake_fetcher({"EURUSD=X": fx_frame(SESSIONS[:3], 1.2)})
    refresh_fx(st, "EURUSD=X", ny(f"{SESSIONS[2]} 12:00"), GRACE,
               fetcher=fetch, sleep=lambda s: None)
    assert st.fx_before(SESSIONS[2]) == 1.2          # day before: closed
    assert st.fx_before(SESSIONS[0]) is None
    assert st._conn.execute("SELECT COUNT(*) FROM fx").fetchone()[0] == 2


# ── providers: no look-ahead ─────────────────────────────────────────────
def test_providers_never_serve_a_bar_past_now_minus_grace(tmp_path):
    st = SniperStore(tmp_path / "s.db")
    populate(st, SESSIONS[:3])
    now = ny(f"{SESSIONS[2]} 11:02")
    live = StoreBarProvider(st, GRACE).bars(TARGET, "15m", now)
    frozen = FrozenBarProvider(st, GRACE, [(TARGET, "15m")],
                               ny(f"{SESSIONS[2]} 23:00"))
    rep = frozen.bars(TARGET, "15m", now)
    assert live["bar_end"].max() == rep["bar_end"].max() == \
        ny(f"{SESSIONS[2]} 10:45")
    assert len(live) == len(rep)
    since = frozen.bars(TARGET, "15m", now, fmt(ny(f"{SESSIONS[2]} 10:00")))
    assert since["bar_end"].min() == ny(f"{SESSIONS[2]} 10:15")


def test_frozen_provider_refuses_requests_past_the_horizon(tmp_path):
    st = SniperStore(tmp_path / "s.db")
    populate(st, SESSIONS[:2])
    p = FrozenBarProvider(st, GRACE, [(TARGET, "15m")],
                          ny(f"{SESSIONS[0]} 23:00"))
    with pytest.raises(AssertionError, match="horizon"):
        p.bars(TARGET, "15m", ny(f"{SESSIONS[1]} 10:03"))


def test_store_bar_sessions_and_peers(tmp_path):
    st = SniperStore(tmp_path / "s.db")
    populate(st, SESSIONS[:3])
    assert st.bar_sessions(TARGET, "15m") == SESSIONS[:3]
    assert st.bar_tickers("15m") == sorted([TARGET, *PEERS])
    assert st.bar_tickers("5m") == [TARGET]
