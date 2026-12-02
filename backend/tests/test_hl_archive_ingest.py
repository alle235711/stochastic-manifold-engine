"""ingest / verify: schema, duplicates, guard, clean absence, comparison with a fresh download (mock server)."""

import argparse
import json
from pathlib import Path

import pytest

from research.datakit.hyperliquid_archive import guard, hl_client, ingest
from research.datakit.hyperliquid_archive.io_utils import read_json_gz

from test_hl_archive_client import D0, MockHL, FakeClock, candle  # noqa: E402  (same folder)

V = guard.LIMIT_MS


def c4(i):
    return candle(i, 14_400_000)


def test_identical_duplicates_collapse_and_conflicting_ones_raise():
    rows = [c4(0), c4(1), c4(1)]
    out, dup = ingest.dedupe_rows(rows, ("t",), "x")
    assert len(out) == 2 and dup == 1 and [r["t"] for r in out] == sorted(r["t"] for r in out)
    with pytest.raises(ingest.ConflictingDuplicates):
        ingest.dedupe_rows([c4(0), {**c4(0), "h": "999"}], ("t",), "x")


def test_schema_and_guard_on_rows():
    ingest.check_rows([c4(0)], ingest.CANDLE_KEYS, ("t", "T"), "x")
    with pytest.raises(ingest.SchemaError):
        ingest.check_rows([{"t": D0}], ingest.CANDLE_KEYS, ("t", "T"), "x")
    with pytest.raises(ingest.SchemaError):
        ingest.check_rows({"not": "a list"}, ingest.CANDLE_KEYS, ("t",), "x")
    with pytest.raises(guard.PreValidationViolation):
        ingest.check_rows(
            [{"coin": "BTC", "fundingRate": "0", "premium": "0", "time": V}], ingest.FUNDING_KEYS, ("time",), "x"
        )


def write_local(hl: Path, funding_time=D0):
    (hl / "candles_4h").mkdir(parents=True)
    (hl / "funding_1h").mkdir()
    for coin in ("BTC", "ETH", "AAA"):
        (hl / "candles_4h" / f"{coin}.json").write_text(json.dumps([c4(0), c4(1), c4(1), c4(2)]))
        (hl / "funding_1h" / f"{coin}.json").write_text(
            json.dumps(
                [
                    {"coin": coin, "fundingRate": "0.00001", "premium": "0", "time": funding_time + 3_600_000 * i}
                    for i in range(3)
                ]
            )
        )
    (hl / "manifest.json").write_text("{}")


def test_ingest_normalises_hashes_and_reports(tmp_path, monkeypatch, capsys):
    hl = tmp_path / "hl"
    write_local(hl)
    monkeypatch.setenv("HL_ARCHIVE_ROOT", str(tmp_path / "root"))
    a = argparse.Namespace(hl_dir=hl, bulk_dir=tmp_path / "no_bulk")
    assert ingest.cmd_ingest(a) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["status"] == "ok" and rep["bulk"]["status"] == "absent"
    assert (
        rep["hl"]["candles_4h"] == {"files": 3, "rows": 9, "duplicates_dropped": 3}
        and rep["hl"]["funding_1h"]["rows"] == 9
    )
    out = tmp_path / "root" / "raw" / "local_ingest" / "hl" / "candles_4h" / "BTC.json.gz"
    assert len(read_json_gz(out)["rows"]) == 3
    man = (tmp_path / "root" / "raw" / "local_ingest" / "MANIFEST.csv").read_text().splitlines()
    assert (
        man[0] == "role,path,bytes,sha256" and len(man) == 1 + 2 * 6
    )  # 3 candle + 3 funding files, each as input and as normalised copy
    n_in = sum(ln.startswith("local_input") for ln in man)
    assert n_in == 6 and sum(ln.startswith("local_ingest") for ln in man) == 6


def test_ingest_stops_on_a_row_in_2026(tmp_path, monkeypatch):
    hl = tmp_path / "hl"
    write_local(hl, funding_time=V - 3_600_000)  # the 2nd and 3rd funding row reach 2026
    monkeypatch.setenv("HL_ARCHIVE_ROOT", str(tmp_path / "root"))
    with pytest.raises(guard.PreValidationViolation):
        ingest.cmd_ingest(argparse.Namespace(hl_dir=hl, bulk_dir=tmp_path / "no_bulk"))


def test_absent_folders_are_reported_not_fatal(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HL_ARCHIVE_ROOT", str(tmp_path / "root"))
    assert ingest.main(["ingest", "--hl-dir", str(tmp_path / "x"), "--bulk-dir", str(tmp_path / "y")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "absent"
    assert ingest.main(["verify", "--hl-dir", str(tmp_path / "x")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "absent"
    assert not (tmp_path / "root").exists()  # nothing was created


def test_stratified_sample_is_reproducible_and_keeps_the_majors():
    coins = [f"C{i:02d}" for i in range(40)] + ["BTC", "ETH", "SOL"]
    s1 = ingest.stratified_sample(coins, 6, 20261202)
    assert s1 == ingest.stratified_sample(coins, 6, 20261202) and s1[:3] == ["BTC", "ETH", "SOL"] and len(s1) == 6
    assert ingest.stratified_sample(coins, 6, 1) != s1


def test_compare_candles_detects_a_changed_and_a_missing_row():
    a = [c4(0), c4(1), c4(2)]
    assert ingest.compare_candles(a, a)["different"] == 0
    r = ingest.compare_candles(a, [c4(0), {**c4(1), "l": "50.0"}, c4(3)])
    assert (r["different"], r["only_local"], r["only_fresh"], r["common"]) == (1, 1, 1, 2)


def test_verify_against_a_mock_server_counts_discrepancies(tmp_path, monkeypatch, capsys):
    hl = tmp_path / "hl"
    (hl / "candles_4h").mkdir(parents=True)
    # the mock answers 5 daily candles whatever is asked: the local file holds the same 5 rows with one changed
    rows = [candle(i) for i in range(5)]
    rows[2] = {**rows[2], "c": "123.0"}
    (hl / "candles_4h" / "BTC.json").write_text(json.dumps(rows))
    m = MockHL()
    try:
        clk = FakeClock()
        real = hl_client.HLClient
        monkeypatch.setattr(
            ingest.hl_client,
            "HLClient",
            lambda: real(m.url, limiter=hl_client.RateLimiter(clock=clk.now, sleep=clk.sleep), sleep=clk.sleep),
        )
        assert ingest.main(["verify", "--hl-dir", str(hl), "--sample", "3"]) == 0
    finally:
        m.close()
    rep = json.loads(capsys.readouterr().out)
    # the interval of the mock answer is "1d" while the local file is declared 4h: only the rows' t/o/h/l/c/v/n are
    # compared
    assert rep["hl"]["BTC"]["common"] == 5 and rep["hl"]["BTC"]["different"] == 1 and rep["discrepancies"] == 1


def test_verify_also_compares_funding_with_pagination(tmp_path, monkeypatch, capsys):
    hl = tmp_path / "hl"
    (hl / "candles_4h").mkdir(parents=True)
    (hl / "funding_1h").mkdir()
    (hl / "candles_4h" / "BTC.json").write_text(json.dumps([candle(i) for i in range(5)]))
    fr = [{"coin": "BTC", "fundingRate": "0.0000125", "premium": "0", "time": D0 + 3_600_000 * i} for i in range(24)]
    fr[7] = {**fr[7], "premium": "0.001"}  # one row differs from what the server returns
    (hl / "funding_1h" / "BTC.json").write_text(json.dumps(fr))
    m = MockHL()
    try:
        clk = FakeClock()
        real = hl_client.HLClient
        monkeypatch.setattr(
            ingest.hl_client,
            "HLClient",
            lambda: real(m.url, limiter=hl_client.RateLimiter(clock=clk.now, sleep=clk.sleep), sleep=clk.sleep),
        )
        assert ingest.main(["verify", "--hl-dir", str(hl), "--sample", "2"]) == 0
    finally:
        m.close()
    rep = json.loads(capsys.readouterr().out)
    assert (
        rep["funding"]["BTC"]["common"] == 24 and rep["funding"]["BTC"]["different"] == 1 and rep["discrepancies"] == 1
    )


def test_funding_pagination_follows_the_last_row_and_stops_on_a_short_page():
    class C:
        calls = []

        def funding(self, coin, s, e):
            self.calls.append(s)
            n = 500 if len(self.calls) == 1 else 120
            return [{"coin": coin, "fundingRate": "0", "premium": "0", "time": s + 3_600_000 * i} for i in range(n)]

    c = C()
    out = ingest.fetch_funding_range(c, "BTC", D0, D0 + 700 * 3_600_000)
    assert len(out) == 620 and c.calls == [D0, D0 + 499 * 3_600_000 + 1]


def test_a_one_key_envelope_around_the_api_list_is_accepted(tmp_path, monkeypatch, capsys):
    hl = tmp_path / "hl"
    (hl / "candles_4h").mkdir(parents=True)
    (hl / "candles_4h" / "BTC.json").write_text(json.dumps({"coin": "BTC", "rows": [c4(0), c4(1)]}))
    assert (
        ingest.unwrap_rows({"rows": [1]}) == [1]
        and ingest.unwrap_rows([2]) == [2]
        and ingest.unwrap_rows({"x": 1}) == {"x": 1}
    )
    monkeypatch.setenv("HL_ARCHIVE_ROOT", str(tmp_path / "root"))
    assert ingest.cmd_ingest(argparse.Namespace(hl_dir=hl, bulk_dir=tmp_path / "none")) == 0
    assert json.loads(capsys.readouterr().out)["hl"]["candles_4h"]["rows"] == 2
