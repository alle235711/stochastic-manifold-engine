"""End-to-end derive on a synthetic raw tree: outputs A–E, manifest, canonical loader, cut, flags."""

import argparse
import io
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from research.datakit import loader
from research.datakit.hyperliquid_archive import cex, derive, fetch, guard
from research.datakit.hyperliquid_archive.io_utils import write_json_gz_atomic

DAY = 86_400_000
CRASH_PANIC_MS = 1760131200000  # 2025-10-10T21:20:00Z
DAYS = fetch.CRASH_GRID_DAYS


def day_ms(d):
    return fetch.day_to_ms(d)


def zip_klines(day, close, low):
    t0 = day_ms(day)
    rows = "".join(
        f"{t0 + i * 60_000},{close[i]},{close[i]},{low[i]},{close[i]},1,{t0 + i * 60_000 + 59_999},1,1,1,1,0\n"
        for i in range(1440)
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "k.csv", "open_time,open,high,low,close,volume,close_time,quote_volume,count,tbv,tbqv,ignore\n" + rows
        )
    return buf.getvalue()


def candle(t, step, o=100.0, h=101.0, low=99.0, c=100.0, v=10_000.0, n=500):
    return {
        "t": t,
        "T": t + step - 1,
        "s": "X",
        "i": "x",
        "o": str(o),
        "c": str(c),
        "h": str(h),
        "l": str(low),
        "v": str(v),
        "n": n,
    }


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("root")
    out = tmp_path_factory.mktemp("out")
    local = tmp_path_factory.mktemp("local")
    mp = pytest.MonkeyPatch()
    mp.setenv("HL_ARCHIVE_ROOT", str(root))
    write_json_gz_atomic(
        fetch.meta_path(root),
        {
            "universe": [
                {"name": "AAA", "szDecimals": 2, "maxLeverage": 10, "marginTableId": 1},
                {"name": "NAT", "szDecimals": 2, "maxLeverage": 3, "marginTableId": 2, "isDelisted": True},
            ],
            "marginTables": [],
        },
    )
    d1_start = day_ms("2025-07-01")
    for coin in ("AAA", "NAT"):
        rows = [
            candle(d1_start + i * DAY, DAY, v=10_000.0 + (500 if coin == "AAA" else 0)) for i in range(184)
        ]  # 2025-07-01 .. 2025-12-31
        write_json_gz_atomic(
            fetch.candles_path(root, "1d", coin), {"coin": coin, "interval": "1d", "status": "ok", "rows": rows}
        )
        b4 = []
        for d in list(DAYS) + ["2025-09-01"]:
            for k in range(6):
                t = day_ms(d) + k * 14_400_000
                lo = 80.0 if (coin == "AAA" and d == "2025-10-10" and k == 5) else 99.0
                b4.append(candle(t, 14_400_000, low=lo))
        write_json_gz_atomic(
            fetch.candles_path(root, "4h", coin), {"coin": coin, "interval": "4h", "status": "ok", "rows": b4}
        )
        fr = [
            {
                "coin": coin,
                "fundingRate": "0.0000125",
                "premium": "0.00001" if coin == "AAA" else "-0.00001",
                "time": t + 17,
            }
            for t in range(day_ms("2025-10-08"), day_ms("2025-10-15"), 3_600_000)
        ]
        fr += [
            {"coin": coin, "fundingRate": "0.0000125", "premium": "0.0", "time": t + 3}
            for t in range(day_ms("2025-09-01"), day_ms("2025-09-02") + 3_600_000, 3_600_000)
        ]
        write_json_gz_atomic(
            fetch.funding_path(root, coin, day_ms("2025-10-08"), day_ms("2025-10-15")), {"coin": coin, "rows": fr}
        )
    for d in list(DAYS) + ["2025-09-01"]:
        close = np.full(1440, 100.0)
        low = close.copy()
        if d == "2025-10-10":
            low[1280] = 90.0  # 21:20
        for kind in cex.BINANCE_KINDS:
            p = cex.binance_zip_path(root, kind, "AAAUSDT", d)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(zip_klines(d, close, low))
    csv = tmp_path_factory.mktemp("csv") / "h5_days.csv"
    pd.DataFrame(
        {
            "coin": ["AAA", "NAT", "AAA"],
            "day": ["2025-10-10", "2025-10-10", "2025-09-01"],
            "day_ms": [day_ms("2025-10-10"), day_ms("2025-10-10"), day_ms("2025-09-01")],
            "cells": ["C1", "C1", "C1"],
            "n_positions": [1, 1, 1],
        }
    ).to_csv(csv, index=False)
    args = argparse.Namespace(set_name="all", out=out, local_dir=local, trades_dir=None, h5_days=csv)
    assert derive.run(args) == 0
    yield {"root": root, "out": out, "local": local}
    mp.undo()


def test_manifest_lists_every_file_with_a_matching_sha256_and_nothing_reaches_2026(built):
    out = built["out"]
    man = json.loads((out / "MANIFEST.json").read_text())
    assert (
        man["dataset"] == "hl_mark_bracket_v1"
        and man["validation_start_ms"] == guard.VALIDATION_START_MS == 1767225600000
    )
    assert derive.check(argparse.Namespace(out=out)) == 0
    kinds = {f["kind"] for f in man["files"]}
    assert {
        "grid_1m_window",
        "universe_pit",
        "candles_1d_n0",
        "daily_summary",
        "exec_pess",
        "mark_bracket",
        "premium_hourly_diag",
        "symbol_map",
        "unmapped",
        "report",
    } <= kinds
    assert all(f["max_ts"] < guard.LIMIT_MS for f in man["files"] if f.get("max_ts") is not None)
    assert "python -m research.datakit.hyperliquid_archive.derive run" in man["regenerate"]
    assert (out / "MANIFEST.csv").read_text().splitlines()[0] == "role,path,bytes,sha256"
    assert sum(1 for ln in (out / "MANIFEST.csv").read_text().splitlines() if ln.startswith("raw,")) > 20
    assert (
        man["local_only_not_published"] and not (out / man["local_only_not_published"][0]["path"]).exists()
    )  # A of the h5-days stays local
    assert (built["local"] / man["local_only_not_published"][0]["path"]).exists()


def test_the_loader_reads_the_dataset_and_refuses_a_modified_file(built, tmp_path):
    out = built["out"]
    e = loader.load_hl_archive("mark_bracket", root=out)
    assert set(e["coin"]) == {"AAA", "NAT"} | set(
        fetch.MAJORS
    )  # the majors are always part of the crash set (their rows are NaN here: no files)
    assert len(loader.load_hl_archive("mark_bracket", root=out, coins=["AAA"])) < len(e)
    with pytest.raises(loader.DatasetNotFound):
        loader.load_hl_archive("nope", root=out)
    man = json.loads((out / "MANIFEST.json").read_text())
    f = next(x for x in man["files"] if x["kind"] == "daily_summary")
    p = out / f["path"]
    raw = p.read_bytes()
    try:
        p.write_bytes(raw + b"x")
        with pytest.raises(loader.IntegrityError):
            loader.load_hl_archive("daily_summary", root=out)
    finally:
        p.write_bytes(raw)


def test_outputs_e_d_bracket_and_flags(built):
    out = built["out"]
    e = loader.load_hl_archive("mark_bracket", root=out)
    a = e[e["coin"] == "AAA"]
    ok = a[["mark_pess_bar", "mark_pess_sync", "mark_mid", "mark_opt"]].dropna()
    assert (
        len(ok) > 1000
        and (ok["mark_pess_bar"] <= ok["mark_pess_sync"] + 1e-9).all()
        and (ok["mark_pess_sync"] <= ok["mark_mid"] + 1e-9).all()
        and (ok["mark_mid"] <= ok["mark_opt"] + 1e-9).all()
    )
    panic = a[a["ts_ms"] == CRASH_PANIC_MS].iloc[0]
    assert (
        panic["mark_pess_bar"] == 80.0
        and panic["mark_pess_sync"] == 80.0
        and panic["mark_opt"] == 100.0
        and bool(panic["has_cex_reference"])
    )
    n = e[e["coin"] == "NAT"]
    assert (
        n[["mark_pess_bar", "mark_pess_sync", "mark_mid", "mark_opt"]].isna().all().all()
        and not n["has_cex_reference"].any()
    )
    assert (n["hl_4h_low"].notna()).any()  # the HL columns are still there for a coin without a CEX reference
    d = loader.load_hl_archive("exec_pess", root=out)
    pan = d[(d["coin"] == "AAA") & (d["ts_ms"] == CRASH_PANIC_MS)].iloc[0]
    # AAA is the more liquid of the two eligible synthetic coins: tercile of the day before (2025-10-09) = 1 (mid) -> 15
    # bp
    assert pan["exec_pess_bar"] == pytest.approx(80.0 * (1 - 0.0015)) and pan["slip_bp"] == 15.0
    pit = loader.load_hl_archive("universe_pit", root=out)
    assert pit[(pit["coin"] == "AAA") & (pit["day_ms"] == day_ms("2025-10-09"))]["tier_h5"].iloc[0] == 1


def test_output_a_is_the_synchronous_grid_with_the_three_gap_thresholds(built):
    out = built["out"]
    a = loader.load_hl_archive("grid_1m_window", root=out)
    assert (
        len(a) == 12 * 5 * 1440
        and a["ts_ms"].min() == day_ms("2025-10-09")
        and a["ts_ms"].max() == day_ms("2025-10-14") - 60_000
    )
    aa = a[a["coin"] == "AAA"]
    assert (
        aa["valid_g0"].all()
        and (aa["gap_class"] == 0).all()
        and (aa["c3_sources_used"] == "B").all()
        and (aa["c3_total_weight"] == 3.0).all()
    )
    assert {
        "oracle_proxy",
        "binance_perp",
        "okx_perp",
        "bybit_perp",
        "c3_weighted_median",
        "hl_4h_low",
        "hl_4h_close",
        "hl_4h_volume",
        "hl_4h_trades_n",
        "hl_1h_premium",
        "hl_1h_funding",
        "valid_g1",
        "valid_g3",
        "age_index",
    } <= set(a.columns)
    assert aa["okx_perp"].isna().all() and aa["bybit_perp"].isna().all()


def test_b_c_and_the_hourly_diagnostic(built):
    out = built["out"]
    b = loader.load_hl_archive("universe_pit", root=out)
    assert (
        set(b["coin"]) == {"AAA", "NAT"}
        and b[b["coin"] == "NAT"]["is_delisted_meta"].all()
        and not b[b["coin"] == "AAA"]["is_delisted_meta"].any()
    )
    assert (
        (b["n_trades"] > 0).all()
        and b["day_ms"].max() < guard.LIMIT_MS
        and (b["first_trade_day_ms"] == day_ms("2025-07-01")).all()
    )
    c = loader.load_hl_archive("daily_summary", root=out)
    r = c[(c["coin"] == "AAA") & (c["day_ms"] == day_ms("2025-10-10"))].iloc[0]
    assert (
        r["index_min_low"] == 90.0
        and r["index_min_low_ts_ms"] == CRASH_PANIC_MS
        and r["cex_perp_min_low_ts_ms"] == CRASH_PANIC_MS
    )
    assert r["hl_4h_min_low"] == 80.0 and r["hl_1d_low"] == 99.0 and r["n_funding_rows"] == 24
    assert (
        r["funding_sum_day"] == pytest.approx(24 * 0.0000125)
        and r["premium_max"] == pytest.approx(0.00001)
        and r["n_hours_abs_premium_gt_0_005"] == 0
    )
    assert (
        len(c) == 12 * 5 + 1
    )  # 12 crash coins x 5 grid days, plus AAA on 2025-09-01 (NAT's only H5 day is inside the crash grid)
    extra = c[(c["coin"] == "AAA") & (c["day_ms"] == day_ms("2025-09-01"))].iloc[0]
    assert extra["index_min_low"] == 100.0 and extra["n_funding_rows"] == 24
    h = loader.load_hl_archive("premium_hourly_diag", root=out)
    hh = h[(h["coin"] == "AAA") & (h["hour_start_ms"] == day_ms("2025-10-10") + 21 * 3_600_000)].iloc[
        0
    ]  # the hour [21:00, 22:00) holds the panic
    assert (
        hh["hl_low_dev"] == pytest.approx(-0.20)
        and hh["premium_avg"] == pytest.approx(0.00001)
        and 0 <= hh["rho"] < 1e-3
    )
    assert h["hour_start_ms"].max() < guard.LIMIT_MS
