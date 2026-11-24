"""Synthetic-data tests of research/index_close (no real market data, no real registry)."""
from __future__ import annotations

import io
import math
import zipfile
from datetime import date

import numpy as np
import pytest

from crypto import holdout
from research import registry
from research.index_close import calendar as cal
from research.index_close import clock, data, histdata, instants, model, portfolio, rules, stats, study

EPOCH = date(1970, 1, 1).toordinal()


def _zip(rows):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("DAT_ASCII_SPXUSD_M1_2026.csv", "\n".join(rows) + "\n")
    return buf.getvalue()


def _fmin(y, m, d, hh, mi):
    return (date(y, m, d).toordinal() - EPOCH) * 1440 + hh * 60 + mi


# ───────────────────────── 1. holdout / sentinel ─────────────────────────
def test_files_to_fetch_never_crosses_cutoff():
    specs = histdata.files_to_fetch()
    assert specs[-1].label == "2026-07"
    assert all(f.last_day < date(2026, 8, 1) for f in specs)
    assert specs[0].label == "2010"
    assert "2026-08" not in [f.label for f in specs]


def test_bars_from_zip_drops_sentinel_row():
    rows = ["20260731 100000;1.0;2.0;0.5;1.5;0",
            "20260731 195900;1.0;2.0;0.5;1.5;0",       # file 19:59 -> 23:59 UTC, kept
            "20260731 200000;9.0;9.0;9.0;9.0;0"]       # file 20:00 -> 2026-08-01 00:00 UTC, sentinel
    utc, px, dropped = data.bars_from_zip(_zip(rows))
    assert dropped == 1
    assert utc.size == 2 and px.shape == (2, 4)
    assert utc.max() < data.CUTOFF_UTC_MIN
    assert 9.0 not in px


def test_parse_fred_drops_sentinel():
    raw = b"observation_date,VIXCLS\n2026-07-30,15.0\n2026-07-31,.\n2026-08-01,99.0\n"
    d, v, dropped = data.parse_fred(raw)
    assert dropped == 1
    assert d.size == 2 and d.max() == np.datetime64("2026-07-31")
    assert np.isnan(v[1]) and v[0] == 15.0


def test_assert_times_clean_raises_at_cutoff():
    ms = data.CUTOFF_UTC_MIN * 60_000
    with pytest.raises(holdout.HoldoutViolation):
        holdout.assert_times_clean([ms], what="t")
    holdout.assert_times_clean([ms - 60_000], what="t")


# ───────────────────────── 2. histdata stamps ─────────────────────────
def test_stamp_to_minutes_known():
    out = histdata._stamp_to_minutes(np.array([b"19700101 000000", b"19700102 000100", b"20240301 153000"], "S15"))
    assert out[0] == 0
    assert out[1] == 1441
    assert out[2] == _fmin(2024, 3, 1, 15, 30)


@pytest.mark.parametrize("bad", [b"20240301 153030", b"20240X01 153000", b"20240301T153000"])
def test_stamp_to_minutes_rejects(bad):
    with pytest.raises(histdata.FetchError):
        histdata._stamp_to_minutes(np.array([bad], "S15"))


def test_parse_zip_dedups_and_sorts():
    rows = ["20240301 100100;2;2;2;2;0", "20240301 100000;1;1;1;1;0", "20240301 100100;9;9;9;9;0"]
    t, px = histdata.parse_zip(_zip(rows))
    assert list(np.diff(t)) == [1] and t.size == 2
    assert px[0, 0] == 1.0 and px[1, 0] == 2.0       # first row of a duplicated stamp wins


# ───────────────────────── 3. clock ─────────────────────────
@pytest.mark.parametrize("ymd,hm", [((2014, 3, 12), (15, 30)), ((2019, 3, 12), (14, 30)), ((2019, 7, 10), (15, 30)),
                                    ((2019, 1, 15), (15, 30)), ((2025, 10, 29), (14, 30))])
def test_registered_clock_gives_new_york_1530(ymd, hm):
    # The first case is NY-clock era (file = NY); the others follow the eu rule. All are 15:30 New York.
    f = np.array([_fmin(*ymd, *hm)])
    ny = clock.file_to_ny_registered(f)[0]
    assert ny % 1440 == 15 * 60 + 30
    assert ny // 1440 == f[0] // 1440


def test_dst_boundary_dates():
    assert clock.us_summer(date(2019, 3, 10)) and not clock.us_summer(date(2019, 3, 9))
    assert clock.eu_summer(date(2019, 3, 31)) and not clock.eu_summer(date(2019, 3, 30))
    assert not clock.eu_summer(date(2019, 10, 27)) and clock.eu_summer(date(2019, 10, 26))
    assert not clock.us_summer(date(2019, 11, 3)) and clock.us_summer(date(2019, 11, 2))


# ───────────────────────── 4. calendar ─────────────────────────
@pytest.mark.parametrize("d", [date(2012, 10, 29), date(2012, 10, 30), date(2018, 12, 5), date(2025, 1, 9),
                               date(2016, 12, 26), date(2022, 6, 20), date(2021, 12, 24)])
def test_not_sessions(d):
    assert not cal.is_session(d)


@pytest.mark.parametrize("d", [date(2019, 7, 3), date(2020, 11, 27), date(2024, 12, 24)])
def test_early_closes(d):
    assert cal.is_session(d) and cal.is_early_close(d)
    assert cal.close_minute(d) == 780


def test_regular_close_minute():
    assert cal.close_minute(date(2024, 3, 4)) == 960
    assert not cal.is_early_close(date(2024, 3, 4))
    assert cal.previous_session(date(2024, 3, 4)) == date(2024, 3, 1)


# ───────────────────────── 5. instants ─────────────────────────
DAYS = cal.sessions(date(2024, 3, 4), date(2024, 3, 22))     # 15 plain sessions
MINS = np.arange(570, 975)                                    # 09:30 .. 16:14


def _bars(days, rng=None):
    t = np.concatenate([(d.toordinal() - EPOCH) * 1440 + MINS for d in days]).astype(np.int64)
    if rng is None:
        o = 1000.0 + np.arange(t.size)
    else:
        o = 1000.0 + np.cumsum(rng.normal(0, 0.3, t.size))
    px = np.column_stack([o, o + 1.0, o - 1.0, o + 0.5])
    return t, px


def _ix(t, d, minute):
    return int(np.searchsorted(t, (d.toordinal() - EPOCH) * 1440 + minute))


def test_instants_exact_selection():
    t, px = _bars(DAYS[:3])
    s = instants.build(t, px, DAYS[1], DAYS[2])
    for i, d in enumerate(DAYS[1:3]):
        pv = DAYS[i]
        assert s.c_prev[i] == px[_ix(t, pv, 959), 3]
        assert s.p1000[i] == px[_ix(t, d, 599), 3]
        assert s.p1530[i] == px[_ix(t, d, 929), 3]
        assert s.p_close[i] == px[_ix(t, d, 959), 3]
        assert s.entry_idx[i, 0] == _ix(t, d, 931) and s.entry_px[i, 0] == px[_ix(t, d, 931), 0]
        assert s.entry_idx[i, 1] == _ix(t, d, 935) and s.entry_px[i, 1] == px[_ix(t, d, 935), 0]
        assert s.exit_idx[i] == _ix(t, d, 959) and s.exit_px[i] == px[_ix(t, d, 959), 0]


def test_instants_missing_windows():
    t, px = _bars(DAYS[:2])
    d = DAYS[1]
    base = (d.toordinal() - EPOCH) * 1440
    drop = ((t >= base + 925) & (t < base + 930)) | ((t >= base + 931) & (t < base + 940)) | (t >= base + 959)
    s = instants.build(t[~drop], px[~drop], d, d)
    assert np.isnan(s.p1530[0])
    assert np.all(s.entry_idx[0] == -1) and np.all(np.isnan(s.entry_px[0]))
    assert s.exit_idx[0] == -1 and np.isnan(s.exit_px[0])
    # a single missing first bar slides to the next one inside the window
    keep = t != base + 931
    s2 = instants.build(t[keep], px[keep], d, d)
    assert s2.entry_px[0, 0] == px[_ix(t, d, 932), 0]


def test_no_lookahead_in_decision_fields():
    rng = np.random.default_rng(7)
    t, px = _bars(DAYS, rng)
    start, end = DAYS[1], DAYS[-1]
    s1 = instants.build(t, px, start, end)
    f1 = model.features(s1)
    k = 12                                              # index in DAYS
    base = (DAYS[k].toordinal() - EPOCH) * 1440
    px2 = px.copy()
    late = t >= base + 930
    px2[late] = px2[late] * 1.3 + rng.normal(0, 5, (late.sum(), 1))
    s2 = instants.build(t, px2, start, end)
    f2 = model.features(s2)
    i = k - 1                                           # session index in build()
    for name in ("c_prev", "p1000", "p1530"):
        np.testing.assert_array_equal(getattr(s1, name)[: i + 1], getattr(s2, name)[: i + 1])
    np.testing.assert_array_equal(f1["rod"][: i + 1], f2["rod"][: i + 1])
    np.testing.assert_array_equal(f1["sigma"][: i + 1], f2["sigma"][: i + 1])
    assert np.isfinite(f1["sigma"][i])
    assert f1["rlh"][i] != f2["rlh"][i]                 # the perturbation did matter for the outcome
    assert f1["sigma"][i + 1] != f2["sigma"][i + 1]


# ───────────────────────── 6. model ─────────────────────────
def test_costs():
    assert model.c_base(np.array([1300.0]))[0] == pytest.approx(1e-4 + 0.5 / 1300)
    assert model.c_base(np.array([6000.0]))[0] == pytest.approx(3e-4)
    assert model.c_stress(np.array([1300.0]))[0] == pytest.approx(1e-4 + 1.0 / 1300)
    assert model.c_stress(np.array([6000.0]))[0] == pytest.approx(5e-4)


def _sess(S, rng):
    p_prev = 1000 * np.exp(np.cumsum(rng.normal(0, 0.01, S)))
    p1530 = p_prev * np.exp(rng.normal(0, 0.005, S))
    pclose = p1530 * np.exp(rng.normal(0, 0.003, S))
    day = np.array([np.datetime64("2020-01-01", "D") + np.timedelta64(i, "D") for i in range(S)])
    z = np.full(S, np.nan)
    return instants.Sessions(day, p_prev, z.copy(), p1530, pclose, np.full((S, 2), np.nan),
                             np.full((S, 2), -1, np.int64), z.copy(), np.full(S, -1, np.int64))


def test_sigma_uses_only_past_rlh():
    rng = np.random.default_rng(1)
    s = _sess(40, rng)
    f1 = model.features(s)
    i = 25
    s2 = _sess(40, np.random.default_rng(1))
    s2.p_close[i:] = s2.p_close[i:] * 1.2
    f2 = model.features(s2)
    np.testing.assert_array_equal(f1["sigma"][: i + 1], f2["sigma"][: i + 1])
    assert f1["sigma"][i + 1] != f2["sigma"][i + 1]
    assert np.isnan(f1["sigma"][model.EWMA_MIN - 1]) and np.isfinite(f1["sigma"][model.EWMA_MIN])


def test_expanding_beta_is_causal():
    rng = np.random.default_rng(2)
    S = 420
    rod = rng.normal(0, 0.01, S)
    g = 0.5 * rod + rng.normal(0, 0.005, S)
    state = rng.integers(0, 2, S)
    mask = np.ones(S, bool)
    b1 = model.expanding_beta(rod, g, state, mask)
    i = 350
    g2 = g.copy()
    g2[i:] += 0.5
    b2 = model.expanding_beta(rod, g2, state, mask)
    np.testing.assert_array_equal(b1[: i + 1], b2[: i + 1])
    assert np.isnan(b1[model.WARMUP - 1]) and np.isfinite(b1[i])
    assert b1[i + 5] != b2[i + 5]


def _one_session(rod, sigma, bars, entry=100.0, exit_px=101.0):
    s = instants.Sessions(np.array([np.datetime64("2020-01-02")]), np.array([100.0]), np.array([np.nan]),
                          np.array([100.0]), np.array([100.0]), np.array([[entry, entry]]),
                          np.array([[0, 0]], np.int64), np.array([exit_px]), np.array([3], np.int64))
    feats = {"rod": np.array([rod]), "rlh": np.array([0.0]), "sigma": np.array([sigma])}
    return s, bars, feats


def _run_sim(rod, sigma, bars, **kw):
    s, px, feats = _one_session(rod, sigma, bars, **kw)
    return model.simulate(s, px, feats, np.array([0]), np.array([1.0]), 0, 0.0, np.array([True]))


def test_simulate_long_stop_fill():
    bars = np.array([[100, 100.5, 99.5, 100], [99.0, 99.2, 98.0, 98.5], [98, 98, 98, 98], [101, 101, 101, 101]], float)
    tr = _run_sim(0.01, 0.01, bars)                       # stop = 100*(1-0.015) = 98.5
    assert tr.idx.size == 1 and tr.side[0] == 1 and tr.stopped[0]
    assert tr.out[0] == pytest.approx(min(99.0, 98.5) - 1.0)
    assert tr.gross[0] == pytest.approx(97.5 / 100.0 - 1.0)
    bars[1] = [98.0, 98.2, 97.0, 97.5]                    # gap below the stop: fill at the open
    tr = _run_sim(0.01, 0.01, bars)
    assert tr.out[0] == pytest.approx(98.0 - 1.0)


def test_simulate_short_stop_fill_and_no_stop():
    bars = np.array([[100, 100.5, 99.5, 100], [101.0, 102.0, 100.9, 101.5], [101, 101, 101, 101], [99, 99, 99, 99]], float)
    tr = _run_sim(-0.01, 0.01, bars)                      # stop = 101.5
    assert tr.side[0] == -1 and tr.stopped[0]
    assert tr.out[0] == pytest.approx(max(101.0, 101.5) + 1.0)
    assert tr.gross[0] == pytest.approx(1 - 102.5 / 100.0)
    calm = np.array([[100, 100.5, 99.5, 100]] * 4, float)
    tr = _run_sim(-0.01, 0.01, calm, exit_px=99.0)        # no stop: exit at exit_px, short gains
    assert not tr.stopped[0] and tr.out[0] == 99.0
    assert tr.gross[0] == pytest.approx(1 - 99.0 / 100.0)
    assert tr.net_base[0] == pytest.approx(tr.gross[0] - model.c_base(np.array([100.0]))[0])
    tr = _run_sim(0.01, 0.01, calm, exit_px=101.0)
    assert tr.gross[0] == pytest.approx(0.01) and tr.net_stress[0] < tr.net_base[0]


# ───────────────────────── 7. stats ─────────────────────────
def test_nw_lag_and_se():
    assert stats.nw_lag(100) == 4
    assert stats.nw_lag(0) == 0
    x = np.random.default_rng(3).normal(size=200)
    assert stats.nw_se_mean(x, lag=0) == pytest.approx(x.std(ddof=0) / math.sqrt(200))


def test_shrunk_sharpe():
    assert stats.shrunk_sharpe(0.1, 100, 8) == 0.0                     # 0.01 <= 2 ln 8 / 100
    assert stats.shrunk_sharpe(0.5, 100, 8) == pytest.approx(math.sqrt(0.25 - 2 * math.log(8) / 100))
    assert stats.shrunk_sharpe(-0.5, 100, 8) == pytest.approx(-math.sqrt(0.25 - 2 * math.log(8) / 100))
    assert stats.shrunk_sharpe(0.3, 100, 1) == pytest.approx(0.3)


def test_power_at_zero_effect_is_alpha():
    assert stats.power_one_sided(0.0, 1.7) == pytest.approx(0.05)
    assert stats.power_one_sided(0.0, 1.7, alpha=0.1) == pytest.approx(0.10)


# ───────────────────────── 8. study gates (tmp registry only) ─────────────────────────
def _design_line(path, passed):
    return registry.append_trial(f"{rules.STUDY}.design", label="exploratory",
                                 config={"rules_sha256": study.rules_sha256()},
                                 metrics={"G0": {"pass": passed, "verdict": "v", "power": 0.1}}, path=path)


def test_prereg_writes_once(tmp_path):
    p = tmp_path / "r.jsonl"
    line = study.prereg(path=p)
    assert line["config"]["rules_sha256"] == study.rules_sha256() and line["config"]["frozen"] is True
    with pytest.raises(study.GateError):
        study.prereg(path=p)
    q = tmp_path / "other.jsonl"
    registry.append_trial("x.y", label="exploratory", metrics={}, path=q)
    with pytest.raises(study.GateError):
        study.prereg(path=q)


def test_require_rules_unchanged(tmp_path, monkeypatch):
    p = tmp_path / "r.jsonl"
    with pytest.raises(study.GateError):
        study.require_rules_unchanged(p)                  # no prereg line
    study.prereg(path=p)
    study.require_rules_unchanged(p)
    monkeypatch.setattr(study, "rules_sha256", lambda: "0" * 64)
    with pytest.raises(study.GateError):
        study.require_rules_unchanged(p)
    registry.append_trial(f"{rules.STUDY}.amendment", label="confirmatory",
                          config={"rules_sha256_after": "0" * 64}, metrics={}, path=p)
    study.require_rules_unchanged(p)                      # an amendment line allows the new hash


def test_confirm_refusals(tmp_path):
    p = tmp_path / "r.jsonl"
    study.prereg(path=p)
    with pytest.raises(study.GateError, match="no design"):
        study.confirm(path=p)
    _design_line(p, False)
    with pytest.raises(study.GateError, match="G0 failed"):
        study.confirm(path=p)
    q = tmp_path / "q.jsonl"
    study.prereg(path=q)
    registry.append_trial(f"{rules.STUDY}.C1.start", label="confirmatory", metrics={}, path=q)
    with pytest.raises(study.GateError, match="already started"):
        study.confirm(path=q)
    r = tmp_path / "r2.jsonl"
    study.prereg(path=r)
    _design_line(r, True)
    with pytest.raises(study.GateError, match="freeze"):
        study.confirm(path=r)


def test_stop_line_once_and_only_after_failed_g0(tmp_path):
    p = tmp_path / "r.jsonl"
    study.prereg(path=p)
    with pytest.raises(study.GateError):
        study.stop_line(path=p)                           # no design yet
    d = _design_line(p, False)
    line = study.stop_line(path=p)
    assert line["metrics"]["gate"] == "G0" and line["metrics"]["pass"] is False
    assert line["config"]["design_entry_hash"] == d["entry_hash"]
    with pytest.raises(study.GateError):
        study.stop_line(path=p)
    assert registry.verify(p) == 3
    q = tmp_path / "q.jsonl"
    study.prereg(path=q)
    _design_line(q, True)
    with pytest.raises(study.GateError):
        study.stop_line(path=q)


# ───────────────────────── 9. portfolio ─────────────────────────
FLAT = np.array([[2000, 2001, 1999, 2000]] * 4, float)


def _acct(side, bars, exit_px, size_mult=10.0, entry=2000.0, spread=0.5, slip=1.0, stop=np.nan, n=1, idx=0):
    return portfolio.run(n, np.array([idx]), np.array([side]), np.array([size_mult]), np.array([entry]),
                         np.array([0]), np.array([3]), np.array([exit_px]), np.array([stop]), bars, spread, slip)


def test_portfolio_long_pnl():
    a = _acct(1, FLAT, 2010.0)
    assert a.units[0] == 5 and a.closeouts == 0
    assert a.pnl[0] == pytest.approx(5 * 10 - 2.0 - 0.5 * 5, abs=1e-9)
    assert a.nav[0] == pytest.approx(1000 + 45.5, abs=1e-9)


def test_portfolio_short_pnl():
    a = _acct(-1, FLAT, 1990.0)
    assert a.units[0] == -5
    assert a.pnl[0] == pytest.approx(5 * 10 - 2.0 - 2.5, abs=1e-9)


def test_portfolio_no_units_no_trade():
    a = _acct(1, FLAT, 2010.0, size_mult=0.1)
    assert a.units[0] == 0 and a.pnl[0] == 0.0 and a.nav[0] == 1000.0


def test_portfolio_long_closeout():
    bars = FLAT.copy()
    bars[1] = [1900, 1901, 1840, 1850]                    # equity 1000 + 5*(1840-2000) = 200 < 250
    a = _acct(1, bars, 2010.0)
    assert a.closeouts == 1
    assert a.pnl[0] == pytest.approx(5 * (1839 - 2000) - 2.0 - 2.5)
    assert a.nav[0] == pytest.approx(1000 + a.pnl[0])


def test_portfolio_short_closeout():
    bars = FLAT.copy()
    bars[2] = [2100, 2160, 2099, 2150]
    a = _acct(-1, bars, 1990.0)
    assert a.closeouts == 1
    assert a.pnl[0] == pytest.approx(-5 * (2161 - 2000) - 2.0 - 2.5 * 0 - 0.5 * 5 + 0.0, abs=1e-9)


def test_portfolio_nav_floor_and_dead_account_stops_trading():
    bars = FLAT.copy()
    bars[1] = [1800, 1801, 1700, 1750]                    # loss > NAV
    a = portfolio.run(2, np.array([0, 1]), np.array([1, 1]), np.array([10.0, 10.0]), np.array([2000.0, 2000.0]),
                      np.array([0, 0]), np.array([3, 3]), np.array([2010.0, 2010.0]), np.array([np.nan, np.nan]),
                      bars, 0.5, 1.0)
    assert a.nav[0] == 0.0 and a.nav[1] == 0.0
    assert a.units[0] == 5 and a.units[1] == 0


def test_portfolio_stop_fill_and_drawdown():
    bars = FLAT.copy()
    bars[1] = [1995, 1996, 1980, 1985]
    a = _acct(1, bars, 2010.0, stop=1990.0)
    assert a.closeouts == 0
    assert a.pnl[0] == pytest.approx(5 * ((min(1995, 1990) - 1.0) - 2000) - 2.0 - 2.5)
    assert portfolio.max_drawdown(np.array([1100.0, 880.0, 990.0]), 1000.0) == pytest.approx(0.2)


def test_package_boundaries_no_forbidden_imports_no_orders():
    """research/index_close imports nothing from agent/, services/, execution/; no order or key strings."""
    import ast
    from pathlib import Path

    pkg = Path(__file__).resolve().parents[1] / "research" / "index_close"
    forbidden = ("agent", "services", "execution", "ib_insync", "integrations")
    for f in pkg.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for n in names:
                assert n.split(".")[0] not in forbidden, f"{f.name} imports {n}"
        text = f.read_text(encoding="utf-8").lower()
        for s in ("placeorder", "api_key", "apikey", "secret"):
            assert s not in text, f"{f.name} contains {s!r}"
