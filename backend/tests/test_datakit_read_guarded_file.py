"""
research.datakit.loader.read_guarded_file — the one reader of the Track B HL 01 parquet files (crypto/hlb).

Synthetic frames in tmp_path only (the one row inside the holdout is built here to exercise the guard); no dataset on
disk is read. test_datakit.py::test_loader_is_the_only_reader_of_the_dataset_in_the_backend is NOT touched by this
file: it stays red for the seven pre-existing offenders, and the last test below pins that the two hlb files are no
longer among them.
"""

import ast
import re
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from crypto import holdout
from crypto.hlb import __main__ as hlb_main
from crypto.hlb import cutoff, fetch, store
from research.datakit import loader

TODAY = date(2026, 12, 2)
BACKEND = Path(__file__).resolve().parents[1]
H4 = 14_400_000
T0 = 1_748_736_000_000  # 2025-06-01T00:00:00Z, well inside discovery
READER_PATTERN = re.compile(r"read_parquet|read_table|ParquetFile|ParquetDataset|pyarrow\.dataset|pq\.read_pandas")


def _candles(ts):
    return pd.DataFrame({"coin": "X", "t": [x - H4 + 1 for x in ts], "T": ts, "c": 1.0}).astype(
        {"t": "int64", "T": "int64"}
    )


def _funding(ts):
    return pd.DataFrame({"coin": "X", "time": ts, "rate": 0.0}).astype({"time": "int64"})


def _write(path, df):
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    return path


def test_the_file_is_returned_unfiltered(tmp_path):
    df = _candles([T0, T0 + H4, T0 + 2 * H4])
    p = _write(tmp_path / "f.parquet", df)
    pd.testing.assert_frame_equal(loader.read_guarded_file(p), df)
    pd.testing.assert_frame_equal(loader.read_guarded_file(p, time_columns=("T", "t"), today=TODAY), df)


def test_time_columns_are_checked_on_the_whole_file(tmp_path):
    start = holdout.holdout_start_ms(TODAY)
    ok = _write(tmp_path / "ok.parquet", _candles([T0, start - 1]))
    assert len(loader.read_guarded_file(ok, time_columns=("T",), today=TODAY)) == 2
    for bad_ts in (start, start + 5 * H4):  # on the holdout start, and well inside
        bad = _write(tmp_path / f"bad_{bad_ts}.parquet", _candles([T0, bad_ts]))
        with pytest.raises(holdout.HoldoutViolation):
            loader.read_guarded_file(bad, time_columns=("T",), today=TODAY)
    # without time_columns nothing is checked: the caller owns its own guards (hlb.loader keeps its cutoff asserts)
    assert len(loader.read_guarded_file(tmp_path / f"bad_{start}.parquet")) == 2


def test_a_time_column_that_is_not_in_the_file_fails_closed(tmp_path):
    p = _write(tmp_path / "f.parquet", _funding([T0]))
    with pytest.raises(KeyError):
        loader.read_guarded_file(p, time_columns=("T",), today=TODAY)


def test_the_datakit_guard_and_the_hlb_cutoff_are_the_same_instant():
    # the claim "no behaviour change" for hlb rests on this equality (holdout_freeze.json, 2026-08-01)
    assert holdout.holdout_start_ms(TODAY) == cutoff.CUTOFF_MS


def _status_lines(tmp_path, monkeypatch, capsys, frames):
    v1 = tmp_path / "v1"
    for kind, df in frames.items():
        _write(v1 / f"{kind}.parquet", df)
    monkeypatch.setattr(store, "V1", v1)
    monkeypatch.setattr(fetch, "RAW", tmp_path / "raw")
    assert hlb_main.cmd_status() == 0
    return capsys.readouterr().out.splitlines()


def test_hlb_status_prints_the_same_counts(tmp_path, monkeypatch, capsys):
    meta = pd.DataFrame({"coin": ["X", "Y"], "isDelisted": [True, False]})
    lines = _status_lines(
        tmp_path,
        monkeypatch,
        capsys,
        {
            "meta": meta,
            "candles_4h": _candles([T0, T0 + H4]).assign(coin=["X", "Y"]),
            "funding": _funding([T0, T0 + 3_600_000, T0 + 7_200_000]),
        },
    )
    assert lines == [
        "candles_4h: coins=2 rows=2 delisted_with_data=1 first=2025-06-01T00:00 last=2025-06-01T04:00",
        "candles_1d: not built",
        "candles_1h: not built",
        "funding: coins=1 rows=3 delisted_with_data=1 first=2025-06-01T00:00 last=2025-06-01T02:00",
    ]


def test_hlb_status_refuses_a_file_inside_the_holdout(tmp_path, monkeypatch, capsys):
    with pytest.raises(holdout.HoldoutViolation):
        _status_lines(tmp_path, monkeypatch, capsys, {"funding": _funding([T0, cutoff.CUTOFF_MS])})


def test_hlb_loader_and_main_use_the_datakit_reader_and_name_no_parquet_reader():
    for name in ("loader.py", "__main__.py"):
        p = BACKEND / "crypto" / "hlb" / name
        text = p.read_text(encoding="utf-8")
        assert not READER_PATTERN.search(text), name
        imports = [
            (n.module, [a.name for a in n.names]) for n in ast.walk(ast.parse(text)) if isinstance(n, ast.ImportFrom)
        ]
        assert ("research.datakit.loader", ["read_guarded_file"]) in imports, name
