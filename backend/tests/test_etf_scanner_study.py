"""etf_scanner.study_daily: pre-registration, guards, outcomes, scan, statistics, freeze -> run (synthetic, offline)."""

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("exchange_calendars")

from crypto.holdout import HoldoutViolation  # noqa: E402
from research import holdout_guard, registry  # noqa: E402
from etf_scanner import bars as B  # noqa: E402
from etf_scanner import study_daily as SD  # noqa: E402
from etf_scanner import study_rules as R  # noqa: E402
from etf_scanner import universe as U  # noqa: E402
from etf_scanner import venues as V  # noqa: E402

DROPS = ("2007-06-15", "2012-03-14", "2020-03-12", "2026-07-30")


def synth(venue_code, seed=0, drops=DROPS, start="2007-01-02", end="2026-07-31", dividends=()):
    v = V.VENUES[venue_code]
    idx = V.sessions(v, start, end)
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0003, 0.003, len(idx))          # noise alone never drops 4 %
    for d in drops:
        r[idx.get_loc(pd.Timestamp(d))] = np.log(0.95)
    close = 50 * np.exp(np.cumsum(r))
    open_ = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, 0.001, len(idx)))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.002, len(idx))))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.002, len(idx))))
    div = pd.Series(0.0, index=idx)
    for d, amount in dividends:
        div.loc[pd.Timestamp(d)] = amount
    raw = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": 1e5,
                        "dividend": div.to_numpy(), "adj_close": close, "stale": False, "open_ok": True}, index=idx)
    adj = raw.drop(columns=["dividend", "adj_close"]).copy()
    return raw, adj


# ── guards and registry ───────────────────────────────────────────────────
def test_windows_guard_and_row_check():
    w = SD.guard_windows()
    assert w.dev_to == date(2026, 7, 31) and w.holdout_from == date(2026, 8, 1)
    SD.window_guard(date(2007, 1, 1), date(2026, 7, 31))
    with pytest.raises(holdout_guard.HoldoutLockedError):
        SD.window_guard(date(2007, 1, 1), date(2026, 8, 1))
    with pytest.raises(holdout_guard.WindowGuardError):
        SD.window_guard(date(2006, 12, 29), date(2010, 1, 1))
    SD.assert_rows_clean(pd.to_datetime(["2026-07-31"]), "x")
    with pytest.raises(HoldoutViolation):
        SD.assert_rows_clean(pd.to_datetime(["2026-07-31", "2026-08-03"]), "x")


def test_signal_bounds_leave_room_for_the_last_exit():
    first, last, exit_ = SD.signal_bounds(V.VENUES["XETRA"])
    assert first == pd.Timestamp("2008-01-02") and exit_ == pd.Timestamp("2026-07-31")
    assert V.offset_session(V.VENUES["XETRA"], last, R.H_MAX) == exit_
    assert last == pd.Timestamp("2026-07-28")


def test_prereg_written_once_and_hash_check(tmp_path, monkeypatch):
    reg = tmp_path / "registry.jsonl"
    e = SD.write_prereg(reg)
    assert e["study"] == "etf_rebound.prereg" and e["label"] == "confirmatory"
    assert e["metrics"]["prices_read"] is False
    assert set(e["config"]["sha256"]) == set(SD.HASHED)
    assert json.loads((tmp_path / "PREREG.json").read_text())["entry_hash"] == e["entry_hash"]
    assert e["config"]["prereg"]["primary"]["definition"] == "pct_3"
    with pytest.raises(SystemExit):
        SD.write_prereg(reg)
    SD.check_hashes(reg)
    changed = dict(SD.code_hashes(), **{"etf_scanner/signals.py": "0" * 64})
    monkeypatch.setattr(SD, "code_hashes", lambda: changed)
    with pytest.raises(SystemExit, match="signals.py"):
        SD.check_hashes(reg)
    a = SD.write_amendment("test amendment", reg)
    assert a["metrics"]["changed"] == ["etf_scanner/signals.py"]
    SD.check_hashes(reg)
    assert registry.verify(reg) == 2


def test_commands_need_the_prereg_line(tmp_path):
    with pytest.raises(SystemExit, match="prereg"):
        SD.check_hashes(tmp_path / "none.jsonl")


# ── outcomes ──────────────────────────────────────────────────────────────
def test_outcomes_entries_dividends_and_validity():
    idx = pd.bdate_range("2024-01-08", periods=6, name="session")
    raw = pd.DataFrame({
        "open": [100, 95, 96.5, 98.6, 98.5, 99.5], "high": [101, 97, 98, 99, 100, 101],
        "low": [99, 94, 96, 97, 98, 99], "close": [100, 96, 97, 98, 99, 100],
        "dividend": [0, 0.5, 1.0, 0, 0, 0], "open_ok": [True, True, False, True, True, True]}, index=idx, dtype=float)
    raw["open_ok"] = raw["open_ok"].astype(bool)
    o = SD.outcomes(raw)
    # t = 0: entry Open(1) = 95; the dividend going ex on t+1 is not the buyer's, the one on t+2 is
    assert o["oc_1"].iloc[0] == pytest.approx(96 / 95 - 1)
    assert o["oc_2"].iloc[0] == pytest.approx((97 + 1.0) / 95 - 1)
    assert o["oc_3"].iloc[0] == pytest.approx((98 + 1.0) / 95 - 1)
    assert o["lc_1"].iloc[0] == pytest.approx(96 / 94 - 1)
    assert o["touch_oc_1"].iloc[0] == 1.0                     # High(1) = 97 >= 1.005 * 95
    # t = 1: open of t+1 not valid -> oc not evaluable, lc still is
    assert np.isnan(o["oc_1"].iloc[1]) and np.isnan(o["touch_oc_1"].iloc[1])
    assert o["lc_1"].iloc[1] == pytest.approx(97 / 96 - 1)
    assert o["oc_1"].iloc[2] == pytest.approx(98 / 98.6 - 1)
    assert o["touch_oc_1"].iloc[2] == 0.0                     # High(3) = 99 < 1.005 * 98.6
    assert o["touch_oc_2"].iloc[2] == 1.0                     # High(4) = 100 within t+1..t+2
    # the end of the panel: not evaluable, never filled
    assert o[["oc_3", "lc_3"]].iloc[3:].isna().all().all()
    assert np.isnan(o["oc_1"].iloc[5])


def test_outcomes_missing_exit_is_not_evaluable():
    raw, _ = synth("XETRA", drops=(), start="2024-01-02", end="2024-03-28")
    raw.iloc[10, raw.columns.get_loc("close")] = np.nan
    o = SD.outcomes(raw)
    assert np.isnan(o["oc_1"].iloc[9]) and np.isnan(o["oc_2"].iloc[8]) and np.isnan(o["oc_3"].iloc[7])
    assert np.isfinite(o["oc_1"].iloc[10])


# ── scan ──────────────────────────────────────────────────────────────────
def _listings():
    cat = U.load_catalogue()
    return cat[cat["ticker"].isin(["EUNL.DE", "IWM"])].reset_index(drop=True)


def test_scan_finds_planted_drops_inside_the_window_only():
    raw_x, adj_x = synth("XETRA", seed=1)
    raw_n, adj_n = synth("NYSE", seed=2)
    events, base, exposure = SD.scan({"EUNL.DE": raw_x, "IWM": raw_n}, {"EUNL.DE": adj_x, "IWM": adj_n},
                                     _listings(), with_outcomes=True)
    inside = {pd.Timestamp("2012-03-14"), pd.Timestamp("2020-03-12")}
    for pop, t in (("UCITS", "EUNL.DE"), ("US", "IWM")):
        for name in ("pct_2", "pct_3", "pct_5"):
            got = set(events[(events["ticker"] == t) & (events["definition"] == name)]["session"])
            assert got == inside, (t, name)                        # 2007 before signal_first, 2026-07-30 after last
        for name in ("sig_2", "sig_3", "sig_5"):
            got = set(events[(events["ticker"] == t) & (events["definition"] == name)]["session"])
            assert inside <= got
            assert max(got) <= pd.Timestamp("2026-07-28") and min(got) >= pd.Timestamp("2008-01-02")
    # the session after a planted drop still triggers pct_3 but is declustered, and is not in the baseline
    b = base[(base["ticker"] == "EUNL.DE") & (base["definition"] == "pct_3")]
    assert pd.Timestamp("2012-03-15") not in set(b["session"]) and pd.Timestamp("2012-03-14") not in set(b["session"])
    # exposure = evaluable sessions in the window; baseline = exposure minus the trigger sessions
    f = SD.definition_frame(raw_x, R.DEFINITIONS["pct_3"])
    first, last, _ = SD.signal_bounds(V.VENUES["XETRA"])
    ok = f["evaluable"] & (f.index >= first) & (f.index <= last)
    assert exposure[("UCITS", "pct_3")] == int(ok.sum())
    assert len(b) == int((ok & ~f["trigger"]).sum())
    # outcomes attached to the events; trend split only on the primary definition of the UCITS population
    e = events[(events["ticker"] == "EUNL.DE") & (events["definition"] == "pct_3")].iloc[0]
    o = SD.outcomes(raw_x).loc[e["session"]]
    assert e["oc_1"] == pytest.approx(o["oc_1"]) and e["lc_3"] == pytest.approx(o["lc_3"])
    assert e["trend_regular"] in (True, False)
    assert events[events["population"] == "US"]["trend_regular"].isna().all()


def test_scan_without_outcomes_reads_no_future_price():
    raw_x, adj_x = synth("XETRA", seed=1)
    ev1, _, _ = SD.scan({"EUNL.DE": raw_x}, {"EUNL.DE": adj_x}, _listings().iloc[:1], with_outcomes=False)
    assert "oc_1" not in ev1.columns or ev1["oc_1"].isna().all()
    changed = raw_x.copy()
    changed.loc["2012-03-15":"2012-03-20", ["open", "high", "low", "close"]] *= 1.3   # after the 2012 event
    ev2, _, _ = SD.scan({"EUNL.DE": changed}, {"EUNL.DE": adj_x}, _listings().iloc[:1], with_outcomes=False)
    key = ["definition", "session", "dd"]
    a = ev1[ev1["session"] <= pd.Timestamp("2012-03-14")][key].reset_index(drop=True)
    b = ev2[ev2["session"] <= pd.Timestamp("2012-03-14")][key].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)


def test_scan_refuses_rows_after_the_cutoff():
    raw_x, adj_x = synth("XETRA", seed=1, end="2026-08-04", drops=())
    with pytest.raises(HoldoutViolation):
        SD.scan({"EUNL.DE": raw_x}, {"EUNL.DE": adj_x}, _listings().iloc[:1], with_outcomes=False)


def test_sibling_confirmation_uses_same_isin_and_currency_only():
    cat = U.load_catalogue()
    sib = SD.siblings_map(cat, ["EUNL.DE", "SWDA.MI", "IWDA.AS", "SWDA.L", "SXR8.DE", "CSPX.L"])
    assert sorted(sib["EUNL.DE"]) == ["IWDA.AS", "SWDA.MI"]          # SWDA.L is GBX: not compared
    assert sib["SWDA.L"] == [] and sib["CSPX.L"] == [] and sib["SXR8.DE"] == []
    raw_x, adj_x = synth("XETRA", seed=1)
    raw_m, _ = synth("MIL", seed=3)                                  # same planted drops: confirms
    raw_a, _ = synth("EAM", seed=4, drops=())                         # no drop: does not confirm
    lst = _listings().iloc[:1]
    ev, _, _ = SD.scan({"EUNL.DE": raw_x, "SWDA.MI": raw_m}, {"EUNL.DE": adj_x}, lst, with_outcomes=False,
                       siblings={"EUNL.DE": ["SWDA.MI"]})
    assert ev[ev["definition"].str.startswith("pct")]["confirmed"].eq(True).all()
    ev, _, _ = SD.scan({"EUNL.DE": raw_x, "IWDA.AS": raw_a}, {"EUNL.DE": adj_x}, lst, with_outcomes=False,
                       siblings={"EUNL.DE": ["IWDA.AS"]})
    assert ev[ev["definition"].str.startswith("pct")]["confirmed"].eq(False).all()
    ev, _, _ = SD.scan({"EUNL.DE": raw_x}, {"EUNL.DE": adj_x}, lst, with_outcomes=False)
    assert ev["confirmed"].isna().all()
    # a sibling not trading that day (Ferragosto: XETRA open, MIL closed) is no evidence either way
    s = pd.Series([0.05], index=[pd.Timestamp("2025-08-14")])
    assert SD.confirmed_by_siblings(pd.Timestamp("2025-08-15"), 0.05, [s]) is None
    assert SD.confirmed_by_siblings(pd.Timestamp("2025-08-14"), 0.08, [s]) is True
    assert SD.confirmed_by_siblings(pd.Timestamp("2025-08-14"), 0.12, [s]) is False


# ── statistics and selection ──────────────────────────────────────────────
def test_cell_stats_contrast_and_exceed():
    rng = np.random.default_rng(5)
    days = pd.bdate_range("2010-01-04", periods=400)
    ev = pd.DataFrame({"session": days[::10], "oc_1": 0.01 + rng.normal(0, 0.005, 40)})
    ev["touch_oc_1"] = 1.0
    base = pd.DataFrame({"session": days, "oc_1": rng.normal(0, 0.005, 400), "touch_oc_1": 0.5})
    c = SD.cell_stats(ev, base, "oc_1", exposure_sessions=2520, costs={"base": 0.001}, B=500, seed=1,
                      span_years=10.0)
    assert c["n"] == 40 and c["events_per_listing_year"] == pytest.approx(4.0) and c["events_per_year"] == 4.0
    assert c["mean"] == pytest.approx(ev["oc_1"].mean())
    assert c["contrast"]["diff"] == pytest.approx(ev["oc_1"].mean() - base["oc_1"].mean())
    assert c["contrast"]["lo"] > 0
    assert c["exceed"]["share"] == pytest.approx((ev["oc_1"] >= 0.005).mean())
    assert c["net"]["base"]["mean"] == pytest.approx(c["mean"] - 0.001)
    assert c["touch"] == 1.0 and c["baseline"]["touch"] == 0.5
    empty = SD.cell_stats(ev.iloc[:0], base, "oc_1", 0, {"base": 0.001}, 100, 1)
    assert empty["n"] == 0 and empty["events_per_listing_year"] is None


def _cells(spec):
    cells = {}
    for name in R.DEFINITIONS:
        for h in R.OUTCOMES["horizons"]:
            n, lo, clo = spec.get((name, h), (10, -0.01, -0.01))
            cells[f"UCITS|{name}|oc_{h}"] = {"n": n, "lo": lo, "contrast": {"lo": clo}}
    return cells


def test_selection_rule():
    assert SD.selection(_cells({}))["proposed"] is None
    sel = SD.selection(_cells({("pct_3", 1): (40, 0.002, 0.001), ("sig_5", 2): (35, 0.004, 0.0005),
                               ("pct_2", 3): (20, 0.02, 0.01)}))              # n < 30: never eligible
    assert sel["proposed"] == {"definition": "sig_5", "entry": "oc", "h": 2, "lo_net_base": pytest.approx(0.003)}
    assert [c["definition"] for c in sel["candidates"]] == ["sig_5", "pct_3"]
    sel = SD.selection(_cells({("pct_3", 1): (40, 0.002, -0.0001)}))           # contrast CI touches 0
    assert sel["proposed"] is None


# ── panels round trip and freeze -> run ───────────────────────────────────
def test_panels_round_trip(tmp_path):
    raw, _ = synth("XETRA", drops=(), start="2024-01-02", end="2024-06-28", dividends=(("2024-03-14", 0.37),))
    raw.iloc[5, raw.columns.get_loc("stale")] = True
    raw.iloc[7, :4] = np.nan
    p = tmp_path / "x.csv.gz"
    SD.frames_to_long({"EUNL.DE": raw}).to_csv(p, index=False, compression=SD.GZ)
    back = SD.long_to_frames(pd.read_csv(p))["EUNL.DE"]
    pd.testing.assert_frame_equal(back, raw, check_freq=False, check_dtype=False)
    assert back["stale"].dtype == bool and back.index.name == "session"


@pytest.fixture
def offline_study(tmp_path, monkeypatch):
    cat = U.load_catalogue()
    cat = cat[cat["ticker"].isin(["EUNL.DE", "SWDA.MI", "IWM"])].reset_index(drop=True)
    panels = {"EUNL.DE": synth("XETRA", seed=1), "SWDA.MI": synth("MIL", seed=3), "IWM": synth("NYSE", seed=2)}
    panels["SWDA.MI"][0]["volume"] = 10.0                                   # less liquid than EUNL.DE
    calls = []

    def fake_daily(self, tickers, start, end, adjusted):
        calls.append((tuple(tickers), start, end, adjusted))
        self.window_guard(pd.Timestamp(start).date(), min(pd.Timestamp(end).date(), self.cutoff) - pd.Timedelta(days=1))
        frames = {t: panels[t][1 if adjusted else 0].copy() for t in tickers}
        return B.DailyResult(frames, {t: {"missing_sessions": 0} for t in tickers}, [], [])

    monkeypatch.setattr(U, "load_catalogue", lambda path=None: cat)
    monkeypatch.setattr(U, "validate_quote_types",
                        lambda df, **kw: (df, [], {t: {"source": "fake"} for t in df["ticker"]}))
    monkeypatch.setattr(B.MultiVenueYahooSource, "daily", fake_daily)
    reg = tmp_path / "docs" / "registry.jsonl"
    SD.write_prereg(reg)
    return {"reg": reg, "out": tmp_path / "panels", "results": tmp_path / "results", "calls": calls}


def test_freeze_then_run_end_to_end(offline_study):
    s = offline_study
    fz = SD.freeze(s["reg"], s["out"])
    assert {c[3] for c in s["calls"]} == {False, True}
    assert all(c[1] == "2007-01-01" and c[2] == "2026-08-01" for c in s["calls"])
    assert fz["metrics"]["returns_computed"] is False
    assert [u["ticker"] for u in fz["config"]["universe"]] == ["EUNL.DE", "IWM"]
    dropped = {d["ticker"]: d["reason"] for d in fz["metrics"]["dropped"]}
    assert dropped["SWDA.MI"].startswith("duplicate ISIN: kept EUNL.DE")
    assert fz["metrics"]["event_counts"]["UCITS|pct_3"] == 2
    manifest = json.loads((s["out"] / "MANIFEST.json").read_text())
    assert manifest["tickers"]["EUNL.DE"]["last"] <= "2026-07-31"
    with pytest.raises(SystemExit, match="freeze line exists"):
        SD.freeze(s["reg"], s["out"])

    payload = SD.run(s["reg"], s["out"], s["results"])
    assert payload["K_trials"] == 87 and len(payload["cells"]) == 72 and len(payload["splits"]) == 15
    assert payload["sensitivity"]["UCITS|pct_3|unconfirmed"] == {"events": 2, "unconfirmed": 0, "confirmed": 2,
                                                                 "unknown": 0}       # SWDA.MI confirms
    assert fz["metrics"]["unconfirmed_events"]["UCITS|pct_3"] == 0
    c = payload["cells"]["UCITS|pct_3|oc_1"]
    assert c["n_events"] == 2 and c["baseline"]["n"] > 4000
    ev = pd.read_csv(s["results"] / "events.csv")
    primary = ev[(ev["definition"] == "pct_3") & (ev["population"] == "UCITS")]
    assert set(primary["session"]) == {"2012-03-14", "2020-03-12"}
    assert "| pct_3 | oc | 1 | 2 |" in (s["results"] / "tables.md").read_text()
    studies = [e["study"] for e in registry.read_trials(s["reg"])]
    assert studies == ["etf_rebound.prereg", "etf_rebound.freeze", "etf_rebound.calibration", "etf_rebound.decision"]
    assert registry.verify(s["reg"]) == 4
    assert registry.read_trials(s["reg"])[-1]["metrics"]["proposed"] is None          # n = 2 < 30
    with pytest.raises(SystemExit, match="calibration line exists"):
        SD.run(s["reg"], s["out"], s["results"])


def test_run_refuses_a_modified_panel(offline_study):
    s = offline_study
    SD.freeze(s["reg"], s["out"])
    p = s["out"] / SD.RAW_FILE
    p.write_bytes(p.read_bytes() + b"\n")
    with pytest.raises(SystemExit, match="sha256"):
        SD.run(s["reg"], s["out"], s["results"])
