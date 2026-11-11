"""
C2 replay layer (crypto/mm): NYSE calendar, P3/P3f on a synthetic lead-lag market with known truth (positive
markout where the theory predicts it, zero in the negative control theta = 0), dev calibration recovers the truth,
the merged recorded source (split on every record), the CLI end to end and its refusals.
"""

import json
import math
from datetime import date, datetime, timezone

import numpy as np
import pytest

from crypto import tradfi_map
from crypto.fees import FeeBook
from crypto.holdout import HoldoutViolation
from crypto.mm import fv_calibrate as fc
from crypto.mm import rec_split as rs
from crypto.mm import session_calendar as sc
from crypto.mm import synthetic_fv as sf
from crypto.mm.__main__ import main
from crypto.mm.events import Book, Mark, Trade, UQuote
from crypto.mm.policies import FairValuePolicy, FilteredFairValuePolicy, FVPolicyConfig, TouchPolicy, View
from crypto.mm.simulator import Agent, SimConfig, Simulator
from crypto.mm.sources import SourceError, iter_rec_fv
from models.market_making import markout as mkt
from models.market_making.causal import LookAheadError
from models.market_making.fairvalue import FVParams, OUParams, PiecewiseConstant

NS = 1_000_000_000
T0 = 1_800_000_000 * NS
FEES = FeeBook({"binance": {"usdm": {"maker": 0.0002, "taker": 0.0005}}})


def _ns(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()) * NS


# ── calendar ──
def test_nyse_calendar_matches_agent_nyse_holidays():
    pytest.importorskip("pandas")
    from agent import nyse

    for y in range(2022, 2031):  # weekday holidays (a Saturday New Year is a no-op in both)
        mine = {d for d in sc.holidays(y) if d.weekday() < 5}
        theirs = {d for d in nyse._holidays() if d.year == y and d.weekday() < 5}
        assert mine == theirs, y


def test_sessions_are_in_utc_with_dst_and_early_closes():
    s = dict((datetime.fromtimestamp(o / NS, timezone.utc).date(), (o, c)) for o, c in
             sc.sessions(date(2026, 7, 1), date(2026, 12, 31)))
    o, c = s[date(2026, 7, 15)]
    assert (o, c) == (_ns("2026-07-15T13:30:00"), _ns("2026-07-15T20:00:00"))  # EDT
    o, c = s[date(2026, 11, 16)]
    assert (o, c) == (_ns("2026-11-16T14:30:00"), _ns("2026-11-16T21:00:00"))  # EST
    assert s[date(2026, 11, 27)][1] == _ns("2026-11-27T18:00:00")  # day after Thanksgiving, 13:00 New York
    assert s[date(2026, 12, 24)][1] == _ns("2026-12-24T18:00:00")
    assert date(2026, 11, 26) not in s and date(2026, 7, 3) not in s  # Thanksgiving; July 4 is a Saturday
    r = sc.regime(_ns("2026-11-16T00:00:00"), _ns("2026-11-17T00:00:00"))
    assert r.at(_ns("2026-11-16T15:00:00")) == 1.0 and r.at(_ns("2026-11-16T21:00:00")) == 0.0


# ── synthetic market: theory vs simulation ──
def _true_cfg(spec, **kw):
    ou = OUParams(spec.kappa, (spec.eta_bps * 1e-4) ** 2, spec.mu_bps * 1e-4)
    fvp = FVParams(int(spec.theta_s * NS), ((spec.sigma_bps * 1e-4) ** 2,) * 2, (ou, ou))
    base = dict(fv=fvp, r_perp=(1e-4) ** 2 / 12, r_under=(spec.under_noise_bps * 1e-4) ** 2, delta0_bps=2.0, z=2.0,
                fee_bps=2.0, max_sd_x_bps=50.0)
    base.update(kw)
    return FVPolicyConfig(**base)


def _run(theta_s, seed=7, duration_s=2400):
    spec = sf.FVSynthSpec(start_ns=T0, duration_s=duration_s, theta_s=theta_s, seed=seed)
    cfg = SimConfig(tick=spec.tick, order_qty=0.2, max_units=5, capital=1000, maker_fee=0.0002,
                    participation_cap=None, horizons_ns=(NS, 10 * NS))
    reg = sc.always_open()
    agents = [Agent("P0", TouchPolicy(), 50_000_000, cfg),
              Agent("P3", FairValuePolicy(_true_cfg(spec), reg), 50_000_000, cfg)]
    Simulator(agents, cfg).run(sf.generate(spec))
    out = {}
    for a in agents:
        M = np.array([m for _, _, m in a.all_markouts]) * 1e4
        out[a.name] = mkt.markout_curve(M, [NS, 10 * NS], B=200)[1]  # tau = 10 s
        out[a.name]["fair_edge"] = float(np.mean(a.fair_edges) * 1e4) if a.fair_edges else None
    return out


def test_p3_markout_is_positive_with_a_lag_and_touch_quoting_is_adversely_selected():
    r = _run(2.0)
    assert r["P3"]["n"] > 500 and r["P3"]["lo_hac"] > 0.3  # favourable, CI excludes 0 (C2_THEORY Prop. 3.1)
    assert r["P0"]["hi_hac"] < -0.3  # picked off by the arbitrageurs (the C1 finding, reproduced)
    assert r["P3"]["fair_edge"] > 2.0


def test_negative_control_no_lag_no_markout():
    r = _run(0.0)
    for k in ("P0", "P3"):
        assert r[k]["n"] > 500
        assert r[k]["lo_hac"] < 0 < r[k]["hi_hac"] or abs(r[k]["mean"]) < 0.15, (k, r[k])


# ── calibration recovers the truth ──
@pytest.fixture(scope="module")
def cal_lag():
    spec = sf.FVSynthSpec(start_ns=T0, duration_s=4 * 3600, theta_s=2.0, seed=3)
    return spec, fc.calibrate(lambda: sf.generate(spec), sc.always_open(), fc.FVCalConfig(), maker_fee=0.0002)


def test_calibration_recovers_lag_volatility_noise_and_basis(cal_lag):
    spec, c = cal_lag
    assert abs(c["theta_ns"] - 2 * NS) <= 100_000_000
    assert c["lead_lag"]["peak_ratio"] > 10
    assert c["sigma2_session"] == pytest.approx((spec.sigma_bps * 1e-4) ** 2, rel=0.1)
    assert c["r_under"] == pytest.approx((spec.under_noise_bps * 1e-4) ** 2, rel=0.3)
    assert c["basis"]["kappa"] == pytest.approx(spec.kappa, rel=0.5)
    assert c["basis"]["mu"] == pytest.approx(spec.mu_bps * 1e-4, abs=3e-4)
    assert c["predictability"]["10s"]["beta"] == pytest.approx(-1.0, abs=0.15)
    assert c["predictability"]["1s"]["r2"] > 0.3
    assert c["sha256"] == fc.freeze(c)
    assert "Predictability" in fc.calibration_md({**c, "symbol": "X", "underlying": "Y"})


def test_calibration_negative_control_finds_no_lag_and_no_predictability():
    spec = sf.FVSynthSpec(start_ns=T0, duration_s=3 * 3600, theta_s=0.0, seed=4)
    c = fc.calibrate(lambda: sf.generate(spec), sc.always_open(), fc.FVCalConfig(), maker_fee=None)
    assert abs(c["theta_ns"]) <= 100_000_000
    assert c["predictability"]["1s"]["r2"] < 0.01  # tick-rounding reversion only (C2_THEORY §3.2 caveat)


def test_calibration_without_session_data_is_refused():
    spec = sf.FVSynthSpec(start_ns=T0, duration_s=60, seed=1)
    with pytest.raises(fc.FVCalibrationError):
        fc.calibrate(lambda: sf.generate(spec), PiecewiseConstant.constant(0.0), fc.FVCalConfig(), maker_fee=None)


# ── P3 / P3f decisions ──
def _fed_policy(cls, regime, **kw):
    spec = sf.FVSynthSpec(start_ns=T0, duration_s=30, theta_s=1.0, seed=2)
    p = cls(_true_cfg(spec, **kw), regime)
    last = None
    for e in sf.generate(spec):
        if isinstance(e, Book):
            p.observe_book(e)
            last = e
        elif isinstance(e, UQuote):
            p.observe_underlying(e)
        elif isinstance(e, Mark):
            p.observe_mark(e)
    return p, last, e.ts + 1


def test_p3_quotes_around_the_fair_value_with_uncertainty_width_and_skew():
    p, bk, t = _fed_policy(FairValuePolicy, sc.always_open())
    b, a = p.raw_quotes(View(t, 0, bk.bid, bk.ask, 0.01, 0, True))
    c = p.last_fair
    w = 2.0 + 2.0 * math.sqrt(p.last_est.var_F) * 1e4
    assert (c - b * 0.01) / c * 1e4 >= w - 1e-6 and (a * 0.01 - c) / c * 1e4 >= w - 1e-6
    b2, a2 = p.raw_quotes(View(t, 0, bk.bid, bk.ask, 0.01, 3, True))  # long 3 units: both quotes lower
    assert b2 < b and a2 <= a
    with pytest.raises(LookAheadError):
        p.raw_quotes(View(t - 1, 0, bk.bid, bk.ask, 0.01, 0, True))


def test_p3f_does_not_quote_outside_the_session_or_with_a_stale_or_uncertain_underlying():
    closed = PiecewiseConstant([T0 + 10 * NS], [1.0, 0.0])
    p, bk, t = _fed_policy(FilteredFairValuePolicy, closed)
    assert p.decide(View(t, 0, bk.bid, bk.ask, 0.01, 0, True), 5) == (None, None) and p.blocked["session"] == 1
    p, bk, t = _fed_policy(FilteredFairValuePolicy, sc.always_open(), max_age_s=1e-9)
    assert p.decide(View(t, 0, bk.bid, bk.ask, 0.01, 0, True), 5) == (None, None) and p.blocked["stale"] == 1
    p, bk, t = _fed_policy(FilteredFairValuePolicy, sc.always_open(), max_sd_x_bps=1e-6)
    assert p.decide(View(t, 0, bk.bid, bk.ask, 0.01, 0, True), 5) == (None, None) and p.blocked["uncertain"] == 1
    p, bk, t = _fed_policy(FilteredFairValuePolicy, sc.always_open())
    b, a = p.decide(View(t, 0, bk.bid, bk.ask, 0.01, 0, True), 5)
    assert b is not None and a is not None


def test_p3f_edge_filter_keeps_the_inventory_reducing_side():
    """Edge below fee + c_as: nothing at q = 0; at q = −5 the bid (reducing) passes, the ask (increasing) not."""
    p, bk, t = _fed_policy(FilteredFairValuePolicy, sc.always_open(), fee_bps=2.0, c_as_bps=4.0, skew_bps=2.0)
    assert p.decide(View(t, 0, bk.bid, bk.ask, 0.01, 0, True), 5) == (None, None)
    b, a = p.decide(View(t, 0, bk.bid, bk.ask, 0.01, -5, True), 5)
    assert b is not None and a is None


# ── recorded source ──
def _write_two_days(tmp_path, theta_s=1.5, seconds=1800):
    rec, eq = tmp_path / "rec", tmp_path / "eq"
    for day, seed in (("2026-10-05", 1), ("2026-10-06", 2)):
        spec = sf.FVSynthSpec(start_ns=_ns(f"{day}T13:30:00"), duration_s=seconds, theta_s=theta_s, seed=seed)
        sf.write_rec(sf.generate(spec), rec, eq, "SONYUSDT", "SONY")
    split = tmp_path / "split.json"
    split.write_text(json.dumps({"dev_start": "2026-10-05T00:00:00Z", "dev_end": "2026-10-07T00:00:00Z",
                                 "frozen_at": "2026-10-04T00:00:00Z"}))
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps({"binance_usdm": {"SONYUSDT": {"underlying": "SONY", "confirmed": True}}}))
    return rec, eq, split, mp


def test_merged_source_is_time_ordered_and_split_checked_on_equity_records(tmp_path):
    rec, eq, split_p, _ = _write_two_days(tmp_path, seconds=120)
    split = rs.load(split_p)
    stats = {}
    evs = list(iter_rec_fv(rec, eq, "SONYUSDT", "SONY", _ns("2026-10-05T00:00:00"), _ns("2026-10-06T00:00:00"),
                           split=split, stats=stats))
    kinds = {type(e).__name__ for e in evs}
    assert kinds == {"Book", "Trade", "UQuote", "Mark"}
    assert all(a.ts <= b.ts for a, b in zip(evs, evs[1:]))
    assert stats["equity_gaps"] == 0 and stats["mark_files"] >= 1
    with pytest.raises(SourceError):
        list(iter_rec_fv(rec, eq, "SONYUSDT", "SONY", _ns("2026-10-05T00:00:00"), _ns("2026-10-06T00:00:00"),
                         split=None))
    narrow = tmp_path / "narrow.json"  # dev ends at 13:31 UTC: the window is refused, and so is any later record
    narrow.write_text(json.dumps({"dev_start": "2026-10-05T00:00:00Z", "dev_end": "2026-10-05T13:31:00Z",
                                  "frozen_at": "2026-10-04T00:00:00Z"}))
    with pytest.raises(HoldoutViolation):
        list(iter_rec_fv(rec, eq, "SONYUSDT", "SONY", _ns("2026-10-05T00:00:00"), _ns("2026-10-06T00:00:00"),
                         split=rs.load(narrow)))
    sp = rs.load(narrow)
    object.__setattr__(sp, "dev_end", datetime(2026, 10, 6, tzinfo=timezone.utc))  # window passes ...
    real_assert = sp.assert_record
    seen = []

    def spy(rx):
        seen.append(rx)
        return real_assert(rx)

    object.__setattr__(sp, "assert_record", spy)
    list(iter_rec_fv(rec, eq, "SONYUSDT", "SONY", _ns("2026-10-05T00:00:00"), _ns("2026-10-06T00:00:00"), split=sp))
    assert len(seen) == len(evs)  # ... and every record of every stream (equity and mark included) is re-checked


def test_tradfi_map_loader_and_confirmation(tmp_path):
    m = tradfi_map.load()
    assert {"SONYUSDT", "MDBUSDT", "CRMUSDT", "ANETUSDT", "GDXUSDT"} <= set(m)
    assert not any(u.confirmed for u in m.values())  # shipped as guesses: the user confirms them
    with pytest.raises(tradfi_map.MapError):
        tradfi_map.resolve("SONYUSDT")
    assert tradfi_map.resolve("SONYUSDT", allow_unconfirmed=True).symbol == "SONY"
    with pytest.raises(tradfi_map.MapError):
        tradfi_map.resolve("NOPEUSDT")


# ── CLI end to end ──
def test_cli_fv_calibrate_then_replay_end_to_end(tmp_path):
    rec, eq, split, mp = _write_two_days(tmp_path)
    reg = tmp_path / "reg.jsonl"
    common = ["--symbols", "SONYUSDT", "--rec-split", str(split), "--rec-dir", str(rec), "--eq-dir", str(eq),
              "--map", str(mp)]
    assert main(["fv-calibrate", "--from", "2026-10-05", "--to", "2026-10-05", "--out", str(tmp_path / "cal")]
                + common, fees=FEES, registry_path=reg) == 0
    cal = json.loads((tmp_path / "cal" / "SONYUSDT" / "calibration.json").read_text())
    assert abs(cal["theta_ns"] - 1_500_000_000) <= 100_000_000 and cal["tick"] == pytest.approx(0.01)
    assert cal["rec_split"]["sha256"] and cal["underlying"] == "SONY"
    assert main(["fv-replay", "--from", "2026-10-06", "--to", "2026-10-06", "--calibration-dir",
                 str(tmp_path / "cal"), "--out", str(tmp_path / "rep"), "--latency-ms", "50"] + common,
                fees=FEES, registry_path=reg) == 0
    summ = json.loads((tmp_path / "rep" / "SONYUSDT" / "summary.json").read_text())
    pa = summ["per_agent"]
    assert set(pa) == {"null@50ms", "P0@50ms", "P3@50ms", "P3f@50ms"} and pa["null@50ms"]["fills"] == 0
    assert pa["P3@50ms"]["fair_edge_bps"]["mean"] > 0
    assert any(t["test"].startswith("P3@50ms - P0@50ms") for t in summ["tests"])
    assert "C2: edge vs the external fair value" in (tmp_path / "rep" / "SONYUSDT" / "report.md").read_text()
    lines = [json.loads(x) for x in reg.read_text().splitlines()]
    assert [x["study"] for x in lines] == ["crypto_mm_c2_calibrate", "crypto_mm_c2_replay"]
    assert all(x["label"] == "exploratory" and x["config"]["source"] == "rec" for x in lines)
    # refusals: overlap with dev, tampered calibration, unconfirmed map, split frozen after a registered run
    over = ["fv-replay", "--from", "2026-10-05", "--to", "2026-10-05", "--calibration-dir", str(tmp_path / "cal"),
            "--no-registry"] + common
    assert "overlaps" in str(_exit(lambda: main(over, fees=FEES, registry_path=reg)))
    p = tmp_path / "cal" / "SONYUSDT" / "calibration.json"
    c2 = json.loads(p.read_text())
    c2["theta_ns"] = 0
    p.write_text(json.dumps(c2))
    tamp = ["fv-replay", "--from", "2026-10-06", "--to", "2026-10-06", "--calibration-dir", str(tmp_path / "cal"),
            "--no-registry"] + common
    assert "sha256" in str(_exit(lambda: main(tamp, fees=FEES, registry_path=reg)))
    mp.write_text(json.dumps({"binance_usdm": {"SONYUSDT": {"underlying": "SONY", "confirmed": False}}}))
    assert main(["fv-calibrate", "--from", "2026-10-05", "--to", "2026-10-05", "--no-registry", "--out",
                 str(tmp_path / "cal2")] + common, fees=FEES, registry_path=reg) == 2
    mp.write_text(json.dumps({"binance_usdm": {"SONYUSDT": {"underlying": "SONY", "confirmed": True}}}))
    late = tmp_path / "late.json"
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()  # frozen AFTER the runs registered above
    late.write_text(json.dumps({"dev_start": "2026-10-05T00:00:00Z", "dev_end": "2026-10-07T00:00:00Z",
                                "frozen_at": now}))
    late_common = [x if x != str(split) else str(late) for x in common]
    assert main(["fv-calibrate", "--from", "2026-10-05", "--to", "2026-10-05", "--no-registry", "--out",
                 str(tmp_path / "cal2")] + late_common, fees=FEES, registry_path=reg) == 2
    assert not (tmp_path / "cal2").exists()


def _exit(fn):
    with pytest.raises(SystemExit) as ei:
        fn()
    return ei.value


def test_paths_and_trade_event_order():
    from crypto import paths

    assert paths.record_equity_dir().name == "rec_equity"
    # at equal timestamps the perpetual's trade is matched before its book, the underlying comes after both
    from crypto.mm.events import sort_key

    evs = [UQuote(5, 1, 2, 1, 1), Book(5, 1, 2, 1, 1), Trade(5, 1.5, 1, 1)]
    assert [type(e).__name__ for e in sorted(evs, key=sort_key)] == ["Trade", "Book", "UQuote"]


def test_planned_edge_at_every_fill_uses_the_decision_that_placed_the_order():
    """skew 0: every P3 quote is at least delta0 from the F of ITS decision (post-only only widens), so the planned
    edge recorded at each fill is >= delta0 (up to the 1/(1+w) of the ask side)."""
    spec = sf.FVSynthSpec(start_ns=T0, duration_s=900, theta_s=2.0, seed=9)
    cfg = SimConfig(tick=spec.tick, order_qty=0.2, max_units=5, capital=1000, maker_fee=0.0002,
                    participation_cap=None)
    a = Agent("P3", FairValuePolicy(_true_cfg(spec, skew_bps=0.0, delta0_bps=3.0), sc.always_open()), 200_000_000,
              cfg)
    Simulator([a], cfg).run(sf.generate(spec))
    assert len(a.fair_edges) > 100
    assert min(a.fair_edges) * 1e4 >= 3.0 * 0.999
