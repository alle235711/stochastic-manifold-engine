"""In-sample exploratory map of the peak-recovery levels (etf_scanner.explore_rebound_drivers) on synthetic panels:
pure helpers, the grid shape and its invariants, the plan line and the one-shot run. No network; tmp registry."""

import hashlib

import numpy as np
import pandas as pd
import pytest

from etf_scanner import explore_rebound_drivers as EX
from etf_scanner import hitting as HT
from etf_scanner import study_daily as SD
from etf_scanner import study_rules as R
from etf_scanner import universe as U
from etf_scanner import venues as V
from research import registry


def _panel(venue, seed=0, drop_every=90, start="2006-01-02", end="2026-07-31"):
    idx = pd.DatetimeIndex(V.sessions(V.VENUES[venue], start, end), name="session")
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0004, 0.006, len(idx))
    drops = np.arange(400, len(idx) - 60, drop_every)
    r[drops] = -0.05
    for d in drops:
        r[d + 1:d + 8] += 0.004 * rng.choice([-1, 1])           # half the drops recover, half do not
    c = 50 * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.001, len(idx)))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0.004, 0.002, len(idx))))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0.004, 0.002, len(idx))))
    lo[drops] = c[drops] * 0.998
    raw = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": 1000.0, "dividend": 0.0,
                        "adj_close": c, "stale": False, "open_ok": True}, index=idx)
    adj = raw[["open", "high", "low", "close", "volume", "stale", "open_ok"]].copy()
    return raw, adj


def _funds():
    cat = U.load_catalogue()
    return cat[cat["ticker"].isin(["EUNL.DE", "IWM"])].reset_index(drop=True)


def test_sequential_one_position_at_a_time():
    pos = np.array([10, 11, 12, 20, 21, 40])
    hold = np.array([5, 1, 1, 1, 30, 2])
    assert EX.sequential(pos, hold).tolist() == [0, 3, 5]          # 10 -> exit 15; 20 -> exit 21; 40
    assert EX.sequential(np.array([], dtype=int), np.array([], dtype=int)).tolist() == []


def test_sma_regime_is_measured_at_t0_minus_k():
    c = pd.Series(np.r_[np.full(200, 100.0), 101.0, 99.0, 98.0])
    s = EX.sma_regime(c, k=2, window=200)
    assert np.isnan(s[200]) and s[202] == 1.0                      # t0 = 202 looks at 200 (101 > mean)
    assert np.isnan(EX.sma_regime(c.iloc[:150], k=2)[-1])


def test_grid_size_and_base():
    assert EX.n_rows() == 2 * 3 * 2 * 4 * 2 * 6 * 3
    b = EX.GRID["base"]
    assert (b["k"], b["sl_pct"], b["tp_gap"], b["h"]) == (3, 0.01, 0.005, 20) and EX.GRID["no_pass_fail"]


def test_compute_on_a_synthetic_panel():
    raw, adj = {}, {}
    raw["EUNL.DE"], adj["EUNL.DE"] = _panel("XETRA", seed=1)
    raw["IWM"], adj["IWM"] = _panel("NYSE", seed=2)
    res = EX.compute(raw, adj, _funds())
    g = res["grid"]
    assert len(g) == EX.n_rows() and g["base"].sum() == 2
    ok = g[g["n_trades"] > 0]
    mkt = g["filter"].isin(["systemic", "idiosyncratic"])           # fewer than 5 broad listings: undefined
    assert (g.loc[mkt, "n_trades"] == 0).all() and (g.loc[~mkt, "n_trades"] > 0).all()
    s = ok["pct_tp"] + ok["pct_sl"] + ok["pct_expired"]
    assert np.allclose(s.dropna(), 1.0)
    assert (ok["mean_gross_opt"] >= ok["mean_gross"] - 1e-12).all()          # optimistic never worse
    assert (ok["pct_tp_opt"] >= ok["pct_tp"] - 1e-12).all()
    assert np.allclose(ok["mean_net_10"], ok["mean_gross"] - 0.001)
    close = ok[ok["stop_mode"] == "close"]
    assert (close["pct_ambiguous"] == 0).all()                             # no ambiguity on a close stop
    assert set(g["filter"]) == set(EX.GRID["filters"]) and set(g["population"]) == {"UCITS", "US"}
    bt = res["base_trades"]
    assert len(bt) and (bt["h"] == 20).all() and (bt["tp"] > bt["entry"]).all() and (bt["sl"] < bt["entry"]).all()
    assert bt["tp"].to_numpy() == pytest.approx(bt["peak"].to_numpy() * 0.995)
    assert pd.Timestamp(bt["session"].max()) <= EX.last_t0(V.VENUES["XETRA"], 40) or \
        pd.Timestamp(bt["session"].max()) <= EX.last_t0(V.VENUES["NYSE"], 40)
    ent = pd.to_datetime(bt.sort_values(["ticker", "session"])["session"])
    assert ent.is_unique                                                   # sequential: one position per listing
    assert set(res["drift"]["h"]) == {10, 20, 40} and res["last_session"] <= "2026-06-03"
    assert set(res["per_year"]["population"]) <= {"UCITS", "US"}


def test_listing_trades_respect_the_holdout_window():
    raw, adj = _panel("XETRA", seed=3)
    L = EX.Listing("EUNL.DE", "UCITS", raw, adj, V.VENUES["XETRA"], 3, 40, None)
    last = EX.last_t0(V.VENUES["XETRA"], 40)
    assert (L.cand["session"] <= last).all()
    assert V.offset_session(V.VENUES["XETRA"], last, 40) <= pd.Timestamp("2026-07-31")
    tr = L.trades(20, "intrabar", 0.01, 0.005, ["all", "systemic"])
    assert "all" in tr and "systemic" not in tr                           # no market reference: systemic unknown
    assert set(tr["all"]["status"]) <= {HT.DB_TP, HT.DB_SL, HT.DB_EXPIRED, HT.DB_CENSORED}


def test_plan_then_run_once(tmp_path, monkeypatch):
    raw, adj = {}, {}
    raw["EUNL.DE"], adj["EUNL.DE"] = _panel("XETRA", seed=1)
    raw["IWM"], adj["IWM"] = _panel("NYSE", seed=2)
    root = tmp_path / "panels"
    root.mkdir()
    SD.frames_to_long(raw).to_csv(root / "daily_raw.csv.gz", index=False)
    SD.frames_to_long(adj).to_csv(root / "daily_adjusted.csv.gz", index=False)
    _funds().to_csv(root / "universe.csv", index=False)
    files = {fn: hashlib.sha256((root / fn).read_bytes()).hexdigest() for fn in R.HT_DATASET["files"]}
    monkeypatch.setitem(R.HT_DATASET, "files", files)
    monkeypatch.setitem(EX.GRID["bootstrap"], "B", 200)
    reg = tmp_path / "reg" / "registry.jsonl"
    with pytest.raises(SystemExit):
        EX.run(reg, root=root, results=tmp_path / "res")                  # no plan line
    e = EX.write_plan(reg)
    assert e["study"] == "etf_peak_recovery.plan" and e["config"]["K_rows"] == EX.n_rows()
    assert e["metrics"]["panels_read"] is False
    with pytest.raises(SystemExit):
        EX.write_plan(reg)
    out = EX.run(reg, root=root, results=tmp_path / "res")
    assert out["K_rows"] == EX.n_rows() and out["last_exit"] <= "2026-07-31"
    assert {p.name for p in (tmp_path / "res").iterdir()} == {"grid.csv", "per_year.csv", "trades_base.csv",
                                                              "summary.json"}
    assert [x["study"] for x in registry.read_trials(reg)] == ["etf_peak_recovery.plan", "etf_peak_recovery.map"]
    assert registry.verify(reg) == 2
    with pytest.raises(SystemExit):
        EX.run(reg, root=root, results=tmp_path / "res")                  # one shot


def test_run_refuses_changed_code(tmp_path, monkeypatch):
    reg = tmp_path / "registry.jsonl"
    EX.write_plan(reg)
    monkeypatch.setattr(EX, "code_hashes", lambda: {f: "0" * 64 for f in EX.HASHED})
    with pytest.raises(SystemExit):
        EX.check_plan(reg)


def test_market_drawdown_needs_five_broad_listings():
    raw = {f"B{i}": _panel("XETRA", seed=10 + i, start="2020-01-02", end="2021-12-31")[0] for i in range(5)}
    m = EX.market_drawdown(raw, list(raw), 3)
    assert m.notna().sum() > 400 and np.isfinite(m.dropna()).all()
    assert EX.market_drawdown(raw, list(raw)[:4], 3).notna().sum() == 0
