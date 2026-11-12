# flake8: noqa: E501  (long assertion messages)
"""
Archive timestamps: ONE normaliser (ms / µs / ns by magnitude, per file) for every reader of data.binance.vision, and
per-symbol isolation of data errors in `crypto.f1 build`. Synthetic files only (no network).

Background (README of binance-public-data): SPOT files carry µs from 2025-01-01, ms before; USDⓈ-M stays in ms.
"""

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

import crypto_f1_helpers as W
import crypto_helpers as CH
from crypto import bulk, holdout
from crypto.bulk import BulkTimestampError, EpochNs, epoch_unit, normalize_epoch_ms
from crypto.f1 import data as fd
from crypto.f1 import __main__ as f1cli
from crypto.f1.build import HourlyGrid, KlineGridError
from crypto.fees import FeeBook
from crypto.mm import sources as src
from crypto.mm import synthetic as sy
from crypto_helpers import FakeBulk, ms
from research import registry as reg

H = CH.HOUR
TODAY = date(2026, 11, 8)
JAN25 = ms(2025, 1, 1)


# ── the normaliser ──────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("factor, unit", [(1, "ms"), (1_000, "us"), (1_000_000, "ns")])
def test_unit_is_recognised_by_magnitude_and_everything_lands_in_ms(factor, unit):
    base = np.array([ms(2018, 2, 1), ms(2024, 12, 31, 23), JAN25, ms(2026, 7, 31)], dtype=np.int64)
    raw = base * factor + (np.array([0, 0, 0, 0]) if factor == 1 else np.array([0, 0, 0, 0]))
    assert epoch_unit(int(raw[0])) == unit
    assert np.array_equal(normalize_epoch_ms(raw, what="t"), base)
    # sub-millisecond digits are floored, not rounded
    if factor > 1:
        assert np.array_equal(normalize_epoch_ms(raw + (factor - 1), what="t"), base)


def test_ms_and_us_files_give_identical_klines_and_concatenate_across_2025_01_01():
    t0 = JAN25 - 48 * H
    n = 96
    o, h, lw, c = W.walk(n, seed=3)
    rows = [(t0 + i * H, o[i], h[i], lw[i], c[i], 1.0, 1e6, 5) for i in range(n)]
    dec = [r for r in rows if r[0] < JAN25]
    jan = [r for r in rows if r[0] >= JAN25]
    # the real archive: December in ms (headerless), January in µs (headerless)
    mixed = pd.concat(
        [
            bulk.parse_klines_zip(CH.kline_zip(dec), check_holdout=False),
            bulk.parse_klines_zip(CH.kline_zip(jan, micro=True), check_holdout=False),
        ],
        ignore_index=True,
    )
    all_ms = bulk.parse_klines_zip(CH.kline_zip(rows), check_holdout=False)
    all_us = bulk.parse_klines_zip(CH.kline_zip(rows, micro=True), check_holdout=False)
    pd.testing.assert_frame_equal(mixed, all_ms)
    pd.testing.assert_frame_equal(all_us, all_ms)
    g_mixed, g_ms = HourlyGrid.from_klines(mixed), HourlyGrid.from_klines(all_ms)  # on the hour, no ValueError
    assert g_mixed.t0 == g_ms.t0 == t0 and np.array_equal(g_mixed.open, g_ms.open)
    # with a header (the USDⓈ-M style) and µs works the same
    pd.testing.assert_frame_equal(bulk.parse_klines_zip(CH.kline_zip(rows, header=True, micro=True), check_holdout=False), all_ms)


def test_funding_file_in_microseconds_gives_the_same_settlements():
    rows = [(JAN25 + i * 8 * H, 8, 1e-4 * (i + 1)) for i in range(5)]
    us = [(t * 1000, h, r) for t, h, r in rows]
    a = bulk.parse_funding_zip(CH.funding_zip(rows), check_holdout=False)
    b = bulk.parse_funding_zip(CH.funding_zip(us), check_holdout=False)
    pd.testing.assert_frame_equal(a, b)


@pytest.mark.parametrize(
    "raw, why",
    [
        (np.array([1_700_000_000, 1_700_003_600]), "seconds"),
        (np.array([JAN25, 5 * 10**18]), "past the last ns band"),
        (np.array([JAN25, JAN25 * 1000]), "mixes units"),
        (np.array([JAN25 * 1000, JAN25 * 10**6]), "mixes units"),
        (np.array([-1, JAN25]), "negative"),
        (np.array([0]), "zero"),
        (np.array([JAN25, np.nan]), "non-finite"),
        (np.array([JAN25 + 0.5]), "fractional"),
    ],
)
def test_inconsistent_values_raise_an_explicit_error_naming_file_and_value(raw, why):
    with pytest.raises(BulkTimestampError) as ei:
        normalize_epoch_ms(raw, what="spot:XYZUSDT:1h:2025-03 [data/spot/.../XYZUSDT-1h-2025-03.zip]", column="open_time")
    msg = str(ei.value)
    assert "XYZUSDT" in msg and "XYZUSDT-1h-2025-03.zip" in msg and "open_time" in msg, why
    assert isinstance(ei.value, bulk.BulkError)  # callers that catch BulkError keep working


def test_a_bad_file_is_named_by_symbol_and_key_through_the_month_loader():
    rows = [(1_700_000_000 + i * 3600, 1, 1, 1, 1, 1.0, 1.0, 1) for i in range(10)]  # seconds
    key = bulk.kline_key("spot", "OLDUSDT", "1h", "2024-03")
    fake = FakeBulk({key: CH.kline_zip(rows)})
    with pytest.raises(BulkTimestampError) as ei:
        bulk.load_klines_month(fake, "spot", "OLDUSDT", "1h", "2024-03", today=TODAY)
    assert "OLDUSDT" in str(ei.value) and key in str(ei.value) and "1700000000" in str(ei.value)


def test_streaming_normaliser_fixes_the_unit_on_the_first_value_and_refuses_a_change():
    c = EpochNs("book.zip")
    assert c.to_ns("1740787200000") == 1740787200000 * 10**6
    assert c.to_ns(1740787200123) == 1740787200123 * 10**6
    c = EpochNs("trades.zip")
    assert c.to_ns("1740787200000123") == 1740787200000123 * 10**3  # µs, no float round-trip
    c = EpochNs("t.zip")
    assert c.to_ns(1740787200000123456) == 1740787200000123456  # ns exact (a float would lose the low digits)
    c = EpochNs("t.zip")
    c.to_ns(1740787200000)
    with pytest.raises(BulkTimestampError, match="mixes units"):
        c.to_ns(1740787200000000)
    for bad in ("abc", "1.5", "nan", "42"):
        with pytest.raises(BulkTimestampError, match="t.zip"):
            EpochNs("t.zip").to_ns(bad)


# ── the day-file reader of crypto.mm / research.ceiling (bookTicker + trades / aggTrades) ──────────────
class _NoNet:
    def fetch_to_file(self, key, dest, **kw):  # pragma: no cover - the cache must satisfy every read
        raise AssertionError(f"network access attempted: {key}")


def _stream(tmp_path, unit, dataset="trades"):
    d = date(2024, 3, 1)
    spec = sy.SynthSpec(start_ns=src.day_start_ns(d), duration_s=1800, A=0.3, k=0.6, sigma_bps=1.0, book_dt_s=2.0, xi_bps=0.2, seed=3)
    sy.write_bulk_days(list(sy.generate(spec)), tmp_path / unit, "SYNUSDT", time_unit=unit, trades_dataset=dataset)
    return list(src.iter_bulk_day(_NoNet(), tmp_path / unit, "SYNUSDT", d, trades_dataset=dataset, today=TODAY))


@pytest.mark.parametrize("dataset", ["trades", "aggTrades"])
def test_bulk_day_files_in_ms_us_and_ns_give_the_same_event_stream(tmp_path, dataset):
    a, b, c = (_stream(tmp_path, u, dataset) for u in ("ms", "us", "ns"))
    assert a == b == c and len(a) > 100


def test_bulk_day_file_with_an_implausible_time_column_is_a_source_error_naming_the_file(tmp_path):
    d = date(2024, 3, 1)
    p = tmp_path / src.bulk_day_key("bookTicker", "XUSDT", d)
    p.parent.mkdir(parents=True)
    bh = ["update_id", "best_bid_price", "best_bid_qty", "best_ask_price", "best_ask_qty", "transaction_time", "event_time"]
    p.write_bytes(sy._zip("b.csv", [[1, 1.0, 1, 1.1, 1, 1_700_000_000, 1_700_000_000]], bh))  # seconds
    t = tmp_path / src.bulk_day_key("trades", "XUSDT", d)
    t.parent.mkdir(parents=True)
    t.write_bytes(sy._zip("t.csv", [], ["id", "price", "qty", "quote_qty", "time", "is_buyer_maker"]))
    with pytest.raises(src.SourceError, match=r"XUSDT-bookTicker-2024-01-01|XUSDT-bookTicker-2024-03-01"):
        list(src.iter_bulk_day(_NoNet(), tmp_path, "XUSDT", d, today=TODAY))


# ── crypto.f1 build: a broken symbol does not stop the others ─────────────────────────────────────────
def _put_raw(files, market, sym, rows_by_month, micro_from="2025-01"):
    for m, rows in rows_by_month.items():
        files[bulk.kline_key(market, sym, "1h", m)] = CH.kline_zip(rows, micro=(market == "spot" and m >= micro_from))


def _rows(t0, n, seed, shift_ms=0):
    o, h, lw, c = W.walk(n, seed=seed)
    by = {}
    for i in range(n):
        t = t0 + i * H + shift_ms
        by.setdefault(W.month_of(t), []).append((t, o[i], h[i], lw[i], c[i], 1.0, 1e6, 5))
    return by


def _world_around_2025(days=170):
    """AAA (perp + spot in the realistic units: spot µs from 2025-01), BTC; plus a few damaged ones."""
    t0 = ms(2024, 10, 1)
    n = days * 24
    files, _ = W.make_world(("AAAUSDT", "BADPERPUSDT", "BADSPOTUSDT"), start=(2024, 10, 1), days=days, spot=(), extreme_every=30)
    for k, sym in enumerate(("AAAUSDT", "BADSPOTUSDT")):
        perp_o, perp_h, perp_l, perp_c = W.walk(n, seed=7 + 10 * (k), drift=0.00001 * (k + 1))
        spot_rows = {}
        for i in range(n):
            t = t0 + i * H
            spot_rows.setdefault(W.month_of(t), []).append(
                (t, perp_o[i] * 1.0005, perp_h[i] * 1.0005, perp_l[i] * 1.0005, perp_c[i] * 1.0005, 1.0, 1e6, 5)
            )
        _put_raw(files, "spot", sym, spot_rows)
    return files, t0, n


def test_spot_in_microseconds_from_2025_gives_the_same_events_as_all_ms():
    files, t0, n = _world_around_2025()
    ms_files = dict(files)
    for k in list(ms_files):
        if "/spot/" in k:  # the same spot series, every month in ms
            ms_files[k] = CH.kline_zip(_read_rows(files[k], micro=k.split("-")[-1][:7] >= "2025-01"))
    kw = dict(today=TODAY, pcts=[1.0], min_history=40, mode="expanding", entry_delay_bars=1)
    a = fd.build_all(FakeBulk(files), ["AAAUSDT"], **kw)
    b = fd.build_all(FakeBulk(ms_files), ["AAAUSDT"], **kw)
    assert a["results"]["AAAUSDT"]["info"]["spot_state"] == "ok" == b["results"]["AAAUSDT"]["info"]["spot_state"]
    pd.testing.assert_frame_equal(a["events"], b["events"])
    assert len(a["events"]) > 0


def _read_rows(data, *, micro):
    df = bulk.parse_klines_zip(data, check_holdout=False)
    return [
        (int(r.open_time), r.open, r.high, r.low, r.close, 1.0, r.quote_volume, int(r["count"])) for _, r in df.iterrows()
    ]


def test_one_broken_symbol_is_recorded_with_state_and_reason_and_the_others_continue():
    files, t0, n = _world_around_2025()
    # BADPERPUSDT: its perp klines are off the hour grid (a shifted grid) -> symbol lost, reason recorded
    o, h, lw, c = W.walk(n, seed=99)
    bad_rows = {}
    for i in range(n):
        t = t0 + i * H + 17 * 60_000
        bad_rows.setdefault(W.month_of(t), []).append((t, o[i], h[i], lw[i], c[i], 1.0, 1e6, 5))
    for m, rr in bad_rows.items():
        files[bulk.kline_key("usdm", "BADPERPUSDT", "1h", m)] = CH.kline_zip(rr)
    # SECUSDT: a second reason - perp klines whose timestamps are in seconds (funding copied from BADPERPUSDT)
    for k in [k for k in files if "/fundingRate/BADPERPUSDT/" in k]:
        files[k.replace("BADPERPUSDT", "SECUSDT")] = files[k]
    for m in W.month_of(t0), W.month_of(t0 + 40 * 24 * H):
        files[bulk.kline_key("usdm", "SECUSDT", "1h", m)] = CH.kline_zip(
            [(1_700_000_000 + i * 3600, 1, 1, 1, 1, 1.0, 1.0, 1) for i in range(30)]
        )
    # BADSPOTUSDT: a damaged spot month INSIDE the perp history -> spot leg lost, symbol kept (perp only)
    files[bulk.kline_key("spot", "BADSPOTUSDT", "1h", "2024-11")] = CH.kline_zip(
        [(ms(2024, 11, 3) + i * H + 25 * 60_000, 1, 1, 1, 1, 1.0, 1.0, 1) for i in range(48)]
    )
    built = fd.build_all(
        FakeBulk(files),
        ["AAAUSDT", "BADPERPUSDT", "SECUSDT", "BADSPOTUSDT"],
        today=TODAY,
        pcts=[1.0],
        min_history=40,
        mode="expanding",
        entry_delay_bars=1,
    )
    r = built["results"]
    assert r["AAAUSDT"]["status"] == "ok" and r["AAAUSDT"]["info"]["spot_state"] == "ok"
    assert r["BADPERPUSDT"]["status"] == "error:off_hour_bars" and r["BADPERPUSDT"]["stage"] == "perp"
    assert "off-grid" in r["BADPERPUSDT"]["reason"] and "17" not in r["AAAUSDT"].get("reason", "")
    assert r["SECUSDT"]["status"] == "error:bad_timestamp" and "SECUSDT" in r["SECUSDT"]["reason"]
    assert r["BADSPOTUSDT"]["status"] == "ok"  # the perp survives
    assert r["BADSPOTUSDT"]["info"]["spot_state"] == "error:off_hour_bars" and "spot_error" in r["BADSPOTUSDT"]["info"]
    assert r["BADSPOTUSDT"]["spot"] is None and set(built["events"]["symbol"]) >= {"AAAUSDT", "BADSPOTUSDT"}
    s = fd.survivorship(r, built["holdout_start_ms"])
    assert s["symbol_error_counts"] == {"bad_timestamp": 1, "off_hour_bars": 1}
    assert s["spot_error_counts"] == {"off_hour_bars": 1}
    assert s["symbol_error_symbols"]["bad_timestamp"] == ["SECUSDT"]
    tab = s["table"].set_index("symbol")
    assert "BADPERPUSDT" in tab.index and "off-grid" in tab.loc["BADPERPUSDT", "error_reason"]


def test_spot_bars_older_than_the_perp_are_not_loaded_so_the_2018_style_off_grid_stretch_is_harmless():
    """The real archive: spot BTC/ETH/BNB 2018-02 has bars at hh:28:15.787. The perp starts much later; the spot leg survives."""
    files, t0, n = _world_around_2025()
    old = [(ms(2018, 2, 9, 9) + 28 * 60_000 + 15_787 + i * H, 8.0, 9.0, 7.0, 8.5, 1.0, 1e6, 5) for i in range(40)]
    files[bulk.kline_key("spot", "AAAUSDT", "1h", "2018-02")] = CH.kline_zip(old)
    kw = dict(today=TODAY, pcts=[1.0], min_history=40, mode="expanding", entry_delay_bars=1)
    built = fd.build_all(FakeBulk(files), ["AAAUSDT"], **kw)
    res = built["results"]["AAAUSDT"]
    assert res["status"] == "ok" and res["info"]["spot_state"] == "ok"
    assert res["spot"].t0 >= res["perp"].t0 - fd.SPOT_LEAD_H * H  # nothing from 2018 in the grid
    # ... and the same off-grid bars INSIDE the perp history are still an error (recorded, not ignored)
    files2, _, _ = _world_around_2025()
    files2[bulk.kline_key("spot", "AAAUSDT", "1h", "2024-11")] = CH.kline_zip(
        [(ms(2024, 11, 9, 9) + 28 * 60_000 + 15_787 + i * H, 8.0, 9.0, 7.0, 8.5, 1.0, 1e6, 5) for i in range(40)]
    )
    r2 = fd.build_all(FakeBulk(files2), ["AAAUSDT"], **kw)["results"]["AAAUSDT"]
    assert r2["info"]["spot_state"] == "error:off_hour_bars"


def test_holdout_violation_is_never_swallowed_as_a_data_error():
    assert not issubclass(holdout.HoldoutViolation, fd.DATA_ERRORS)
    assert issubclass(KlineGridError, ValueError)  # older callers that catch ValueError keep working


def test_btc_with_a_damaged_file_stops_the_run_with_a_clear_message():
    files, _, _ = _world_around_2025()
    for k in [k for k in files if "usdm" not in k and "/futures/um/monthly/klines/BTCUSDT/" in k]:
        files[k] = CH.kline_zip([(1_700_000_000 + i * 3600, 1, 1, 1, 1, 1.0, 1.0, 1) for i in range(30)])
    with pytest.raises(RuntimeError, match="BTCUSDT is required.*BTCUSDT"):
        fd.build_all(FakeBulk(files), ["AAAUSDT"], today=TODAY, pcts=[1.0], min_history=40, mode="expanding", entry_delay_bars=1)


def test_cli_build_logs_and_writes_the_error_counts_by_reason(tmp_path, capsys):
    files, t0, n = _world_around_2025()
    files[bulk.kline_key("spot", "BADSPOTUSDT", "1h", "2024-11")] = CH.kline_zip(
        [(ms(2024, 11, 3) + i * H + 25 * 60_000, 1, 1, 1, 1, 1.0, 1.0, 1) for i in range(48)]
    )
    fees = FeeBook(
        {"binance": {"usdm": {"maker": 0.0002, "taker": 0.0005, "symbol_overrides": {}}, "spot": {"maker": None, "taker": None, "symbol_overrides": {}}}}
    )
    reg_path = tmp_path / "reg.jsonl"
    out = tmp_path / "out"
    rc = f1cli.main(
        ["all", "--min-history", "40", "--bootstrap", "100", "--workers", "1", "--borrow-rates", "0", "--horizons", "8", "24",
         "--out", str(out), "--symbols", "AAAUSDT", "BADSPOTUSDT"],
        client=FakeBulk(files),
        fees=fees,
        registry_path=reg_path,
        today=TODAY,
    )
    assert rc in (0, None)
    meta = json.loads((out / "meta.json").read_text())
    assert meta["survivorship"]["spot_error_counts"] == {"off_hour_bars": 1}
    cap = capsys.readouterr()
    assert "data errors by reason" in cap.err + cap.out
    assert "spot leg lost" in (out / "report.md").read_text()  # the report names them too
    tab = pd.read_csv(out / "f1_symbols.csv").set_index("symbol")
    assert tab.loc["BADSPOTUSDT", "spot_state"] == "error:off_hour_bars"
    assert reg.verify(reg_path) >= 3  # chain intact: build, report, portfolio all logged
