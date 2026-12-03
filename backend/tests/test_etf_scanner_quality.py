"""Data-quality guard of etf_scanner.bars (Step 2): degenerate bars, zero volume, cross-listing coherence.
Synthetic data only; no network."""

from datetime import timedelta

import numpy as np
import pandas as pd

from etf_scanner import bars as B
from etf_scanner import venues as V


def _daily(rows, start="2016-01-04"):
    idx = pd.DatetimeIndex(pd.bdate_range(start, periods=len(rows)), name="session")
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=idx, dtype=float)
    df["open_ok"] = True
    return df


def test_flat_bar_is_blanked_on_daily():
    df = _daily([[10, 10.2, 9.9, 10.1, 100], [10.1, 10.1, 10.1, 10.1, 50], [10.1, 10.3, 10.0, 10.2, 80]])
    q = B.bar_quality(df)
    assert list(q) == [B.Q_OK, B.Q_FLAT, B.Q_OK]
    out, rep = B.apply_quality_guard(df)
    assert np.isnan(out["close"].iloc[1]) and np.isnan(out["open"].iloc[1])
    assert out["quality"].iloc[1] == B.Q_FLAT and not bool(out["open_ok"].iloc[1])
    assert rep["flat_bar"] == 1 and rep["flagged_by_year"] == {2016: 1}
    assert out["close"].iloc[0] == 10.1 and out["close"].iloc[2] == 10.2      # never filled


def test_flat_bar_with_volume_is_still_degenerate_on_daily():
    df = _daily([[10, 10, 10, 10, 1e6], [10, 10.5, 9.5, 10.2, 1e6]])
    assert list(B.bar_quality(df)) == [B.Q_FLAT, B.Q_OK]


def test_zero_volume_only_when_volume_is_reported():
    df = _daily([[10, 10.2, 9.9, 10.1, 100], [10.1, 10.4, 10.0, 10.3, 0], [10.3, 10.5, 10.2, 10.4, 90]])
    assert list(B.bar_quality(df)) == [B.Q_OK, B.Q_ZERO_VOLUME, B.Q_OK]
    never = _daily([[10, 10.2, 9.9, 10.1, 0], [10.1, 10.4, 10.0, 10.3, 0]])
    assert list(B.bar_quality(never)) == [B.Q_OK, B.Q_OK]          # a listing that never reports volume
    out, rep = B.apply_quality_guard(never)
    assert not rep["volume_reported"] and out["close"].notna().all()


def test_missing_rows_are_labelled_not_flagged():
    df = _daily([[10, 10.2, 9.9, 10.1, 100], [np.nan] * 4 + [np.nan]])
    q = B.bar_quality(df)
    assert q.iloc[1] == B.Q_MISSING
    _, rep = B.apply_quality_guard(df)
    assert rep["flat_bar"] == 0 and rep["zero_volume"] == 0


def test_open_ok_requires_a_range_after_the_guard():
    df = _daily([[10, 10.2, 9.9, 10.1, 100], [10.3, 10.2, 9.9, 10.1, 100]])   # open above the high
    out, _ = B.apply_quality_guard(df)
    assert list(out["open_ok"]) == [True, False]


def test_intraday_flat_bar_with_a_print_is_kept_without_volume_dropped():
    idx = pd.DatetimeIndex(pd.date_range("2026-03-02 08:00", periods=4, freq="5min", tz="UTC"), name="bar_start")
    df = pd.DataFrame({"open": [10, 10.1, 10.1, 10.2], "high": [10.2, 10.1, 10.1, 10.3],
                       "low": [9.9, 10.1, 10.1, 10.1], "close": [10.1, 10.1, 10.1, 10.2],
                       "volume": [500, 20, 0, 0], "session": pd.Timestamp("2026-03-02")}, index=idx)
    q = B.bar_quality(df, intraday=True)
    # bar 1: flat with one print -> ok; bar 2: flat, no volume -> flat_bar; bar 3: a range but zero volume in a
    # session that reports volume -> zero_volume
    assert list(q) == [B.Q_OK, B.Q_OK, B.Q_FLAT, B.Q_ZERO_VOLUME]


def test_intraday_session_without_volume_is_not_judged_on_volume():
    idx = pd.DatetimeIndex(pd.date_range("2026-03-02 08:00", periods=3, freq="5min", tz="UTC"), name="bar_start")
    df = pd.DataFrame({"open": [10, 10.1, 10.1], "high": [10.2, 10.3, 10.1], "low": [9.9, 10.0, 10.1],
                       "close": [10.1, 10.2, 10.1], "volume": [0, 0, 0], "session": pd.Timestamp("2026-03-02")},
                      index=idx)
    assert list(B.bar_quality(df, intraday=True)) == [B.Q_OK, B.Q_OK, B.Q_FLAT]


def test_normalize_intraday_with_guard_drops_degenerate_bars():
    v = V.VENUES["XETRA"]
    idx = pd.date_range("2026-03-02 08:00", periods=6, freq="5min", tz="UTC")     # 09:00 CET open
    raw = pd.DataFrame({"Open": [10, 10.1, 10.1, 10.2, 10.2, 10.3], "High": [10.2, 10.2, 10.1, 10.3, 10.2, 10.4],
                        "Low": [9.9, 10.0, 10.1, 10.1, 10.2, 10.2], "Close": [10.1, 10.1, 10.1, 10.2, 10.2, 10.3],
                        "Volume": [100, 50, 0, 70, 0, 30]}, index=idx)
    now = pd.Timestamp("2026-03-02 12:00", tz="UTC")
    plain = B.normalize_intraday(raw, v, "EUR", "5m", now, timedelta(minutes=3), "t", now)
    guarded = B.normalize_intraday(raw, v, "EUR", "5m", now, timedelta(minutes=3), "t", now, quality_guard=True)
    assert len(plain) == 6 and len(guarded) == 4
    assert guarded.attrs["quality"]["flat_bar"] == 2


def test_normalize_daily_guard_is_opt_in():
    v = V.VENUES["XETRA"]
    idx = pd.DatetimeIndex(pd.bdate_range("2016-03-01", periods=4))
    raw = pd.DataFrame({"Open": [10, 10.1, 10.2, 10.3], "High": [10.2, 10.1, 10.4, 10.5],
                        "Low": [9.9, 10.1, 10.1, 10.2], "Close": [10.1, 10.1, 10.3, 10.4],
                        "Volume": [100, 100, 100, 100]}, index=idx)
    a, _ = B.normalize_daily(raw, v, "EUR", adjusted=True)
    b, rep = B.normalize_daily(raw, v, "EUR", adjusted=True, quality_guard=True)
    assert "quality" not in a.columns and a["close"].notna().all()                    # Step 1 behaviour unchanged
    assert b["quality"].iloc[1] == B.Q_FLAT and np.isnan(b["close"].iloc[1]) and rep["quality"]["flat_bar"] == 1


def test_isin_siblings_by_isin_and_iso_currency():
    cat = pd.DataFrame({"ticker": ["EUNL.DE", "SWDA.MI", "IWDA.AS", "SWDA.L", "XYZ.DE"],
                        "isin": ["IE00B4L5Y983"] * 4 + ["IE0000000000"],
                        "currency": ["EUR", "EUR", "EUR", "GBX", "EUR"]})
    sib = B.isin_siblings(cat)
    assert sorted(sib["EUNL.DE"]) == ["IWDA.AS", "SWDA.MI"]
    assert sib["SWDA.L"] == [] and sib["XYZ.DE"] == []


def test_cross_listing_guard_blanks_the_outlier_with_three_listings():
    idx = pd.DatetimeIndex(pd.bdate_range("2012-01-02", periods=3), name="session")

    def f(closes):
        return pd.DataFrame({"open": closes, "high": [c * 1.01 for c in closes], "low": [c * 0.99 for c in closes],
                             "close": closes, "volume": 1.0, "open_ok": True}, index=idx)
    frames = {"A.DE": f([20.0, 20.2, 20.4]), "A.MI": f([20.01, 21.5, 20.41]), "A.AS": f([19.99, 20.21, 20.39])}
    sib = {"A.DE": ["A.MI", "A.AS"], "A.MI": ["A.DE", "A.AS"], "A.AS": ["A.DE", "A.MI"]}
    out, rep = B.cross_listing_guard(frames, sib)
    assert np.isnan(out["A.MI"]["close"].iloc[1]) and out["A.MI"]["quality"].iloc[1] == B.Q_XL
    assert out["A.DE"]["close"].notna().all() and out["A.AS"]["close"].notna().all()   # the median rules them in
    assert rep["A.MI"]["mismatch"] == 1 and rep["A.MI"]["first_mismatch"] == "2012-01-03"
    assert rep["A.DE"]["mismatch"] == 0 and rep["A.DE"]["sessions_compared"] == 3


def test_cross_listing_guard_two_listings_blanks_both_and_skips_missing_siblings():
    idx = pd.DatetimeIndex(pd.bdate_range("2012-01-02", periods=3), name="session")
    a = pd.DataFrame({"open": 10.0, "high": 10.1, "low": 9.9, "close": [10.0, 10.0, 10.0], "volume": 1.0}, index=idx)
    b = a.copy()
    b.loc[idx[1], "close"] = 10.5
    b.loc[idx[2], "close"] = np.nan
    out, rep = B.cross_listing_guard({"A": a, "B": b}, {"A": ["B"], "B": ["A"]})
    assert np.isnan(out["A"]["close"].iloc[1]) and np.isnan(out["B"]["close"].iloc[1])
    assert rep["A"]["sessions_compared"] == 2 and out["A"]["close"].iloc[2] == 10.0   # no sibling that day: kept


def test_cross_listing_guard_resolves_a_flat_early_bar_with_a_wrong_close():
    """Pre-2017 Yahoo artefact: a flat bar is blanked by the flat rule; a wrong close on a bar with a range is
    caught by the siblings."""
    idx = pd.DatetimeIndex(pd.bdate_range("2009-05-04", periods=2), name="session")
    a = pd.DataFrame({"open": [30.0, 31.0], "high": [30.0, 31.6], "low": [30.0, 30.9], "close": [30.0, 31.5],
                      "volume": [10.0, 10.0]}, index=idx)
    s1 = pd.DataFrame({"open": [29.5, 30.6], "high": [30.4, 31.0], "low": [29.4, 30.5], "close": [30.1, 30.8],
                       "volume": [10.0, 10.0]}, index=idx)
    s2 = s1 * 1.001
    g = {k: B.apply_quality_guard(v)[0] for k, v in {"A": a, "S1": s1, "S2": s2}.items()}
    out, rep = B.cross_listing_guard(g, {"A": ["S1", "S2"], "S1": ["A", "S2"], "S2": ["A", "S1"]})
    # day 1: A is flat (blanked by the flat rule); day 2: 31.5 vs the siblings' median 30.82 = +2.2 % > 1.5 %
    assert out["A"]["quality"].tolist() == [B.Q_FLAT, B.Q_XL]
    assert out["A"]["close"].isna().all()
    # the siblings stay: S1 vs median(A, S2) = 31.17 is -1.2 % on day 2, and on day 1 A has no close
    assert out["S1"]["close"].notna().all() and out["S2"]["close"].notna().all()
    assert rep["S1"]["mismatch"] == 0


def test_source_guard_is_on_by_default():
    src = B.MultiVenueYahooSource(currencies={"X.DE": "EUR"})
    assert src.quality_guard is True
    assert B.MultiVenueYahooSource(quality_guard=False).quality_guard is False
