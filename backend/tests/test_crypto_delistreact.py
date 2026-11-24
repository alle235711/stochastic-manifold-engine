"""crypto.delistreact: events from titles, short capture, no look-ahead, side of prints, holdout sentinel, day statistic,
gates, one-shot C1, frozen code, Kraken rule, portfolio accounting, boundaries. No network."""
import ast
import importlib.util
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from crypto import bulk, holdout
from crypto.delistreact import capture as cap
from crypto.delistreact import data as io_
from crypto.delistreact import events as evm
from crypto.delistreact import portfolio, rules, stats, study
from research import registry

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
PKG = BACKEND / "crypto" / "delistreact"
T0 = 1_700_000_000_250          # s0 = 1_700_000_000_000
S0 = T0 // 1000 * 1000


def _bars(secs, hi, lo):
    t = np.array([S0 + 1000 * s for s in secs], dtype=np.int64)
    return t, np.array(hi, float), np.array(lo, float)


# ── events ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _doc_module():
    pytest.importorskip("httpx")
    p = REPO / "docs" / "research" / "direction_3" / "announcements.py"
    spec = importlib.util.spec_from_file_location("d3_announcements", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_title_parsers_are_verbatim_copies_on_the_whole_catalog():
    an = _doc_module()
    cat = pd.read_csv(REPO / rules.CATALOG_FILE)
    for t in cat["title"].astype(str):
        assert evm.classify_delisting(t) == an.classify_delisting(t)
        assert evm.tickers_delisting(t) == an.tickers_delisting(t)


def test_catalog_and_event_files_match_the_pins():
    assert study.sha256_file(REPO / rules.CATALOG_FILE) == rules.CATALOG_SHA256
    pre = [t for t in registry.read_trials(study.REGISTRY) if t["study"] == "delist.prereg"]
    assert len(pre) == 1
    assert study.sha256_file(REPO / rules.EVENTS_FILE) == pre[0]["config"]["events_sha256"]
    assert study.sha256_file(REPO / rules.E0_EVENTS_FILE) == rules.E0_EVENTS_SHA256


def test_confirmation_candidates_are_first_per_ticker_and_in_window():
    cat = pd.read_csv(REPO / rules.CATALOG_FILE)
    c = evm.confirmation_candidates(cat)
    assert len(c) == 42 and c["day"].nunique() == 12
    assert (c["t0"] >= rules.CONFIRM_START_MS).all() and (c["t0"] < rules.CONFIRM_END_MS).all()
    allrows = evm.delist_rows(cat)
    first_t0 = allrows.groupby("ticker")["t0"].min()
    assert all(first_t0[tk] == t for tk, t in zip(c["ticker"], c["t0"]))


def test_first_announcement_rule_drops_a_repeat():
    cat = pd.DataFrame({"id": [1, 2], "release_ms": [rules.CONFIRM_START_MS + 10, rules.CONFIRM_START_MS + 99],
                        "title": ["Binance Will Delist AAA and BBB on 2022-03-08", "Binance Will Delist AAA on 2022-04-01"]})
    d = evm.delist_rows(cat)
    assert d["first"].tolist() == [True, True, False]
    c = evm.confirmation_candidates(cat)
    assert sorted(c["ticker"]) == ["AAA", "BBB"] and (c["t0"] == rules.CONFIRM_START_MS + 10).all()


def test_choose_pair_follows_the_quote_chain():
    assert evm.choose_pair("X", {"USDT": True, "BUSD": True, "BTC": True}) == ("XUSDT", "USDT")
    assert evm.choose_pair("X", {"USDT": False, "BUSD": True, "BTC": True}) == ("XBUSD", "BUSD")
    assert evm.choose_pair("X", {"USDT": False, "BUSD": False, "BTC": True}) == ("XBTC", "BTC")
    assert evm.choose_pair("X", {}) == (None, None)


def test_event_table_contents():
    e = pd.read_csv(REPO / rules.EVENTS_FILE)
    assert len(e) == 42 and (e["status"] == "pair").sum() == 40
    assert set(e.loc[e["status"] == "no_pair", "ticker"]) == {"NCASH", "SPARTA"}
    assert e.loc[e["status"] == "pair", "one_s_file"].astype(bool).all()


# ── capture ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_short_sells_at_entry_low_and_buys_back_at_exit_high():
    t, hi, lo = _bars([0, 30, 300], [1.00, 0.95, 0.80], [0.99, 0.90, 0.70])
    g, st = cap.short_bar(t, hi, lo, T0, 30, 300)
    assert st == "ok" and g == pytest.approx(np.log(0.90 / 0.80))


def test_slots_are_half_open_and_no_bar_before_d_is_used():
    t, hi, lo = _bars([35, 300], [1.0, 1.0], [1.0, 1.0])                 # entry at s0+35: outside [30, 35)
    assert cap.short_bar(t, hi, lo, T0, 30, 300)[1] == "no_entry"
    t, hi, lo = _bars([34, 305], [1.0, 1.0], [1.0, 1.0])                 # exit at 305: outside [300, 305)
    assert cap.short_bar(t, hi, lo, T0, 30, 300)[1] == "no_exit"
    t, hi, lo = _bars([29, 31, 300], [9.0, 1.0, 2.0], [0.1, 1.0, 1.0])  # the bar at 29 s is never the entry
    assert cap.short_bar(t, hi, lo, T0, 30, 300)[0] == pytest.approx(np.log(1.0 / 2.0))


def test_truncation_invariance_no_look_ahead():
    rng = np.random.default_rng(3)
    secs = np.arange(-100, 3700)
    hi = 1 + rng.random(secs.size)
    lo = hi - 0.05
    t, hi, lo = _bars(secs, hi, lo)
    from crypto.annreact.capture import first_bar
    ix = first_bar(t, S0, 300)
    g = cap.short_bar(t, hi, lo, T0, 30, 300)
    hi2, lo2 = hi.copy(), lo.copy()
    hi2[ix + 1:], lo2[ix + 1:] = 99.0, 98.0                              # change everything after the exit bar
    assert cap.short_bar(t, hi2, lo2, T0, 30, 300) == g
    assert cap.short_bar(t[: ix + 1], hi[: ix + 1], lo[: ix + 1], T0, 30, 300) == g
    w = cap.short_worst_window(t, hi, lo, T0)
    m = t < S0 + 360_000
    assert cap.short_worst_window(t[m], hi[m], lo[m], T0) == w


def test_bar_rule_is_at_least_as_pessimistic_as_right_side_prints():
    rng = np.random.default_rng(5)
    from crypto.annreact.capture import bars_from_trades
    for _ in range(50):
        ts = np.sort(rng.integers(S0, S0 + 400_000, 3000))
        px = np.exp(np.cumsum(rng.normal(0, 0.002, ts.size)))
        side = rng.choice([-1, 1], ts.size)                             # taker side
        t, hi, lo, _ = bars_from_trades(ts, px)
        g, st = cap.short_bar(t, hi, lo, T0, 30, 300)
        if st != "ok":
            continue
        from crypto.annreact.capture import first_bar
        ib, ix = first_bar(t, S0, 30), first_bar(t, S0, 300)
        sec = ts // 1000 * 1000
        sells = px[(sec == t[ib]) & (side == -1)]
        buys = px[(sec == t[ix]) & (side == 1)]
        if sells.size and buys.size:
            assert g <= np.log(sells.min() / buys.max()) + 1e-15


def test_worst_window_is_never_better_than_the_primary_cell():
    rng = np.random.default_rng(7)
    secs = np.arange(0, 400)
    hi = 1 + rng.random(secs.size)
    lo = hi - 0.1
    t, hi, lo = _bars(secs, hi, lo)
    assert cap.short_worst_window(t, hi, lo, T0)[0] <= cap.short_bar(t, hi, lo, T0, 30, 300)[0]


# ── holdout ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _kline_zip(open_times_ms):
    rows = "\n".join(f"{t},1,1,1,1,1,{t + 999},1,1,1,1,0" for t in open_times_ms)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as zf:
        zf.writestr("x.csv", rows + "\n")
    return b.getvalue()


def test_sentinel_row_in_the_holdout_raises_in_the_parser():
    ok = bulk.parse_klines_zip(_kline_zip([1_700_000_000_000]), check_holdout=True)
    assert len(ok) == 1
    with pytest.raises(holdout.HoldoutViolation):
        bulk.parse_klines_zip(_kline_zip([1_700_000_000_000, holdout.holdout_start_ms()]), check_holdout=True)


def test_no_file_of_the_holdout_is_ever_requested():
    late = holdout.holdout_start_ms() - 60_000                          # window would reach 2026-08-01
    with pytest.raises(holdout.HoldoutViolation):
        io_.event_days(late)
    assert io_.event_days(T0) == ["2023-11-14"]


def test_window_is_cut_by_the_label_of_the_second():
    # the window is compared with t0 (ms), as in annreact after its amendment 1: the label of the second that contains
    # t0 - 180 s is below t0 - 180 s and is dropped; the last kept label is the one below t0 + 3700 s
    lab = np.array([T0 - 180_000, T0 - 179_000, T0 + 3_699_000, T0 + 3_700_000, T0 + 3_701_000],
                   dtype=np.int64) // 1000 * 1000
    m = io_.cut_window(lab, T0)
    assert m.tolist() == [False, True, True, True, False]


# ── statistics and gates ────────────────────────────────────────────────────────────────────────────────────────────
def test_day_statistic_is_the_mean_of_daily_means():
    v = np.array([0.10, 0.30, -0.20, np.nan])
    d = np.array([1, 1, 2, 3])
    days, dm, n = stats.daily_means(v, d)
    assert days.tolist() == [1, 2] and dm.tolist() == pytest.approx([0.20, -0.20]) and n.tolist() == [2, 1]
    s = stats.day_summary(v, d)
    assert s["mean"] == pytest.approx(0.0) and s["days"] == 2 and s["events"] == 3


def test_day_bootstrap_matches_a_hand_rolled_reference():
    rng = np.random.default_rng(0)
    dm = rng.normal(0.02, 0.05, 12)
    r = np.random.default_rng(20261119)
    pick = r.integers(0, 12, size=(2000, 12))
    ref = dm[pick].mean(1)
    s = stats.day_summary(dm, np.arange(12))
    assert s["lower95"] == pytest.approx(float(np.quantile(ref, 0.05)), abs=1e-15)
    assert s["se"] == pytest.approx(float(ref.std(ddof=1)), abs=1e-15)
    assert s["mde"] == pytest.approx(2.486 * float(ref.std(ddof=1)))


def _gate_inputs(day_means, years):
    v = np.array(day_means, float)
    return v, np.arange(v.size), np.array(years)


def test_gate_cdl_conditions():
    v, d, y = _gate_inputs([0.05] * 6 + [0.04] * 6, [2022] * 6 + [2023] * 6)
    v = v + np.linspace(-0.01, 0.01, 12)
    g = stats.gate_cdl(v, d, y)
    assert g["passed"] and g["label"] == "confirmed"
    v2 = v.copy()
    v2[6:] = -0.01                                                      # 2023 negative
    g2 = stats.gate_cdl(v2, d, y)
    assert not g2["conditions"]["each_year_positive"] and not g2["passed"]
    g3 = stats.gate_cdl(v[:6], d[:6], y[:6])                            # no 2023 day -> fails
    assert not g3["conditions"]["each_year_positive"]
    v4 = np.array([0.5, 0.4] + [-0.01] * 10)                            # two huge days carry everything
    g4 = stats.gate_cdl(v4, np.arange(12), y)
    assert not g4["conditions"]["positive_without_2_best_days"]


def test_gate_g1_conditions():
    net = np.array([0.02, 0.03, 0.01, 0.025])
    spot = np.array([0.03, 0.04, 0.02, 0.03])
    g = stats.gate_g1(net, spot, np.arange(4))
    assert g["conditions"]["net_mean_gt_0.5pct"] and g["conditions"]["net_ge_half_spot"]
    g2 = stats.gate_g1(net * 0.2, spot, np.arange(4))
    assert not g2["passed"]


# ── Kraken rule ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_kraken_short_uses_right_side_prints_and_excludes_assignments():
    t0 = 1_720_000_000_123
    ts = np.array([t0 + 29_000, t0 + 40_000, t0 + 50_000, t0 + 60_000, t0 + 301_000, t0 + 320_000, t0 + 330_000,
                   t0 + 361_000])
    px = np.array([0.50, 1.00, 0.90, 0.80, 0.70, 0.75, 0.95, 2.00])
    side = np.array([-1, -1, 1, -1, 1, 1, -1, 1])
    mt = np.array(["Limit", "Limit", "Limit", "Assignment", "Limit", "Unwind", "Limit", "Limit"], dtype=object)
    k = cap.kraken_short(ts, px, side, mt, t0)
    assert k["status"] == "ok" and k["sell"] == 1.00 and k["buy"] == 0.70 and k["exit_rule"] == "buy_window"


def test_kraken_exit_fallbacks():
    t0 = 1_720_000_000_000
    ts = np.array([t0 + 31_000, t0 + 400_000, t0 + 500_000])
    k = cap.kraken_short(ts, np.array([1.0, 0.8, 0.9]), np.array([-1, 1, 1]), np.array(["Limit"] * 3, dtype=object), t0)
    assert k["exit_rule"] == "buy_fallback" and k["buy"] == 0.9
    k2 = cap.kraken_short(ts, np.array([1.0, 0.8, 0.9]), np.array([-1, -1, -1]), np.array(["Limit"] * 3, dtype=object), t0)
    assert k2["exit_rule"] == "any_fallback" and k2["buy"] == 0.9
    k3 = cap.kraken_short(ts[:1], np.array([1.0]), np.array([-1]), np.array(["Limit"], dtype=object), t0)
    assert k3["status"] == "no_exit"
    k4 = cap.kraken_short(ts[1:], np.array([0.8, 0.9]), np.array([-1, 1]), np.array(["Limit"] * 2, dtype=object), t0)
    assert k4["status"] == "no_entry"


def test_kraken_candles_drop_placeholders():
    t0 = 1_720_000_000_000
    tm = np.array([t0 // 60_000 * 60_000 + 60_000 * i for i in range(8)])
    hi = np.array([1, 1, 1, 1, 1, 0.9, 5.0, 1.0])
    lo = np.array([0.9, 0.8, 0.85, 0.7, 0.7, 0.6, 0.1, 0.5])
    vol = np.array([1, 1, 1, 1, 1, 1, 0, 1])
    c = cap.kraken_short_candles(tm, hi, lo, vol, t0)
    # minutes open at t0-40 s + 60 s i: entry overlaps i = 1, 2; exit overlaps i = 5, 6 (6 has volume 0: dropped)
    assert c["status"] == "ok" and c["sell"] == 0.8 and c["buy"] == 0.9


def test_net_log_charges_fees_and_funding():
    n = cap.net_log(1.0, 0.9, 3600.0, fee=0.0005, funding_per_h=0.0025)
    assert n == pytest.approx(np.log(0.9995 / (0.9 * 1.0005)) - 0.0025)


# ── portfolio ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_portfolio_accounting_and_liquidation():
    r, lq = portfolio.position_return(1.0, 0.9, 1.0, 0.0, 1.0, 1, fee=0.0, funding_per_h=0.0)
    assert r == pytest.approx(0.1) and not lq
    r, lq = portfolio.position_return(1.0, 0.9, 1.5, 0.0, 1.0, 2, fee=0.0, funding_per_h=0.0)
    assert lq and r == pytest.approx(-0.5)
    ev = pd.DataFrame({"date": ["2024-01-02", "2024-01-02", "2024-01-05"], "ticker": ["B", "A", "C"],
                       "sell": [1.0, 1.0, 1.0], "buy": [0.9, 1.1, 0.8], "worst": [1.0, 1.1, 1.0], "hold_s": [0, 0, 0]})
    out = portfolio.simulate(ev, "2024-01-01", "2024-01-10", 1.0)
    fee = rules.KRAKEN_FEE_TAKER
    day1 = 0.5 * ((1 - fee) - 0.9 * (1 + fee)) + 0.5 * ((1 - fee) - 1.1 * (1 + fee))
    day2 = (1 - fee) - 0.8 * (1 + fee)
    assert out["nav_end"] == pytest.approx(1000 * (1 + day1) * (1 + day2))
    assert out["calendar_days"] == 10 and out["active_days"] == 2
    with pytest.raises(ValueError):
        portfolio.simulate(ev, "2024-01-01", "2024-01-10", 3.0)


# ── one shot and frozen code ────────────────────────────────────────────────────────────────────────────────────────
def test_confirm_refuses_without_gates_and_is_one_shot(tmp_path, monkeypatch):
    reg = tmp_path / "r.jsonl"
    monkeypatch.setattr(study, "REGISTRY", reg)
    with pytest.raises(SystemExit):
        study.cmd_confirm()                                             # nothing written
    registry.append_trial("delist.C1.start", label="confirmatory", metrics={}, path=reg)
    with pytest.raises(SystemExit, match="one-shot"):
        study.cmd_confirm()


def test_confirm_refuses_if_the_code_changed_after_the_audit(tmp_path, monkeypatch):
    reg = tmp_path / "r.jsonl"
    monkeypatch.setattr(study, "REGISTRY", reg)
    registry.append_trial("delist.prereg", label="exploratory", metrics={}, config={"events_sha256": "x"}, path=reg)
    registry.append_trial("delist.E0", label="exploratory", metrics={"passed": True}, path=reg)
    registry.append_trial("delist.audit", label="exploratory", metrics={}, config={"code_sha256": {"a.py": "0"}}, path=reg)
    with pytest.raises(SystemExit, match="differs"):
        study.cmd_confirm()


def test_fetch_confirm_refuses_before_e0_passed(tmp_path, monkeypatch):
    reg = tmp_path / "r.jsonl"
    monkeypatch.setattr(study, "REGISTRY", reg)
    registry.append_trial("delist.prereg", label="exploratory", metrics={}, config={"events_sha256": "x"}, path=reg)
    with pytest.raises(SystemExit, match="E0"):
        study.cmd_fetch("confirm")


def test_g1_refuses_unless_c1_passed(tmp_path, monkeypatch):
    reg = tmp_path / "r.jsonl"
    monkeypatch.setattr(study, "REGISTRY", reg)
    with pytest.raises(SystemExit, match="C-DL"):
        study.cmd_g1_fetch()
    registry.append_trial("delist.C1", label="confirmatory", metrics={"gate": {"passed": False}}, path=reg)
    with pytest.raises(SystemExit, match="C-DL"):
        study.cmd_g1()


# ── boundaries ──────────────────────────────────────────────────────────────────────────────────────────────────────
ALLOWED_TOP = {"crypto", "research", "numpy", "pandas", "scipy", "httpx", "__future__", "json", "hashlib", "sys",
               "concurrent", "pathlib", "math", "re", "datetime"}
ALLOWED_CRYPTO = ("crypto.delistreact", "crypto.annreact", "crypto.bulk", "crypto.holdout", "crypto.forcedflow.kraken",
                  "crypto.forcedflow.parsers_kraken", "crypto.forcedflow.stats", "crypto")


def test_imports_stay_inside_the_allowed_set():
    bad = []
    for f in PKG.glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module + "." + a.name for a in node.names]
            for n in names:
                top = n.split(".")[0]
                if top not in ALLOWED_TOP:
                    bad.append(f"{f.name}: {n}")
                if top == "crypto" and not any(n == a or n.startswith(a + ".") for a in ALLOWED_CRYPTO):
                    bad.append(f"{f.name}: {n}")
                if n.startswith("research.") and not n.startswith("research.registry"):
                    bad.append(f"{f.name}: {n}")
    assert not bad, bad


def test_pure_modules_do_no_io():
    for name in ("rules.py", "events.py", "capture.py", "stats.py", "portfolio.py"):
        src = (PKG / name).read_text()
        assert "httpx" not in src and "open(" not in src and "read_text" not in src and "to_parquet" not in src, name


def test_results_json_has_no_nan(tmp_path, monkeypatch):
    monkeypatch.setattr(study, "RESULTS", tmp_path)
    p = study.write_json("x.json", {"a": np.int64(1), "b": np.float64(0.5)})
    assert json.loads(p.read_text()) == {"a": 1, "b": 0.5}


# ── amendment 1 (audit) ─────────────────────────────────────────────────────────────────────────────────────────────
def test_precheck_refuses_incomplete_data_without_writing(tmp_path):
    ev = pd.DataFrame({"key": ["DL_A_1", "DL_B_1"], "ticker": ["A", "B"], "t0": [T0, T0], "status": ["pair", "pair"],
                       "symbol": ["AUSDT", "BUSDT"], "quote": ["USDT", "USDT"], "year": [2023, 2023]})
    (tmp_path / "DL_A_1.json").write_text(json.dumps({"status": "ok"}))
    with pytest.raises(SystemExit, match="incomplete"):
        study.confirm_precheck(ev, tmp_path)
    (tmp_path / "DL_B_1.json").write_text(json.dumps({"status": "no_file"}))
    tab = study.confirm_precheck(ev, tmp_path)          # A has meta ok but no parquet -> no_bars, columns still exist
    assert set(study.RESULT_COLUMNS) <= set(tab.columns) and len(tab) == 2


def test_confirm_requires_e0_run_with_the_frozen_code(tmp_path, monkeypatch):
    reg = tmp_path / "r.jsonl"
    monkeypatch.setattr(study, "REGISTRY", reg)
    h = study.code_hashes()
    registry.append_trial("delist.prereg", label="exploratory", metrics={}, config={"events_sha256": "x"}, path=reg)
    registry.append_trial("delist.E0", label="exploratory", metrics={"passed": True},
                          config={"code_sha256": {"old.py": "0"}}, path=reg)
    registry.append_trial("delist.audit", label="exploratory", metrics={}, config={"code_sha256": h}, path=reg)
    with pytest.raises(SystemExit, match="E0 was not run with the frozen code"):
        study.cmd_confirm()
    assert "delist.C1.start" not in study.studies()


def test_code_hashes_cover_the_reused_modules():
    h = study.code_hashes()
    assert "dep:crypto/annreact/capture.py" in h and "dep:crypto/bulk.py" in h and "capture.py" in h


def test_no_exit_sensitivity_buys_back_at_the_worst_later_high():
    t, hi, lo = _bars([31, 299, 306, 400], [1.0, 1.0, 1.2, 1.5], [0.9, 0.9, 1.1, 1.4])
    assert cap.short_bar(t, hi, lo, T0, 30, 300)[1] == "no_exit"
    g, st = cap.short_no_exit_worst(t, hi, lo, T0, 30, 300)
    assert st == "ok_worst" and g == pytest.approx(np.log(0.9 / 1.5))
    t, hi, lo = _bars([31, 300], [1.0, 1.1], [0.9, 1.0])
    assert cap.short_no_exit_worst(t, hi, lo, T0, 30, 300) == cap.short_bar(t, hi, lo, T0, 30, 300)
