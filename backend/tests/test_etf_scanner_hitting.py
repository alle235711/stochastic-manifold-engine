"""First passage of the +0.5 % take-profit (etf_scanner.hitting) and the Step 2 study on synthetic panels.
No network; no registry outside tmp_path."""

import json

import numpy as np
import pandas as pd
import pytest

from etf_scanner import hitting as HT
from etf_scanner import study_hitting_time as SH
from etf_scanner import study_rules as R
from research import registry


def _bars(rows):
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], dtype=float)


# ── first passage ─────────────────────────────────────────────────────────
def test_touch_fill_at_target_and_conservative_mae():
    b = _bars([[100.0, 100.3, 98.0, 99.0],       # j=1: adverse, no touch
               [99.0, 100.2, 97.5, 100.0],       # j=2: worst low 97.5, no touch (target 100.5)
               [100.0, 100.6, 99.0, 100.4]])     # j=3: touch -> fill at 100.5
    p = HT.first_passage_path(100.0, 0.005, b, h_max=20)
    assert p.status == "filled" and p.days == 3 and not p.gap
    assert p.fill_price == pytest.approx(100.5) and p.ret_fill == pytest.approx(0.005)
    assert p.mae == pytest.approx(-0.025) and p.mae_prior == pytest.approx(-0.025)


def test_gap_up_fills_at_the_open_and_ignores_that_days_low():
    b = _bars([[99.5, 100.2, 99.0, 100.0],
               [101.2, 101.5, 98.0, 101.0]])     # opens above the target: fill at 101.2 before the low 98
    p = HT.first_passage_path(100.0, 0.005, b, h_max=20)
    assert p.status == "filled" and p.days == 2 and p.gap
    assert p.fill_price == pytest.approx(101.2) and p.ret_fill == pytest.approx(0.012)
    assert p.mae == pytest.approx(-0.01)          # only the bar before the fill session


def test_gap_on_the_first_bar_has_zero_mae():
    p = HT.first_passage_path(100.0, 0.005, _bars([[100.9, 101.0, 100.7, 100.8]]), h_max=20)
    assert p.gap and p.days == 1 and p.mae == 0.0 and p.ret_fill == pytest.approx(0.009)


def test_touch_fill_counts_the_fill_session_low_but_mae_prior_does_not():
    b = _bars([[100.1, 100.4, 99.9, 100.2],
               [100.2, 100.8, 97.0, 100.6]])     # touch; its low (97) may have come first
    p = HT.first_passage_path(100.0, 0.005, b, h_max=20)
    assert p.mae == pytest.approx(-0.03) and p.mae_prior == pytest.approx(-0.001)


def test_invalid_open_is_not_a_gap():
    b = _bars([[102.0, 100.6, 99.5, 100.0]])      # open above the high: not a price
    p = HT.first_passage_path(100.0, 0.005, b, h_max=20)
    assert p.status == "filled" and not p.gap and p.fill_price == pytest.approx(100.5)


def test_not_filled_by_h_max_is_marked_to_market():
    rows = [[100 - j * 0.2, 100.2 - j * 0.2, 99.5 - j * 0.2, 99.8 - j * 0.2] for j in range(5)]
    p = HT.first_passage_path(100.0, 0.005, _bars(rows), h_max=5)
    assert p.status == HT.STATUS_OPEN and p.days is None
    assert p.mtm_h == pytest.approx(99.0 / 100.0 - 1) and p.mae == pytest.approx(98.7 / 100 - 1)


def test_fewer_bars_than_h_max_is_still_running():
    p = HT.first_passage_path(100.0, 0.005, _bars([[100, 100.2, 99.8, 100]]), h_max=20)
    assert p.status == "open" and p.bars_seen == 1


def test_invalid_bar_before_the_fill_censors_the_path():
    b = _bars([[100, 100.2, 99.6, 100], [np.nan] * 4, [100, 101, 99.9, 100.8]])
    p = HT.first_passage_path(100.0, 0.005, b, h_max=20)
    assert p.status == HT.STATUS_CENSORED and p.censor_at == 2 and p.ret_fill is None


def test_invalid_bar_after_the_fill_does_not_matter():
    b = _bars([[100, 100.7, 99.6, 100.6], [np.nan] * 4])
    assert HT.first_passage_path(100.0, 0.005, b, h_max=20).status == "filled"


def test_dividends_are_added_to_the_return():
    b = _bars([[99.2, 99.6, 99.0, 99.4], [99.4, 100.6, 99.3, 100.5]])
    b["dividend"] = [0.8, 0.0]                    # ex-date on t0+1: the price drops by the dividend
    p = HT.first_passage_path(100.0, 0.005, b, h_max=20)
    assert p.days == 2 and p.ret_fill == pytest.approx((100.5 + 0.8) / 100 - 1)


def test_vectorised_policy_per_horizon():
    ent = np.array([100.0, 100.0])
    op = np.array([[100.0, 100.1, 100.2], [99.0, 98.0, 97.0]])
    hi = np.array([[100.3, 100.7, 100.4], [99.5, 98.5, 97.5]])
    lo = np.array([[99.0, 99.8, 99.9], [98.5, 97.5, 96.5]])
    cl = np.array([[100.1, 100.4, 100.3], [99.0, 98.0, 97.0]])
    r = HT.first_passage(ent, 0.005, op, hi, lo, cl)
    assert list(r["status"]) == [HT.STATUS_FILLED, HT.STATUS_OPEN]
    pol = r["policy"]
    assert pol[0, 0] == pytest.approx(0.001)      # h=1: not yet filled -> close of bar 1
    assert pol[0, 1] == pytest.approx(0.005) and pol[0, 2] == pytest.approx(0.005)
    assert pol[1, 2] == pytest.approx(-0.03) and r["mtm_h"][1] == pytest.approx(-0.03)


def test_forward_matrix_pads_with_nan():
    m = HT.forward_matrix(np.arange(5.0), [0, 3], 3)
    assert m[0].tolist() == [1.0, 2.0, 3.0]
    assert m[1, 0] == 4.0 and np.isnan(m[1, 1:]).all()


# ── the study on a synthetic panel ────────────────────────────────────────
def _panel(seed=0, drop_every=120, start="2006-01-02", end="2026-07-31", venue_sessions=None):
    idx = pd.DatetimeIndex(venue_sessions if venue_sessions is not None else pd.bdate_range(start, end),
                           name="session")
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0006, 0.004, len(idx))
    drops = np.arange(400, len(idx) - 40, drop_every)
    r[drops] = -0.05                              # one sharp drop, then a mild rebound drift
    for d in drops:
        r[d + 1:d + 6] += 0.002
    c = 50 * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.001, len(idx)))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0.003, 0.002, len(idx))))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0.003, 0.002, len(idx))))
    lo[drops] = c[drops] * 0.998                   # the drop closes near its low
    raw = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": 1000.0, "dividend": 0.0,
                        "adj_close": c, "stale": False, "open_ok": True}, index=idx)
    adj = raw[["open", "high", "low", "close", "volume", "stale", "open_ok"]].copy()
    return raw, adj, drops


def test_listing_scan_and_compute_on_a_synthetic_panel():
    from etf_scanner import venues as V
    v = V.VENUES["XETRA"]
    sess = V.sessions(v, "2006-01-02", "2026-07-31")
    raw, adj, drops = _panel(venue_sessions=sess)
    defs = SH.listing_scan(raw, adj, v)
    ev = np.flatnonzero(defs["k3"]["event"])
    assert len(ev) > 10 and set(ev) <= set(drops)          # only the planted drops (smooth trend otherwise)
    assert not (defs["k3"]["base"] & defs["k3"]["event"]).any()
    funds = pd.DataFrame([{"ticker": "AAA.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "currency": "EUR",
                           "ucits": True, "distribution": "ACC", "asset_class": "equity", "sector": "broad",
                           "leveraged_or_inverse": False, "role": "tradable", "primary_listing": True,
                           "index_key": "X", "name": "x"}])
    res = SH.compute({"AAA.DE": raw}, {"AAA.DE": adj}, funds, bs={"B": 200, "seed": 1, "ci": 0.9})
    cell = res["cells"]["UCITS|k3|0.005"]
    assert cell["n_events"] == len(ev) and cell["n_eval"] > 0
    assert set(cell["hit"]) == {"1", "3", "5", "10", "20"}
    shares = [cell["hit"][h]["share"] for h in ("1", "3", "5", "10", "20")]
    assert shares == sorted(shares) and shares[-1] > 0.5
    assert cell["mae"]["median"] <= 0 and cell["policy"]["20"]["mean"] is not None
    assert "UCITS|k3_no_trend|0.005" in res["cells"] and "UCITS|k2|0.01" in res["cells"]
    sel = SH.selection(res["cells"])
    assert sel["primary"] == "UCITS|k3|0.005"
    tables = SH.render_tables({"K_trials": len(res["cells"]), "last_signal": "x", "last_exit": "y",
                               "cells": res["cells"], "selection": sel}, {"summary": {}})
    assert "Hit share" in tables and "UCITS | k3 | 0.50" in tables


def test_degenerate_bars_censor_paths_in_the_study():
    from etf_scanner import bars as B
    from etf_scanner import venues as V
    v = V.VENUES["XETRA"]
    raw, adj, drops = _panel(venue_sessions=V.sessions(v, "2006-01-02", "2026-07-31"))
    d0 = drops[3]
    raw.iloc[d0 + 1, :4] = raw["close"].iloc[d0]             # flat bar right after an event
    g, _ = B.apply_quality_guard(raw)
    r = SH.passages(g, np.array([d0]), 0.005)
    assert r["status"][0] == HT.STATUS_CENSORED


def test_prereg_and_hash_check_in_tmp(tmp_path, monkeypatch):
    reg = tmp_path / "registry.jsonl"
    e = SH.write_prereg(reg)
    assert e["study"] == "etf_hitting_time.prereg" and e["label"] == "exploratory"
    assert json.loads((tmp_path / "PREREG.json").read_text())["entry_hash"] == e["entry_hash"]
    assert e["config"]["prereg"]["primary"]["delta"] == 0.005
    SH.check_hashes(reg)
    with pytest.raises(SystemExit):
        SH.write_prereg(reg)
    changed = dict(SH.code_hashes(), **{"etf_scanner/hitting.py": "0" * 64})
    monkeypatch.setattr(SH, "code_hashes", lambda: changed)
    with pytest.raises(SystemExit):
        SH.check_hashes(reg)
    SH.write_amendment("test", reg)
    SH.check_hashes(reg)
    assert registry.verify(reg) == 2


def test_load_panels_refuses_a_wrong_sha(tmp_path):
    for fn in R.HT_DATASET["files"]:
        (tmp_path / fn).write_bytes(b"not the frozen panel")
    with pytest.raises(SystemExit):
        SH.load_panels(tmp_path)


def test_run_is_one_shot(tmp_path, monkeypatch):
    reg = tmp_path / "registry.jsonl"
    SH.write_prereg(reg)
    registry.append_trial("etf_hitting_time.calibration", label="exploratory", metrics={}, path=reg)
    with pytest.raises(SystemExit):
        SH.run(reg, root=tmp_path, results=tmp_path / "res")


def test_run_end_to_end_on_a_synthetic_panel(tmp_path, monkeypatch):
    """The whole `run` path (sha256 check, guard, compute, results, registry line 2) on a one-listing synthetic
    panel; only the expected panel hashes and the bootstrap size are replaced, in memory, for the test."""
    import hashlib

    from etf_scanner import study_daily as SD
    from etf_scanner import universe as U
    from etf_scanner import venues as V
    v = V.VENUES["XETRA"]
    raw, adj, drops = _panel(venue_sessions=V.sessions(v, "2007-01-02", "2026-07-31"))
    root = tmp_path / "panels"
    root.mkdir()
    SD.frames_to_long({"EUNL.DE": raw}).to_csv(root / "daily_raw.csv.gz", index=False)
    SD.frames_to_long({"EUNL.DE": adj}).to_csv(root / "daily_adjusted.csv.gz", index=False)
    cat = U.load_catalogue()
    cat[cat["ticker"] == "EUNL.DE"].to_csv(root / "universe.csv", index=False)
    files = {fn: hashlib.sha256((root / fn).read_bytes()).hexdigest() for fn in R.HT_DATASET["files"]}
    monkeypatch.setitem(R.HT_DATASET, "files", files)
    monkeypatch.setitem(R.HT_STATS["bootstrap"], "B", 200)
    reg = tmp_path / "reg" / "registry.jsonl"
    reg.parent.mkdir()
    SH.write_prereg(reg)
    out = SH.run(reg, root=root, results=tmp_path / "results")
    assert out["last_exit"] == "2026-07-31" and out["selection"]["primary"] == "UCITS|k3|0.005"
    cell = out["cells"]["UCITS|k3|0.005"]
    assert cell["n_events"] > 10 and cell["hit"]["20"]["share"] is not None
    assert {p.name for p in (tmp_path / "results").iterdir()} == {"hitting_time.json", "quality.json", "events.csv",
                                                                  "tables.md"}
    lines = registry.read_trials(reg)
    assert [e["study"] for e in lines] == ["etf_hitting_time.prereg", "etf_hitting_time.calibration"]
    assert registry.verify(reg) == 2
    ev = pd.read_csv(tmp_path / "results" / "events.csv")
    assert ev["session"].max() <= "2026-07-02" and ev["fill_session"].dropna().max() <= "2026-07-31"
    with pytest.raises(SystemExit):
        SH.run(reg, root=root, results=tmp_path / "results")          # one shot
