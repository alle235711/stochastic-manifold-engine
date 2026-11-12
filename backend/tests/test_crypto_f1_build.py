"""F1 event builder + data layer on synthetic archives: columns, statuses, carry, spot leg, survivorship, store."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

import crypto_f1_helpers as W
import crypto_helpers as CH
from crypto import bulk, holdout
from crypto.f1 import data as fd
from crypto.f1.build import HourlyGrid, build_symbol_events, event_columns, perp_spot_correlation
from crypto.f1.carry import HOUR_MS
from crypto_helpers import FakeBulk, ms

H = HOUR_MS
TODAY = date(2026, 11, 8)
T0 = ms(2024, 1, 1)


def _grid(n=400, seed=1, t0=T0, qv=1e6, drift=0.0, scale=1.0):
    o, h, l, c = W.walk(n, seed=seed, drift=drift)
    df = pd.DataFrame(
        {
            "open_time": t0 + np.arange(n) * H,
            "open": o * scale,
            "high": h * scale,
            "low": l * scale,
            "close": c * scale,
            "quote_volume": np.full(n, qv),
        }
    )
    return HourlyGrid.from_klines(df)


def _funding(n_settle=120, extreme_at=(100,), rate=-0.004, intervals=None, t0=T0, skip=()):
    times = [t0 + i * 8 * H for i in range(n_settle) if i not in skip]
    rates = [1e-4] * len(times)
    for j in extreme_at:
        rates[j] = rate
    iv = [8] * len(times) if intervals is None else intervals
    return pd.DataFrame({"calc_time": times, "rate": rates, "interval_h": iv})


def test_columns_and_one_low_extreme_with_manual_numbers():
    g = _grid(n=1200)
    ev = build_symbol_events("X", _funding(), g, pcts=[1.0], min_history=40, holdout_start_ms=None)
    lo = ev[ev["tail"] == "lo"]
    assert len(lo) == 1 and set(event_columns()) <= set(ev.columns)
    r = lo.iloc[0]
    settle = T0 + 100 * 8 * H
    assert r["calc_time"] == settle and r["entry_ms"] == settle + H and r["interval_h"] == 8
    i = (r["entry_ms"] - T0) // H
    assert r["ret_8h"] == pytest.approx(g.open[i + 8] / g.open[i] - 1)
    assert r["ret_24h"] == pytest.approx(g.open[i + 24] / g.open[i] - 1)
    assert r["ret_72h"] == pytest.approx(g.open[i + 72] / g.open[i] - 1)
    # carry: settlements at settle+8h (and +16h, +24h): rates 1e-4 each, the extreme itself is BEFORE the entry
    assert r["carry_long_8h"] == pytest.approx(1e-4) and r["nset_8h"] == 1
    assert r["carry_long_24h"] == pytest.approx(3e-4) and r["carry_long_72h"] == pytest.approx(9e-4)
    assert r["qv24"] == pytest.approx(24 * 1e6)  # 24 closed bars of 1e6
    assert r["rate_ann"] == pytest.approx(-0.004 / 8 * 24 * 365)
    assert (r["status_8h"], r["status_24h"], r["status_72h"]) == ("complete",) * 3
    assert r["cgap_8h"] == 0 and np.isnan(r["retlast_8h"])
    assert r["spot_status_8h"] == "no_spot" and np.isnan(r["spot_ret_8h"])
    assert np.isfinite(r["spread_perp"]) and r["spread_perp"] >= 0


def test_mixed_funding_intervals_carry_is_the_sum_of_the_real_settlements():
    g = _grid(n=1200)
    t = [T0 + i * 8 * H for i in range(0, 100)]  # 8 h regime up to the extreme at settlement 99
    ext = T0 + 99 * 8 * H
    t4 = [ext + 4 * H * k for k in range(1, 8)]  # then 4 h
    t1 = [t4[-1] + H * k for k in range(1, 60)]  # then 1 h
    times = t + t4 + t1
    iv = [8] * len(t) + [4] * len(t4) + [1] * len(t1)
    rates = [1e-4] * len(times)
    rates[99] = -0.004
    fr = pd.DataFrame({"calc_time": times, "rate": rates, "interval_h": iv})
    ev = build_symbol_events("X", fr, g, pcts=[1.0], min_history=40)
    r = ev[ev["tail"] == "lo"].iloc[0]
    entry = ext + H
    exp = sum(rt for tt, rt in zip(times, rates) if entry < tt <= entry + 24 * H)
    assert r["carry_long_24h"] == pytest.approx(exp)
    assert r["nset_24h"] == sum(1 for tt in times if entry < tt <= entry + 24 * H)
    assert r["interval_h"] == 8  # the interval of the event settlement itself
    assert r["cgap_24h"] == 0


def test_a_missing_settlement_inside_the_window_is_flagged():
    g = _grid(n=1200)
    fr = _funding(skip=(101,))  # settlement 101 is absent from the archive
    ev = build_symbol_events("X", fr, g, pcts=[1.0], min_history=40)
    r = ev[ev["tail"] == "lo"].iloc[0]
    assert r["cgap_24h"] == 1 and r["cgap_8h"] == 1  # (entry, +8h] contains the hole 100 -> 102


def test_series_end_gets_a_last_close_return_and_a_status_while_holdout_cut_does_not():
    n = 100 * 8 + 12  # the perp series ends 12 h after the event settlement: delisting
    g = _grid(n=n)
    ev = build_symbol_events("X", _funding(n_settle=101), g, pcts=[1.0], min_history=40, holdout_start_ms=T0 + 10**12)
    r = ev[ev["tail"] == "lo"].iloc[0]
    i = (r["entry_ms"] - T0) // H
    assert r["status_8h"] == "complete" and r["status_24h"] == "series_end"
    assert r["retlast_24h"] == pytest.approx(g.last_close / g.open[i] - 1)
    assert np.isnan(r["retlast_8h"])  # only where the window really runs past the end
    # same data, but the series stops exactly at the holdout: the window is cut by the holdout, not by a delisting
    ho = T0 + n * H
    ev2 = build_symbol_events("X", _funding(n_settle=101), g, pcts=[1.0], min_history=40, holdout_start_ms=ho)
    r2 = ev2[ev2["tail"] == "lo"].iloc[0]
    assert r2["status_24h"] == "holdout_cut" and np.isnan(r2["retlast_24h"])


def test_spot_leg_uses_the_same_window_and_only_where_the_perp_window_is_complete():
    g = _grid(n=1200, seed=1)
    spot = _grid(n=1200, seed=1, scale=0.999)  # same path: correlation 1
    assert perp_spot_correlation(g, spot)["corr"] == pytest.approx(1.0)
    ev = build_symbol_events("X", _funding(), g, spot=spot, pcts=[1.0], min_history=40)
    r = ev[ev["tail"] == "lo"].iloc[0]
    assert r["spot_ret_24h"] == pytest.approx(r["ret_24h"]) and r["spot_status_24h"] == "complete"
    assert np.isfinite(r["spread_spot"])


def test_btc_regime_is_the_causal_7d_return_at_the_entry():
    g, btc = _grid(n=1200, seed=1), _grid(n=1200, seed=9, drift=0.0005)
    ev = build_symbol_events("X", _funding(), g, btc=btc, pcts=[1.0], min_history=40)
    r = ev[ev["tail"] == "lo"].iloc[0]
    i = (r["entry_ms"] - T0) // H
    assert r["btc_ret7d"] == pytest.approx(btc.open[i] / btc.open[i - 168] - 1)


def test_no_event_without_enough_history_returns_an_empty_typed_frame():
    ev = build_symbol_events("X", _funding(extreme_at=()), _grid(n=1200), pcts=[1.0], min_history=40)
    assert ev.empty and "entry_ms" in ev.columns


# ── data layer ──
def test_spot_pairing_requires_the_returns_to_track_each_other_and_maps_1000_prefix():
    files, _ = W.make_world(("1000XUSDT", "ZZZUSDT"), days=100, spot=(), extreme_every=30)
    o, h, l, c = W.walk(100 * 24, seed=7)  # spot of "X" = the SAME walk as 1000XUSDT (k=0 in make_world -> seed 7)
    W.put_klines(files, "spot", "XUSDT", T0, o, h, l, c)
    o2, h2, l2, c2 = W.walk(100 * 24, seed=123)
    W.put_klines(files, "spot", "ZZZUSDT", T0, o2, h2, l2, c2)
    fake = FakeBulk(files)
    st, _, grid_x = fd.load_perp(fake, "1000XUSDT", today=TODAY, min_history=40)
    sp, info = fd.load_spot(fake, "1000XUSDT", grid_x, today=TODAY)
    assert info["spot_state"] == "ok" and info["spot_symbol"] == "XUSDT" and sp is not None
    st, _, grid_z = fd.load_perp(fake, "ZZZUSDT", today=TODAY, min_history=40)
    sp2, info2 = fd.load_spot(fake, "ZZZUSDT", grid_z, today=TODAY)
    assert sp2 is None and info2["spot_state"] == "spot_mismatch" and abs(info2["spot_corr"]) < 0.9
    st, _, grid_n = fd.load_perp(
        FakeBulk({k: v for k, v in files.items() if "spot" not in k}), "ZZZUSDT", today=TODAY, min_history=40
    )
    assert (
        fd.load_spot(FakeBulk({k: v for k, v in files.items() if "spot" not in k}), "ZZZUSDT", grid_n, today=TODAY)[1][
            "spot_state"
        ]
        == "no_spot"
    )


def test_load_perp_never_requests_a_holdout_month_and_reports_statuses():
    files, _ = W.make_world(("AAAUSDT",), days=60)
    files[bulk.funding_key("LATEUSDT", "2026-09")] = CH.funding_zip([(ms(2026, 9, 1), 8, 0.0001)])
    files[bulk.funding_key("SHORTUSDT", "2024-01")] = CH.funding_zip([(T0, 8, 1e-4)])
    fake = FakeBulk(files)
    assert fd.load_perp(fake, "LATEUSDT", today=TODAY, min_history=40)[0] == "no_allowed_funding_months"
    assert fd.load_perp(fake, "SHORTUSDT", today=TODAY, min_history=40)[0] == "too_little_funding_history"
    assert not [k for k in fake.fetched if "2026-09" in k]


def test_build_all_survivorship_and_store_roundtrip(tmp_path):
    files, _ = W.make_world(("AAAUSDT", "BBBUSDT"), days=120, spot=("AAAUSDT",), extreme_every=25)
    # BBBUSDT is delisted: its series ends early in the archive
    fake = FakeBulk(files)
    built = fd.build_all(
        fake, ["AAAUSDT", "BBBUSDT"], today=TODAY, pcts=[1.0, 5.0], min_history=40, mode="expanding", entry_delay_bars=1
    )
    res, ev = built["results"], built["events"]
    assert set(res) == {"AAAUSDT", "BBBUSDT", "BTCUSDT"} and set(ev["symbol"]) <= {"AAAUSDT", "BBBUSDT"}
    s = fd.survivorship({k: v for k, v in res.items() if k != "BTCUSDT"}, built["holdout_start_ms"])
    assert s["n_ok"] == 2 and s["n_ended_before_window_end"] == 2  # the synthetic archive stops in 2024
    assert s["symbols_with_data_by_year"]["2024"] == 2 and s["spot_state_counts"] == {"ok": 1, "no_spot": 1}
    p = tmp_path / "s.npz"
    fd.save_store(p, res)
    st = fd.load_store(p)
    assert set(st["perp"]) == {"AAAUSDT", "BBBUSDT", "BTCUSDT"} and set(st["spot"]) == {"AAAUSDT"}
    a = res["AAAUSDT"]["perp"]
    assert st["perp"]["AAAUSDT"].t0 == a.t0 and np.array_equal(st["perp"]["AAAUSDT"].open, a.open, equal_nan=True)
    assert st["perp"]["AAAUSDT"].last_close == pytest.approx(a.last_close)
    f0, f1 = res["AAAUSDT"]["funding"], st["funding"]["AAAUSDT"]
    assert np.array_equal(f0.st, f1.st) and np.allclose(f0.rate, f1.rate)


def test_btc_is_required():
    files, _ = W.make_world(("AAAUSDT",), days=60)
    files = {k: v for k, v in files.items() if "BTCUSDT" not in k}
    with pytest.raises(RuntimeError):
        fd.build_all(
            FakeBulk(files), ["AAAUSDT"], today=TODAY, pcts=[1.0], min_history=40, mode="expanding", entry_delay_bars=1
        )


def test_holdout_months_are_clipped_by_the_guard():
    assert holdout.is_allowed_month("2026-07", TODAY) and not holdout.is_allowed_month("2026-08", TODAY)
