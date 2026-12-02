"""Date guard of research.datakit.hyperliquid_archive: nothing on/after the validation start (2026-01-01) or the holdout
(2026-08-01)."""

import ast
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from crypto.holdout import HoldoutViolation
from research.datakit import loader
from research.datakit.hyperliquid_archive import cex, guard, hl_client, ingest

PKG = Path(__file__).resolve().parents[1] / "research" / "datakit" / "hyperliquid_archive"
V = 1767225600000  # 2026-01-01T00:00:00Z
H = 1785542400000  # 2026-08-01T00:00:00Z


def test_validation_start_comes_from_registry_line_1_and_is_2026_01_01():
    assert guard.read_validation_start_ms(guard.REGISTRY_PATH) == V == guard.VALIDATION_START_MS == guard.LIMIT_MS
    assert guard.HARD_CUTOFF_MS == H and guard.LAST_ALLOWED_MS == V - 1


def test_a_registry_with_another_date_stops_everything(tmp_path, monkeypatch):
    first = json.loads(guard.REGISTRY_PATH.open().readline())
    first["config"]["split"]["validation"] = "[2026-02-01T00:00Z, 2026-08-01T00:00Z) changed"
    p = tmp_path / "registry.jsonl"
    p.write_text(json.dumps(first) + "\n")
    assert guard.read_validation_start_ms(p) == V + 31 * 86_400_000
    monkeypatch.setattr(guard, "REGISTRY_PATH", p)
    with pytest.raises(guard.ValidationStartMismatch, match="expected 2026-01-01"):
        guard._load_validation_start()
    first["config"]["split"]["validation"] = "nothing parseable"
    p.write_text(json.dumps(first) + "\n")
    with pytest.raises(guard.ValidationStartMismatch):
        guard.read_validation_start_ms(p)


@pytest.mark.parametrize("bad", [V, V + 1, H, H + 1, [1759968000000, V], np.array([V - 5, V + 5]), (V,)])
def test_timestamps_on_or_after_the_validation_start_are_refused(bad):
    with pytest.raises(guard.PreValidationViolation):
        guard.assert_pre_validation_timestamp(bad)


@pytest.mark.parametrize(
    "ok", [V - 1, 1759968000000, [V - 1, V - 2], np.array([1700000000000, V - 1], dtype=np.int64), []]
)
def test_timestamps_before_it_pass(ok):
    guard.assert_pre_validation_timestamp(ok)


def test_the_violation_is_a_holdout_violation_and_seconds_are_not_accepted_silently():
    assert issubclass(guard.PreValidationViolation, HoldoutViolation)
    with pytest.raises(ValueError, match="seconds"):
        guard.assert_pre_validation_timestamp(1759968000)
    with pytest.raises(ValueError):
        guard.assert_pre_validation_timestamp(float("nan"))
    with pytest.raises(guard.PreValidationViolation):
        guard.assert_pre_validation_timestamp(1.6e15)  # microseconds are far past the limit, not "early"


def test_whole_days_must_end_before_the_start():
    guard.assert_date_pre_validation("2025-12-31")
    with pytest.raises(guard.PreValidationViolation):
        guard.assert_date_pre_validation("2026-01-01")


def test_guarded_decorator_checks_named_arguments_before_the_call():
    called = []

    @guard.guarded("end_ms")
    def f(start_ms, end_ms=None):
        called.append(1)

    f(1, V - 1)
    f(1)
    assert called == [1, 1]
    with pytest.raises(guard.PreValidationViolation):
        f(1, end_ms=V)
    assert called == [1, 1]
    with pytest.raises(TypeError):
        guard.guarded("nope")(lambda x: x)


def test_no_flag_environment_variable_or_argument_moves_the_limit(monkeypatch):
    src = (PKG / "guard.py").read_text()
    tree = ast.parse(src)
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name)
    }
    assert "environ" not in names and "getenv" not in names and "argv" not in names
    for var in ("HL_ARCHIVE_ROOT", "HOLDOUT_DISABLE", "ALLOW_VALIDATION", "TODAY"):
        monkeypatch.setenv(var, "1")
    import importlib

    importlib.reload(guard)
    assert guard.LIMIT_MS == V


def test_the_violation_is_never_caught_in_the_package():
    bad = []
    for f in PKG.glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.ExceptHandler):
                t = ast.dump(n.type) if n.type is not None else "BARE"
                if n.type is None or any(
                    k in t for k in ("PreValidationViolation", "HoldoutViolation", "BaseException")
                ):
                    bad.append(f"{f.name}:{n.lineno}")
                if n.type is not None and ast.dump(n.type) in ("Name(id='Exception', ctx=Load())",):
                    # a broad handler is only acceptable where it cannot swallow the violation: re-raise it first
                    body = ast.dump(ast.Module(body=n.body, type_ignores=[]))
                    if "Raise" not in body and f.name not in ("ingest.py",):
                        bad.append(f"{f.name}:{n.lineno} broad")
    assert bad == []


# ── the guard acts before the network is touched ────────────────────────────────────────────────────────────
class Boom:
    def post(self, *a, **k):
        raise AssertionError("the network was touched")

    def get(self, *a, **k):
        raise AssertionError("the network was touched")


def test_hl_requests_beyond_the_start_never_leave():
    c = hl_client.HLClient(client=Boom(), sleep=lambda s: None)
    with pytest.raises(guard.PreValidationViolation):
        c.candles("BTC", "1d", 1700000000000, V)
    with pytest.raises(guard.PreValidationViolation):
        c.funding("BTC", 1700000000000, H)
    with pytest.raises(ValueError, match="open end"):
        c.info({"type": "fundingHistory", "coin": "BTC", "startTime": 1700000000000})
    with pytest.raises(guard.PreValidationViolation):
        c.info(
            {"type": "candleSnapshot", "req": {"coin": "BTC", "interval": "4h", "startTime": V, "endTime": V + 1000}}
        )


def test_cex_requests_beyond_the_start_never_leave(tmp_path):
    for day in ("2026-01-01", "2026-07-31"):
        with pytest.raises(guard.PreValidationViolation):
            cex.fetch_binance_day(tmp_path, Boom(), "klines", "BTCUSDT", day, sleep=lambda s: None)
        with pytest.raises(guard.PreValidationViolation):
            cex.fetch_okx_day(
                tmp_path,
                Boom(),
                "BTC-USDT-SWAP",
                day,
                pacer=cex.OkxPacer(0, lambda: 0.0, lambda s: None),
                sleep=lambda s: None,
            )
    with pytest.raises(guard.PreValidationViolation):
        cex.fetch_bybit_month(tmp_path, Boom(), "BTCUSDT", "2026-01", sleep=lambda s: None)
    # the last day before the start is allowed to reach the transport (here it is the Boom that stops it)
    with pytest.raises(AssertionError):
        cex.fetch_binance_day(tmp_path, Boom(), "klines", "BTCUSDT", "2025-12-31", sleep=lambda s: None)


def test_parsers_refuse_rows_at_or_after_the_start():
    row = {"t": V - 14_400_000, "T": V - 1, "o": "1", "h": "1", "l": "1", "c": "1", "v": "1", "n": 1}
    assert hl_client.parse_candles([row]) == [row]
    with pytest.raises(guard.PreValidationViolation):
        hl_client.parse_candles([{**row, "t": V, "T": V + 14_399_999}])
    with pytest.raises(guard.PreValidationViolation):
        hl_client.parse_funding([{"coin": "BTC", "fundingRate": "0", "premium": "0", "time": V}])


def _klines_zip(open_times):
    csv = "open_time,open,high,low,close,volume,close_time,quote_volume,count,tbv,tbqv,ignore\n" + "".join(
        f"{t},1,1,1,1,1,{t + 59999},1,1,1,1,0\n" for t in open_times
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x.csv", csv)
    return buf.getvalue()


def test_a_binance_file_with_a_row_in_2026_is_refused_whole():
    cex.parse_binance_klines(_klines_zip([V - 120_000, V - 60_000]), what="t")
    with pytest.raises(guard.PreValidationViolation):
        cex.parse_binance_klines(_klines_zip([V - 60_000, V]), what="t")


def test_ingest_never_opens_a_month_that_reaches_2026_and_stops_on_a_bad_row(tmp_path, monkeypatch):
    assert (
        ingest.month_allowed("2025-12") and not ingest.month_allowed("2026-01") and not ingest.month_allowed("2026-07")
    )
    bulk = tmp_path / "bulk" / "klines" / "BTCUSDT" / "1m"
    bulk.mkdir(parents=True)
    (bulk / "BTCUSDT-1m-2026-01.zip").write_bytes(b"NOT A ZIP: must never be opened")
    (bulk / "BTCUSDT-1m-2025-12.zip").write_bytes(_klines_zip([V - 60_000]))
    monkeypatch.setenv("HL_ARCHIVE_ROOT", str(tmp_path / "root"))
    rep, man = {}, []
    ingest.ingest_bulk(tmp_path / "bulk", tmp_path / "root" / "raw", rep, man)
    assert (
        rep["bulk"]["files_skipped_by_guard"] == ["klines/BTCUSDT/1m/BTCUSDT-1m-2026-01.zip"]
        and rep["bulk"]["files_opened"] == 1
    )
    (bulk / "BTCUSDT-1m-2025-11.zip").write_bytes(_klines_zip([V + 1_000]))  # named November, content in 2026
    with pytest.raises(guard.PreValidationViolation):
        ingest.ingest_bulk(tmp_path / "bulk", tmp_path / "root" / "raw", {}, [])


# ── the canonical reader applies the same guard to every parquet it returns ──────────────────────────────────
def test_loader_refuses_a_registered_table_or_dataset_reaching_the_start(tmp_path):
    ok = pd.DataFrame({"fill_open_ms": [1700000000000, V - 86_400_000], "coin": ["A", "B"]})
    p = tmp_path / "ok.parquet"
    ok.to_parquet(p)
    assert len(loader.load_registered_table(p, time_columns=["fill_open_ms"])) == 2
    bad = tmp_path / "bad.parquet"
    pd.DataFrame({"fill_open_ms": [1700000000000, V], "coin": ["A", "B"]}).to_parquet(bad)
    with pytest.raises(guard.PreValidationViolation):
        loader.load_registered_table(bad, time_columns=["fill_open_ms"])
    with pytest.raises(loader.IntegrityError):
        loader.load_registered_table(p, time_columns=["fill_open_ms"], sha256="0" * 64)
