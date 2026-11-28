"""Track B HL 01: the date cut at request, parse and load time (offline, fake info function)."""

import json

import pandas as pd
import pytest

from crypto.hlb import cutoff, fetch, loader, store
from research import registry

C = cutoff.CUTOFF_MS
S = cutoff.SPLIT_MS
H4 = 14_400_000


def _candle(t, iv=H4):
    return {"t": t, "T": t + iv - 1, "s": "X", "i": "4h", "o": "1", "c": "1", "h": "1", "l": "1", "v": "1", "n": 1}


def test_request_bodies_clipped_and_refused():
    b = fetch.candle_body("X", "4h", 0, C + 10**9)
    assert b["req"]["endTime"] == C - 1
    assert fetch.funding_body("X", 0)["endTime"] == C - 1
    with pytest.raises(cutoff.HoldoutViolation):
        fetch.candle_body("X", "4h", C)
    with pytest.raises(cutoff.HoldoutViolation):
        fetch.funding_body("X", C + 1)
    with pytest.raises(cutoff.HoldoutViolation):
        cutoff.check_request(0, C)


def test_every_request_sent_is_below_cut(tmp_path):
    seen = []

    def info(body):
        seen.append(body)
        return []

    fetch.fetch_candles("X", "4h", info, tmp_path)
    fetch.fetch_funding("X", 0, None, info, tmp_path)
    for b in seen:
        end = b["req"]["endTime"] if "req" in b else b["endTime"]
        assert end <= C - 1


def test_parsers_drop_and_count():
    kept, n = fetch.parse_candles([_candle(C - H4), _candle(C), _candle(C + H4)])
    assert len(kept) == 1 and n == 2
    kept, n = fetch.parse_funding([{"time": C - 1}, {"time": C}, {"time": C + 5}])
    assert len(kept) == 1 and n == 2


def _frame(kind, ts):
    if kind == "funding":
        return pd.DataFrame({"coin": "X", "time": ts, "rate": 0.0, "premium": 0.0}).astype({"time": "int64"})
    return pd.DataFrame({"coin": "X", "t": [x - H4 + 1 for x in ts], "T": ts, "o": 1.0, "h": 1.0, "l": 1.0,
                         "c": 1.0, "v": 1.0, "n": 1}).astype({"t": "int64", "T": "int64", "n": "int64"})


def _write(root, kind, df):
    root.mkdir(parents=True, exist_ok=True)
    p = root / f"{kind}.parquet"
    df.to_parquet(p, index=False)
    mp = root / "MANIFEST.json"
    man = json.loads(mp.read_text()) if mp.exists() else {"files": {}}
    man["files"][kind] = {"sha256": store.sha256_file(p)}
    mp.write_text(json.dumps(man))
    return p


def _registry(path, frozen):
    registry.append_trial("t", label="exploratory", metrics={}, config={"frozen": frozen}, path=path,
                          git={"git_commit": None, "git_dirty": None})
    return registry.read_trials(path)[-1]["entry_hash"]


def test_loader_raises_on_row_at_cut(tmp_path):
    _write(tmp_path, "candles_4h", _frame("candles_4h", [S - 1, C + 5]))
    with pytest.raises(cutoff.HoldoutViolation):
        loader.load("candles_4h", root=tmp_path)


def test_discovery_split_and_tokens(tmp_path):
    _write(tmp_path, "candles_4h", _frame("candles_4h", [S - 1, S, C - 1]))
    df = loader.load("candles_4h", root=tmp_path)
    assert list(df["T"]) == [S - 1] and df["T"].max() < S
    rp = tmp_path / "reg.jsonl"
    with pytest.raises(loader.ValidationTokenError):
        loader.load("candles_4h", "validation", root=tmp_path, registry_path=rp)
    with pytest.raises(loader.ValidationTokenError):
        loader.load("candles_4h", "all", "deadbeef", root=tmp_path, registry_path=rp)
    unfrozen = _registry(rp, False)
    with pytest.raises(loader.ValidationTokenError):
        loader.load("candles_4h", "validation", unfrozen, root=tmp_path, registry_path=rp)
    frozen = _registry(rp, True)
    v = loader.load("candles_4h", "validation", frozen, root=tmp_path, registry_path=rp)
    assert list(v["T"]) == [S, C - 1]
    assert len(loader.load("candles_4h", "all", frozen, root=tmp_path, registry_path=rp)) == 3


def test_sha_mismatch(tmp_path):
    p = _write(tmp_path, "funding", _frame("funding", [S - 5]))
    _frame("funding", [S - 6]).to_parquet(p, index=False)
    with pytest.raises(loader.IntegrityError):
        loader.load("funding", root=tmp_path)


def test_funding_pagination_terminates_and_resumes(tmp_path):
    allrows = [{"time": 1000 + i, "fundingRate": "0", "premium": "0"} for i in range(1100)] + [
        {"time": C + 1, "fundingRate": "0", "premium": "0"}]
    calls = []

    def info(body):
        calls.append(body)
        rows = [r for r in allrows if body["startTime"] <= r["time"] <= body["endTime"]]
        return rows[:500]

    st = fetch.fetch_funding("X", 0, None, info, tmp_path, max_pages=1)  # interrupted
    assert st["status"] == "partial" and len(st["rows"]) == 500
    st = fetch.fetch_funding("X", 0, None, info, tmp_path)
    assert st["status"] == "ok" and len(st["rows"]) == 1100 and len(calls) == 3
    assert [r["time"] for r in st["rows"]] == sorted(r["time"] for r in st["rows"])
    assert fetch.fetch_funding("X", 0, None, info, tmp_path)["status"] == "ok" and len(calls) == 3


def test_candle_backward_pagination_and_build(tmp_path):
    ts = [C - H4 * (i + 1) for i in range(5200)][::-1]
    allr = [_candle(t) for t in ts]

    def info(body):
        r = body["req"]
        rows = [x for x in allr if x["t"] <= r["endTime"]]
        return rows[-5000:]

    out = fetch.fetch_candles("X", "4h", info, tmp_path)
    assert len(out["rows"]) == 5200
    man = store.build("candles", raw_root=tmp_path, out_root=tmp_path / "v1")
    assert man["files"]["candles_4h"]["rows"] == 5200
    assert man["files"]["candles_4h"]["last_ts"] < C
