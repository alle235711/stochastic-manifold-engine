"""Intraday Sniper: payload of the non-stationary models (real models on
synthetic bars; no network)."""

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from agent.sniper.clock import utc
from agent.sniper.data import FrozenBarProvider, StoreBarProvider
from agent.sniper.features import (
    MARKET_KEYS, PAYLOAD_KEYS, QD_KEYS, StaleBar, WV_KEYS,
    compute_market_payload, cost_sigma, decision_payload,
    session_log_returns,
)
from agent.sniper.store import SniperStore
from sniper_helpers import PEERS, SESSIONS, TARGET, populate, sniper_cfg

GRACE = timedelta(minutes=3)
CFG = sniper_cfg()


def ny(s):
    return utc(pd.Timestamp(s).tz_localize("America/New_York"))


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    st = SniperStore(tmp_path_factory.mktemp("feat") / "s.db")
    populate(st, SESSIONS[:7])
    yield st
    st.close()


def payload_at(store, when, peers=PEERS, cfg=CFG):
    t = ny(when)
    prov = StoreBarProvider(store, GRACE)
    return compute_market_payload(prov, cfg, TARGET, peers, t, t + GRACE)


def test_payload_keys_order_rounding_and_status(store):
    p = payload_at(store, f"{SESSIONS[6]} 11:00")
    assert tuple(p.features) == MARKET_KEYS
    assert p.features["wv_status"] == "ok" and p.features["qd_status"] == "ok"
    for k, v in p.features.items():
        if isinstance(v, float):
            assert v == round(v, 4)
    assert p.features["qd_n_assets"] == 6
    assert p.diagnostics["n_bars"] == CFG.instrument.window_bars == 130
    assert p.session == SESSIONS[6]


def test_coi_ages_are_reported(store):
    f = payload_at(store, f"{SESSIONS[6]} 14:00").features
    assert f["wv_shock_age"] == 3
    assert f["wv_b28_age"] == 11
    assert f["wv_ridge_age"] is None or f["wv_ridge_age"] >= 30
    assert 0.0 <= f["wv_shock_pctile"] <= 1.0
    assert 0.0 <= f["qd_gap_pctile"] <= 1.0


def test_no_look_ahead_future_bars_do_not_change_the_payload(
        store, tmp_path):
    """Payload(t) with the full history == payload(t) with bars <= t only."""
    t = ny(f"{SESSIONS[6]} 12:15")
    full = payload_at(store, f"{SESSIONS[6]} 12:15")
    cut = SniperStore(tmp_path / "cut.db")
    for tk in [TARGET, *PEERS]:
        df = store.bars(tk, "15m")
        cut.put_bars(tk, "15m", df.loc[df["bar_end"] <= t])
    prov = FrozenBarProvider(cut, GRACE, [(x, "15m") for x in
                                          [TARGET, *PEERS]], t + GRACE)
    p2 = compute_market_payload(prov, CFG, TARGET, PEERS, t, t + GRACE)
    assert p2.payload_hash == full.payload_hash
    assert p2.features == full.features


def test_bars_after_t_are_never_used_even_if_served(store):
    """A provider that (wrongly) serves later bars is cut at t."""
    t = ny(f"{SESSIONS[6]} 12:15")

    class Leaky:
        def bars(self, ticker, interval, now, since=None):
            return store.bars(ticker, interval, since)

    p = compute_market_payload(Leaky(), CFG, TARGET, PEERS, t, t + GRACE)
    assert p.payload_hash == payload_at(store,
                                        f"{SESSIONS[6]} 12:15").payload_hash


def test_payload_is_deterministic(store):
    a = payload_at(store, f"{SESSIONS[5]} 13:30")
    b = payload_at(store, f"{SESSIONS[5]} 13:30")
    assert a.payload_hash == b.payload_hash and a.features == b.features


def test_stale_target_bar_raises(store):
    t = ny(f"{SESSIONS[6]} 16:30")             # after the close: no bar
    with pytest.raises(StaleBar):
        compute_market_payload(StoreBarProvider(store, GRACE), CFG, TARGET,
                               PEERS, t, t + GRACE)


def test_short_history_degrades_the_wavelet(store):
    p = payload_at(store, f"{SESSIONS[1]} 10:00")   # ~30 bars of history
    assert p.features["wv_status"] == "degraded"
    assert all(p.features[k] is None for k in WV_KEYS[1:])
    assert p.features["qd_status"] == "degraded"
    assert all(p.features[k] is None for k in QD_KEYS[1:])


def test_too_few_assets_degrades_quantum_dynamics(store):
    p = payload_at(store, f"{SESSIONS[6]} 11:00", peers=PEERS[:2])
    assert p.features["qd_status"] == "degraded"
    assert all(p.features[k] is None for k in QD_KEYS[1:])
    assert p.features["wv_status"] == "ok"


def test_peer_without_bar_t_is_dropped(tmp_path):
    st = SniperStore(tmp_path / "s.db")
    populate(st, SESSIONS[:7])
    t = ny(f"{SESSIONS[6]} 11:00")
    st._conn.execute("DELETE FROM bars WHERE ticker = ? AND bar_end = ?",
                     (PEERS[0], t.strftime("%Y-%m-%d %H:%M:%S")))
    st._conn.commit()
    p = compute_market_payload(StoreBarProvider(st, GRACE), CFG, TARGET,
                               PEERS, t, t + GRACE)
    assert p.features["qd_status"] == "ok"
    assert p.features["qd_n_assets"] == 5


def test_session_returns_exclude_the_overnight_gap(store):
    df = store.bars(TARGET, "15m")
    r = session_log_returns(df)
    days = df.index.tz_convert("America/New_York").date
    first = np.r_[True, days[1:] != days[:-1]]
    np.testing.assert_allclose(r[first], np.log(df.Close / df.Open)[first])
    np.testing.assert_allclose(
        r[~first], np.log(df.Close / df.Close.shift(1))[~first])


def test_decision_payload_has_no_signed_price_feature():
    market = {k: None for k in MARKET_KEYS}
    p = decision_payload(market, "FLAT", 7, True, 0.523456)
    assert tuple(p) == PAYLOAD_KEYS
    assert [k for k in p if k.startswith("px_")] == ["px_cost_sigma"]
    assert p["px_cost_sigma"] == 0.5235 and p["st_bars_to_close"] == 7
    assert "st_pnl_vs_stop" not in p


def test_cost_sigma_is_round_trip_cost_over_bar_sigma():
    c = cost_sigma(3.3, 10000.0, 5e-4, 0.0023)
    assert c == pytest.approx(2 * (3.3 / 10000 + 2.5e-4) / 0.0023)
    assert cost_sigma(None, 10000.0, 5e-4, 0.0023) is None
