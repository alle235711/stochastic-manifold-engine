# flake8: noqa: E501
"""Binance data layer of the forced-flow study: parsers (cut + holdout), downloader (checksum, keys), loader. No network."""

import hashlib
import io
import zipfile
from datetime import datetime, timezone

import httpx
import pandas as pd
import pytest

from crypto import holdout
from crypto.forcedflow import binance as B
from crypto.forcedflow import parsers_binance as P


def _ms(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp() * 1000)


def _zip(text, name="x.csv"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, text)
    return buf.getvalue()


def _klines_zip(times, header=True):
    lines = ["open_time,open,high,low,close,volume,close_time,quote_volume,count,tb,tq,ignore"] if header else []
    for i, t in enumerate(times):
        lines.append(f"{_ms(t)},1,2,0.5,{10 + i},3,{_ms(t) + 299999},4,5,6,7,0")
    return _zip("\n".join(lines) + "\n")


def _metrics_zip(times):
    lines = ["create_time,symbol,sum_open_interest,sum_open_interest_value,count_toptrader_long_short_ratio,"
             "sum_toptrader_long_short_ratio,count_long_short_ratio,sum_taker_long_short_vol_ratio"]
    for i, t in enumerate(times):
        lines.append(f"{t},BTCUSDT,{100 + i},5,1,1,1,1")
    return _zip("\n".join(lines) + "\n")


# (1) sentinel rows ---------------------------------------------------------------------------------------------
def test_klines_sentinel_rows_cut_and_counted():
    z = _klines_zip(["2024-12-30 23:55:00", "2024-12-31 00:00:00", "2024-12-31 12:00:00", "2025-01-01 00:00:00",
                     "2026-08-01 00:00:00"])
    df, dropped = P.parse_klines_zip(z, _ms("2024-12-31"), _ms("2025-01-01"))
    assert list(df["open_time_ms"]) == [_ms("2024-12-31 00:00:00"), _ms("2024-12-31 12:00:00")]
    assert dropped == 3
    assert list(df["close_time_ms"] - df["open_time_ms"]) == [300000, 300000]
    assert list(df.columns) == P.KLINE_COLS


def test_klines_holdout_row_surviving_the_cut_raises():
    z = _klines_zip(["2025-01-01 00:00:00", "2026-08-01 00:00:00"])
    with pytest.raises(holdout.HoldoutViolation):
        P.parse_klines_zip(z, _ms("2025-01-01"), _ms("2026-09-01"))
    # with the real window end the same row is cut
    df, dropped = P.parse_klines_zip(z, _ms("2025-01-01"), _ms("2026-08-01"))
    assert len(df) == 1 and dropped == 1


def test_metrics_sentinel_rows_and_holdout():
    z = _metrics_zip(["2024-12-30 23:55:00", "2024-12-31 00:00:00", "2024-12-31 00:05:00", "2025-01-01 00:00:00",
                      "2026-08-01 00:00:00"])
    df, dropped = P.parse_metrics_zip(z, _ms("2024-12-31"), _ms("2025-01-01"))
    assert list(df["create_time_ms"]) == [_ms("2024-12-31 00:00:00"), _ms("2024-12-31 00:05:00")]
    assert list(df["sum_open_interest"]) == [101.0, 102.0] and dropped == 3
    with pytest.raises(holdout.HoldoutViolation):
        P.parse_metrics_zip(z, _ms("2025-01-01"), _ms("2026-09-01"))


def test_assert_times_clean_raises_on_surviving_row():
    with pytest.raises(holdout.HoldoutViolation):
        holdout.assert_times_clean([_ms("2026-08-01 00:00:00")])


def test_metrics_non_numeric_oi_is_nan():
    z = _zip("create_time,symbol,sum_open_interest\n2025-01-02 00:00:00,BTCUSDT,\n2025-01-02 00:05:00,BTCUSDT,abc\n")
    df, _ = P.parse_metrics_zip(z, _ms("2025-01-01"), _ms("2025-02-01"))
    assert df["sum_open_interest"].isna().all() and len(df) == 2


# (2) header / no header -------------------------------------------------------------------------------------------
def test_klines_header_and_headerless_agree():
    ts = ["2025-01-02 00:00:00", "2025-01-02 00:05:00"]
    a, _ = P.parse_klines_zip(_klines_zip(ts, True), _ms("2025-01-01"), _ms("2025-02-01"))
    b, _ = P.parse_klines_zip(_klines_zip(ts, False), _ms("2025-01-01"), _ms("2025-02-01"))
    pd.testing.assert_frame_equal(a, b)


def test_bad_zip_raises_parse_error():
    with pytest.raises(P.ParseError):
        P.parse_klines_zip(b"not a zip", 0, 1)


# (3) checksum handling --------------------------------------------------------------------------------------------
def _transport(files, calls=None):
    def handler(req):
        if calls is not None:
            calls.append((req.method, req.url.path))
        p = req.url.path.lstrip("/")
        return httpx.Response(200, content=files[p]) if p in files else httpx.Response(404)
    return httpx.MockTransport(handler)


def test_checksum_ok_mismatch_and_404(tmp_path):
    good, bad = b"good-bytes", b"bad-bytes"
    k_ok, k_bad, k_404 = "data/a.zip", "data/b.zip", "data/c.zip"
    files = {k_ok: good, k_ok + ".CHECKSUM": (hashlib.sha256(good).hexdigest() + "  a.zip").encode(),
             k_bad: bad, k_bad + ".CHECKSUM": b"0" * 64 + b"  b.zip"}
    calls = []
    d = B.Downloader(tmp_path, threads=2, transport=_transport(files, calls), sleep=lambda s: None)
    assert d.fetch_one(k_ok) == "ok" and (tmp_path / k_ok).read_bytes() == good
    assert d.fetch_one(k_bad) == "badchecksum"
    assert not (tmp_path / k_bad).exists() and (tmp_path / (k_bad + ".badchecksum")).exists()
    assert sum(1 for m, p in calls if p.endswith("b.zip")) == 3  # retried 3 times
    assert d.fetch_one(k_404) == "missing" and (tmp_path / (k_404 + ".missing")).exists()
    n = len(calls)
    assert [d.fetch_one(k) for k in (k_ok, k_bad, k_404)] == ["skipped"] * 3  # resume: no new request
    assert len(calls) == n and {m for m, _ in calls} == {"GET"}


# (4) loader -------------------------------------------------------------------------------------------------------
def test_loader_cuts_warmup_month_dedups_and_counts(tmp_path):
    sym = "TESTUSDT"
    w0, ws, w1 = B.window_bounds(1)
    dec = ["2024-12-30 23:55:00", "2024-12-31 00:00:00", "2024-12-31 00:05:00", "2024-12-31 00:05:00"]
    for m in B.months_in(w0, w1):
        p = tmp_path / B.kline_key(sym, m)
        p.parent.mkdir(parents=True, exist_ok=True)
        if m == "2024-12":
            p.write_bytes(_klines_zip(dec))
        elif m == "2025-01":
            p.write_bytes(_klines_zip(["2025-01-01 00:00:00"]))
        else:
            p.with_name(p.name + ".missing").write_text("404")
    d0 = tmp_path / B.metrics_key(sym, "2024-12-31")
    d0.parent.mkdir(parents=True, exist_ok=True)
    d0.write_bytes(_metrics_zip(["2024-12-31 00:00:00", "2024-12-30 23:00:00"]))
    d1 = tmp_path / B.metrics_key(sym, "2025-01-01")
    d1.write_bytes(b"garbage")
    close, oi, info = B.load_symbol_window(sym, 1, tmp_path)
    assert close.index[0] == pd.Timestamp("2024-12-31 00:05:00", tz="UTC")  # close time = open + 5 min
    assert close.index.is_monotonic_increasing and close.index.is_unique
    assert len(close) == 3 and close.dtype == "float64"  # 12-31 00:00, 00:05 (dup removed), 2025-01-01 00:00
    assert info["rows_dropped_by_cut_klines"] == 1 and info["months_missing"] == len(B.months_in(w0, w1)) - 2
    assert len(oi) == 1 and info["rows_dropped_by_cut_metrics"] == 1 and info["days_parse_error"] == 1
    assert info["days_expected"] == len(B.days_in(w0, w1)) and info["days_missing_404"] == info["days_expected"] - 2


# (5) keys ----------------------------------------------------------------------------------------------------------
def test_keys_never_reach_the_holdout():
    for sym in ("BTCUSDT", "ETHUSDT"):
        for wi in (0, 1):
            keys = [k for _, k in B.window_keys(sym, wi)]
            assert keys
            for k in keys:
                if "/monthly/" in k:
                    assert k.rsplit("-5m-", 1)[1][:7] < "2026-08"
                else:
                    assert k.rsplit("-metrics-", 1)[1][:10] < "2026-08-01"
    ks = [k for _, k in B.window_keys("BTCUSDT", 1)]
    assert any("5m-2024-12" in k for k in ks) and any("5m-2026-07" in k for k in ks)
    assert any("metrics-2024-12-31" in k for k in ks) and any("metrics-2026-07-31" in k for k in ks)


def test_key_builder_refuses_holdout():
    with pytest.raises(holdout.HoldoutViolation):
        B._assert_key_allowed(month="2026-08")
    with pytest.raises(holdout.HoldoutViolation):
        B._assert_key_allowed(day="2026-08-01")
    with pytest.raises(holdout.HoldoutViolation):
        B.holdout.assert_window(_ms("2025-01-01"), _ms("2026-08-02"))


def test_broad_universe_excludes_primary():
    if not (B.KRAKEN_INSTRUMENTS.exists() and B.EXPLORE_UNIVERSE.exists()):
        pytest.skip("inputs not present")
    allc, broad, _ = B.broad_candidates()
    assert not set(broad) & set(B.PRIMARY_UNIVERSE) and set(B.PRIMARY_UNIVERSE) <= set(allc)
