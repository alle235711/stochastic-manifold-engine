"""
Regression for `python -m crypto.events funding` crashing in the summary
(TypeError: ufunc 'isfinite' not supported ...): the event frame of a symbol without events had object columns,
the concat with the other symbols turned every column into object, and np.isfinite refused it.
Also: incomplete events are counted per reason (never filled), listings statistics survive None/NaN, and a rerun
reuses the zip cache. Synthetic data only, no network.
"""

import hashlib
import json
from datetime import date

import httpx
import numpy as np
import pandas as pd
import pytest

import crypto_helpers as H
from crypto import bulk, events
from crypto.fees import FeeBook
from crypto_helpers import HOUR, ms

TODAY = date(2026, 11, 8)  # holdout starts 2026-08-01
HOLDOUT_MS = ms(2026, 8, 1)


# ── helpers ────────────────────────────────────────────────────────────────────────────────────
def _event_frame(rows):
    """rows: dicts with the funding-event fields; anything left out is NaN / `complete`."""
    base = {
        "pct": 1.0,
        "tail": "hi",
        "calc_time": 0,
        "rate": 0.004,
        "entry_ms": 0,
        "day": "2024-01-01",
        "symbol": "X",
    }
    for n in events.FUNDING_HORIZONS_H:
        base.update({f"ret_{n}": np.nan, f"excess_{n}": np.nan, f"carry_long_{n}": 0.0, f"status_{n}": "complete"})
    return pd.DataFrame([{**base, **r} for r in rows])


def _old_style_concat(frames):
    """What the old code did: an empty frame built with columns=... (object dtype) concatenated with real ones."""
    empty = pd.DataFrame([], columns=events.FUNDING_EVENT_COLUMNS)
    return pd.concat([empty] + list(frames), ignore_index=True)


# ── the bug ────────────────────────────────────────────────────────────────────────────────────
def test_old_style_object_frame_is_the_trigger_and_summary_now_survives_it():
    real = _event_frame(
        [
            {"ret_8h": 0.02, "ret_24h": 0.03, "excess_8h": 0.01, "excess_24h": 0.02, "calc_time": 1, "entry_ms": 2},
            {"ret_8h": -0.01, "ret_24h": 0.01, "excess_8h": -0.02, "excess_24h": 0.0, "day": "2024-01-02"},
        ]
    )
    mixed = _old_style_concat([real])
    assert mixed["ret_8h"].dtype == object  # the pathology: np.isfinite(mixed["ret_8h"].to_numpy()) raises
    with pytest.raises(TypeError):
        np.isfinite(mixed["ret_8h"].to_numpy())
    got = events.summarize_funding(mixed, 0.0005, B=50)
    ref = events.summarize_funding(real, 0.0005, B=50)
    assert got == ref  # same numbers as without the empty-frame pollution


def test_none_values_in_object_columns_are_treated_as_missing_not_invented():
    ev = _event_frame(
        [
            {"ret_8h": 0.02, "excess_8h": 0.01, "day": "2024-01-01"},
            {"ret_8h": None, "excess_8h": None, "day": "2024-01-02", "status_8h": "series_end"},
            {"ret_8h": np.nan, "excess_8h": np.nan, "day": "2024-01-03", "status_8h": "gap_in_prices"},
            {"ret_8h": 0.04, "excess_8h": 0.03, "day": "2024-01-04"},
        ]
    )
    ev["ret_8h"] = pd.Series([0.02, None, np.nan, 0.04], dtype=object)  # real None inside object columns
    ev["excess_8h"] = pd.Series([0.01, None, np.nan, 0.03], dtype=object)
    assert ev["ret_8h"].tolist()[1] is None and ev["ret_8h"].dtype == object
    c = events.summarize_funding(ev, None, B=50)["cells"]["p1_hi_8h"]
    assert (c["n_events"], c["n_complete"], c["n_incomplete"]) == (4, 2, 2)
    assert c["incomplete_reasons"] == {"gap_in_prices": 1, "series_end": 1}
    assert c["ret_long"]["mean"] == pytest.approx(0.03)  # only the two complete events
    assert c["fade_price_raw"]["mean"] == pytest.approx(-0.03)  # hi tail -> short
    assert c["fade_price_excess_vs_baseline"]["mean"] == pytest.approx(-0.02)
    assert c["fade_total_gross_mean"] == pytest.approx(-0.03)  # carry is 0 in this fixture
    assert c["fade_total_net_mean"] is None  # unknown fee -> no net figure
    # 24h horizon: every return is NaN in the fixture -> no statistic at all, not zeros
    c24 = events.summarize_funding(ev, None, B=50)["cells"]["p1_hi_24h"]
    assert c24["n_complete"] == 0 and c24["ret_long"]["mean"] is None and c24["fade_total_gross_mean"] is None


def test_garbage_in_a_numeric_column_raises_instead_of_becoming_nan():
    ev = _event_frame([{"ret_8h": 0.01}]).astype({"ret_8h": object})
    ev.loc[0, "ret_8h"] = "abc"
    with pytest.raises(ValueError):
        events.summarize_funding(ev, None, B=10)


@pytest.mark.parametrize("n_complete", [0, 1])
def test_all_incomplete_and_single_event(n_complete):
    r = {"ret_8h": 0.05, "excess_8h": 0.04} if n_complete else {"status_8h": "holdout_cut"}
    ev = _event_frame([r])
    c = events.summarize_funding(ev, 0.0005, B=50)["cells"]["p1_hi_8h"]
    assert c["n_events"] == 1 and c["n_complete"] == n_complete
    if n_complete:
        assert c["ret_long"]["mean"] == pytest.approx(0.05) and c["ret_long"]["mean_lo"] is None  # 1 cluster: no CI
        assert c["fade_total_net_mean"] == pytest.approx(-0.05 - 0.001)
        assert c["incomplete_reasons"] == {}
    else:
        assert c["ret_long"]["mean"] is None and c["fade_total_net_mean"] is None
        assert c["incomplete_reasons"] == {"holdout_cut": 1}


def test_no_events_at_all_gives_an_empty_typed_summary():
    out = events.summarize_funding(events.empty_funding_events(), 0.0005, B=10)
    assert out["cells"] == {} and out["incomplete_by_reason"] == {} and out["round_trip_taker_cost"] == 0.001
    ev = events.empty_funding_events()
    assert ev["ret_8h"].dtype == np.float64 and ev["calc_time"].dtype == np.int64
    assert events.summarize_funding(pd.DataFrame(columns=events.FUNDING_EVENT_COLUMNS), None, B=10)["cells"] == {}


def test_nan_without_a_reason_is_labelled_not_dropped():
    ev = _event_frame([{"ret_8h": np.nan}]).drop(columns=["status_8h", "status_24h"])  # e.g. a CSV of an old version
    c = events.summarize_funding(ev, None, B=10)["cells"]["p1_hi_8h"]
    assert c["incomplete_reasons"] == {"unclassified_nan": 1}
    # a `complete` label on a NaN return is a mismatch, reported as such
    ev2 = _event_frame([{"ret_8h": np.nan, "status_8h": "complete"}])
    assert events.summarize_funding(ev2, None, B=10)["cells"]["p1_hi_8h"]["incomplete_reasons"] == {
        "unclassified_nan": 1
    }


def test_reason_totals_add_up_across_cells():
    ev = _event_frame(
        [
            {"ret_8h": 0.01, "excess_8h": 0.0, "ret_24h": 0.02, "excess_24h": 0.0},
            {"status_8h": "series_end", "status_24h": "series_end"},
            {"status_8h": "gap_in_prices", "status_24h": "series_end", "day": "2024-01-05"},
        ]
    )
    s = events.summarize_funding(ev, None, B=10)
    n_incomplete = sum(c["n_incomplete"] for c in s["cells"].values())
    assert sum(s["incomplete_by_reason"].values()) == n_incomplete == 4
    assert s["incomplete_by_reason"] == {"gap_in_prices": 1, "series_end": 3}


# ── reasons for missing forward returns ──────────────────────────────────────────────────────
def test_forward_returns_with_reason_distinguishes_end_gap_entry_and_holdout():
    px = {t * HOUR: 100.0 + t for t in range(0, 50) if t != 20 and t != 30}  # holes at 20 and 30, last bar = 49
    entries = [0, 5, 12, 19, 20, 25, 45, 49, 60]
    ret, why = events.forward_returns_with_reason(px, [e * HOUR for e in entries], 8, holdout_start_ms=None)
    assert dict(zip(entries, why)) == {
        0: "complete",  # 0 -> 8
        5: "complete",  # 5 -> 13
        12: "gap_in_prices",  # 12 -> 20: exit bar missing inside the series
        19: "complete",  # 19 -> 27
        20: "no_entry_bar",  # entry bar missing inside the series
        25: "complete",  # 25 -> 33 (both exist)
        45: "series_end",  # 45 -> 53 runs past the last bar (49)
        49: "series_end",
        60: "series_end",  # entry itself past the end
    }
    assert np.isnan(ret[entries.index(12)]) and np.isnan(ret[entries.index(60)])
    assert ret[0] == pytest.approx(108.0 / 100.0 - 1)
    # same data, but the loaded prices stop at the holdout boundary -> holdout_cut instead of series_end
    px2 = {t * HOUR: 100.0 + t for t in range(0, 50)}
    _, why2 = events.forward_returns_with_reason(px2, [45 * HOUR], 8, holdout_start_ms=50 * HOUR)
    assert why2 == ["holdout_cut"]
    _, why3 = events.forward_returns_with_reason(px2, [45 * HOUR], 8, holdout_start_ms=500 * HOUR)
    assert why3 == ["series_end"]  # the data end well before the boundary: a delisting / archive end
    # the plain helper keeps its contract
    np.testing.assert_array_equal(events.forward_returns(px2, [0, 45 * HOUR], 8), np.array([108 / 100 - 1, np.nan]))


def test_symbol_without_extremes_returns_a_typed_empty_frame():
    t0 = ms(2024, 1, 1)
    rates = pd.DataFrame({"calc_time": [t0 + i * 8 * HOUR for i in range(400)], "rate": [0.0001] * 400})
    px = {t0 + i * HOUR: 100.0 + i for i in range(1300)}
    ev = events.funding_symbol_events(
        rates, px, pcts=[1.0], min_history=270, mode="expanding", entry_delay_bars=1, holdout_start_ms=HOLDOUT_MS
    )
    assert len(ev) == 0 and list(ev.columns) == events.FUNDING_EVENT_COLUMNS
    assert ev["ret_8h"].dtype == np.float64 and pd.api.types.is_string_dtype(ev["status_8h"])
    # concatenated with a non-empty frame the numeric columns stay float
    real = _event_frame([{"ret_8h": 0.01, "excess_8h": 0.0, "calc_time": 3, "entry_ms": 4}])
    both = pd.concat([ev, real], ignore_index=True)
    assert both["ret_8h"].dtype == np.float64 and np.isfinite(both["ret_8h"].to_numpy()).all()


# ── listings: same class of problem ──────────────────────────────────────────────────────────
def _lrow(i, ret=0.02, bench="x"):
    cell = {"ret": ret, "max_runup": 0.05, "max_drawdown": -0.01, "quote_volume": 10.0, "exit_stale_min": 0.0}
    if bench != "x":
        cell["bench_ret"] = bench
    return {
        "symbol": f"S{i}",
        "status": "ok",
        "entry_ms": ms(2024, 1, 1 + i),
        "1h": dict(cell),
        "24h": None,
        "7d": dict(cell) if i == 0 else None,
    }


def test_summarize_listings_with_none_nan_missing_and_degenerate_inputs():
    rows = [_lrow(0, 0.02, None), _lrow(1, 0.04, 0.01), _lrow(2, 0.06, float("nan"))]
    s = events.summarize_listings(rows, 0.0005, B=50)
    h1 = s["horizons"]["1h"]
    assert h1["n_complete"] == 3 and h1["ret"]["mean"] == pytest.approx(0.04)
    assert h1["ret_excess_vs_btc"]["n"] == 1.0 and h1["ret_excess_vs_btc"]["mean"] == pytest.approx(0.03)
    assert h1["net_mean_after_taker_rt"] == pytest.approx(0.04 - 0.001)
    h24 = s["horizons"]["24h"]  # nothing complete at 24h
    assert h24["n_complete"] == 0 and h24["n_incomplete"] == 3 and h24["ret"]["mean"] is None
    assert h24["net_mean_after_taker_rt"] is None and h24["mean_max_runup"] is None
    # zero rows / only failed symbols / a single symbol
    assert events.summarize_listings([], 0.0005, B=10)["horizons"]["1h"]["n_complete"] == 0
    failed = [{"symbol": "A", "status": "no_full_minute"}]
    assert events.summarize_listings(failed, None, B=10)["n_symbols_ok"] == 0
    one = events.summarize_listings([_lrow(0, 0.02, None)], None, B=10)["horizons"]["7d"]
    assert one["n_complete"] == 1 and one["ret"]["mean"] == pytest.approx(0.02) and one["ret"]["mean_lo"] is None
    md = events.render_listings_md(s, {"quote": "USDT", "holdout_start": "2026-08-01"})
    assert "incomplete" in md


# ── end to end: CLI on synthetic data + cache reuse ──────────────────────────────────────────
def _funding_files(sym, first_ms, n, spike_idx, klines_end_ms, rate=0.0001, spike=0.004):
    """Monthly funding files (n 8h settlements from first_ms) and monthly 1h klines until klines_end_ms (excl.)."""
    files, by_month = {}, {}
    for i in range(n):
        t = first_ms + i * 8 * HOUR
        r = spike if i == spike_idx else rate
        by_month.setdefault(pd.Timestamp(t, unit="ms").strftime("%Y-%m"), []).append((t, 8, r))
    for m, rows in by_month.items():
        files[bulk.funding_key(sym, m)] = H.funding_zip(rows)
    byk, t, i = {}, first_ms, 0
    while t < klines_end_ms:
        byk.setdefault(pd.Timestamp(t, unit="ms").strftime("%Y-%m"), []).append(
            (t, 100 + i, 100 + i + 1, 100 + i, 100 + i + 1, 1, 1, 1)
        )
        t += HOUR
        i += 1
    for m, rows in byk.items():
        files[bulk.kline_key("usdm", sym, "1h", m)] = H.kline_zip(rows)
    return files


def _world():
    files = {}
    t24 = ms(2024, 1, 1)
    # QUIET: no extremes at all -> a symbol with an EMPTY event frame (the trigger of the bug)
    files.update(_funding_files("QUIETUSDT", t24, 366, -1, ms(2024, 6, 1)))
    # SPIKE: a complete event
    files.update(_funding_files("SPIKEUSDT", t24, 366, 320, ms(2024, 6, 1)))
    # END: spike at the end of a price series that stops 5 h later (delisting-like) -> series_end
    end_t = t24 + 360 * 8 * HOUR
    files.update(_funding_files("ENDUSDT", t24, 366, 360, end_t + 5 * HOUR))
    # HOLD: last July settlement spikes, prices loaded only up to the holdout boundary -> holdout_cut
    first = ms(2025, 12, 20)
    n = (HOLDOUT_MS - first) // (8 * HOUR)
    files.update(_funding_files("HOLDUSDT", first, n, n - 1, HOLDOUT_MS))
    # LATE: only holdout data
    files[bulk.funding_key("LATEUSDT", "2026-09")] = H.funding_zip([(ms(2026, 9, 1), 8, 0.0001)])
    return files


class _Bucket:
    """httpx MockTransport serving the S3 index + files + .CHECKSUM from a dict; counts what is served."""

    def __init__(self, files):
        self.files, self.served, self.not_found, self.index_calls = dict(files), [], [], 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.host.startswith("s3-"):
            self.index_calls += 1
            prefix, delim = req.url.params.get("prefix", ""), req.url.params.get("delimiter")
            ns = 'xmlns="http://s3.amazonaws.com/doc/2006-03-01/"'
            keys = sorted(k for k in self.files if k.startswith(prefix))
            if delim:
                rests = [k[len(prefix) :] for k in keys]
                pre = sorted({prefix + r.split("/", 1)[0] + "/" for r in rests if "/" in r})
                body = "".join(f"<CommonPrefixes><Prefix>{p}</Prefix></CommonPrefixes>" for p in pre)
            else:
                body = "".join(f"<Contents><Key>{k}</Key></Contents>" for k in keys)
            xml = f"<ListBucketResult {ns}><IsTruncated>false</IsTruncated>{body}</ListBucketResult>"
            return httpx.Response(200, text=xml)
        key = req.url.path.lstrip("/")
        if key.endswith(".CHECKSUM"):
            data = self.files.get(key[: -len(".CHECKSUM")])
            if data is None:
                return httpx.Response(404)
            return httpx.Response(200, text=f"{hashlib.sha256(data).hexdigest()}  f.zip\n")
        if key in self.files:
            self.served.append(key)
            return httpx.Response(200, content=self.files[key])
        self.not_found.append(key)
        return httpx.Response(404)


def _run_cli(tmp_path, bucket, name, cache):
    client = bulk.BulkClient(cache_dir=cache, transport=httpx.MockTransport(bucket), sleep=lambda s: None)
    fees = FeeBook({"binance": {"usdm": {"maker": None, "taker": 0.0005, "symbol_overrides": {}}}})
    out = tmp_path / name
    rc = events.main(
        ["funding", "--pcts", "1", "--bootstrap", "100", "--workers", "1", "--out", str(out)],
        client=client,
        fees=fees,
        registry_path=tmp_path / "reg.jsonl",
        today=TODAY,
    )
    assert rc == 0
    return out, client


def test_funding_cli_end_to_end_reasons_in_report_and_cache_reuse(tmp_path):
    bucket = _Bucket(_world())
    cache = tmp_path / "cache"
    out, c1 = _run_cli(tmp_path, bucket, "run1", cache)

    csv = pd.read_csv(out / "funding_events.csv")
    assert set(csv["symbol"]) == {"SPIKEUSDT", "ENDUSDT", "HOLDUSDT"}  # QUIET has none, LATE is holdout-only
    assert csv["ret_8h"].dtype == np.float64
    summ = json.loads((out / "summary.json").read_text())
    cell8, cell24 = summ["cells"]["p1_hi_8h"], summ["cells"]["p1_hi_24h"]
    assert cell8["n_events"] == 3 and cell8["n_complete"] == 1
    assert cell8["incomplete_reasons"] == {"holdout_cut": 1, "series_end": 1}
    assert cell24["incomplete_reasons"] == {"holdout_cut": 1, "series_end": 1}
    assert summ["incomplete_by_reason"] == {"holdout_cut": 2, "series_end": 2}
    # the complete event is the only one entering the statistics, and its value is the exact one
    h = (ms(2024, 1, 1) + 320 * 8 * HOUR - ms(2024, 1, 1)) // HOUR + 1
    assert cell8["ret_long"]["mean"] == pytest.approx((100 + h + 8) / (100 + h) - 1)
    assert cell8["ret_long"]["n"] == 1.0
    assert summ["symbol_status"]["QUIETUSDT"] == "ok"
    assert summ["symbol_status"]["LATEUSDT"] == "no_allowed_funding_months"
    md = (out / "report.md").read_text()
    assert "Incomplete events" in md and "holdout_cut" in md and "series_end" in md
    assert "symbol status counts" in md and "EXPLORATORY" in md
    assert not [k for k in bucket.served + bucket.not_found if "2026-09" in k or "2026-08" in k]  # holdout never asked

    # rerun of the same command: every zip comes from the cache, nothing is downloaded again
    n_before, served_before = c1.downloads, len(bucket.served)
    out2, c2 = _run_cli(tmp_path, bucket, "run2", cache)
    assert c2.downloads == 0 and len(bucket.served) == served_before and n_before > 0
    assert (out2 / "summary.json").read_text() == (out / "summary.json").read_text()


def test_funding_cli_with_no_events_or_no_symbols_still_writes_a_report(tmp_path):
    files = _funding_files("QUIETUSDT", ms(2024, 1, 1), 366, -1, ms(2024, 6, 1))
    out, _ = _run_cli(tmp_path, _Bucket(files), "quiet", None)
    summ = json.loads((out / "summary.json").read_text())
    assert summ["cells"] == {} and summ["incomplete_by_reason"] == {}
    assert (out / "funding_events.csv").exists() and "Incomplete events" in (out / "report.md").read_text()
