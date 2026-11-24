"""Tests of research/bad_news (synthetic data only, no network)."""

from __future__ import annotations

import json
from collections import Counter

import numpy as np
import pandas as pd
import pytest

from crypto.holdout import HoldoutViolation
from research.bad_news import classify as clf
from research.bad_news import cutoff, events, filings, rules, stats, study, text


# ------------------------------------------------------------------ cut-off (sentinel rows)
def _sub_json(rows):
    cols = {k: [] for k in ["accessionNumber", "filingDate", "acceptanceDateTime", "form", "items", "primaryDocument"]}
    for r in rows:
        for k in cols:
            cols[k].append(r.get(k, ""))
    return {"filings": {"recent": cols, "files": []}}


def test_filings_sentinel_after_cutoff_is_dropped_and_counted():
    rows = [
        {"accessionNumber": "a-1", "filingDate": "2008-03-03", "acceptanceDateTime": "2008-03-03T21:10:00.000Z",
         "form": "8-K", "items": "2.02,9.01"},
        {"accessionNumber": "a-2", "filingDate": "2026-08-01", "acceptanceDateTime": "2026-08-01T12:00:00.000Z",
         "form": "8-K", "items": "5.02"},  # sentinel: exactly the cut-off
        {"accessionNumber": "a-3", "filingDate": "2026-07-31", "acceptanceDateTime": "2026-08-01T00:30:00.000Z",
         "form": "8-K", "items": "8.01"},  # filed before, accepted after (UTC): dropped
        {"accessionNumber": "a-4", "filingDate": "2008-03-04", "acceptanceDateTime": "2008-03-04T10:00:00.000Z",
         "form": "4", "items": ""},
    ]
    cnt = Counter()
    out = filings.parse_block(json.dumps(_sub_json(rows)), "66740", "2005-12-01", "2027-01-01", cnt)
    assert [r["adsh"] for r in out] == ["a-1"]
    assert out[0]["items"] == ("2.02", "9.01")
    assert str(out[0]["accepted_utc"].tz) == "UTC"
    assert cnt["filing:after_cutoff"] == 1 and cnt["filing_accepted:after_cutoff"] == 1
    assert cnt["filing:other_form"] == 1


def test_assert_clean_raises_holdout_violation():
    with pytest.raises(HoldoutViolation):
        cutoff.assert_clean(["2015-01-02", "2026-08-01"], "x")
    cutoff.assert_clean(["2026-07-31"], "x")


def test_price_rows_after_cutoff_never_enter_panel():
    from research.bad_news import prices

    df = pd.DataFrame({
        "date": ["2010-01-04", "2010-01-05", "2026-08-03"], "ticker": ["A", "A", "A"],
        "Open": [10.0, 11.0, 99.0], "High": [10, 11, 99], "Low": [10, 11, 99], "Close": [10.0, 11.0, 99.0],
        "Adj Close": [5.0, 5.5, 49.5], "Volume": [1e6, 1e6, 1e6],
    })
    p = prices.long_to_panel(df)
    assert list(p.adj_close.index.strftime("%Y-%m-%d")) == ["2010-01-04", "2010-01-05"]
    assert p.dropped["bar:after_cutoff"] == 1
    assert p.adj_open.iloc[1, 0] == pytest.approx(11.0 * 0.5)


# ------------------------------------------------------------------ events: causal, truncation invariant
def _synthetic_panel(seed=1, n=420, k=12):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2006-01-02", periods=n)
    m = rng.normal(0.0003, 0.01, n)
    R = 0.9 * m[:, None] + rng.normal(0, 0.012, (n, k))
    R[300, 3] = -0.20  # a clean idiosyncratic crash
    R[310, 3] = -0.15  # inside the decluster gap: must be dropped
    R[350, 7] = -0.12
    C = 50 * np.exp(np.cumsum(R, axis=0))
    O = C * (1 + rng.normal(0, 0.002, (n, k)))
    cols = [f"T{i}" for i in range(k)]
    mk = pd.Series(100 * np.exp(np.cumsum(m)), index=idx)
    df = lambda a: pd.DataFrame(a, index=idx, columns=cols)  # noqa: E731
    vol = df(np.full((n, k), 1e6))
    sector = {c: ("S1" if i < 6 else "S2") for i, c in enumerate(cols)}
    sector.update({c: "S1" for c in cols})  # one big sector (>= 5 others)
    return df(O), df(C), df(C), vol, mk, sector, {c: str(100 + i) for i, c in enumerate(cols)}


def test_detect_finds_crash_and_declusters():
    O, C, raw, V, mk, sec, cik = _synthetic_panel()
    ev = events.detect(O, C, raw, V, mk, sec, cik, "2006-01-02", "2010-12-31")
    got = {(r.ticker, r.t_idx) for r in ev.itertuples()}
    assert ("T3", 300) in got and ("T7", 350) in got
    assert ("T3", 310) not in got


def test_detect_is_truncation_invariant():
    O, C, raw, V, mk, sec, cik = _synthetic_panel(seed=3)
    full = events.detect(O, C, raw, V, mk, sec, cik, "2006-01-02", "2010-12-31")
    cut = 330  # the panel ends at session 330: events with t <= 328 must be identical (t+1 open needed)
    part = events.detect(O.iloc[:cut], C.iloc[:cut], raw.iloc[:cut], V.iloc[:cut], mk.iloc[:cut], sec, cik,
                         "2006-01-02", "2010-12-31")
    a = full[full.t_idx <= cut - 2][["ticker", "t_idx", "e", "s", "beta", "sigma"]].reset_index(drop=True)
    b = part[part.t_idx <= cut - 2][["ticker", "t_idx", "e", "s", "beta", "sigma"]].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)
    # changing every price AFTER t+1 changes nothing for the event at t=300
    C2 = C.copy()
    C2.iloc[302:] *= 3.0
    O2 = O.copy()
    O2.iloc[302:] *= 3.0
    ev2 = events.detect(O2, C2, C2, V, mk, sec, cik, "2006-01-02", "2010-12-31")
    e1 = full[(full.ticker == "T3") & (full.t_idx == 300)].iloc[0]
    e2 = ev2[(ev2.ticker == "T3") & (ev2.t_idx == 300)].iloc[0]
    assert e1["e"] == pytest.approx(e2["e"]) and e1["beta"] == pytest.approx(e2["beta"])


def test_beta_sigma_uses_only_past_sessions():
    idx = pd.bdate_range("2006-01-02", periods=260)
    rng = np.random.default_rng(0)
    m = pd.Series(rng.normal(0, 0.01, 260), index=idx)
    r = pd.DataFrame({"A": 2.0 * m + rng.normal(0, 0.001, 260)}, index=idx)
    bs = events.rolling_beta_sigma(r, m)
    b = bs["beta"]["A"].iloc[255]
    x, y = m.iloc[5:255].to_numpy(), r["A"].iloc[5:255].to_numpy()
    ols = np.polyfit(x, y, 1)[0]
    assert b == pytest.approx(ols, rel=1e-9)
    assert np.isnan(bs["beta"]["A"].iloc[150])  # fewer than 200 past obs


# ------------------------------------------------------------------ classifier
def _fl(rows):
    df = pd.DataFrame(rows)
    df["accepted_utc"] = pd.to_datetime(df["accepted_utc"], utc=True)
    df["items"] = df["items"].apply(tuple)
    return df


def test_window_edges_in_eastern_time():
    s = pd.DatetimeIndex(["2010-03-05", "2010-03-08", "2010-03-09", "2010-03-10", "2010-03-11"])  # DST 2010-03-14
    start, end = clf.window(s, 1, 1)
    assert start == pd.Timestamp("2010-03-05 21:00", tz="UTC")  # 16:00 EST
    assert end == pd.Timestamp("2010-03-09 14:00", tz="UTC")  # 09:00 EST
    fl = _fl([
        {"adsh": "x1", "form": "8-K", "items": ["2.02"], "accepted_utc": "2010-03-05 21:00:00"},  # == start: out
        {"adsh": "x2", "form": "8-K", "items": ["5.02"], "accepted_utc": "2010-03-05 21:00:01"},
        {"adsh": "x3", "form": "8-K", "items": ["8.01"], "accepted_utc": "2010-03-09 14:00:00"},  # == end: in
        {"adsh": "x4", "form": "8-K", "items": ["2.02"], "accepted_utc": "2010-03-09 14:00:01"},  # after: out
    ])
    assert list(clf.in_window(fl, start, end)["adsh"]) == ["x2", "x3"]


def test_class_priority():
    base = {"form": "8-K", "accepted_utc": "2010-01-01 12:00"}
    struct = _fl([{**base, "adsh": "a", "items": ["2.02", "9.01"]}])
    assert clf.classify(struct, {})["cls"] == "STRUCT"
    nf = _fl([{**base, "adsh": "b", "items": ["5.02", "9.01"]}])
    t_nf = "the board concluded that mr. smith violated the company's code of business conduct and he resigned"
    assert clf.classify(nf, {"b": t_nf})["cls"] == "NF"
    t_both = t_nf + ". the company also lowered its full-year guidance"
    assert clf.classify(nf, {"b": t_both})["cls"] == "STRUCT"
    assert clf.classify(nf, {"b": "mr. smith will retire as chief executive officer"})["cls"] == "GOV"
    oth = _fl([{**base, "adsh": "c", "items": ["8.01"]}])
    assert clf.classify(oth, {"c": "the company announced a share repurchase program"})["cls"] == "OTHER"
    t_deny = "the company denies the allegations made in a short seller report published today"
    assert clf.classify(oth, {"c": t_deny})["cls"] == "NF"
    q = _fl([{**base, "adsh": "d", "form": "10-Q", "items": []}])
    assert clf.classify(q, {})["cls"] == "STRUCT"
    assert clf.classify(q.iloc[0:0], {})["cls"] == "NONE"


def test_boilerplate_sentences_are_removed_before_matching():
    raw = ("<DOCUMENT><TYPE>EX-99.1<TEXT><p>Mr. Smith resigned for personal reasons. This release contains "
           "forward-looking statements; factors include regulatory investigations and impairment charges. "
           "</p></TEXT></DOCUMENT><DOCUMENT><TYPE>EX-10.1<TEXT>default under the credit facility</TEXT></DOCUMENT>")
    t = text.submission_text(raw)
    assert "personal reasons" in t
    assert "impairment" not in t and "credit facility" not in t  # boilerplate sentence and EX-10 dropped
    base = {"form": "8-K", "accepted_utc": "2010-01-01 12:00", "adsh": "z", "items": ["5.02"]}
    assert clf.classify(_fl([base]), {"z": t})["cls"] == "NF"


# ------------------------------------------------------------------ returns and statistics
def test_trade_returns_entry_open_t1_exit_close_t5():
    from research.bad_news.prices import Panel

    idx = pd.bdate_range("2010-01-04", periods=10)
    O = pd.DataFrame({"A": np.arange(10, 20, dtype=float), "SPY": np.full(10, 100.0)}, index=idx)
    C = pd.DataFrame({"A": np.arange(10, 20, dtype=float) + 0.5, "SPY": np.full(10, 101.0)}, index=idx)
    p = Panel(O, C, C, C, {})
    ev = pd.DataFrame({"ticker": ["A"], "t_idx": [2]})
    r = study.trade_returns(ev, p, p, 1, 5)
    assert r["R"].iloc[0] == pytest.approx(C["A"].iloc[7] / O["A"].iloc[3] - 1)
    assert r["X"].iloc[0] == pytest.approx(r["R"].iloc[0] - 0.01)


def test_cluster_bootstrap_deterministic_and_covers_mean():
    rng = np.random.default_rng(1)
    x = rng.normal(0.01, 0.05, 400)
    t = pd.Series(pd.bdate_range("2010-01-04", periods=400))
    a = stats.describe(x, t, 2000, 7)
    b = stats.describe(x, t, 2000, 7)
    assert a == b
    assert a["lo"] < a["mean"] < a["hi"]
    d = stats.cluster_boot_diff(x, stats.week_key(t), x - 0.02, stats.week_key(t), 2000, 7)
    assert d["diff"] == pytest.approx(0.02) and d["lo"] < 0.02 < d["hi"]


def test_growth_arithmetic():
    g = stats.growth(e=0.01, s=0.05, nu=0.1, L=2, k_open=1, d=0.0)
    assert g["f"] == pytest.approx(2.0)  # Kelly 4 capped at 2
    assert g["g"] == pytest.approx(0.1 * (0.02 - 0.5 * 4 * 0.0025))
    need = stats.gross_needed(s=0.05, nu=0.1, L=2, k_open=1, d=0.0, cost=0.0)
    assert stats.growth(need, 0.05, 0.1, 2, 1, 0.0)["g"] == pytest.approx(stats.G_TARGET, abs=1e-6)


def test_rules_regexes_compile_and_prereg_is_complete():
    import re

    for p in rules.STRUCT_TEXT + rules.NONFUND_TEXT + rules.BOILERPLATE:
        re.compile(p, re.I)
    for k in ["events", "trades", "validation", "quick_check", "arithmetic", "survivorship"]:
        assert k in rules.PREREG


def test_amendment_a3_fixes_legal_phrases_only():
    from research.bad_news import amend

    base = {"form": "8-K", "accepted_utc": "2010-01-01 12:00", "adsh": "q", "items": ["5.03", "9.01"]}
    fl = _fl([base])
    assert clf.classify(fl, {"q": "the board adopted amended and restated bylaws effective today"})["cls"] == "OTHER"
    assert clf.classify(fl, {"q": "the employment agreement contains restrictive covenants"})["cls"] == "OTHER"
    assert clf.classify(fl, {"q": "the 2008 outlook is in the table below"})["cls"] == "OTHER"
    assert clf.classify(fl, {"q": "the company will restate its 2006 financial statements"})["cls"] == "STRUCT"
    assert clf.classify(fl, {"q": "we obtained a waiver of the financial covenants"})["cls"] == "STRUCT"
    assert len(amend.STRUCT_TEXT) == len(rules.STRUCT_TEXT)


def test_recall_match_window():
    from research.bad_news import recall

    s = pd.bdate_range("2010-08-02", periods=10)
    ev = pd.DataFrame({"ticker": ["HPQ", "HPQ"], "t": [s[5], s[9]], "cls": ["STRUCT", "GOV"]})
    ep = pd.DataFrame({"company": ["HP", "X"], "ticker": ["hpq", "ZZZ"], "first_news_date": [str(s[4].date())] * 2,
                       "kind": ["a", "a"]})
    m = recall.match(ep, ev, s, {"HPQ"})
    assert bool(m.loc[0, "event"]) and m.loc[0, "t"] == str(s[5].date()) and m.loc[0, "cls_primary"] == "STRUCT"
    assert not bool(m.loc[1, "event"]) and not bool(m.loc[1, "in_panel"])
