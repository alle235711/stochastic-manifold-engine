"""F1 robustness slices, concentration, spread-cost net, vectorised cluster bootstrap, delta-neutral comparison."""

import numpy as np
import pandas as pd
import pytest

from crypto.f1 import deltaneutral as dnm
from crypto.f1 import robustness as rb
from crypto.f1 import report as rp
from crypto.stats import cluster_bootstrap_ci, cluster_bootstrap_means


# ── bootstrap ──
def test_cluster_bootstrap_means_matches_the_slow_one_on_the_mean_and_is_deterministic():
    rng = np.random.default_rng(1)
    v = rng.normal(0.002, 0.02, 600)
    cl = rng.integers(0, 120, 600).astype(str)
    fast = cluster_bootstrap_means({"a": v}, cl, B=1500)["a"]
    slow = cluster_bootstrap_ci(v, cl, B=1500)
    assert fast["mean"] == pytest.approx(slow["mean"]) and fast["n"] == 600
    assert fast["lo"] == pytest.approx(slow["mean_lo"], abs=4e-4) and fast["hi"] == pytest.approx(
        slow["mean_hi"], abs=4e-4
    )
    again = cluster_bootstrap_means({"a": v}, cl, B=1500)["a"]
    assert (again["lo"], again["hi"]) == (fast["lo"], fast["hi"])


def test_cluster_bootstrap_means_columns_ignore_their_own_nans_and_share_the_resamples():
    v = np.array([1.0, 2.0, np.nan, 4.0, 5.0, 6.0])
    w = np.array([1.0, 1.0, 1.0, 1.0, 1.0, 1.0])
    cl = ["a", "a", "b", "b", "c", "c"]
    out = cluster_bootstrap_means({"v": v, "w": w}, cl, B=300)
    assert out["v"]["n"] == 5 and out["v"]["mean"] == pytest.approx(3.6) and out["w"]["lo"] == out["w"]["hi"] == 1.0
    empty = cluster_bootstrap_means({"x": [np.nan, np.nan]}, ["a", "b"], B=50)["x"]
    assert empty["mean"] is None and empty["lo"] is None


def test_cluster_bootstrap_ci_covers_the_true_mean_at_about_the_nominal_rate():
    rng = np.random.default_rng(5)
    hits = 0
    for rep in range(60):
        cl = np.repeat(np.arange(40), 5).astype(str)
        shock = np.repeat(rng.normal(0, 1, 40), 5)
        v = shock + rng.normal(0, 0.3, 200)  # true mean 0, strong within-day correlation
        r = cluster_bootstrap_means({"v": v}, cl, B=400, seed=rep)["v"]
        hits += r["lo"] <= 0 <= r["hi"]
    assert 48 <= hits <= 60  # naive iid CIs would cover far less often


# ── cell frame, slices ──
def _events(n=200, seed=2):
    rng = np.random.default_rng(seed)
    days = pd.date_range("2022-01-01", periods=n // 2, freq="D").strftime("%Y-%m-%d").to_numpy()
    return pd.DataFrame(
        {
            "symbol": [f"S{i % 7}" for i in range(n)],
            "pct": 1.0,
            "tail": "lo",
            "day": np.repeat(days, 2)[:n],
            "interval_h": rng.choice([8.0, 4.0, 1.0], n),
            "qv24": rng.lognormal(15, 1, n),
            "btc_ret7d": rng.normal(0, 0.08, n),
            "rate": -0.004,
            "spread_perp": np.where(rng.random(n) < 0.9, 0.001, np.nan),
            "ret_8h": rng.normal(0.001, 0.02, n),
            "status_8h": "complete",
            "carry_long_8h": -0.002,
            "cgap_8h": 0.0,
        }
    )


def test_cell_frame_legs_costs_and_exclusions():
    ev = _events()
    ev.loc[0, "status_8h"] = "series_end"
    ev.loc[0, "ret_8h"] = np.nan
    ev.loc[1, "cgap_8h"] = 1.0
    ev.loc[2, "ret_8h"] = np.nan
    ev.loc[2, "status_8h"] = "gap_in_prices"
    cf = rb.cell_frame(ev, 1.0, "lo", 8, 0.0005)
    df = cf["frame"]
    assert cf["n_events"] == 200 and cf["n_complete"] == 198 and cf["n_carry_gap"] == 1 and len(df) == 197
    assert cf["n_incomplete_by_reason"] == {"gap_in_prices": 1, "series_end": 1}
    assert np.allclose(df["gross"], df["price"] + df["carry"]) and np.allclose(df["carry"], 0.002)
    assert np.allclose(df["net"], df["gross"] - 0.001) and cf["round_trip_taker_cost"] == pytest.approx(0.001)
    ok = df["spread"].notna()
    assert np.allclose((df["net"] - df["net_s1"])[ok], df["spread"][ok]) and np.allclose(
        (df["net"] - df["net_s2"])[ok], 2 * df["spread"][ok]
    )
    kept = rb.cell_frame(ev, 1.0, "lo", 8, 0.0005, exclude_carry_gap=False)
    assert len(kept["frame"]) == 198


def test_unknown_fee_gives_no_net_anywhere():
    cf = rb.cell_frame(_events(), 1.0, "lo", 8, None)
    assert (
        cf["round_trip_taker_cost"] is None and cf["frame"]["net"].isna().all() and cf["frame"]["net_s1"].isna().all()
    )
    s = rb.summarize(cf["frame"], B=50)
    assert s["net"]["mean"] is None and s["gross"]["mean"] is not None


def test_hi_tail_fade_is_short_price_leg_flips_and_carry_is_received_on_positive_rates():
    ev = _events(40)
    ev["tail"] = "hi"
    ev["carry_long_8h"] = 0.003  # a long pays 0.3%: the short receives it
    cf = rb.cell_frame(ev, 1.0, "hi", 8, 0.0005)["frame"]
    assert np.allclose(cf["price"], -ev["ret_8h"]) and np.allclose(cf["carry"], 0.003)


def test_concentration_known_numbers():
    net = np.array([10.0] + [0.0] * 98 + [-5.0])  # 100 events, sum 5
    c = rb.concentration(net)
    assert c["sum"] == pytest.approx(5.0) and c["top1pct"]["k"] == 1
    assert c["top1pct"]["share_of_sum"] == pytest.approx(2.0)  # the best event alone is 200% of the total
    assert c["top1pct"]["mean_without"] == pytest.approx(-5.0 / 99)
    assert c["top5pct"]["k"] == 5
    neg = rb.concentration(np.array([-1.0, -2.0, -3.0]))
    assert neg["top1pct"]["share_of_sum"] is None  # undefined when the total is not positive, not a fake number


def test_slices_partition_the_cell_and_drop_the_busiest_days():
    ev = _events(300)
    ev.loc[:59, "day"] = np.repeat(
        ["2022-03-01", "2022-03-02", "2022-03-03", "2022-03-04", "2022-03-05", "2022-03-06"], 10
    )
    ev.loc[60:119, "day"] = np.repeat(
        ["2022-04-01", "2022-04-02", "2022-04-03", "2022-04-04", "2022-04-05", "2022-04-06"], 10
    )
    cf = rb.cell_frame(ev, 1.0, "lo", 8, 0.0005)["frame"]
    r = rb.robustness(cf, B=60)
    n = len(cf)
    for key in ("by_year", "by_volume_decile", "by_interval", "by_btc_regime"):
        assert sum(g["n"] for g in r[key]) == n, key
    dec = {g["group"]: g["n"] for g in r["by_volume_decile"]}
    assert all(abs(dec[f"D{i}"] - n / 10) <= 1 for i in range(1, 11))  # equal-count deciles
    d = r["drop_top_days"]
    assert len(d["dropped_days"]) == 5 and d["n"] == n - d["events_dropped"]
    counts = cf.groupby("day").size().sort_values(ascending=False)
    assert d["events_dropped"] == counts.iloc[:5].sum()
    labels = rb.btc_regime_labels(np.array([-0.10, 0.0, 0.10, np.nan]))
    assert labels.tolist() == ["down", "flat", "up", "n/a"]
    assert rb.interval_labels(np.array([8.0, 1.0, np.nan])).tolist() == ["8h", "1h", "n/a"]


def test_spread_cost_table_uses_only_events_with_a_proxy():
    cf = rb.cell_frame(_events(), 1.0, "lo", 8, 0.0005)["frame"]
    t = rb.spread_cost_table(cf, B=100)
    have = cf[cf["spread"].notna()]
    assert t["n_with_spread"] == len(have) and t["n_without_spread"] == len(cf) - len(have)
    assert t["net_s1"]["mean"] == pytest.approx(have["net"].mean() - 0.001)
    assert t["net_s2"]["mean"] == pytest.approx(have["net"].mean() - 0.002)


# ── delta-neutral ──
def _dn_events(n=120, seed=4):
    rng = np.random.default_rng(seed)
    common = rng.normal(0, 0.03, n)  # the market move shared by perp and spot
    ev = _events(n, seed)
    ev["ret_24h"] = common + rng.normal(0, 0.002, n)
    ev["spot_ret_24h"] = common + rng.normal(0, 0.002, n) - 0.0005
    ev["status_24h"] = "complete"
    ev["spot_status_24h"] = "complete"
    ev["carry_long_24h"] = -0.006
    ev["cgap_24h"] = 0.0
    ev["spread_spot"] = 0.0008
    return ev


def test_delta_neutral_price_leg_is_the_basis_and_variance_collapses():
    ev = _dn_events()
    df = dnm.dn_frame(ev, 1.0, 24)
    assert np.allclose(df["basis"], df["ret_perp"] - df["ret_spot"]) and np.allclose(
        df["gross_dn"], df["basis"] + 0.006
    )
    s = dnm.summarize_dn(df, 24, fee_perp=0.0005, fee_spot=None, B=100)
    assert s["std_ratio_dn_over_perp"] < 0.2  # the hedge removes the common move
    assert s["fees_status"].startswith("unknown") and "net_dn_b0" not in s["means"]  # unknown spot fee: no net figure
    frac = 24 / 8760
    assert s["means"]["gross_dn_b20"]["mean"] == pytest.approx(s["means"]["gross_dn_b0"]["mean"] - 0.2 * frac)
    assert s["breakeven_borrow_rate_ann_gross"] == pytest.approx(s["means"]["gross_dn_b0"]["mean"] / frac)
    gd = s["means"]["gross_dn_b0"]["mean"]
    assert s["breakeven_spot_taker_fee_at_zero_borrow"] == pytest.approx((gd - 0.001) / 2)


def test_delta_neutral_net_with_known_fees_and_borrow():
    df = dnm.dn_frame(_dn_events(), 1.0, 24)
    s = dnm.summarize_dn(df, 24, fee_perp=0.0005, fee_spot=0.001, B=100)
    assert s["fees_status"] == "known"
    fee_rt = 2 * 0.0005 + 2 * 0.001
    frac = 24 / 8760
    assert s["means"]["net_dn_b0"]["mean"] == pytest.approx(df["gross_dn"].mean() - fee_rt)
    assert s["means"]["net_dn_b50"]["mean"] == pytest.approx(df["gross_dn"].mean() - fee_rt - 0.5 * frac)
    pair = df["spread_pair"]
    assert s["means"]["net_dn_s1_b0"]["mean"] == pytest.approx((df["gross_dn"] - fee_rt - pair).mean())


def test_dn_uses_only_events_with_both_legs_and_counts_the_rest():
    ev = _dn_events()
    ev.loc[:9, "spot_status_24h"] = "no_spot"
    ev.loc[:9, "spot_ret_24h"] = np.nan
    assert len(dnm.dn_frame(ev, 1.0, 24)) == len(ev) - 10
    c = dnm.n_candidates(ev, 1.0, 24)
    assert c == {"events": len(ev), "with_spot_window": len(ev) - 10, "spot_no_spot": 10}


def test_report_computes_and_renders_with_unknown_spot_fee():
    ev = _dn_events()
    for tail in ("hi",):
        e2 = ev.copy()
        e2["tail"] = tail
        ev = pd.concat([ev, e2], ignore_index=True)
    for c in ("ret_8h", "status_8h", "carry_long_8h", "cgap_8h"):
        pass
    for h in (8, 72):
        for c in ("ret", "carry_long", "cgap", "status", "spot_ret", "spot_status"):
            ev[f"{c}_{h}h"] = ev[f"{c}_24h"] if f"{c}_24h" in ev else ev.get(f"{c}_8h")
    rep = rp.compute_report(ev, fee_perp=0.0005, fee_spot=None, pcts=[1.0], B=60)
    md = rp.render_md(
        rep,
        {
            "holdout_start": "2026-08-01",
            "n_symbols_ok": 7,
            "n_symbols": 7,
            "threshold": "expanding",
            "min_history": 40,
            "entry_delay_bars": 1,
        },
    )
    assert "p1_lo_24h" in md and "unknown — fees.json has null" in md and "Break-even spot taker fee" in md
    assert "net-1S" in md and "Limits" in md
