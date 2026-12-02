"""Synchronous grid and mark bracket on synthetic data with known truth (research.datakit.hyperliquid_archive.grid)."""

import numpy as np
import pytest

from research.datakit.hyperliquid_archive import grid

T0 = 1760054400000  # 2025-10-10T00:00:00Z
N = 1440
MIN = 60_000
TS = T0 + np.arange(N, dtype=np.int64) * MIN


def flat(v=100.0):
    return np.full(N, float(v))


def bars(low=80.0, n=500, k=1):
    """k consecutive 4h bars starting at T0; the first one carries the HL low."""
    t = T0 + np.arange(k, dtype=np.int64) * grid.FOUR_H_MS
    lo = np.full(k, 100.0)
    lo[0] = low
    return {
        "t": t,
        "o": np.full(k, 100.0),
        "h": np.full(k, 101.0),
        "l": lo,
        "c": np.full(k, 100.0),
        "v": np.full(k, 5.0),
        "n": np.full(k, float(n)),
    }


def funding(premium=0.0, rate=1.25e-5):
    stamps = (TS // grid.HOUR_MS + 1) * grid.HOUR_MS
    return {int(s): (premium, rate) for s in np.unique(stamps)}


def inputs(**kw):
    base = dict(
        coin="X",
        ts_ms=TS,
        index_close=flat(),
        index_low=flat(),
        perp_close={"binance": flat()},
        perp_low={"binance": flat()},
        binance_mark_close=flat(),
        bars_4h=bars(),
        funding=funding(),
        slip_bp=np.full(N, 5.0),
    )
    base.update(kw)
    return grid.CoinInputs(**base)


def panic_at(minute, low=90.0):
    lo = flat()
    lo[minute] = low
    return lo


def test_scenarios_on_a_flat_market_with_a_short_hl_tear():
    res = grid.compute_coin(inputs(index_low=panic_at(100), perp_low={"binance": panic_at(100, 91.0)}))
    assert (res["mark_opt"] == 100.0).all() and np.allclose(
        res["mark_mid"], 100.0
    )  # no CEX dislocation, premium 0 -> mid = O
    inbar = np.arange(N) < 240
    assert (res["mark_pess_bar"][inbar] == 80.0).all() and np.isnan(
        res["mark_pess_bar"][~inbar]
    ).all()  # the bar low on the whole bar only
    s = res["mark_pess_sync"]
    assert (s[:98] == 100.0).all()  # before t* - 2 min: base
    assert (s[98:103] == 80.0).all()  # |t - t*| <= 2 min: the HL low
    for k in (103, 110, 150):
        assert s[k] == pytest.approx(100 - 20 * np.exp(-(k - 102) * 60 / 150))  # exponential relaxation, tau = 150 s
    assert res["_t_star"].tolist() == [[T0, T0 + 100 * MIN]]
    assert (res["mark_pess_bar"][inbar] <= res["mark_pess_sync"][inbar] + 1e-12).all()
    assert (res["mark_pess_sync"][inbar] <= res["mark_mid"][inbar]).all() and (res["mark_mid"] <= res["mark_opt"]).all()


def test_the_bracket_is_ordered_everywhere_on_random_markets():
    rng = np.random.default_rng(20261202)
    for _ in range(25):
        idx = 100 * np.exp(np.cumsum(rng.normal(0, 0.002, N)))
        per = idx * (1 + rng.normal(-0.01, 0.01, N))
        low_i, low_p = idx * (1 - np.abs(rng.normal(0, 0.003, N))), per * (1 - np.abs(rng.normal(0, 0.003, N)))
        for arr in (idx, per, low_i, low_p):
            arr[rng.random(N) < 0.02] = np.nan
        f = {
            int(s): (float(rng.normal(-0.002, 0.003)), 1e-5) for s in np.unique((TS // grid.HOUR_MS + 1) * grid.HOUR_MS)
        }
        b = bars(low=float(idx[np.isfinite(idx)].min()) * rng.uniform(0.7, 1.05), k=6)
        res = grid.compute_coin(
            inputs(
                index_close=idx,
                index_low=low_i,
                perp_close={"binance": per},
                perp_low={"binance": low_p},
                funding=f,
                bars_4h=b,
            )
        )
        ok = (
            np.isfinite(res["mark_pess_bar"])
            & np.isfinite(res["mark_pess_sync"])
            & np.isfinite(res["mark_mid"])
            & np.isfinite(res["mark_opt"])
        )
        assert ok.sum() > 1000
        assert (res["mark_pess_bar"][ok] <= res["mark_pess_sync"][ok] + 1e-9).all()
        assert (res["mark_pess_sync"][ok] <= res["mark_mid"][ok] + 1e-9).all()
        assert (res["mark_mid"][ok] <= res["mark_opt"][ok] + 1e-9).all()


def test_premium_zero_keeps_the_mark_on_the_oracle_and_a_large_premium_drags_it_down():
    perp = flat(90.0)  # CEX perp 10 % under the index for the whole day
    quiet = grid.compute_coin(
        inputs(perp_close={"binance": perp}, perp_low={"binance": perp}, funding=funding(premium=1e-9))
    )
    assert (
        np.allclose(quiet["mark_mid"], 100.0) and (quiet["mid_status"] == 1).all()
    )  # opposite sign of basis and premium -> premium itself
    assert np.allclose(quiet["d_hat"], 0.0, atol=1e-6)  # premium ~ 0: no sustained local dislocation
    persistent = grid.compute_coin(
        inputs(perp_close={"binance": perp}, perp_low={"binance": perp}, funding=funding(premium=-0.05))
    )
    assert (
        np.allclose(persistent["d_hat"], -0.05) and (persistent["mid_status"] == 0).all()
    )  # hourly mean of d^ equals the premium (bar low 80 allows -20 %)
    assert np.allclose(persistent["mark_mid"], 95.0)  # median(C1 = 95, C2 = 95, C3 = 90)
    assert np.allclose(persistent["mark_opt"], 100.0)  # max(O, C3)


def test_no_premium_row_is_flagged_and_falls_back_on_the_cex_basis_never_on_c1_equal_o():
    res = grid.compute_coin(inputs(funding=None))
    assert (res["mid_status"] == 2).all() and np.isnan(res["hl_1h_premium"]).all()
    assert np.allclose(res["mark_mid"], 100.0)  # flat market, basis 0
    perp = flat(95.0)  # a 5 % CEX basis and no premium row: the HL deviation is taken equal to the basis, not to zero
    r2 = grid.compute_coin(inputs(funding=None, perp_close={"binance": perp}, perp_low={"binance": perp}))
    assert (r2["mid_status"] == 2).all() and np.allclose(r2["d_hat"], -0.05)
    assert np.allclose(r2["mark_mid"], 95.0) and np.allclose(r2["mark_opt"], 100.0)


def test_c3_uses_the_available_sources_with_renormalised_weights():
    b, o, y = flat(100.0), flat(102.0), flat(98.0)
    b[10:20] = np.nan  # binance absent -> okx (2) vs bybit (2): exact half -> midpoint
    o[20:30] = np.nan
    b[20:30] = np.nan  # only bybit left
    y[40:50] = np.nan
    o[40:50] = np.nan  # binance alone
    res = grid.compute_coin(
        inputs(perp_close={"binance": b, "okx": o, "bybit": y}, perp_low={"binance": b, "okx": o, "bybit": y})
    )
    c3, used, tot = res["c3_weighted_median"], res["c3_sources_used"], res["c3_total_weight"]
    assert c3[:3].tolist() == [100.0] * 3 and used[0] == "B+O+Y" and tot[0] == 7.0
    assert c3[15] == 100.0 and used[15] == "O+Y" and tot[15] == 4.0
    assert c3[25] == 98.0 and used[25] == "Y" and tot[25] == 2.0
    assert c3[45] == 100.0 and used[45] == "B" and tot[45] == 3.0


def test_max_gap_flags_are_nested_and_prices_of_too_old_samples_are_missing():
    idx = flat()
    idx[300:304] = np.nan  # a four-minute hole
    res = grid.compute_coin(inputs(index_close=idx, index_low=idx))
    assert res["gap_class"][298:306].tolist() == [0, 0, 1, 2, 3, 4, 0, 0]
    v0, v1, v3 = res["valid_g0"], res["valid_g1"], res["valid_g3"]
    assert not v0[300:304].any() and v1[300] and not v1[301] and v3[300:303].all() and not v3[303]
    assert (v0 <= v1).all() and (v1 <= v3).all()
    assert (
        np.isfinite(res["oracle_proxy"][302])
        and np.isnan(res["oracle_proxy"][303])
        and not res["has_cex_reference"][303]
    )
    assert np.isnan(res["mark_mid"][303]) and np.isfinite(res["mark_mid"][302])


def test_a_hl_native_coin_without_cex_populates_only_the_hl_columns():
    res = grid.compute_coin(
        inputs(index_close=flat(np.nan), index_low=flat(np.nan), perp_close={}, perp_low={}, binance_mark_close=None)
    )
    assert not res["has_cex_reference"].any() and np.isnan(res["mark_mid"]).all() and np.isnan(res["mark_opt"]).all()
    assert np.isnan(res["mark_pess_bar"]).all() and np.isnan(res["mark_pess_sync"]).all()
    assert (
        (res["hl_4h_low"][:240] == 80.0).all()
        and (res["c3_total_weight"] == 0).all()
        and (res["c3_sources_used"] == "").all()
    )


def test_hl_bar_without_trades_is_never_used_and_is_flagged():
    res = grid.compute_coin(inputs(bars_4h=bars(low=80.0, n=0)))
    assert (
        res["hl_4h_n0"][:240].all() and np.isnan(res["hl_4h_low"][:240]).all() and np.isnan(res["mark_pess_bar"]).all()
    )
    assert np.isfinite(res["mark_mid"]).all()


def test_the_decay_of_a_panic_carries_into_the_next_bar():
    b = bars(low=80.0, k=2)
    res = grid.compute_coin(inputs(index_low=panic_at(238), perp_low={"binance": panic_at(238, 91.0)}, bars_4h=b))
    s = res["mark_pess_sync"]
    assert s[238] == 80.0 and s[241] == pytest.approx(
        100 - 20 * np.exp(-(241 - 240) * 60 / 150)
    )  # t* = minute 238 -> gate ends at minute 240
    assert s[260] == pytest.approx(100 - 20 * np.exp(-(260 - 240) * 60 / 150))


def test_exec_prices_apply_the_registered_slippage_to_the_hl_low():
    res = grid.compute_coin(
        inputs(slip_bp=np.full(N, 30.0), index_low=panic_at(100), perp_low={"binance": panic_at(100, 91.0)})
    )
    assert res["exec_pess_bar"][50] == pytest.approx(80.0 * (1 - 0.0030)) and res["exec_pess_sync"][
        100
    ] == pytest.approx(80.0 * (1 - 0.0030))
    assert res["exec_pess_sync"][10] == pytest.approx(
        100.0 * (1 - 0.0030)
    )  # far from the panic: the CEX reference minus slippage
    assert grid.SLIP_BP_BY_TIER == {2: 5.0, 1: 15.0, 0: 30.0}


def test_the_premium_stamp_is_the_end_of_the_hour_it_averages():
    s = grid.hl_hour_stamp(np.array([T0, T0 + 59 * MIN, T0 + 60 * MIN], dtype=np.int64))
    assert s.tolist() == [T0 + 3_600_000, T0 + 3_600_000, T0 + 7_200_000]


def test_hourly_diagnostic_separates_a_short_tear_from_a_persistent_dislocation():
    b = flat(100.0)
    for prem, kind in ((-1e-6, "short"), (-0.18, "persistent")):
        res = grid.compute_coin(
            inputs(
                index_low=panic_at(100),
                perp_low={"binance": panic_at(100, 91.0)},
                perp_close={"binance": b},
                funding=funding(premium=prem),
            )
        )
        rows = grid.hourly_diagnostic("X", TS, res, bars(), funding(premium=prem))
        h = [r for r in rows if r["hour_start_ms"] == T0 + 3_600_000][0]  # hour 01:00-02:00 holds the minute-100 panic
        assert h["hl_low_dev"] == pytest.approx(-0.20)
        if kind == "short":
            assert h["rho"] < 1e-4 and h["min_duration_s"] < 1.0
        else:
            assert h["rho"] == pytest.approx(0.9) and h["min_duration_s"] == pytest.approx(3240.0)


def test_a_4h_bar_absent_inside_the_series_is_a_zero_trade_bar_but_before_the_first_bar_it_is_unknown():
    full = bars(low=80.0, k=6)
    keep = [0, 1, 3, 5]  # the bars 2 and 4 are omitted by the endpoint (no trades)
    b = {k: v[keep] for k, v in full.items()}
    res = grid.compute_coin(inputs(bars_4h=b))
    m = np.arange(N)
    assert res["hl_4h_n0"][(m >= 480) & (m < 720)].all() and res["hl_4h_n0"][(m >= 960) & (m < 1200)].all()
    assert (res["hl_4h_trades_n"][(m >= 480) & (m < 720)] == 0).all() and np.isnan(
        res["hl_4h_low"][(m >= 480) & (m < 720)]
    ).all()
    assert not res["hl_4h_n0"][:480].any() and not res["hl_4h_n0"][720:960].any()
    late = {
        k: v[[3, 4, 5]] for k, v in full.items()
    }  # series starting at 12:00: the earlier minutes are outside its span
    r2 = grid.compute_coin(inputs(bars_4h=late))
    assert not r2["hl_4h_n0"][:720].any() and np.isnan(r2["hl_4h_trades_n"][:720]).all()
