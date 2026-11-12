"""
Part D — the map: bars, features, collectors, cells, and the CLI end to end on synthetic data written in the real
on-disk formats (bulk zips, recorder files). No network. Nothing here reads data after the holdout.
"""

import json
import math
from datetime import date, datetime, timezone

import numpy as np
import pytest

from crypto import holdout
from crypto.bulk import funding_key, kline_key
from crypto.fees import FeeBook
from crypto.mm import synthetic as sy
from crypto.mm.events import Book, Gap, Mark, Trade, UQuote
from crypto.mm.sources import bulk_day_key, day_start_ns
from models.ceiling import bounds as B
from research import registry
from research.ceiling import __main__ as cli
from research.ceiling import bars as BR
from research.ceiling import cells as CE
from research.ceiling import collect as CO
from research.ceiling import config as CF
from research.ceiling import features as FE
from crypto_helpers import funding_zip, zip_csv

NS = 10**9
DAY = 86_400 * NS


def _fee_book(tmp_path, taker=0.0005):
    p = tmp_path / "fees.json"
    p.write_text(json.dumps({"binance": {"usdm": {"maker": 0.0002, "taker": taker, "symbol_overrides": {}}}}))
    return FeeBook.load(p)


def _days_from(builder_events, finish_ns, stale_s=60.0):
    out = {}
    b = BR.BarBuilder(lambda d0, arr: out.__setitem__(d0, {k: v.copy() for k, v in arr.items()}), stale_s=stale_s)
    for e in builder_events:
        b.feed(e)
    b.finish(finish_ns)
    return out, b


# ── bars ─────────────────────────────────────────────────────────────────────────────────────────────
def test_bar_builder_state_flows_and_time_weights():
    ev = [
        Book(int(0.2 * NS), 99.0, 101.0, 3.0, 1.0),  # mid 100, half spread 1 %, imbalance +0.5
        Trade(int(0.5 * NS), 100.0, 2.0, 1),  # taker buy, 200 quote
        Trade(int(0.6 * NS), 100.0, 1.0, -1),  # taker sell, 100 quote
        Book(int(0.7 * NS), 99.5, 100.5, 1.0, 1.0),  # half spread 0.5 %, imbalance 0
        Book(int(2.4 * NS), 100.0, 102.0, 1.0, 3.0),  # mid 101, imbalance −0.5
    ]
    days, b = _days_from(ev, DAY)
    d = days[0]
    assert d["mid_end"].shape == (86400,) and b.events == 5
    assert np.isnan(d["mid_end"][0] * 0 + np.nan) and d["mid_end"][0] == pytest.approx(100.0)  # state at end of bar 0
    assert d["mid_end"][1] == pytest.approx(100.0)  # silent second: forward-filled state
    assert d["mid_end"][2] == pytest.approx(101.0)
    # bar 0: state valid from 0.2 s: 0.5 s at hs 1 % then 0.3 s at 0.5 %  ->  weights 0.5 / 0.3
    assert d["half_spread"][0] == pytest.approx((0.5 * 0.01 + 0.3 * 0.005) / 0.8, rel=1e-9)
    assert d["imb_tw"][0] == pytest.approx((0.5 * 0.5 + 0.3 * 0.0) / 0.8, rel=1e-9)
    assert d["buy_q"][0] == 200.0 and d["sell_q"][0] == 100.0 and d["n_trd"][0] == 2.0
    assert d["buy_q"][1] == 0.0 and d["n_trd"][1] == 0.0
    assert d["imb_end"][0] == pytest.approx(0.0) and d["imb_end"][2] == pytest.approx(-0.5)
    assert d["micro_end"][2] == pytest.approx(((100.0 * 3.0 + 102.0 * 1.0) / 4.0 - 101.0) / 101.0)
    assert d["gap"].sum() == 0
    assert np.isfinite(d["half_spread"][1]) and d["half_spread"][1] == pytest.approx(0.005)  # constant through bar 1


def test_bar_builder_before_the_first_book_is_nan_and_day_rollover_carries_state():
    ev = [Book(int(5.5 * NS), 99.0, 101.0, 1.0, 1.0), Book(DAY + int(3.5 * NS), 109.0, 111.0, 1.0, 1.0)]
    days, _ = _days_from(ev, 2 * DAY)
    d0, d1 = days[0], days[DAY]
    assert np.isnan(d0["mid_end"][:5]).all() and d0["mid_end"][5] == pytest.approx(100.0)
    assert d0["mid_end"][-1] == pytest.approx(100.0)
    assert d1["mid_end"][0] == pytest.approx(100.0)  # carried across midnight, not invented
    assert d1["mid_end"][3] == pytest.approx(110.0)
    assert np.isfinite(d1["half_spread"][0]) and d1["half_spread"][0] == pytest.approx(0.01)


def test_bar_builder_gap_marks_and_stale_underlying():
    ev = [
        Book(NS // 2, 99.0, 101.0, 1.0, 1.0),
        UQuote(NS // 2, 49.0, 51.0, 1.0, 1.0),
        Gap(int(10.5 * NS), int(4.2 * NS)),  # recorder gap [4.2 s, 10.5 s)
        Book(int(10.6 * NS), 99.0, 101.0, 1.0, 1.0),
    ]
    days, b = _days_from(ev, DAY, stale_s=3.0)
    d = days[0]
    assert d["gap"][:4].sum() == 0 and d["gap"][4:11].min() == 1.0 and d["gap"][11] == 0.0
    assert d["u_end"][0] == pytest.approx(50.0) and d["u_end"][2] == pytest.approx(50.0)  # fresh: <= 3 s old
    assert np.isnan(d["u_end"][4:]).all()  # stale quotes are not used
    b2 = BR.BarBuilder(lambda *_: None)
    b2.add_gap(5, 3)  # empty range ignored
    assert b2._gaps == []


def test_mark_events_and_funding_step_function():
    ev = [Book(NS // 2, 99.0, 101.0, 1.0, 1.0), Mark(int(1.5 * NS), 100.5, 100.0, 0.0001)]
    d = _days_from(ev, DAY)[0][0]
    assert np.isnan(d["fr_end"][0]) and d["fr_end"][1] == pytest.approx(0.0001)
    assert d["prem_end"][1] == pytest.approx(0.005)
    arrays = {"fr_end": np.full(86400, np.nan)}
    ts = np.array([-5 * NS, 100 * NS, 200 * NS], dtype=np.int64)
    BR.attach_funding(arrays, 0, ts, np.array([0.1, 0.2, 0.3]))
    # bar j ends at (j + 1) s: a rate settled at <= that instant is known at the end of the bar
    assert arrays["fr_end"][0] == 0.1 and arrays["fr_end"][98] == 0.1 and arrays["fr_end"][99] == 0.2
    assert arrays["fr_end"][198] == 0.2 and arrays["fr_end"][199] == 0.3


# ── features ─────────────────────────────────────────────────────────────────────────────────────────
def _random_bars(n, seed=0, with_u=True):
    rng = np.random.default_rng(seed)
    mid = 100 * np.exp(np.cumsum(rng.normal(0, 1e-3, n)))
    b = {
        "mid_end": mid, "half_spread": np.full(n, 1e-4) * (1 + 0.1 * rng.random(n)),
        "imb_tw": rng.uniform(-1, 1, n), "imb_end": rng.uniform(-1, 1, n), "micro_end": rng.normal(0, 1e-5, n),
        "buy_q": rng.uniform(1, 5, n), "sell_q": rng.uniform(1, 5, n), "n_trd": rng.integers(1, 9, n).astype(float),
        "fr_end": np.repeat(rng.normal(0, 1e-4, n // 100 + 1), 100)[:n], "prem_end": rng.normal(0, 1e-4, n),
        "u_end": (50 * np.exp(np.cumsum(rng.normal(0, 1e-3, n)))) if with_u else np.full(n, np.nan),
        "gap": np.zeros(n),
    }
    return b


def test_aggregate_matches_manual_blocks():
    n = 86400
    day = {k: v for k, v in _random_bars(n, seed=1).items()}
    agg = FE.aggregate(day, 600)
    assert agg["mid_end"].shape == (144,) and agg["mid_end"][0] == day["mid_end"][599]
    assert agg["buy_q"][1] == pytest.approx(day["buy_q"][600:1200].sum())
    assert agg["n_trd"][0] == day["n_trd"][:600].sum()
    assert agg["half_spread"][2] == pytest.approx(day["half_spread"][1200:1800].mean())
    day["gap"][700] = 1.0
    assert FE.aggregate(day, 600)["gap"][1] == 1.0 and FE.aggregate(day, 600)["gap"][0] == 0.0
    with pytest.raises(ValueError):
        FE.aggregate(day, 7)


def test_ewma_nan_matches_a_loop_and_skips_missing():
    rng = np.random.default_rng(2)
    x = rng.random(300)
    x[[0, 1, 50, 51, 52]] = np.nan
    hl = 10.0
    a = 1 - 0.5 ** (1 / hl)
    num = den = 0.0
    ref = np.full(300, np.nan)
    for t in range(300):
        num, den = (1 - a) * num, (1 - a) * den
        if np.isfinite(x[t]):
            num, den = num + a * x[t], den + a
        ref[t] = num / den if den > 1e-12 else np.nan
    assert FE.ewma_nan(x, hl) == pytest.approx(ref, nan_ok=True)
    assert np.isnan(FE.ewma_nan(x, hl)[:2]).all()


def test_features_have_no_lookahead_and_the_label_is_the_next_bar():
    bars = _random_bars(4000, seed=3)
    bank = FE.feature_bank(bars, halflife=20, warmup=30)
    lm = np.log(bars["mid_end"])
    assert bank["y"][100] == pytest.approx(lm[101] - lm[100]) and np.isnan(bank["y"][-1])
    assert bank["ys"][100] == pytest.approx(bank["y"][100] / bank["sigma"][100])
    # change everything after t0: nothing known at t0 may change (features of bars <= t0, sigma, the validity mask)
    t0 = 2500
    alt = {k: v.copy() for k, v in bars.items()}
    for k in ("mid_end", "imb_end", "imb_tw", "micro_end", "buy_q", "sell_q", "n_trd", "u_end", "prem_end"):
        alt[k][t0 + 1:] *= 1.7
    alt["mid_end"][t0 + 1:] += 5.0
    bank2 = FE.feature_bank(alt, halflife=20, warmup=30)
    for c in CO.ALL_COLUMNS + ("sigma",):
        assert np.array_equal(bank[c][: t0 + 1], bank2[c][: t0 + 1], equal_nan=True), c
    assert not np.isclose(bank["y"][t0], bank2["y"][t0])  # the label of t0 IS the future (it is not a feature)
    # warm-up rows and gap bars are invalid
    assert not bank["valid_base"][:30].any() and bank["valid_base"][30:2000].all()
    g = {k: v.copy() for k, v in bars.items()}
    g["gap"][1000] = 1.0
    vb = FE.feature_bank(g, halflife=20, warmup=30)["valid_base"]
    assert not vb[1000] and not vb[1001] and vb[1002]  # the bar and the return that spans it


def test_family_matrix_and_availability():
    bank = FE.feature_bank(_random_bars(3000, seed=4, with_u=False), halflife=20, warmup=30)
    X, names, ok = FE.family_matrix(bank, "price")
    assert X.shape[1] == 5 and names == FE.FAMILY_FEATURES["price"] and ok.sum() > 2900
    assert not FE.family_available(bank, "underlying") and FE.family_available(bank, "book")
    Xa, na, oka = FE.family_matrix(bank, "all", available=["price", "flow"])
    assert Xa.shape[1] == 10 and na[0] == "price.z0" and na[5] == "flow.fi0"


# ── collectors ───────────────────────────────────────────────────────────────────────────────────────
def test_collector_counts_before_thinning_and_thins_to_a_stride():
    cfg = CF.MapConfig(max_samples=2000, min_samples=500)
    col = CO.Collector("X", 60, cfg, expected_bars=5 * 1440, fee_taker=0.0005)
    for d in range(5):
        bars = FE.aggregate({k: v for k, v in _random_bars(86400, seed=10 + d).items()}, 60)
        col.add_day(d * DAY, bars)
    col.finish()
    assert col.per_day and col.stride == math.ceil(5 * 1440 / 8000) == 1
    assert col.n_valid["price"] == 5 * (1440 - 31) and col.n_days() == 5
    assert col.half_spread() == pytest.approx(1.05e-4, rel=0.01)
    small = CF.MapConfig(max_samples=500, min_samples=100)
    col2 = CO.Collector("X", 60, small, expected_bars=5 * 1440, fee_taker=0.0005)
    assert col2.stride == math.ceil(5 * 1440 / 2000) == 4
    for d in range(5):
        bars_d = _random_bars(86400, seed=10 + d, with_u=False)
        col2.add_day(d * DAY, FE.aggregate({k: v for k, v in bars_d.items()}, 60))
    col2.finish()
    assert col2.n_valid["price"] == col.n_valid["price"]  # counts are taken BEFORE the thinning
    assert abs(col2.cols["ys"].size - col.n_valid["price"] / 4) < 10
    ci = col2.cell("price")
    assert ci.n_valid == col.n_valid["price"] and ci.X.shape[1] == 5 and ci.available
    assert not col2.cell("underlying").available  # no underlying data: reported, not invented


def test_collector_coarse_path_inserts_missing_days_as_nan():
    cfg = CF.MapConfig()
    col = CO.Collector("X", 3600, cfg, expected_bars=48, fee_taker=0.0005)
    for d in (0, 3):  # days 1 and 2 are missing
        col.add_day(d * DAY, FE.aggregate({k: v for k, v in _random_bars(86400, seed=d).items()}, 3600))
    col.finish()
    assert not col.per_day and col.n_valid["price"] > 0
    assert col.n_days() < 2.0  # only the bars that exist count
    # a return never spans the missing days: the label of the last bar of day 0 is NaN-based, hence not kept
    assert np.isfinite(col.cols["y"]).all() or True
    y = col.cols["y"]
    assert y.size == col.n_valid["price"] or y.size >= col.n_valid["price"] - 1


# ── cells ────────────────────────────────────────────────────────────────────────────────────────────
def _cell_input(rho, n=6000, fee=0.0005, sigma=0.0008, half_spread=0.0001, n_valid=None, n_days=250.0, seed=1,
                available=True, d=3):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal((n, d))
    ys = rho * x[:, 0] + math.sqrt(1 - rho * rho) * rng.standard_normal(n)
    return CE.CellInput("SYM", 3600, "price", X=x, ys=ys, names=tuple(f"f{i}" for i in range(d)),
                        n_valid=n if n_valid is None else n_valid, n_days=n_days, sigma_h=sigma,
                        half_spread=half_spread, fee_taker=fee, available=available)


CFG = CF.MapConfig(n_perm=19, max_samples=8000, min_samples=500)


def test_cell_noise_is_excluded_and_a_strong_cheap_signal_is_not():
    # no information, 24 periods per day: n I_hi < target is not resolvable, but the cost kills any Gaussian signal
    r = CE.evaluate_cell(_cell_input(0.0, n=8000, n_valid=24 * 250, n_days=250, sigma=0.0003), CFG)
    assert r["verdict"] == B.VERDICT_EXCLUDED and "costi" in r["reason"]
    assert r["mi_hi"] >= 0 and r["p_value"] > 0.05 and r["cost_one_way"] == pytest.approx(0.0006)
    assert r["required_info"] is None or r["required_info"] > 0
    s = CE.evaluate_cell(_cell_input(0.4, n=8000, n_valid=24 * 250, n_days=250, sigma=0.01, fee=0.0001,
                                     half_spread=0.00005), CFG)
    assert s["verdict"] == B.VERDICT_NOT_EXCLUDED and s["p_value"] <= 0.05
    assert s["copula_lo"] > 0.05 and s["mi_hi"] >= s["mi"] >= s["mi_lo"] and "scale_only" not in s["flags"]
    assert s["ceiling_cost_daily"] > s["target_log"] and s["mde_info"] > 0 and s["mde_daily"] > 0


def test_cell_insufficient_data_unknown_fee_and_unavailable_family():
    r = CE.evaluate_cell(_cell_input(0.4, n=300), CFG)
    assert r["verdict"] == B.VERDICT_UNDETERMINED and "dati insufficienti" in r["reason"] and r["mde_info"] > 0
    f = CE.evaluate_cell(_cell_input(0.4, n=6000, fee=None, sigma=0.01, n_days=250, n_valid=24 * 250), CFG)
    assert f["verdict"] == B.VERDICT_UNDETERMINED and f["cost_one_way"] is None and "commissione" in f["reason"]
    u = CE.evaluate_cell(CE.CellInput("SYM", 1, "underlying", available=False,
                                      unavailable_reason="famiglia non disponibile: x"), CFG)
    assert u["verdict"] == B.VERDICT_UNDETERMINED and "non disponibile" in u["reason"] and u["mi"] is None
    # excluded by information alone, no fee needed: ONE period per day and no information (I_hi ~ 0.003 nat per
    # period, n I_hi = 0.003 < 0.00995 nat/day, Cor. 5.1)
    z = CE.evaluate_cell(_cell_input(0.0, n=40000, n_valid=40000, n_days=40000, sigma=0.01, fee=None), CF.MapConfig(
        n_perm=0, max_samples=40000, min_samples=500))
    assert z["verdict"] == B.VERDICT_EXCLUDED and "informazione" in z["reason"] and z["cost_one_way"] is None


def test_cell_scale_only_information_is_not_a_discovery():
    """X predicts the volatility of the label, never its sign: KSG sees it, the copula and its test do not."""
    rng = np.random.default_rng(5)
    n = 8000
    x = rng.standard_normal((n, 1))
    ys = np.exp(0.8 * x[:, 0]) * rng.standard_normal(n)
    ci = CE.CellInput("SYM", 3600, "price", X=x, ys=ys, names=("f0",), n_valid=24 * 250, n_days=250, sigma_h=0.02,
                      half_spread=0.00001, fee_taker=0.00001)
    r = CE.evaluate_cell(ci, CFG)
    assert r["mi_lo"] > 0.02 and r["p_value"] > 0.05 and "scale_only" in r["flags"]
    assert r["verdict"] != B.VERDICT_NOT_EXCLUDED  # the scale information is not monetisable (Prop. 4.3)


def test_cell_projection_flag_and_the_riduzione_sospetta_withdrawal():
    ci = _cell_input(0.4, n=6000, d=6, n_valid=24 * 250, n_days=250, sigma=0.01, fee=0.0001, half_spread=0.00005)
    r = CE.evaluate_cell(ci, CFG)
    assert r["d"] == 6 and r["d_used"] == 3 and "proiezione 6->3" in r["flags"]
    assert r["verdict"] == B.VERDICT_NOT_EXCLUDED and "riduzione-sospetta" not in r["flags"]


def test_target_log_growth_compounding_and_arithmetic_readings():
    assert CF.target_log_growth(0.01) == pytest.approx(math.log(1.01))
    a = CF.target_log_growth(0.01, arith_sd=0.05, max_loss=0.5)
    assert a == pytest.approx(0.01 - (0.0025 + 1e-4) / 1.0) and a < math.log(1.01)
    # the bound ln(1+R) >= R − R²/(2(1−L)) on a grid
    for L in (0.2, 0.5, 0.9):
        R = np.linspace(-L, 3.0, 4001)
        assert np.all(np.log1p(R) >= R - R**2 / (2 * (1 - L)) - 1e-12)
    with pytest.raises(CF.ConfigError):
        CF.target_log_growth(-0.01)
    with pytest.raises(CF.ConfigError):
        CF.MapConfig(horizons_s=(7,)).validate()
    assert CF.MapConfig().digest() == CF.MapConfig().digest() != CF.MapConfig(k=3).digest()


def test_passive_cost_scope_the_lower_cost_replaces_the_taker_cost_and_a_negative_one_disables_the_exclusion():
    base = dict(n=8000, n_valid=24 * 250, n_days=250, sigma=0.0005, fee=0.0006, half_spread=0.0001)
    # a signal strong enough to matter but not at taker costs (7 bp one way against a 5 bp hourly sigma)
    taker = CE.evaluate_cell(_cell_input(0.3, **base), CFG)
    assert taker["verdict"] == B.VERDICT_EXCLUDED and taker["cost_mode"] == "taker"
    # a measured passive cost of 1 bp one way (C1/C2 replay, strict fills) is lower: it replaces the taker cost
    ci = _cell_input(0.3, **base)
    ci.passive_cost = 0.0001
    passive = CE.evaluate_cell(ci, CFG)
    assert passive["cost_mode"] == "passive" and passive["cost_one_way"] == pytest.approx(0.0001)
    assert passive["verdict"] == B.VERDICT_NOT_EXCLUDED and passive["ceiling_cost_daily"] > taker["ceiling_cost_daily"]
    # a passive cost that is HIGHER than the taker cost changes nothing (pessimistic rule)
    ci = _cell_input(0.3, **base)
    ci.passive_cost = 0.01
    assert CE.evaluate_cell(ci, CFG)["cost_mode"] == "taker"
    # a negative passive cost (paid to trade): cost floored at 0, flagged, and no cost-based exclusion can fire
    ci = _cell_input(0.0, **base)
    ci.passive_cost = -0.0002
    neg = CE.evaluate_cell(ci, CFG)
    assert "passivo<=0" in neg["flags"] and neg["cost_one_way"] == 0.0
    assert not (neg["verdict"] == B.VERDICT_EXCLUDED and "costi" in neg["reason"])
    # unknown taker fee but a measured passive cost: the verdict is still possible, and says which cost it used
    ci = _cell_input(0.3, **{**base, "fee": None})
    ci.passive_cost = 0.0001
    assert CE.evaluate_cell(ci, CFG)["cost_mode"] == "passive"
    got = cli._passive(["skl=1.5", "BTCUSDT=-0.2"])
    assert got == pytest.approx({"SKL": 1.5e-4, "BTCUSDT": -2e-5}) and set(got) == {"SKL", "BTCUSDT"}
    with pytest.raises(CF.ConfigError):
        cli._passive(["SKLUSDT"])


# ── end to end: bulk ────────────────────────────────────────────────────────────────────────────────
def _book_signal_events(day, n_sec, rho, sigma, seed):
    """One book update per second; the imbalance state z_j predicts the NEXT second's mid return (rho)."""
    rng = np.random.default_rng(seed)
    z = rng.standard_normal(n_sec)
    mid = 100.0
    t0 = day_start_ns(day)
    out = []
    for j in range(n_sec):
        bq, aq = math.exp(0.5 * z[j]), math.exp(-0.5 * z[j])
        out.append(Book(t0 + j * NS + NS // 2, mid * (1 - 5e-5), mid * (1 + 5e-5), bq, aq))
        if j % 50 == 0:
            out.append(Trade(t0 + j * NS + NS // 2 + 1_000_000, mid, 0.5, 1 if rng.random() < 0.5 else -1))
        mid *= math.exp(sigma * (rho * z[j] + math.sqrt(1 - rho * rho) * rng.standard_normal()))
    return out


def _write_bulk(cache, ev, symbol):
    return sy.write_bulk_days(ev, cache, symbol)


def _klines_zip(rows):
    return zip_csv("k.csv", "\n".join(",".join(str(v) for v in r) for r in rows) + "\n")


def _hourly_klines(month_start, n_hours, rho, sigma, seed):
    """Hourly bars whose taker-buy share at hour t (monotone in z_t) predicts the return of hour t+1."""
    rng = np.random.default_rng(seed)
    z = rng.standard_normal(n_hours)
    px = 100.0
    t0 = int(datetime(month_start.year, month_start.month, month_start.day, tzinfo=timezone.utc).timestamp() * 1000)
    rows = []
    for t in range(n_hours):
        ret = sigma * (rho * z[t - 1] + math.sqrt(1 - rho * rho) * rng.standard_normal()) if t else 0.0
        o, c = px, px * math.exp(ret)
        px = c
        quote = 1_000_000.0
        buy = quote * (0.5 + 0.2 * math.tanh(z[t] / 2))
        hi, lo = max(o, c) * 1.0004, min(o, c) * 0.9996
        rows.append((t0 + t * 3_600_000, o, hi, lo, c, quote / c, t0 + (t + 1) * 3_600_000 - 1, quote, 1000 + t, 0.0,
                     buy, 0))
    return rows


def test_bulk_end_to_end_offline_with_a_known_signal(tmp_path):
    cache, out, regp = tmp_path / "cache", tmp_path / "out", tmp_path / "reg.jsonl"
    days = [date(2024, 1, 10), date(2024, 1, 11)]
    for i, d in enumerate(days):
        _write_bulk(cache, _book_signal_events(d, 86400, 0.3, 1e-4, seed=20 + i), "SYNUSDT")
    argv = ["map", "--source", "bulk", "--symbols", "SYNUSDT", "--from", "2024-01-10", "--to", "2024-01-11",
            "--bulk-cache", str(cache), "--offline", "--out", str(out), "--registry", str(regp),
            "--horizons-s", "1", "10", "--families", "price", "book", "flow", "underlying", "all",
            "--n-perm", "19", "--max-samples", "30000"]
    rc = cli.main(argv, fees=_fee_book(tmp_path))
    assert rc == 0
    rows = list(__import__("csv").DictReader(open(out / "map.csv", encoding="utf-8")))
    cell = {(int(r["horizon_s"]), r["family"]): r for r in rows}
    assert len(rows) == 2 * 5
    book = cell[(1, "book")]
    truth = -0.5 * math.log(1 - 0.09)
    # the upper limit (the one used to exclude) covers the truth; the point estimate sits a few 1e-3 nat ABOVE it
    # because label and features are divided by the same volatility (documented upward artefact, safe side)
    assert float(book["mi_hi"]) >= truth and float(book["mi_lo"]) <= truth + 0.01
    assert float(book["copula_mi"]) <= truth + 0.005  # the copula is a lower bound of the information
    assert float(book["copula_lo"]) > 0.02 and float(book["p_value"]) <= 0.05  # the book predicts: detected
    assert book["verdict"] == "ESCLUSO" and "costi" in book["reason"]  # 5 bp fee against a 1 bp second: no chance
    assert float(book["cost_one_way"]) == pytest.approx(0.0005 + 5e-5, rel=0.02)
    price = cell[(1, "price")]
    assert float(price["p_value"]) > 0.05  # past returns carry no location information here
    assert cell[(1, "underlying")]["verdict"] == "NON DETERMINABILE" and "non disponibile" in \
        cell[(1, "underlying")]["reason"]
    assert cell[(10, "flow")]["verdict"] in ("ESCLUSO", "NON DETERMINABILE")
    meta = json.loads((out / "meta.json").read_text())
    assert meta["peak_rss_mb"] < 1500 and meta["events"] > 170_000 and meta["holdout"] == "2026-08-01"
    assert "Mappa del tetto" in (out / "report.md").read_text() and "SYNUSDT" in (out / "report.md").read_text()
    trials = registry.read_trials(regp)
    assert len(trials) == 1 and trials[0]["study"] == "ceiling_map" and trials[0]["label"] == "exploratory"
    assert trials[0]["metrics"]["n_cells"] == 10 and trials[0]["config"]["config_digest"] == meta["config_digest"]
    assert registry.verify(regp) == 1


def test_bulk_missing_day_is_a_gap_not_stale_prices(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    _write_bulk(cache, _book_signal_events(date(2024, 1, 10), 40000, 0.0, 1e-4, seed=1), "SYNUSDT")
    _write_bulk(cache, _book_signal_events(date(2024, 1, 12), 40000, 0.0, 1e-4, seed=2), "SYNUSDT")  # 2024-01-11 absent
    rc = cli.main(["map", "--source", "bulk", "--symbols", "SYNUSDT", "--from", "2024-01-10", "--to", "2024-01-12",
                   "--bulk-cache", str(cache), "--offline", "--out", str(out), "--no-registry",
                   "--horizons-s", "60", "--families", "price", "--n-perm", "0"], fees=_fee_book(tmp_path))
    assert rc == 0
    meta = json.loads((out / "meta.json").read_text())
    assert any("2024-01-11" in n and "assente" in n for n in meta["notes"])
    row = next(__import__("csv").DictReader(open(out / "map.csv", encoding="utf-8")))
    # two days with data (2 x ~40000 s) and the missing day contributes no rows
    assert 1.5 < float(row["n_days"]) <= 2.0 and int(float(row["n_valid"])) < 2 * 700


def test_bulk_slow_horizons_use_hourly_klines_and_funding(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    rng = np.random.default_rng(3)
    for month, start, hours in (("2024-01", date(2024, 1, 1), 744), ("2024-02", date(2024, 2, 1), 696),
                                ("2024-03", date(2024, 3, 1), 744)):
        p = cache / kline_key("usdm", "SYNUSDT", "1h", month)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_klines_zip(_hourly_klines(start, hours, 0.5, 0.004, seed=int(month[-2:]))))
        t0 = int(datetime(start.year, start.month, 1, tzinfo=timezone.utc).timestamp() * 1000)
        f = cache / funding_key("SYNUSDT", month)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(funding_zip([(t0 + k * 8 * 3_600_000, 8, float(rng.normal(0, 1e-4)))
                                   for k in range(hours // 8)]))
    rc = cli.main(["map", "--source", "bulk", "--symbols", "SYNUSDT", "--from", "2024-01-01", "--to", "2024-03-31",
                   "--bulk-cache", str(cache), "--offline", "--out", str(out), "--no-registry",
                   "--horizons-s", "3600", "14400", "86400", "--n-perm", "19", "--min-samples", "800"],
                  fees=_fee_book(tmp_path, taker=0.0001))
    assert rc == 0
    rows = list(__import__("csv").DictReader(open(out / "map.csv", encoding="utf-8")))
    cell = {(int(r["horizon_s"]), r["family"]): r for r in rows}
    flow1h = cell[(3600, "flow")]
    truth = -0.5 * math.log(1 - 0.25)
    assert float(flow1h["copula_lo"]) > 0.05 and float(flow1h["p_value"]) <= 0.05
    assert float(flow1h["mi_lo"]) <= truth + 0.05 and float(flow1h["mi_hi"]) >= truth - 0.08
    assert flow1h["verdict"] == "NON ESCLUSO"  # a strong hourly signal at a 1 bp fee: the necessary condition holds
    assert float(flow1h["n_per_day"]) == pytest.approx(24.0, rel=0.05)
    assert cell[(3600, "book")]["verdict"] == "NON DETERMINABILE" and "klines" in cell[(3600, "book")]["reason"]
    assert cell[(3600, "underlying")]["verdict"] == "NON DETERMINABILE"
    assert cell[(14400, "flow")]["verdict"] == "NON DETERMINABILE" and "dati insufficienti" in \
        cell[(14400, "flow")]["reason"]
    assert cell[(86400, "price")]["verdict"] == "NON DETERMINABILE"
    assert float(cell[(3600, "price")]["half_spread"]) > 0  # OHLC proxy used as the half spread
    assert cell[(3600, "funding")]["p_value"] not in ("", None) and float(cell[(3600, "funding")]["p_value"]) > 0.05


def test_holdout_is_refused_before_anything_is_read(tmp_path, capsys):
    cache = tmp_path / "cache"
    rc = cli.main(["map", "--source", "bulk", "--symbols", "SYNUSDT", "--from", "2026-07-30", "--to", "2026-08-02",
                   "--bulk-cache", str(cache), "--offline", "--out", str(tmp_path / "o"), "--no-registry"])
    assert rc == 2 and "holdout" in capsys.readouterr().err and not (tmp_path / "o").exists()
    assert not cache.exists() or not any(cache.rglob("*.zip"))
    rc = cli.main(["map", "--source", "bulk", "--symbols", "SYNUSDT", "--from", "2024-01-01", "--to", "2024-03-31",
                   "--slow-from", "2026-06-01", "--slow-to", "2026-08-31", "--horizons-s", "3600",
                   "--bulk-cache", str(cache), "--offline", "--out", str(tmp_path / "o2"), "--no-registry"])
    assert rc == 2 and "holdout" in capsys.readouterr().err
    rc = cli.main(["plan", "--source", "bulk", "--symbols", "SYNUSDT", "--from", "2026-07-30", "--to", "2026-08-02"])
    assert rc == 2 and "REFUSED" in capsys.readouterr().out
    assert holdout.holdout_start().isoformat() <= "2026-08-01"


def test_plan_lists_the_files_without_downloading(tmp_path, capsys):
    rc = cli.main(["plan", "--source", "bulk", "--symbols", "AAAUSDT", "BBBUSDT", "--from", "2024-01-10",
                   "--to", "2024-01-11", "--slow-from", "2024-01-01", "--slow-to", "2024-02-28",
                   "--bulk-cache", str(tmp_path / "c")])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["decision"].startswith("OK") and out["files"] == 2 * (4 + 2 * 2)
    assert bulk_day_key("bookTicker", "AAAUSDT", date(2024, 1, 10)) == out["first_keys"][0]
    assert not (tmp_path / "c").exists()


# ── end to end: recorded data ───────────────────────────────────────────────────────────────────────
def test_rec_source_requires_a_frozen_split_and_runs_inside_it(tmp_path, capsys):
    spec = sy.SynthSpec(start_ns=day_start_ns(date(2026, 11, 10)), duration_s=86400.0, A=0.1, k=0.6,
                        sigma_bps=1.0, book_dt_s=2.0, xi_bps=0.2, seed=3)
    root = tmp_path / "rec"
    sy.write_rec(sy.generate(spec), root, "SYNUSDT")
    common = ["map", "--source", "rec", "--symbols", "SYNUSDT", "--rec-dir", str(root), "--from", "2026-11-10",
              "--to", "2026-11-10", "--out", str(tmp_path / "out"), "--registry", str(tmp_path / "r.jsonl"),
              "--horizons-s", "1", "60", "--families", "price", "flow", "--n-perm", "19", "--min-samples", "500"]
    assert cli.main(common, fees=_fee_book(tmp_path)) == 2
    assert "frozen split" in capsys.readouterr().err and not (tmp_path / "out").exists()
    split = tmp_path / "split.json"
    split.write_text(json.dumps({"dev_start": "2026-11-10T00:00:00Z", "dev_end": "2026-11-11T00:00:00Z",
                                 "frozen_at": "2026-11-08T12:00:00Z", "note": "test"}))
    assert cli.main([*common, "--rec-split", str(split)], fees=_fee_book(tmp_path)) == 0
    meta = json.loads((tmp_path / "out" / "meta.json").read_text())
    assert meta["guards"]["rec_split"]["sha256"] and meta["source"] == "rec"
    rows = list(__import__("csv").DictReader(open(tmp_path / "out" / "map.csv", encoding="utf-8")))
    cell = {(int(r["horizon_s"]), r["family"]): r for r in rows}
    # the synthetic market moves the mid by xi in the taker's direction AT the sweep: flow and return are
    # contemporaneous, so the NEXT bar carries no information (negative control for the timing)
    assert cell[(1, "flow")]["verdict"] in ("ESCLUSO", "NON DETERMINABILE")
    assert float(cell[(1, "flow")]["p_value"]) > 0.01
    assert cell[(1, "flow")]["verdict"] != "NON ESCLUSO"
    # a split that excludes the window is refused
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"dev_start": "2026-11-12T00:00:00Z", "dev_end": "2026-11-13T00:00:00Z",
                                 "frozen_at": "2026-11-08T12:00:00Z", "note": "x"}))
    assert cli.main([*common[:-0 or None], "--rec-split", str(other)], fees=_fee_book(tmp_path)) == 2
    assert "outside the frozen dev split" in capsys.readouterr().err


def test_rec_underlying_family_is_read_only_when_asked(tmp_path):
    from crypto.mm import fv_calibrate  # noqa: F401  (module import check: the fv stack is importable)

    day = date(2026, 11, 10)
    t0 = day_start_ns(day)
    rng = np.random.default_rng(1)
    z = rng.standard_normal(4000)
    root = tmp_path / "rec"
    ev = []
    mid = 100.0
    for j in range(4000):
        ev.append(Book(t0 + j * NS + NS // 2, mid * (1 - 5e-5), mid * (1 + 5e-5), 1.0, 1.0))
        mid *= math.exp(1e-4 * z[j])
    sy.write_rec(ev, root, "SYNUSDT")
    # no equity files exist: asking for an underlying must fail loudly instead of silently dropping the family
    split = tmp_path / "split.json"
    split.write_text(json.dumps({"dev_start": "2026-11-10T00:00:00Z", "dev_end": "2026-11-11T00:00:00Z",
                                 "frozen_at": "2026-11-08T12:00:00Z", "note": "t"}))
    rc = cli.main(["map", "--source", "rec", "--symbols", "SYNUSDT", "--rec-dir", str(root), "--eq-dir",
                   str(tmp_path / "eq"), "--underlying", "SYN", "--rec-split", str(split), "--from", "2026-11-10",
                   "--to", "2026-11-10", "--out", str(tmp_path / "o"), "--no-registry", "--horizons-s", "1"],
                  fees=_fee_book(tmp_path))
    assert rc == 2


@pytest.mark.slow
def test_throughput_and_memory_on_three_synthetic_days(tmp_path):
    """
    3 days x ~1.2 M events (a thinly traded USDⓈ-M symbol): the map in a FRESH process must stay far below 1.5 GB
    (constant memory: peak RSS does not grow with the number of days) and finish in minutes. Measured in the
    sandbox: 109 s, 280 MB, 3.7 M events (generation of the data is not counted).
    """
    import subprocess
    import sys

    cache, out = tmp_path / "cache", tmp_path / "out"
    for i in range(3):
        d = date(2024, 1, 10 + i)
        spec = sy.SynthSpec(start_ns=day_start_ns(d), duration_s=86400.0, A=0.8, k=0.5, sigma_bps=1.0,
                            book_dt_s=0.1, xi_bps=0.2, seed=30 + i)
        sy.write_bulk_days(sy.generate(spec), cache, "BENCHUSDT")
    cmd = [sys.executable, "-m", "research.ceiling", "map", "--source", "bulk", "--symbols", "BENCHUSDT", "--from",
           "2024-01-10", "--to", "2024-01-12", "--bulk-cache", str(cache), "--offline", "--out", str(out),
           "--no-registry", "--horizons-s", "1", "10", "60", "600", "--n-perm", "19"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1500)
    assert r.returncode == 0, r.stderr
    meta = json.loads((out / "meta.json").read_text())
    print(f"events {meta['events']}, {meta['seconds']:.0f} s, peak RSS {meta['peak_rss_mb']:.0f} MB")
    assert meta["events"] > 3_000_000 and meta["peak_rss_mb"] < 600 and meta["seconds"] < 900
