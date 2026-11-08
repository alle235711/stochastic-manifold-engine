"""Bulk parsing (header/no header, ms/us), listing inference, funding extremes, holdout enforcement, bucket index."""

import hashlib
import json
from datetime import date

import httpx
import numpy as np
import pandas as pd
import pytest

from crypto import bulk, events, holdout
from crypto.fees import FeeBook
from research import registry as reg
import crypto_helpers as H
from crypto_helpers import HOUR, MIN, FakeBulk, ms

TODAY = date(2026, 11, 8)  # holdout starts 2026-08-01


# ── parsing ──
def test_kline_zip_with_and_without_header_and_microseconds():
    rows = [(ms(2024, 3, 10, 12, 0), 1, 2, 0.5, 1.5, 3, 4.5, 6), (ms(2024, 3, 10, 12, 1), 1.5, 2, 1, 1.7, 3, 5, 7)]
    a = bulk.parse_klines_zip(H.kline_zip(rows))
    b = bulk.parse_klines_zip(H.kline_zip(rows, header=True))
    assert a.equals(b) and list(a["open_time"]) == [r[0] for r in rows] and a["count"].tolist() == [6, 7]
    c = bulk.parse_klines_zip(H.kline_zip(rows, micro=True))  # spot files since 2025-01-01
    assert c["open_time"].tolist() == a["open_time"].tolist()


def test_kline_parser_sorts_and_dedupes():
    r = [
        (ms(2024, 1, 1, 0, 1), 1, 1, 1, 1, 1, 1, 1),
        (ms(2024, 1, 1, 0, 0), 1, 1, 1, 1, 1, 1, 1),
        (ms(2024, 1, 1, 0, 1), 9, 9, 9, 9, 9, 9, 9),
    ]
    df = bulk.parse_klines_zip(H.kline_zip(r))
    assert df["open_time"].tolist() == [ms(2024, 1, 1, 0, 0), ms(2024, 1, 1, 0, 1)]


def test_funding_zip_header_and_positional():
    rows = [(ms(2024, 1, 1, 0), 8, 0.0001), (ms(2024, 1, 1, 8), 8, -0.0002)]
    a = bulk.parse_funding_zip(H.funding_zip(rows))
    b = bulk.parse_funding_zip(H.funding_zip(rows, header=False))
    assert a.equals(b) and a["rate"].tolist() == [0.0001, -0.0002] and a["calc_time"].tolist() == [r[0] for r in rows]


def test_parsers_refuse_rows_inside_the_holdout():
    rows = [(ms(2026, 9, 1), 1, 1, 1, 1, 1, 1, 1)]
    with pytest.raises(holdout.HoldoutViolation):
        bulk.parse_klines_zip(H.kline_zip(rows), what="x")
    with pytest.raises(holdout.HoldoutViolation):
        bulk.parse_funding_zip(H.funding_zip([(ms(2026, 9, 1), 8, 0.0001)]))


def test_holdout_month_is_refused_before_any_download():
    fake = FakeBulk({})
    with pytest.raises(holdout.HoldoutViolation):
        bulk.load_klines_month(fake, "spot", "BTCUSDT", "1m", "2026-09", today=TODAY)
    with pytest.raises(holdout.HoldoutViolation):
        bulk.load_funding_month(fake, "BTCUSDT", "2026-08", today=TODAY)
    assert fake.fetched == []


def test_months_from_keys_ignores_checksums():
    keys = ["a/X-1m-2024-02.zip", "a/X-1m-2024-01.zip", "a/X-1m-2024-01.zip.CHECKSUM"]
    assert bulk.months_from_keys(keys) == ["2024-01", "2024-02"]


# ── bucket index + checksum over a mock transport ──
def test_bucket_listing_pagination_and_checksum():
    payload = b"zipbytes"
    good = hashlib.sha256(payload).hexdigest()
    ns = 'xmlns="http://s3.amazonaws.com/doc/2006-03-01/"'

    def handler(req: httpx.Request):
        if req.url.host.startswith("s3-"):
            marker = req.url.params.get("marker", "")
            if req.url.params.get("delimiter") == "/":
                if not marker:
                    return httpx.Response(
                        200,
                        text=f"<ListBucketResult {ns}><IsTruncated>true</IsTruncated><NextMarker>data/a/</NextMarker>"
                        "<CommonPrefixes><Prefix>data/a/</Prefix></CommonPrefixes></ListBucketResult>",
                    )
                return httpx.Response(
                    200,
                    text=f"<ListBucketResult {ns}><IsTruncated>false</IsTruncated>"
                    "<CommonPrefixes><Prefix>data/b/</Prefix></CommonPrefixes></ListBucketResult>",
                )
            return httpx.Response(
                200,
                text=f"<ListBucketResult {ns}><IsTruncated>false</IsTruncated>"
                "<Contents><Key>data/a/X-1m-2024-01.zip</Key></Contents></ListBucketResult>",
            )
        if req.url.path.endswith(".CHECKSUM"):
            return httpx.Response(200, text=f"{good}  f.zip\n")
        if req.url.path == "/data/bad.zip":
            return httpx.Response(200, content=b"tampered")
        if req.url.path == "/data/ok.zip":
            return httpx.Response(200, content=payload)
        return httpx.Response(404)

    c = bulk.BulkClient(transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert c.list_prefixes("data/") == ["data/a/", "data/b/"]
    assert c.list_keys("data/a/") == ["data/a/X-1m-2024-01.zip"]
    assert c.fetch("data/ok.zip") == payload
    assert c.fetch("data/nope.zip") is None
    with pytest.raises(bulk.BulkError, match="CHECKSUM"):
        c.fetch("data/bad.zip")


# ── listings ──
def _listing_files(sym, first_month_start_ms, n=8 * 1440, month="2024-03", **kw):
    rows = H.linear_minutes(first_month_start_ms, n)
    return {bulk.kline_key("spot", sym, "1m", month): H.kline_zip(rows)}


def test_listing_path_metrics_entry_is_first_full_minute_and_excursions():
    t0 = ms(2024, 3, 10, 12, 0)
    k = bulk.parse_klines_zip(H.kline_zip(H.linear_minutes(t0, 8 * 1440)))
    m = events.listing_path_metrics(k, data_end_ms=ms(2024, 4, 1))
    assert m["t0_ms"] == t0 and m["entry_ms"] == t0 + MIN and m["entry_px"] == pytest.approx(100.0)
    h1 = m["1h"]  # window = minutes 1..60
    assert h1["ret"] == pytest.approx(100.60 / 100.0 - 1) and h1["max_runup"] == pytest.approx(101.10 / 100 - 1)
    assert h1["max_drawdown"] == pytest.approx(99.5 / 100 - 1)
    assert m["7d"]["ret"] == pytest.approx((100 + 0.01 * (7 * 1440)) / 100 - 1)


def test_listing_window_beyond_loaded_data_is_incomplete_not_filled():
    t0 = ms(2024, 3, 31, 23, 0)
    k = bulk.parse_klines_zip(H.kline_zip(H.linear_minutes(t0, 60)))
    m = events.listing_path_metrics(k, data_end_ms=ms(2024, 4, 1))  # only 60 min exist
    assert m["1h"] is None and m["24h"] is None and m["7d"] is None


def test_listing_with_a_single_kline_has_no_full_minute():
    k = bulk.parse_klines_zip(H.kline_zip(H.linear_minutes(ms(2024, 3, 10), 1)))
    assert events.listing_path_metrics(k, ms(2024, 4, 1)) is None


def test_run_listings_infers_dates_filters_and_never_requests_holdout():
    files = {}
    files.update(_listing_files("NEWUSDT", ms(2024, 3, 10, 12, 0)))  # normal
    files.update(_listing_files("OLDUSDT", ms(2018, 1, 5, 0, 0), month="2018-01"))  # t0 before cut-off
    files.update(_listing_files("LATEUSDT", ms(2026, 9, 3, 0, 0), month="2026-09"))  # listed in holdout
    files.update(_listing_files("BTCUSDT", ms(2024, 3, 1, 0, 0), n=31 * 1440))  # benchmark
    files["data/spot/daily/klines/FRESHUSDT/1m/FRESHUSDT-1m-2026-11-07.zip"] = b"x"  # only dailies
    fake = FakeBulk(files)
    rows = events.run_listings(
        fake,
        ["NEWUSDT", "OLDUSDT", "LATEUSDT", "FRESHUSDT", "BTCUSDT"],
        today=TODAY,
        listings_from=date(2018, 6, 1),
        workers=1,
        benchmark="BTCUSDT",
    )
    st = {r["symbol"]: r["status"] for r in rows}
    assert st == {
        "BTCUSDT": "ok",
        "FRESHUSDT": "no_monthly_files",
        "LATEUSDT": "listing_in_holdout",
        "NEWUSDT": "ok",
        "OLDUSDT": "before_listings_from",
    }
    assert not [k for k in fake.fetched if "2026-09" in k or "2026-11" in k]
    new = next(r for r in rows if r["symbol"] == "NEWUSDT")
    assert new["entry_ms"] == ms(2024, 3, 10, 12, 1)
    assert new["24h"]["bench_ret"] == pytest.approx(0.0, abs=0.5)  # BTC fixture drifts too; just must be attached
    assert new["24h"]["bench_ret"] is not None


def test_summarize_listings_costs_separate_and_unknown_fee():
    t0 = ms(2024, 3, 10, 12, 0)
    rows = [
        {
            "symbol": f"S{i}USDT",
            "status": "ok",
            "entry_ms": t0 + i * 86_400_000,
            "1h": {
                "ret": 0.01 * (i + 1),
                "max_runup": 0.05,
                "max_drawdown": -0.02,
                "quote_volume": 1.0,
                "bench_ret": 0.0,
            },
            "24h": None,
            "7d": None,
        }
        for i in range(4)
    ]
    s = events.summarize_listings(rows, taker_fee=None, B=200)
    assert s["round_trip_taker_cost"] is None and s["horizons"]["1h"]["net_mean_after_taker_rt"] is None
    assert s["horizons"]["1h"]["n_complete"] == 4 and s["horizons"]["24h"]["n_complete"] == 0
    s2 = events.summarize_listings(rows, taker_fee=0.001, B=200)
    assert s2["horizons"]["1h"]["ret"]["mean"] == pytest.approx(0.025)
    assert s2["horizons"]["1h"]["net_mean_after_taker_rt"] == pytest.approx(0.025 - 0.002)


# ── funding extremes ──
def _series(n=400, base=0.0001):
    r = np.full(n, base)
    return r


def test_extreme_flags_strict_inequality_ignores_the_constant_baseline():
    r = _series()
    hi, lo = events.extreme_flags(r, 0.01, min_history=270)
    assert not hi.any() and not lo.any()  # all ties -> nothing is "extreme"
    r[300], r[350] = 0.0050, -0.0030
    hi, lo = events.extreme_flags(r, 0.01, min_history=270)
    assert hi.nonzero()[0].tolist() == [300] and lo.nonzero()[0].tolist() == [350]


def test_extreme_flags_respect_min_history_and_are_causal():
    r = _series()
    r[100] = 0.01  # spike before enough history exists
    r[300] = 0.0050
    hi, _ = events.extreme_flags(r, 0.01, min_history=270)
    assert not hi[100] and hi[300]
    r2 = r.copy()
    r2[301:] = 0.9  # change ONLY the future
    hi2, lo2 = events.extreme_flags(r2, 0.01, min_history=270)
    assert (hi2[:301] == hi[:301]).all()  # flags up to 300 do not depend on later data
    hf, _ = events.extreme_flags(r, 0.01, min_history=270, mode="full")
    assert hf[300] and hf[100]  # full-sample mode sees the whole history (look-ahead)


def test_top_5_percent_selects_about_5_percent():
    rng = np.random.default_rng(0)
    r = rng.normal(0.0001, 0.0002, 3000)
    hi, lo = events.extreme_flags(r, 0.05, min_history=270)
    assert 0.03 < hi[270:].mean() < 0.07 and 0.03 < lo[270:].mean() < 0.07


def test_decluster_keeps_first_of_a_cluster():
    t = [0, 8 * HOUR, 16 * HOUR, 24 * HOUR, 80 * HOUR]
    assert events.decluster(t, 24 * HOUR) == [0, 3, 4]


def test_forward_returns_and_carry():
    px = {t * HOUR: 100.0 + t for t in range(0, 100)}
    r = events.forward_returns(px, [10 * HOUR, 95 * HOUR], 8)
    assert r[0] == pytest.approx(118.0 / 110.0 - 1) and np.isnan(r[1])
    ct = np.array([0, 8, 16, 24, 32]) * HOUR
    rates = np.array([0.001, 0.002, 0.003, 0.004, 0.005])
    c = events.carry_long(ct, rates, [8 * HOUR + 1], 16)  # settlements at 16h and 24h only
    assert c[0] == pytest.approx(0.007)
    assert events.carry_long(ct, rates, [8 * HOUR], 8)[0] == pytest.approx(0.003)  # (entry, entry+h]: excludes entry


def _funding_world():
    """4 months of 8h funding for SPIKEUSDT (one big spike) + 1h perp klines rising 1 per hour."""
    start = ms(2024, 1, 1)
    n = 366  # 8h settlements Jan 1 .. Apr 1 (approx)
    times = [start + i * 8 * HOUR for i in range(n)]
    rates = [0.0001] * n
    rates[320] = 0.0040
    files = {}
    by_month = {}
    for t, r in zip(times, rates):
        by_month.setdefault(pd.Timestamp(t, unit="ms").strftime("%Y-%m"), []).append((t, 8, r))
    for m, rows in by_month.items():
        files[bulk.funding_key("SPIKEUSDT", m)] = H.funding_zip(rows)
    px = []
    t = start
    end = ms(2024, 6, 1)
    i = 0
    while t < end:
        px.append((t, 100 + i, 100 + i + 1, 100 + i, 100 + i + 1, 1, 1, 1))
        t += HOUR
        i += 1
    byk = {}
    for row in px:
        byk.setdefault(pd.Timestamp(row[0], unit="ms").strftime("%Y-%m"), []).append(row)
    for m, rows in byk.items():
        files[bulk.kline_key("usdm", "SPIKEUSDT", "1h", m)] = H.kline_zip(rows)
    return files, times


def test_funding_symbol_events_entry_delay_returns_and_baseline():
    files, times = _funding_world()
    fr = pd.concat([bulk.parse_funding_zip(v) for k, v in files.items() if "fundingRate" in k], ignore_index=True)
    kl = pd.concat([bulk.parse_klines_zip(v) for k, v in files.items() if "klines" in k], ignore_index=True)
    px = dict(zip(kl["open_time"], kl["open"]))
    ev = events.funding_symbol_events(fr, px, pcts=[1.0], min_history=270, mode="expanding", entry_delay_bars=1)
    hi = ev[ev["tail"] == "hi"]
    assert len(hi) == 1
    row = hi.iloc[0]
    assert row["calc_time"] == times[320] and row["entry_ms"] == times[320] + HOUR  # delayed by one bar
    h = (times[320] - ms(2024, 1, 1)) // HOUR + 1  # bar index of the entry
    assert row["ret_8h"] == pytest.approx((100 + h + 8) / (100 + h) - 1)
    assert row["carry_long_8h"] == pytest.approx(
        0.0001
    )  # next settlement at +8h: only that one is in (entry, entry+8h]
    assert row["carry_long_24h"] == pytest.approx(0.0003)
    assert row["day"] == pd.Timestamp(times[320], unit="ms").strftime("%Y-%m-%d")


def test_run_funding_end_to_end_with_holdout_and_registry(tmp_path):
    files, _ = _funding_world()
    # a second symbol whose only funding data are in the holdout
    files[bulk.funding_key("LATEUSDT", "2026-09")] = H.funding_zip([(ms(2026, 9, 1), 8, 0.0001)])
    fake = FakeBulk(files)
    ev, status = events.run_funding(
        fake, ["SPIKEUSDT", "LATEUSDT"], today=TODAY, pcts=[1.0], min_history=270, mode="expanding", entry_delay_bars=1
    )
    assert status == {"SPIKEUSDT": "ok", "LATEUSDT": "no_allowed_funding_months"}
    assert not [k for k in fake.fetched if "2026-09" in k]
    fees = FeeBook({"binance": {"usdm": {"maker": None, "taker": 0.0005, "symbol_overrides": {}}}})
    out, regp = tmp_path / "o", tmp_path / "r.jsonl"
    rc = events.main(
        ["funding", "--symbols", "SPIKEUSDT", "LATEUSDT", "--pcts", "1", "--bootstrap", "200", "--out", str(out)],
        client=fake,
        fees=fees,
        registry_path=regp,
        today=TODAY,
    )
    assert rc == 0
    summ = json.loads((out / "summary.json").read_text())
    cell = summ["cells"]["p1_hi_8h"]
    assert cell["n_events"] == 1 and summ["round_trip_taker_cost"] == pytest.approx(0.001)
    # fade of a high-funding extreme = SHORT: price leg negative (market rose), carry received positive
    assert cell["fade_carry_received_mean"] == pytest.approx(0.0001) and cell["fade_price_raw"]["mean"] < 0
    assert cell["fade_total_net_mean"] == pytest.approx(cell["fade_total_gross_mean"] - 0.001)
    assert "EXPLORATORY" in (out / "report.md").read_text()
    e = reg.read_trials(regp)
    assert (
        len(e) == 1
        and e[0]["study"] == events.STUDY_FUNDING
        and e[0]["dataset_window"]["holdout_start"] == "2026-08-01"
    )


def test_listings_cli_end_to_end_unknown_fee_has_no_net(tmp_path):
    files = {}
    files.update(_listing_files("NEWUSDT", ms(2024, 3, 10, 12, 0)))
    files.update(_listing_files("BTCUSDT", ms(2024, 3, 1, 0, 0), n=31 * 1440))
    out, regp = tmp_path / "o", tmp_path / "r.jsonl"
    fees = FeeBook({"binance": {"spot": {"maker": None, "taker": None, "symbol_overrides": {}}}})
    rc = events.main(
        ["listings", "--symbols", "NEWUSDT", "--bootstrap", "100", "--workers", "1", "--out", str(out)],
        client=FakeBulk(files),
        fees=fees,
        registry_path=regp,
        today=TODAY,
    )
    assert rc == 0
    s = json.loads((out / "summary.json").read_text())
    assert s["n_symbols_ok"] == 1 and s["round_trip_taker_cost"] is None
    assert all(c["net_mean_after_taker_rt"] is None for c in s["horizons"].values())
    assert "unknown" in (out / "report.md").read_text()
