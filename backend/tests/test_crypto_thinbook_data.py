"""thinbook data layer: parsers, holdout cut, pagination/resume against mocks, seed merge, export (no network)."""

import hashlib
import json
from pathlib import Path

import httpx
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from crypto.holdout import HoldoutViolation
from crypto.thinbook import export, fetch, net, parsers, store, window
from crypto.thinbook.net import PublicGet, PublicGetError

CUT = window.cutoff_ms()
START = window.START_MS
H = 3_600_000
SENTINEL = 123456.789


def iso(ms):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_client(handler):
    calls = []

    def wrapped(req):
        calls.append(req)
        return handler(req)

    return PublicGet(transport=httpx.MockTransport(wrapped), sleep=lambda s: None, max_rps=1000), calls


def el(ts, uid, price=1.0, side="Buy"):
    return {"uid": f"e{uid}", "timestamp": ts, "event": {"Execution": {"execution": {
        "uid": uid, "timestamp": ts, "quantity": 2, "price": price, "markPrice": 1.0, "limitFilled": True,
        "usdValue": price * 2,
        "takerOrder": {"direction": side, "timestamp": ts - 5, "limitPrice": price, "quantity": 2,
                       "orderType": "lmt", "reduceOnly": False},
        "makerOrder": {"direction": "Sell", "timestamp": ts - 9, "limitPrice": price, "quantity": 3,
                       "orderType": "post", "reduceOnly": True}}}}}


# ── parsers ──────────────────────────────────────────────────────────────────────────────────────
def test_parse_funding_cut():
    rates = [{"timestamp": iso(t), "fundingRate": 1.5, "relativeFundingRate": "0.001"}
             for t in (START - H, START, CUT - H, CUT, CUT + H)]
    cols, dropped = parsers.parse_kraken_funding({"rates": rates}, start_ms=START, cutoff_ms=CUT)
    assert list(cols["ts_ms"]) == [START, CUT - H] and dropped == 3
    assert cols["ts_ms"].dtype == np.int64 and cols["relative_funding_rate"].dtype == np.float64
    cols, dropped = parsers.parse_kraken_funding(
        {"rates": [{"timestamp": iso(CUT + H * i), "fundingRate": 1, "relativeFundingRate": 1} for i in range(3)]},
        start_ms=START, cutoff_ms=CUT)
    assert cols["ts_ms"].size == 0 and dropped == 3


def test_parse_candles_straddle_and_cut():
    res = H
    cs = [{"time": t, "open": "1", "high": 2, "low": "0.5", "close": "1.5", "volume": 3}
          for t in (START - res, START, CUT - res, CUT - res + 1, CUT, CUT + res)]
    cols, dropped = parsers.parse_kraken_candles({"candles": cs}, resolution_ms=res, start_ms=START, cutoff_ms=CUT)
    assert list(cols["ts_ms"]) == [START, CUT - res] and dropped == 4
    hl = [{"t": t, "T": t + H, "o": "1", "h": "2", "l": "1", "c": "2", "v": "5"} for t in (START, CUT - H, CUT - 1)]
    cols, dropped = parsers.parse_hl_candles(hl, interval_ms=H, start_ms=START, cutoff_ms=CUT)
    assert list(cols["ts_ms"]) == [START, CUT - H] and dropped == 1


def test_parse_hl_funding_cut():
    rows = [{"time": t, "fundingRate": "0.0001", "premium": "0.0002"} for t in (START - 1, START, CUT - 1, CUT)]
    cols, dropped = parsers.parse_hl_funding(rows, start_ms=START, cutoff_ms=CUT)
    assert list(cols["ts_ms"]) == [START, CUT - 1] and dropped == 2


def test_parse_executions_columns_cut_malformed_dedup():
    seen = set()
    elements = [el(CUT - 1, 1), el(CUT, 2, price=SENTINEL), el(CUT + 5, 3, price=SENTINEL), el(START - 1, 4),
                {"uid": "x", "timestamp": START + 5, "event": {"Other": {}}}, {"uid": "y"}, el(START + 10, 1),
                el(START + 20, 5, side="Sell")]
    cols, dropped, malformed = parsers.parse_kraken_executions(
        {"elements": elements}, start_ms=START, cutoff_ms=CUT, seen=seen)
    assert dropped == 3 and malformed == 2
    assert list(cols["ts_ms"]) == [START + 20, CUT - 1] or list(cols["ts_ms"]) == sorted(cols["ts_ms"])
    assert not (cols["price"] == SENTINEL).any()
    assert set(cols) == set(parsers.EXEC_COLUMNS)
    i = list(cols["ts_ms"]).index(START + 20)
    assert cols["taker_side"][i] == -1 and cols["taker_side"].dtype == np.int8
    assert cols["maker_reduce_only"][i] and cols["taker_order_type"][i] == "lmt" and cols["limit_filled"][i]
    assert cols["taker_order_ts_ms"][i] == START + 15
    only_post = parsers.parse_kraken_executions({"elements": [el(CUT + 1, 9, SENTINEL)]}, start_ms=START,
                                                cutoff_ms=CUT)
    assert only_post[0]["ts_ms"].size == 0 and only_post[1] == 1


def test_missing_numbers_are_nan_and_timestamps_minus_one():
    e = el(START + 1, 7)
    ex = e["event"]["Execution"]["execution"]
    del ex["usdValue"]
    del ex["takerOrder"]["timestamp"]
    cols, _, _ = parsers.parse_kraken_executions({"elements": [e]}, start_ms=START, cutoff_ms=CUT)
    assert np.isnan(cols["usd_value"][0]) and cols["taker_order_ts_ms"][0] == -1


def test_assert_clean_and_loader_raise(tmp_path):
    with pytest.raises(HoldoutViolation):
        window.assert_clean(np.array([START, CUT]), "x")
    window.assert_clean(np.array([START, CUT - 1]), "x")
    window.assert_clean(np.array([], dtype=np.int64), "x")
    p = store.kraken_funding_path("PF_X", tmp_path)
    p.parent.mkdir(parents=True)
    pq.write_table(pa.table({"ts_ms": np.array([START, CUT], dtype=np.int64), "funding_rate_abs": [1.0, 2.0],
                             "relative_funding_rate": [1.0, 2.0]}), p)
    with pytest.raises(HoldoutViolation):
        store.load_kraken_funding("PF_X", tmp_path)
    with pytest.raises(HoldoutViolation):
        store.write_table(tmp_path / "bad.parquet", {"ts_ms": np.array([CUT], dtype=np.int64)})
    with pytest.raises(FileNotFoundError):
        store.load_kraken_funding("PF_NOPE", tmp_path)


def test_store_roundtrip_strings_and_empty(tmp_path):
    cols = parsers.parse_kraken_executions({"elements": [el(START + 1, 1), el(START + 2, 2)]}, start_ms=START,
                                           cutoff_ms=CUT)[0]
    store.write_table(store.executions_path("PF_X", "2025-11", tmp_path), cols)
    store.write_table(store.executions_path("PF_X", "2025-12", tmp_path), parsers.empty_executions())
    back = store.load_executions("PF_X", tmp_path)
    assert list(back["taker_order_type"]) == ["lmt", "lmt"] and back["taker_reduce_only"].dtype == np.bool_
    assert store.list_symbols("kraken/executions", tmp_path) == ["PF_X"]
    with pytest.raises(ValueError):
        store.safe_name("../x")


# ── net ──────────────────────────────────────────────────────────────────────────────────────────
def test_publicget_retries_and_4xx():
    seq = iter([429, 503, 200])

    def handler(req):
        code = next(seq)
        return httpx.Response(code, json={"ok": 1})

    cl, calls = make_client(handler)
    assert cl.get_json("/x") == {"ok": 1} and len(calls) == 3
    cl2, _ = make_client(lambda r: httpx.Response(404, json={}))
    with pytest.raises(PublicGetError) as e:
        cl2.get_json("/x")
    assert e.value.status == 404
    with pytest.raises(ValueError):
        cl2.get_json("https://evil.example/x")
    assert not hasattr(cl2, "post")


class BoomClient:
    def post(self, *a, **k):
        raise AssertionError("network used")


@pytest.mark.parametrize("kind", ["order", "exchange", "clearinghouseState", "userFills", "", None])
def test_hyperliquid_info_whitelist(kind):
    with pytest.raises(ValueError):
        net.hyperliquid_info({"type": kind}, client=BoomClient())
    with pytest.raises(ValueError):
        net.hyperliquid_info("meta", client=BoomClient())


def test_hyperliquid_info_posts_to_pinned_url_with_spacing():
    sleeps, seen = [], []

    class C:
        def post(self, url, json=None):
            seen.append((url, json))
            return httpx.Response(200, json=[1])

    t = [100.0]
    net._HL_LAST[0] = None
    kw = dict(client=C(), sleep=sleeps.append, clock=lambda: t[0])
    assert net.hyperliquid_info({"type": "meta"}, **kw) == [1]
    net.hyperliquid_info({"type": "meta"}, **kw)
    assert seen[0][0] == net.HL_INFO_URL and sleeps and sleeps[0] == pytest.approx(2.4)


# ── pagination / resume ──────────────────────────────────────────────────────────────────────────
def candle_handler(counter):
    def handler(req):
        q = dict(req.url.params)
        frm, to = int(q["from"]), int(q["to"])
        assert to * 1000 < CUT
        counter.append(frm)
        step = H // 1000
        out, t = [], frm
        while t <= to and len(out) < 2000:
            out.append({"time": t * 1000, "open": "1", "high": "2", "low": "1", "close": "1", "volume": 1})
            t += step
        return httpx.Response(200, json={"candles": out, "more_candles": t <= to})
    return handler


def test_candle_pagination_and_clip(tmp_path):
    frms = []
    cl, _ = make_client(candle_handler(frms))
    end = START + 2500 * H
    r = fetch.fetch_candles("spot", "1h", ["PF_A"], start_ms=START, end_ms=end, root=tmp_path, client=cl, workers=1)
    assert r["rows"] == 2500 and len(frms) == 2
    ts = store.load_candles("spot", "1h", "PF_A", tmp_path)["ts_ms"]
    assert ts[0] == START and np.all(np.diff(ts) == H)
    n = len(frms)
    fetch.fetch_candles("spot", "1h", ["PF_A"], start_ms=START, end_ms=end, root=tmp_path, client=cl)
    assert len(frms) == n  # resume: nothing requested
    # an end beyond the cutoff is clipped (the handler asserts to < cutoff)
    fetch.fetch_candles("mark", "1h", ["PF_A"], start_ms=CUT - 5 * H, end_ms=CUT + 10 * H, root=tmp_path, client=cl)
    assert store.load_candles("mark", "1h", "PF_A", tmp_path)["ts_ms"][-1] == CUT - H


def exec_handler(pages):
    def handler(req):
        q = dict(req.url.params)
        tok = q["continuation_token"] if "continuation_token" in q else None
        assert int(q["before"]) <= CUT
        body = pages[tok]
        return httpx.Response(200, json=body)
    return handler


def test_execution_slice_pagination_dedup_and_resume(tmp_path):
    t0 = 1782864000000
    pages = {
        None: {"elements": [el(t0 + 1, 1), el(t0 + 2, 2)], "len": 2, "continuationToken": "T1"},
        "T1": {"elements": [el(t0 + 2, 2), el(t0 + 3, 3), el(CUT + 9, 4, price=SENTINEL)], "len": 3,
               "continuationToken": "T2"},
        "T2": {"elements": [], "len": 0},
    }
    cl, calls = make_client(exec_handler(pages))
    r = fetch.fetch_execution_slice("PF_A", "2026-07", root=tmp_path, client=cl)
    assert r["rows"] == 3 and r["pages"] == 3 and r["dropped_after_cutoff"] == 1
    n = len(calls)
    r2 = fetch.fetch_execution_slice("PF_A", "2026-07", root=tmp_path, client=cl)
    assert r2["skipped"] and len(calls) == n
    with pytest.raises(ValueError):
        fetch.fetch_execution_slice("PF_A", "2024-01", root=tmp_path, client=cl)


def test_fetch_executions_order_empty_slices_and_max_seconds(tmp_path):
    cl, calls = make_client(lambda r: httpx.Response(200, json={"elements": [], "len": 0}))
    r = fetch.fetch_executions(["PF_B", "PF_A"], root=tmp_path, client=cl, workers=1)
    assert r["complete"] == ["PF_B", "PF_A"] and r["slices_total"] == 9
    assert [c.url.path.split("/")[5] for c in calls][:9] == ["PF_B"] * 9
    assert store.load_executions("PF_B", tmp_path)["ts_ms"].size == 0
    n = len(calls)
    r = fetch.fetch_executions(["PF_C"], root=tmp_path, client=cl, max_seconds=0)
    assert r["stopped_by_time"] and r["incomplete"] == ["PF_C"] and len(calls) == n


def test_hl_funding_pagination(tmp_path):
    seed = make_seed(tmp_path / "seed", kr={}, hl={})
    starts = []

    def info(body):
        starts.append(body["startTime"])
        assert body["endTime"] == CUT - 1
        s = body["startTime"]
        n = 500 if len(starts) == 1 else 100
        return [{"coin": "ZZZ", "fundingRate": "0.0001", "premium": "0.0001", "time": s + i * H} for i in range(n)]

    r = fetch.fetch_hl_funding(["ZZZ"], seed_dir=seed, root=tmp_path / "r", info=info)
    assert r["api_calls"] == 2 and r["coins"]["ZZZ"]["rows"] == 600
    assert starts[1] == START + 499 * H + 1


# ── no leak ──────────────────────────────────────────────────────────────────────────────────────
def test_sentinel_never_in_output_or_files(tmp_path, capsys):
    t0 = 1782864000000

    def handler(req):
        p = req.url.path
        post = {"time": CUT + 5, "open": "1", "high": "1", "low": "1", "close": SENTINEL, "volume": SENTINEL}
        if "/executions" in p:
            return httpx.Response(200, json={"elements": [el(t0, 1), el(CUT, 2, SENTINEL), el(CUT + 1, 3, SENTINEL)],
                                             "continuationToken": None})
        if "/charts/" in p:
            return httpx.Response(200, json={"candles": [dict(post, time=t0, close=1.0, volume=1), post],
                                             "more_candles": False})
        if "historicalfundingrates" in p:
            return httpx.Response(200, json={"rates": [
                {"timestamp": iso(CUT - H), "fundingRate": 1, "relativeFundingRate": 1},
                {"timestamp": iso(CUT), "fundingRate": SENTINEL, "relativeFundingRate": SENTINEL}]})
        return httpx.Response(404, json={})

    cl, _ = make_client(handler)
    seed = make_seed(tmp_path / "seed", kr={}, hl={})
    fetch.fetch_executions(["PF_A"], root=tmp_path / "r", client=cl)
    fetch.fetch_candles("trade", "1m", ["PF_A"], start_ms=t0, end_ms=t0 + 60_000, root=tmp_path / "r", client=cl)
    fetch.fetch_kraken_funding(["PF_A"], seed_dir=seed, root=tmp_path / "r", client=cl)
    fetch.fetch_hl_funding(["Q"], seed_dir=seed, root=tmp_path / "r", info=lambda b: [
        {"time": CUT, "fundingRate": str(SENTINEL), "premium": str(SENTINEL)}])
    out = capsys.readouterr()
    assert "123456" not in out.out + out.err
    raw = b"".join(p.read_bytes() for p in (tmp_path / "r").rglob("*.parquet"))
    assert b"123456" not in raw
    for p in (tmp_path / "r").rglob("*.parquet"):
        for col in pq.read_table(p).to_pydict().values():
            assert SENTINEL not in col


# ── seed ─────────────────────────────────────────────────────────────────────────────────────────
def make_seed(d: Path, kr: dict, hl: dict) -> Path:
    d.mkdir(parents=True, exist_ok=True)

    def table(rows, key, names):
        ts, keys, vals = [], [], {n: [] for n in names}
        for k, lst in rows.items():
            for t, *v in lst:
                keys.append(k)
                ts.append(t)
                for n, x in zip(names, v):
                    vals[n].append(x)
        return {key: np.array(keys, dtype=object), "ts_ms": np.array(ts, dtype=np.int64),
                **{n: np.array(v, dtype=np.float64) for n, v in vals.items()}}

    store.write_table(d / "kraken_funding.parquet",
                      table(kr, "symbol", ["funding_rate_abs", "relative_funding_rate"]))
    store.write_table(d / "hyperliquid_funding.parquet", table(hl, "coin", ["funding_rate", "premium"]))
    files = {n: {"sha256": hashlib.sha256((d / n).read_bytes()).hexdigest()}
             for n in ("kraken_funding.parquet", "hyperliquid_funding.parquet")}
    (d / "MANIFEST.json").write_text(json.dumps({"files": files}))
    return d


def test_seed_sha_mismatch_raises(tmp_path):
    seed = make_seed(tmp_path / "seed", kr={"PF_A": [(START, 1.0, 1.0)]}, hl={})
    fetch.verify_seed(seed)
    m = json.loads((seed / "MANIFEST.json").read_text())
    m["files"]["kraken_funding.parquet"]["sha256"] = "0" * 64
    (seed / "MANIFEST.json").write_text(json.dumps(m))
    with pytest.raises(fetch.SeedError):
        fetch.fetch_kraken_funding(["PF_A"], seed_dir=seed, root=tmp_path / "r", client=object())


def test_kraken_funding_union_and_conflicts(tmp_path):
    rows = [(START, 1.0, 0.1), (START + H, 2.0, 0.2), (START + 2 * H, 3.0, 0.3)]
    seed = make_seed(tmp_path / "seed", hl={}, kr={"PF_A": rows})
    rates = [{"timestamp": iso(START + H), "fundingRate": 2.0, "relativeFundingRate": 0.2},      # same
             {"timestamp": iso(START + 2 * H), "fundingRate": 3.5, "relativeFundingRate": 0.3},  # conflict
             {"timestamp": iso(START + 3 * H), "fundingRate": 4.0, "relativeFundingRate": 0.4}]
    cl, _ = make_client(lambda r: httpx.Response(200, json={"rates": rates}))
    r = fetch.fetch_kraken_funding(["PF_A"], seed_dir=seed, root=tmp_path / "r", client=cl)
    assert r["conflicts"] == 1 and r["rows"] == 4
    c = store.load_kraken_funding("PF_A", tmp_path / "r")
    assert list(c["funding_rate_abs"]) == [1.0, 2.0, 3.5, 4.0]  # fresh wins


def test_hl_coin_complete_in_seed_makes_no_api_call(tmp_path):
    seed = make_seed(tmp_path / "seed", kr={}, hl={"BTC": [(START, 1e-5, 1e-5), (CUT - 2 * H, 1e-5, 1e-5)]})

    def info(body):
        raise AssertionError("API used")

    r = fetch.fetch_hl_funding(["BTC"], seed_dir=seed, root=tmp_path / "r", info=info)
    assert r["api_calls"] == 0 and r["coins"]["BTC"]["source"] == "seed"
    assert store.load_hl_funding("BTC", tmp_path / "r")["ts_ms"].size == 2


# ── export ───────────────────────────────────────────────────────────────────────────────────────
def build_root(root):
    store.write_table(store.kraken_funding_path("PF_A", root), {
        "ts_ms": np.array([START, START + H], dtype=np.int64), "funding_rate_abs": np.array([1.0, 2.0]),
        "relative_funding_rate": np.array([0.1, 0.2])})
    store.write_json(store.instruments_path(root), {"downloaded_at": "x", "instruments": [{"symbol": "PF_A"}]})


def test_export_manifest_verifies_and_never_overwrites(tmp_path):
    src = tmp_path / "src"
    build_root(src)
    extra = tmp_path / "extra.json"
    extra.write_text("{}")
    m = export.export_dataset(src, tmp_path / "out", extra_files={"universe.json": extra})
    assert m["cutoff_exclusive"] == "2026-08-01" and "kraken/funding/PF_A.parquet" in m["files"]
    assert m["files"]["kraken/funding/PF_A.parquet"]["rows"] == 2
    assert export.verify_dataset(tmp_path / "out") == len(m["files"])
    assert (tmp_path / "out" / "README.md").is_file()
    with pytest.raises(FileExistsError):
        export.export_dataset(src, tmp_path / "out")
    (tmp_path / "out" / "kraken" / "funding" / "PF_A.parquet").write_bytes(b"x")
    with pytest.raises(ValueError):
        export.verify_dataset(tmp_path / "out")


def test_export_refuses_post_cutoff_rows(tmp_path):
    src = tmp_path / "src"
    build_root(src)
    pq.write_table(pa.table({"ts_ms": np.array([CUT], dtype=np.int64), "funding_rate_abs": [1.0],
                             "relative_funding_rate": [1.0]}), store.kraken_funding_path("PF_B", src))
    with pytest.raises(HoldoutViolation):
        export.export_dataset(src, tmp_path / "out")
    assert not (tmp_path / "out").exists()
