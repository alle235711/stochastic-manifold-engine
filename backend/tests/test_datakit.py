# flake8: noqa: E501  (long assertions)
"""
research/datakit — frozen exploratory dataset (export + the only loader). Synthetic in-memory archive, no network.

Covers: ms and µs timestamps equivalent across 2025-01-01; the holdout (never downloaded, never read, never caught);
the loader refusing validation without a frozen registered trial and annotating every validation access; rows expected
vs rows written; sha256 of every file; discards with reason; declared gaps / duplicates; phase B (metrics) incl. the
discovery-only selection and a declared failed day; files <= 90 MB; no timestamp >= 2026-08-01 in the manifest; the
loader as the only reader of the parquet files. A last test checks BTCUSDT / ETHUSDT / BNBUSDT (24 bars per day or
declared gaps) on the real export when `backend/data/datakit/out/explore_v1` exists (skipped otherwise).
"""

import ast
import json
import re
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pyarrow")

from crypto import bulk, holdout  # noqa: E402
from research import registry  # noqa: E402
from research.datakit import export as ex  # noqa: E402
from research.datakit import layout as L  # noqa: E402
from research.datakit import loader  # noqa: E402

from crypto_helpers import FakeBulk, ms, zip_csv  # noqa: E402

H = L.HOUR_MS
TODAY = date(2026, 11, 12)
CUT_MS = L.day_ms(L.CUTOFF)
EPOCH0 = ms(2020, 1, 1)


# ── synthetic archive ───────────────────────────────────────────────────────────────────────────────────
def months(first: str, last: str):
    y, m = int(first[:4]), int(first[5:])
    while f"{y:04d}-{m:02d}" <= last:
        yield f"{y:04d}-{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def month_bounds(m: str):
    y, mo = int(m[:4]), int(m[5:])
    ny, nm = (y + 1, 1) if mo == 12 else (y, mo + 1)
    return ms(y, mo, 1), ms(ny, nm, 1)


def kline_month(m, *, micro=False, header=False, drop=(), dup_first=False, qv=1.0, limit=None, t_shift=0):
    t0, t1 = month_bounds(m)
    f = 1000 if micro else 1
    lines = []
    if header:
        lines.append(
            "open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,"
            "taker_buy_quote_volume,ignore"
        )
    for t in range(t0, t1, H):
        if t in drop:
            continue
        k = (t - EPOCH0) // H
        o = 100 + 0.01 * k
        tt = t + t_shift
        lines.append(
            f"{tt * f},{o},{o + 1},{o - 1},{o + 0.5},{10 + k % 7},{(tt + H - 1) * f},{qv * (1000 + k % 11)},"
            f"{50 + k % 5},{3 + k % 3},{300.5 + k % 3},0"
        )
        if limit and len(lines) - int(header) >= limit:
            break
    if dup_first and len(lines) > 1:
        lines.append(lines[1 if header else 0])
    return zip_csv("k.csv", "\n".join(lines) + "\n")


def funding_month(m, interval=8, header=True):
    t0, t1 = month_bounds(m)
    lines = ["calc_time,funding_interval_hours,last_funding_rate"] if header else []
    for i, t in enumerate(range(t0, t1, interval * H)):
        lines.append(f"{t + (2 if i % 3 == 0 else 0)},{interval},{0.0001 * ((i % 5) - 2)}")
    return zip_csv("f.csv", "\n".join(lines) + "\n")


def metrics_day(day: str, hours=3):
    lines = ["create_time,symbol,sum_open_interest,sum_open_interest_value,count_toptrader_long_short_ratio,"
             "sum_toptrader_long_short_ratio,count_long_short_ratio,sum_taker_long_short_vol_ratio"]
    for h in range(hours):
        for k in range(12):
            v = h * 12 + k
            row = f"{day} {h:02d}:{k * 5:02d}:00,X,{1000 + v},{2000 + v},1.{v:02d},1.{v:02d},1.5,0.9"
            lines.append(row)
            if k == 0:
                lines.append(row)  # the archive repeats some snapshots
    return zip_csv("m.csv", "\n".join(lines) + "\n")


def add(files, key, data):
    files[key] = data
    files[key + ".CHECKSUM"] = b"x  x"


def build_archive():
    files = {}
    all_m = list(months("2024-07", "2026-07"))
    # AAAUSDT: full history, spot twin (µs from 2025-01), funding, a 2026-08 month that must never be fetched
    for m in all_m + ["2026-08", "2026-09"]:
        add(files, bulk.kline_key("usdm", "AAAUSDT", "1h", m), kline_month(m, header=(m[-1] in "13579"), qv=3.0))
        add(files, bulk.funding_key("AAAUSDT", m), funding_month(m))
    for m in all_m:
        add(files, bulk.kline_key("spot", "AAAUSDT", "1h", m), kline_month(m, micro=m >= "2025-01"))
    # BBBUSDT: ends 2025-06 (delisted), 5 missing hours in 2024-10, one repeated row in 2024-11, funding 8h -> 4h
    drop = {ms(2024, 10, 3, 4) + i * H for i in range(5)}
    for m in months("2024-07", "2025-06"):
        add(
            files,
            bulk.kline_key("usdm", "BBBUSDT", "1h", m),
            kline_month(m, drop=drop if m == "2024-10" else (), dup_first=(m == "2024-11"), qv=2.5),
        )
        add(files, bulk.funding_key("BBBUSDT", m), funding_month(m, interval=8 if m < "2025-01" else 4))
    # 1000DDDUSDT: spot twin is DDDUSDT
    for m in months("2024-07", "2025-02"):
        add(files, bulk.kline_key("usdm", "1000DDDUSDT", "1h", m), kline_month(m, qv=2.0))
        add(files, bulk.kline_key("spot", "DDDUSDT", "1h", m), kline_month(m, micro=m >= "2025-01"))
    # SONYUSDT is in crypto/tradfi_map.json
    for m in months("2025-01", "2025-08"):
        add(files, bulk.kline_key("usdm", "SONYUSDT", "1h", m), kline_month(m))
    # discards: 4 months only, 6 files with too few rows, delivery contract, USDC quote, timestamps nonsense
    for m in months("2025-01", "2025-04"):
        add(files, bulk.kline_key("usdm", "CCCUSDT", "1h", m), kline_month(m))
    for m in months("2025-01", "2025-06"):
        add(files, bulk.kline_key("usdm", "GGGUSDT", "1h", m), kline_month(m, limit=100))
    for m in months("2025-01", "2025-06"):
        add(files, bulk.kline_key("usdm", "EEEUSDT_250627", "1h", m), kline_month(m))
        add(files, bulk.kline_key("usdm", "FFFUSDC", "1h", m), kline_month(m))
    for m in months("2025-01", "2025-06"):
        data = kline_month(m, t_shift=10**13) if m == "2025-03" else kline_month(m)
        add(files, bulk.kline_key("usdm", "HHHUSDT", "1h", m), data)
    # metrics (phase B): AAA with duplicated snapshots, a day on/after the cut-off, a corrupt day
    for d in ("2024-09-01", "2024-09-02", "2026-07-31", "2026-08-01", "2026-08-02"):
        add(files, f"data/futures/um/daily/metrics/AAAUSDT/AAAUSDT-metrics-{d}.zip", metrics_day(d))
    add(files, "data/futures/um/daily/metrics/AAAUSDT/AAAUSDT-metrics-2024-09-03.zip", b"not a zip")
    for d in ("2024-09-01",):
        add(files, f"data/futures/um/daily/metrics/BBBUSDT/BBBUSDT-metrics-{d}.zip", metrics_day(d))
    return files


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("datakit")
    out, state = root / "explore_v1", root / "explore_v1.state"
    out.mkdir()
    client = FakeBulk(build_archive())
    failures = ex.run_phase_a(client, out, state, today=TODAY, workers=2)
    man = ex.assemble(out, state, today=TODAY, argv=["--phase", "A"])
    return {"root": root, "out": out, "state": state, "client": client, "failures": failures, "manifest": man}


@pytest.fixture(scope="module")
def built_b(built):
    out, state, client = built["out"], built["state"], built["client"]
    fails = ex.run_phase_b(client, out, state, today=TODAY, workers=2, top_n=2)
    man = ex.assemble(out, state, today=TODAY, argv=["--phase", "all"])
    return {**built, "failures_b": fails, "manifest": man}


# ── timestamps: ms and µs ───────────────────────────────────────────────────────────────────────────────
def test_ms_and_us_files_are_equivalent_and_continuous_across_2025_01_01():
    a = pd.concat([ex.parse_klines_full(kline_month(m), what="ms") for m in months("2024-12", "2025-01")])
    b = pd.concat(
        [ex.parse_klines_full(kline_month(m, micro=m >= "2025-01"), what="mixed") for m in months("2024-12", "2025-01")]
    )
    pd.testing.assert_frame_equal(a.reset_index(drop=True), b.reset_index(drop=True))
    assert a["open_time"].diff().dropna().eq(H).all()
    assert (a["close_time"] - a["open_time"]).eq(H - 1).all()  # close_time µs -> ms floor, too
    assert list(a.columns) == list(bulk.KLINE_COLS)  # all 12 columns, taker volumes included
    assert {str(t) for t in a.dtypes[list(ex.FLOAT_KLINE)]} == {"float64"}


def test_exported_spot_across_the_2025_unit_switch_has_no_gap_and_ms_times(built):
    meta = built["manifest"]["symbols"]["AAAUSDT"][L.KLINE_SPOT]
    assert meta["gaps"] == [] and meta["off_grid_rows"] == 0 and meta["spot_symbol"] == "AAAUSDT"
    df = loader.load(L.KLINE_SPOT, ["AAAUSDT"], "validation", trial_id=_trial(built), root=built["out"],
                     registry_path=built["root"] / "reg.jsonl", today=TODAY)
    assert df["open_time"].min() == ms(2025, 1, 1) and df["open_time"].max() < CUT_MS


# ── holdout ─────────────────────────────────────────────────────────────────────────────────────────────
def test_nothing_from_2026_08_is_requested_or_written(built):
    fetched = built["client"].fetched
    assert fetched and not [k for k in fetched if re.search(r"-2026-(0[89]|1[0-2])", k)]
    assert not [k for k in fetched if "2026-08-0" in k]  # incl. the daily metrics keys
    assert max(f["last_ts"] for f in built["manifest"]["files"]) < CUT_MS


def test_export_month_in_holdout_raises_and_is_not_swallowed(tmp_path):
    key = bulk.kline_key("usdm", "AAAUSDT", "1h", "2026-08")
    client = FakeBulk({key: kline_month("2026-08")})
    with pytest.raises(holdout.HoldoutViolation):
        ex.export_monthly_kind(client, tmp_path, L.KLINE_PERP, "AAAUSDT", {"2026-08": key}, today=TODAY)
    assert client.fetched == []  # refused BEFORE the request


def test_parsed_timestamp_in_holdout_stops_the_whole_run(tmp_path):
    files = {}
    for m in months("2025-01", "2025-12"):  # a 2025 file that (wrongly) carries August-2026 rows
        add(files, bulk.kline_key("usdm", "ZZZUSDT", "1h", m), kline_month(m, t_shift=CUT_MS - ms(2025, 1, 1) if m == "2025-12" else 0))
    with pytest.raises(holdout.HoldoutViolation):
        ex.run_phase_a(FakeBulk(files), tmp_path / "o", tmp_path / "s", today=TODAY, workers=1)


def test_period_months_follow_the_guard_and_end_in_2026_07():
    ms_ = ex.period_months(TODAY)
    assert ms_[0] == "2020-01" and ms_[-1] == "2026-07" and "2026-08" not in ms_
    with pytest.raises(ex.ExportError):
        ex.period_months(date(2026, 9, 15))  # rolling guard earlier than the frozen one: refuse


def test_loader_raises_holdout_violation_on_a_tampered_file_and_never_catches_it(built, tmp_path):
    out = tmp_path / "copy"
    shutil.copytree(built["out"], out)
    f = next(x for x in built["manifest"]["files"] if x["kind"] == L.KLINE_PERP and x["symbol"] == "AAAUSDT"
             and x["year"] == 2026)
    p = out / f["path"]
    df = pd.read_parquet(p)
    df.loc[df.index[-1], "open_time"] = CUT_MS + H
    df.to_parquet(p, index=False)
    with pytest.raises(holdout.HoldoutViolation):
        loader.load(L.KLINE_PERP, ["AAAUSDT"], "validation", trial_id=_trial(built), root=out, verify=False,
                    registry_path=built["root"] / "reg.jsonl", today=TODAY)
    with pytest.raises(loader.IntegrityError):  # with the sha256 check the same file is refused earlier
        loader.load(L.KLINE_PERP, ["AAAUSDT"], "validation", trial_id=_trial(built), root=out,
                    registry_path=built["root"] / "reg.jsonl", today=TODAY)


def test_loader_refuses_when_the_clock_makes_the_guard_stricter(built):
    with pytest.raises(holdout.HoldoutViolation):
        loader.load(L.KLINE_PERP, ["AAAUSDT"], "validation", trial_id="x", root=built["out"], today=date(2026, 9, 1))


# ── loader: periods and trials ──────────────────────────────────────────────────────────────────────────
def _trial(built, frozen=True, name="t"):
    reg = built["root"] / "reg.jsonl"
    e = registry.append_trial(
        f"study_{name}", label="exploratory", metrics={}, config={"frozen": frozen, "name": name}, path=reg,
        git={"git_commit": None, "git_dirty": None},
    )
    return e["entry_hash"]


def test_discovery_is_the_default_and_only_rows_before_2025(built):
    df = loader.load(L.KLINE_PERP, root=built["out"], today=TODAY)
    assert df["open_time"].min() >= L.PERIODS["discovery"][0] and df["open_time"].max() < ms(2025, 1, 1)
    assert list(df.columns)[0] == "symbol" and set(df["symbol"]) >= {"AAAUSDT", "BBBUSDT"}
    assert df.equals(df.sort_values(["symbol", "open_time"], kind="stable").reset_index(drop=True))
    only = loader.load(L.FUNDING, ["BBBUSDT"], root=built["out"], today=TODAY)
    assert set(only["symbol"]) == {"BBBUSDT"} and only["calc_time"].max() < ms(2025, 1, 1)


def test_validation_without_trial_raises_typed_error(built):
    with pytest.raises(loader.ValidationTrialRequired):
        loader.load(L.KLINE_PERP, period="validation", root=built["out"], today=TODAY)


def test_validation_with_unknown_or_unfrozen_trial_raises(built):
    reg = built["root"] / "reg.jsonl"
    with pytest.raises(loader.ValidationTrialInvalid, match="not an entry"):
        loader.load(L.KLINE_PERP, period="validation", trial_id="0" * 64, root=built["out"], registry_path=reg,
                    today=TODAY)
    with pytest.raises(loader.ValidationTrialInvalid, match="not frozen"):
        loader.load(L.KLINE_PERP, period="validation", trial_id=_trial(built, frozen=False, name="open"),
                    root=built["out"], registry_path=reg, today=TODAY)


def test_validation_with_frozen_trial_returns_validation_rows_and_annotates_the_registry(built):
    reg = built["root"] / "reg2.jsonl"
    e = registry.append_trial("preregistered", label="confirmatory", metrics={}, config={"frozen": True},
                              path=reg, git={"git_commit": None, "git_dirty": None})
    df = loader.load(L.KLINE_PERP, ["AAAUSDT", "BBBUSDT"], "validation", trial_id=e["entry_hash"],
                     root=built["out"], registry_path=reg, today=TODAY)
    assert df["open_time"].min() >= ms(2025, 1, 1) and df["open_time"].max() < CUT_MS
    acc = [x for x in registry.read_trials(reg) if x["study"] == loader.ACCESS_STUDY]
    assert len(acc) == 1 and registry.verify(reg) == 2
    a = acc[0]
    assert a["config"]["trial_id"] == e["entry_hash"] and a["config"]["symbols"] == ["AAAUSDT", "BBBUSDT"]
    assert a["ts"] and a["label"] == "confirmatory" and a["config"]["kind"] == L.KLINE_PERP
    # an access annotation is not a trial, and neither is a trial of a broken chain
    with pytest.raises(loader.ValidationTrialInvalid, match="annotation"):
        loader.load(L.KLINE_PERP, period="validation", trial_id=a["entry_hash"], root=built["out"],
                    registry_path=reg, today=TODAY)
    lines = reg.read_text().splitlines()
    reg.write_text("\n".join([lines[0].replace("preregistered", "tampered")] + lines[1:]) + "\n")
    with pytest.raises(loader.ValidationTrialInvalid, match="chain"):
        loader.load(L.KLINE_PERP, period="validation", trial_id=e["entry_hash"], root=built["out"],
                    registry_path=reg, today=TODAY)


def test_validation_returns_nothing_if_the_access_cannot_be_logged(built, monkeypatch):
    trial = _trial(built, name="ro")

    def boom(*a, **k):
        raise OSError("registry not writable")

    monkeypatch.setattr(loader.registry, "append_trial", boom)
    with pytest.raises(OSError):
        loader.load(L.KLINE_PERP, ["AAAUSDT"], "validation", trial_id=trial, root=built["out"],
                    registry_path=built["root"] / "reg.jsonl", today=TODAY)


def test_unknown_kind_period_symbol_and_missing_dataset(built, tmp_path):
    with pytest.raises(ValueError):
        loader.load("nope", root=built["out"])
    with pytest.raises(ValueError):
        loader.load(L.KLINE_PERP, period="all", root=built["out"])
    with pytest.raises(loader.UnknownSymbolError):
        loader.load(L.KLINE_PERP, ["NOPEUSDT"], root=built["out"], today=TODAY)
    with pytest.raises(loader.DatasetNotFound):
        loader.load(L.KLINE_PERP, root=tmp_path)


# ── export: rows, sha256, declared gaps, discards ────────────────────────────────────────────────────────
def test_phase_a_closed_with_no_failures_and_universe_as_expected(built):
    man = built["manifest"]
    assert built["failures"] == [] and man["phases"]["A"]["closed"]
    uni = pd.read_csv(built["out"] / "universe.csv")
    assert list(uni.columns[:5]) == ["symbol", "first_ts", "last_ts", "delisted", "tradfi"]
    assert set(uni["symbol"]) == {"1000DDDUSDT", "AAAUSDT", "BBBUSDT", "SONYUSDT"}
    row = uni.set_index("symbol")
    assert bool(row.loc["BBBUSDT", "delisted"]) and not bool(row.loc["AAAUSDT", "delisted"])
    assert bool(row.loc["SONYUSDT", "tradfi"]) and not bool(row.loc["AAAUSDT", "tradfi"])
    assert row.loc["AAAUSDT", "first_ts"] == "2024-07-01T00:00:00Z" and row.loc["AAAUSDT", "last_ts"] == "2026-07-31T23:00:00Z"
    u = man["universe"]
    assert (u["n_symbols"], u["n_active"], u["n_delisted"]) == (4, 1, 3) and u["n_with_spot"] == 2


def test_discards_carry_their_reason(built):
    d = {(x["symbol"], x["scope"]): x["reason"] for x in built["manifest"]["discarded"]}
    assert d[("EEEUSDT_250627", "symbol")] == "delivery_contract"
    assert d[("FFFUSDC", "symbol")] == "non_usdt_quote"
    assert d[("CCCUSDT", "symbol")] == "lt_6_months" and d[("GGGUSDT", "symbol")] == "lt_6_months"
    assert d[("HHHUSDT", "symbol")] == "bad_timestamp"
    assert built["manifest"]["discard_counts"]["symbol:lt_6_months"] == 2
    assert not (built["out"] / "klines_perp" / "GGGUSDT").exists()  # nothing written for a discarded symbol


def test_rows_expected_equal_rows_written_and_sha256_matches(built):
    import pyarrow.parquet as pq

    man = built["manifest"]
    assert man["files"]
    for f in man["files"]:
        p = built["out"] / f["path"]
        assert pq.read_metadata(p).num_rows == f["rows"] and ex.sha256_file(p) == f["sha256"]
        assert p.stat().st_size == f["bytes"] <= L.MAX_FILE_BYTES
    assert man["totals"]["rows"] == sum(f["rows"] for f in man["files"])
    aaa = [f for f in man["files"] if f["symbol"] == "AAAUSDT" and f["kind"] == L.KLINE_PERP]
    expected = int((ms(2026, 8, 1) - ms(2024, 7, 1)) // H)
    assert sum(f["rows"] for f in aaa) == expected  # 2026-08/09 files never read
    assert [f["year"] for f in aaa] == [2024, 2025, 2026]
    assert all(k.endswith(".zip") and "2026-08" not in k for f in aaa for k in f["source"]["keys"])


def test_modified_file_is_an_integrity_error(built, tmp_path):
    out = tmp_path / "copy"
    shutil.copytree(built["out"], out)
    f = next(x for x in built["manifest"]["files"] if x["kind"] == L.FUNDING and x["symbol"] == "BBBUSDT")
    (out / f["path"]).write_bytes((out / f["path"]).read_bytes()[:-1] + b"\x00")
    with pytest.raises(loader.IntegrityError):
        loader.load(L.FUNDING, ["BBBUSDT"], root=out, today=TODAY)
    ok = loader.load(L.FUNDING, ["AAAUSDT"], root=out, today=TODAY)  # other files unaffected
    assert len(ok)


def test_gaps_duplicates_and_funding_intervals_are_declared(built):
    bbb = built["manifest"]["symbols"]["BBBUSDT"]
    assert bbb[L.KLINE_PERP]["gaps"] == [[ms(2024, 10, 3, 4), 5]] and bbb[L.KLINE_PERP]["missing_bars"] == 5
    assert bbb[L.KLINE_PERP]["duplicates_dropped"] == 1 and bbb[L.KLINE_PERP]["duplicates_conflicting"] == 0
    assert bbb[L.FUNDING]["interval_hours_seen"] == [4.0, 8.0]
    assert built["manifest"]["symbols"]["AAAUSDT"][L.KLINE_PERP]["gaps"] == []
    assert built["manifest"]["symbols"]["1000DDDUSDT"][L.KLINE_SPOT]["spot_symbol"] == "DDDUSDT"
    df = loader.load(L.FUNDING, ["BBBUSDT"], "discovery", root=built["out"], today=TODAY)
    assert set(df.columns) == {"symbol", "calc_time", "funding_interval_hours", "last_funding_rate"}
    assert set(df["funding_interval_hours"]) == {8.0}


def test_hourly_gaps_unit():
    t = np.array([0, H, 2 * H, 5 * H, 6 * H, 6 * H + 1800_000], dtype=np.int64)
    gaps, off = ex.hourly_gaps(t)
    assert gaps == [[3 * H, 2]] and off == 1


def test_manifest_has_no_timestamp_at_or_after_the_cutoff(built_b):
    man = built_b["manifest"]
    bad = []

    def walk(o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, k)
        elif isinstance(o, list):
            if key == "gaps":
                bad.extend(g[0] for g in o if g[0] >= CUT_MS)
                return
            for v in o:
                walk(v, key)
        elif isinstance(o, int) and not isinstance(o, bool) and key in ("first_ts", "last_ts"):
            if o >= CUT_MS:
                bad.append(o)

    walk({k: man[k] for k in ("files", "symbols", "phases", "universe")})
    assert bad == []
    text = json.dumps(man["files"]) + json.dumps(man["phases"]["B"].get("failed_days"))
    assert not re.search(r"(?:20(?:2[7-9]|[3-9]\d)|2026-(?:0[89]|1[0-2]))-\d\d", text.replace("source", ""))
    assert man["cutoff"]["cutoff_exclusive"] == "2026-08-01"
    assert man["script"]["export_py_sha256"] == ex.sha256_file(ex.SCRIPT)


def test_resume_skips_finished_symbols(built, tmp_path):
    client = FakeBulk(build_archive())
    failures = ex.run_phase_a(client, built["out"], built["state"], today=TODAY, workers=2)
    assert failures == [] and not [k for k in client.fetched if k.endswith(".zip")]


def test_download_failure_is_reported_not_recorded(tmp_path):
    files = {}
    for m in months("2025-01", "2025-08"):
        add(files, bulk.kline_key("usdm", "QQQUSDT", "1h", m), kline_month(m))

    class Flaky(FakeBulk):
        def fetch(self, key, **kw):
            if "2025-03" in key:
                raise bulk.BulkError(f"giving up on {key}")
            return super().fetch(key, **kw)

    failures = ex.run_phase_a(Flaky(files), tmp_path / "o", tmp_path / "s", today=TODAY, workers=1)
    assert [f["symbol"] for f in failures] == ["QQQUSDT"] and "giving up" in failures[0]["error"]
    assert not (tmp_path / "s" / "symbols" / "QQQUSDT.json").exists()  # a rerun will retry it
    man = ex.assemble(tmp_path / "o", tmp_path / "s", today=TODAY, argv=[])
    assert not man["phases"]["A"]["closed"] and man["phases"]["A"]["symbols_not_done"] == ["QQQUSDT"]


# ── phase B ─────────────────────────────────────────────────────────────────────────────────────────────
def test_metrics_day_hourly_aggregation():
    df, st = ex.parse_metrics_day(metrics_day("2024-09-01", hours=3), what="t")
    assert st["duplicates_dropped"] == 3 and st["raw_rows"] == 39
    assert list(df["open_time"]) == [ms(2024, 9, 1, h) for h in range(3)] and list(df["n_obs"]) == [12, 12, 12]
    assert df["sum_open_interest"].tolist() == [1011.0, 1023.0, 1035.0]  # the last 5-minute snapshot of each hour
    assert {str(t) for t in df.dtypes[ex.METRIC_VALUE_COLS]} == {"float64"} and str(df["open_time"].dtype) == "int64"


def test_phase_b_selection_uses_discovery_only_and_declares_failed_days(built_b):
    man = built_b["manifest"]
    pb = man["phases"]["B"]
    sel = pb["selection"]
    assert sel["symbols"] == ["AAAUSDT", "BBBUSDT"]  # higher median daily quote volume first (qv 3.0, 2.5, then 2.0 of 1000DDD is out)
    assert "discovery" in sel["criterion"] and sel["values"]["AAAUSDT"]["median_daily_quote_volume"] > sel["values"]["BBBUSDT"]["median_daily_quote_volume"]
    assert pb["closed"] and [(f["symbol"], f["day"]) for f in pb["failed_days"]] == [("AAAUSDT", "2024-09-03")]
    assert built_b["failures_b"] and built_b["failures_b"][0]["error"].startswith("malformed_file")
    m = man["symbols"]["AAAUSDT"][L.METRICS]
    assert m["days_listed"] == 4 and m["duplicates_dropped"] == 9  # 2024-09-01/02 and 2026-07-31; 08-01/08-02 never listed in
    df = loader.load(L.METRICS, ["AAAUSDT"], "discovery", root=built_b["out"], today=TODAY)
    assert len(df) == 6 and df["open_time"].is_monotonic_increasing and set(df.columns) >= {"n_obs", "sum_open_interest"}
    val = loader.load(L.METRICS, ["AAAUSDT"], "validation", trial_id=_trial(built_b, name="m"), root=built_b["out"],
                      registry_path=built_b["root"] / "reg.jsonl", today=TODAY)
    assert val["open_time"].tolist() == [ms(2026, 7, 31, h) for h in range(3)]


def test_phase_b_refuses_when_phase_a_is_not_closed(tmp_path):
    out = tmp_path / "o"
    out.mkdir()
    (out / "MANIFEST.json").write_text(json.dumps({"phases": {"A": {"closed": False}}}))
    with pytest.raises(ex.ExportError, match="not closed"):
        ex.run_phase_b(FakeBulk({}), out, tmp_path / "s", today=TODAY, workers=1, top_n=60)


# ── structure of the code ───────────────────────────────────────────────────────────────────────────────
def test_loader_is_the_only_reader_of_the_dataset_in_the_backend():
    backend = Path(__file__).resolve().parents[1]
    pat = re.compile(r"read_parquet|read_table|ParquetFile|ParquetDataset|pyarrow\.dataset|pq\.read_pandas")
    offenders = []
    # crypto/thinbook has its own frozen dataset (thinbook_v1) and its own parquet store; it is exempt from the
    # "single reader" rule ONLY because it never names this dataset (checked below), so it cannot read explore_v1
    thinbook = Path("crypto/thinbook")
    for p in backend.rglob("*.py"):
        rel = p.relative_to(backend)
        if rel.parts[0] in ("tests", "venv", ".venv") or rel == Path("research/datakit/loader.py"):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        if thinbook in rel.parents:
            assert not re.search(r"explore_v1|datakit", text), rel
            continue
        if pat.search(text):
            offenders.append(str(rel))
    assert offenders == []
    tree = ast.parse((backend / "research/datakit/export.py").read_text())
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.type is not None
                and "HoldoutViolation" in ast.dump(n.type)]  # never caught


def test_datakit_does_not_touch_agent_or_alpaca():
    for name in ("export.py", "loader.py", "layout.py"):
        text = (Path(ex.__file__).parent / name).read_text(encoding="utf-8").lower()
        assert not re.search(r"^\s*(from|import)\s+(agent|reader|execution|services)\b", text, re.M)
        assert "alpaca" not in text.replace("alpaca data are never touched", "")


# ── the real export (only if it is on disk) ──────────────────────────────────────────────────────────────
REAL = L.DEFAULT_OUT


@pytest.mark.skipif(not (REAL / "MANIFEST.json").exists(), reason="real export not present")
@pytest.mark.parametrize("sym", ["BTCUSDT", "ETHUSDT", "BNBUSDT"])
def test_real_majors_have_24_bars_per_day_or_declared_gaps(sym, tmp_path):
    man = json.loads((REAL / "MANIFEST.json").read_text())
    reg = tmp_path / "reg.jsonl"
    trial = registry.append_trial("real_check", label="exploratory", metrics={}, config={"frozen": True}, path=reg,
                                  git={"git_commit": None, "git_dirty": None})["entry_hash"]
    df = pd.concat([
        loader.load(L.KLINE_PERP, [sym], "discovery", root=REAL),
        loader.load(L.KLINE_PERP, [sym], "validation", trial_id=trial, root=REAL, registry_path=reg),
    ])
    t = df["open_time"].to_numpy()
    assert t[0] >= L.PERIODS["discovery"][0] and t[-1] < CUT_MS and (np.diff(t) > 0).all()
    declared = set()
    for start, n in man["symbols"][sym][L.KLINE_PERP]["gaps"]:
        declared.update(range(start, start + n * H, H))
    present = set(t.tolist())
    assert set(range(int(t[0]), int(t[-1]) + H, H)) - present <= declared  # every missing hour is declared
    per_day = pd.Series(t // (24 * H)).value_counts()
    for d in per_day[per_day != 24].index:
        hours = set(range(int(d) * 24 * H, (int(d) + 1) * 24 * H, H))
        assert (hours - present) <= declared or d in (t[0] // (24 * H), t[-1] // (24 * H))
