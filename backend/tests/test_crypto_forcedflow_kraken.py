"""Kraken data layer of the forced-flow study: parsers (sentinel rows), pagination, chunking, window merging,
coverage, export. No network (httpx.MockTransport)."""

import json
from datetime import datetime

import httpx
import pandas as pd
import pytest

from crypto.forcedflow import export_ffkraken as ex
from crypto.forcedflow import kraken as kr
from crypto.forcedflow import parsers_kraken as pk
from crypto.holdout import HoldoutViolation

CUT = kr.CUTOFF_MS
START = 1_000_000_000_000
END = START + 10_000_000


def ms(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


# ── parsers: sentinel rows ────────────────────────────────────────────────────────────────────────────────────────
def test_candles_sentinels():
    pay = {"candles": [{"time": START - 60000, "open": "1", "high": "1", "low": "1", "close": "1", "volume": "1"},
                       {"time": START, "open": "1", "high": "2", "low": "0.5", "close": "1.5", "volume": "3"},
                       {"time": END, "open": "9", "high": "9", "low": "9", "close": "9", "volume": "9"},
                       {"time": CUT + 60000, "open": "9", "high": "9", "low": "9", "close": "9", "volume": "9"}],
           "more_candles": False}
    cols, dropped = pk.parse_candles(pay, start_ms=START, cutoff_ms=END)
    assert cols["ts_ms"].tolist() == [START] and dropped == 3
    with pytest.raises(HoldoutViolation):  # a cutoff beyond the holdout lets a row survive: must raise
        pk.parse_candles(pay, start_ms=START, cutoff_ms=CUT + 10 * 60000)


def _el(ts, uid, taker="Buy", tt="Market", mt="Post"):
    return {"timestamp": ts, "event": {"Execution": {"execution": {
        "uid": uid, "price": 10.0, "quantity": 2.0, "markPrice": 10.1, "usdValue": 20.0,
        "takerOrder": {"direction": taker, "orderType": tt}, "makerOrder": {"orderType": mt}}}}}


def test_executions_sentinels_and_dedup():
    pay = {"elements": [_el(START - 1, "a"), _el(START, "b"), _el(START + 5, "b"), _el(START + 6, "c", "Sell", "Liquidation", "Unwind"),
                        _el(END, "d"), _el(CUT + 1, "e"), {"timestamp": START + 1, "event": {}}]}
    seen = set()
    cols, dropped, malformed = pk.parse_executions(pay, start_ms=START, cutoff_ms=END, seen=seen)
    assert cols["uid"].tolist() == ["b", "c"]
    assert dropped == 3 and malformed == 1
    assert cols["taker_side"].tolist() == [1, -1]
    assert cols["taker_order_type"].tolist() == ["Market", "Liquidation"]
    assert cols["maker_order_type"].tolist() == ["Post", "Unwind"]
    with pytest.raises(HoldoutViolation):
        pk.parse_executions(pay, start_ms=START, cutoff_ms=CUT + 10)


def test_analytics_sentinels_and_shapes():
    s = START // 1000
    oi = {"result": {"timestamp": [s - 300, s, s + 300, CUT // 1000 + 5],
                     "data": [["1", "1", "1", "1"], ["1", "2", "0.5", "1.5"], ["bad"], ["9", "9", "9", "9"]], "more": False}}
    cols, dropped = pk.parse_analytics(oi, "open-interest", start_ms=START, cutoff_ms=START + 600_000)
    assert cols["ts_ms"].tolist() == [START] and cols["close"].tolist() == [1.5] and dropped == 3
    lv = {"result": {"timestamp": [s - 300, s, CUT // 1000], "data": ["0", "4.5", "1"], "more": False}}
    cols, dropped = pk.parse_analytics(lv, "liquidation-volume", start_ms=START, cutoff_ms=START + 600_000)
    assert cols["quantity"].tolist() == [4.5] and dropped == 2
    with pytest.raises(HoldoutViolation):
        pk.parse_analytics(lv, "liquidation-volume", start_ms=START, cutoff_ms=CUT + 1000)


def test_funding_sentinels():
    pay = {"rates": [{"timestamp": "2024-12-31T23:00:00Z", "fundingRate": 1, "relativeFundingRate": 1},
                     {"timestamp": "2025-01-01T00:00:00Z", "fundingRate": 0.5, "relativeFundingRate": 0.25},
                     {"timestamp": "2026-08-01T00:00:00Z", "fundingRate": 7, "relativeFundingRate": 7},
                     {"timestamp": "2026-11-01T00:00:00Z", "fundingRate": 7, "relativeFundingRate": 7}]}
    cols, dropped = pk.parse_funding(pay, start_ms=kr.WINDOW_START_MS, cutoff_ms=CUT)
    assert cols["ts_ms"].tolist() == [kr.WINDOW_START_MS] and dropped == 3
    assert cols["relative_rate"].tolist() == [0.25] and cols["abs_rate"].tolist() == [0.5]
    with pytest.raises(HoldoutViolation):
        pk.parse_funding(pay, start_ms=kr.WINDOW_START_MS, cutoff_ms=CUT + 10**10)


def test_instruments():
    inst = pk.parse_instruments({"instruments": [
        {"symbol": "PF_SOLUSD", "openingDate": "2022-03-22T14:16:56Z", "retailMarginLevels": [{"initialMargin": 0.01}]},
        {"symbol": "FI_XBTUSD_X", "openingDate": "x"}]})
    assert list(inst) == ["PF_SOLUSD"] and inst["PF_SOLUSD"]["retailMarginLevels"]


# ── intervals ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_interval_algebra():
    assert kr.merge_intervals([(5, 10), (0, 3), (3, 4), (8, 12)]) == [(0, 4), (5, 12)]
    assert kr.subtract_intervals([(0, 20)], [(5, 10), (15, 30)]) == [(0, 5), (10, 15)]
    assert kr.subtract_intervals([(0, 20)], [(0, 20)]) == []


def test_window_clipped_at_cutoff():
    w = kr.event_windows(CUT - 5 * 60000)
    assert all(b <= CUT for ws in w.values() for _, b in ws)


# ── fake Kraken ───────────────────────────────────────────────────────────────────────────────────────────────────
class Fake:
    def __init__(self):
        self.calls = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        assert req.method == "GET" and req.url.host == "futures.kraken.com"
        q = dict(req.url.params)
        path = req.url.path
        self.calls.append((path, q))
        if "/charts/v1/trade/" in path or "/charts/v1/mark/" in path:
            frm, to = int(q["from"]), int(q["to"])
            step = 86400 if path.endswith("/1d") else 60
            t = (frm + step - 1) // step * step
            cs = []
            while t <= to:
                cs.append({"time": t * 1000, "open": "1", "high": "1", "low": "1", "close": "1", "volume": "1"})
                t += step
            assert len(cs) <= 2000
            return httpx.Response(200, json={"candles": cs, "more_candles": False})
        if "/history/v3/market/" in path:
            a, b = int(q["since"]), int(q["before"])
            tok = q.get("continuation_token")
            pages = {None: ([_el(a, f"{a}u1"), _el(a + 1, f"{a}u2")], "t1"),
                     "t1": ([_el(a + 1, f"{a}u2"), _el(a + 2, f"{a}u3")], "t2"),   # u2 repeated: de-dup
                     "t2": ([_el(a + 3, f"{a}u4")], None)}
            els, nxt = pages[tok]
            body = {"elements": [e for e in els if a <= e["timestamp"] < b]}
            if nxt:
                body["continuationToken"] = nxt
            return httpx.Response(200, json=body)
        if "/analytics/" in path:
            s, to, iv = int(q["since"]), int(q["to"]), int(q["interval"])
            assert iv == 300
            ts = list(range((s + 299) // 300 * 300, to + 1, 300))
            data = ["0"] * len(ts) if path.endswith("liquidation-volume") else [["1", "2", "0.5", "1.5"]] * len(ts)
            return httpx.Response(200, json={"result": {"timestamp": ts, "data": data, "more": False}, "errors": []})
        raise AssertionError(path)


def make_client(fake):
    return kr.PublicGet(transport=httpx.MockTransport(fake.handler), sleep=lambda s: None, max_rps=1000)


def test_executions_pagination_and_dedup():
    fake = Fake()
    cl = make_client(fake)
    a = ms("2025-03-01T10:00:00Z")
    df, info = kr.fetch_executions_window(cl, "PF_XBTUSD", a, a + 1000)
    assert [u[-2:] for u in df["uid"]] == ["u1", "u2", "u3", "u4"] and info["pages"] == 3
    toks = [c[1].get("continuation_token") for c in fake.calls]
    assert toks == [None, "t1", "t2"] and all(c[1]["sort"] == "asc" for c in fake.calls)


def test_candle_chunking_at_most_2000():
    fake = Fake()
    cl = make_client(fake)
    a = ms("2025-03-01T00:00:00Z")
    df, _, calls = kr._download_candles(cl, "trade", "1m", kr.MIN, "PF_XBTUSD", a, a + 4500 * kr.MIN)
    assert calls == 3 and len(df) == 4500 and df["ts_ms"].is_unique and df["ts_ms"].is_monotonic_increasing


def test_never_requests_beyond_cutoff():
    cl = make_client(Fake())
    with pytest.raises(HoldoutViolation):
        kr.fetch_executions_window(cl, "PF_XBTUSD", CUT - 1000, CUT + 1000)


def _events(tmp_path, rows):
    p = tmp_path / "ev.csv"
    pd.DataFrame(rows, columns=["symbol", "ksym", "T"]).to_csv(p, index=False)
    return p


def test_event_window_merging_and_no_refetch(tmp_path):
    fake = Fake()
    cl = make_client(fake)
    # two events of the same symbol 20 min apart (overlapping windows), one other symbol
    p = _events(tmp_path, [("BTCUSDT", "PF_XBTUSD", "2025-03-01T10:00:00Z"), ("BTCUSDT", "PF_XBTUSD", "2025-03-01T10:20:00Z"),
                           ("ETHUSDT", "PF_ETHUSD", "2025-03-01T10:00:00Z")])
    plan = kr.plan_event_windows(pd.read_csv(p))
    t1, t2 = ms("2025-03-01T10:00:00Z"), ms("2025-03-01T10:20:00Z")
    assert plan["PF_XBTUSD"]["candles"] == [(t1 + kr.CANDLE_WINDOW[0], t2 + kr.CANDLE_WINDOW[1])]  # merged: one window
    assert plan["PF_XBTUSD"]["analytics"] == [(t1 + kr.ANALYTICS_WINDOW[0], t2 + kr.ANALYTICS_WINDOW[1])]
    ex_w = plan["PF_XBTUSD"]["executions"]
    # [T1-10, T1+15), [T1+50, T1+80), [T1+230, T1+255) and the same shifted by 20 min: first two shifted overlap T1+15..T2-10
    assert ex_w[0] == (t1 - 10 * kr.MIN, t2 + 15 * kr.MIN) and all(b > a for a, b in ex_w)
    assert all(ex_w[i][1] < ex_w[i + 1][0] for i in range(len(ex_w) - 1))
    res = kr.fetch_event_windows(p, tmp_path / "cache", cl, workers=2)
    assert not res["errors"]
    n_first = len(fake.calls)
    st = kr.KrakenStore(tmp_path / "cache")
    c = st.candles("PF_XBTUSD", "trade", t1 + kr.CANDLE_WINDOW[0], t2 + kr.CANDLE_WINDOW[1])
    assert len(c) == (kr.CANDLE_WINDOW[1] - kr.CANDLE_WINDOW[0]) // kr.MIN + 20 and c["ts_ms"].is_unique
    ex = st.executions("PF_XBTUSD", 0, CUT)
    assert len(ex) == 4 * len(ex_w) and "uid" not in ex.columns and ex["ts_ms"].is_monotonic_increasing
    assert not st.analytics("PF_XBTUSD", "open-interest", 0, CUT).empty
    kr.fetch_event_windows(p, tmp_path / "cache", cl, workers=2)  # free re-run
    assert len(fake.calls) == n_first


def test_covered_exec_windows_semantics(tmp_path):
    cl = make_client(Fake())
    p = _events(tmp_path, [("BTCUSDT", "PF_XBTUSD", "2025-03-01T10:00:00Z")])
    kr.fetch_event_windows(p, tmp_path / "c", cl, workers=1)
    st = kr.KrakenStore(tmp_path / "c")
    t = ms("2025-03-01T10:00:00Z")
    cov = st.covered_exec_windows("PF_XBTUSD")
    assert cov == [(t + a, t + b) for a, b in kr.EXEC_WINDOWS]
    assert st.covered_exec_windows("PF_NOPE") == []  # never fetched
    # a gap between windows is "not fetched", not "no prints"
    assert not any(a <= t + 30 * kr.MIN < b for a, b in cov)


def test_event_near_cutoff_is_clipped(tmp_path):
    cl = make_client(Fake())
    p = _events(tmp_path, [("BTCUSDT", "PF_XBTUSD", "2026-07-31T23:50:00Z")])
    kr.fetch_event_windows(p, tmp_path / "c", cl, workers=1)
    assert all(b <= CUT for _, b in kr.KrakenStore(tmp_path / "c").covered_exec_windows("PF_XBTUSD"))


def test_labelcheck_draw_and_compare():
    sym, days = kr.labelcheck_draw()
    assert sym not in kr.LABEL_EXCLUDED and sym in kr.primary_ksyms() and len(set(days)) == 5
    assert (sym, days) == kr.labelcheck_draw()
    a = ms("2025-03-01T00:00:00Z")
    prints = pd.DataFrame({"ts_ms": [a + 10_000, a + 299_999, a + 300_000 + 5], "quantity": [1.0, 2.0, 4.0],
                           "taker_order_type": ["Liquidation", "PartialLiquidation", "Market"]})
    an = pd.DataFrame({"ts_ms": [a, a + 300_000], "quantity": [3.0, 0.0]})
    r = kr.compare_label(prints, an)
    assert r["matches_open"] == 2 and r["nonzero_matches_open"] == 1 and r["nonzero_buckets"] == 1
    assert r["matches_close"] == 0  # close label puts the 3.0 into the next bucket (3 vs 0 and 0 vs 3)


def test_funding_daily_and_meta_cached(tmp_path):
    fake = Fake()
    cl = kr.PublicGet(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={
        "rates": [{"timestamp": "2025-01-01T00:00:00Z", "fundingRate": 1, "relativeFundingRate": 2},
                  {"timestamp": "2026-09-01T00:00:00Z", "fundingRate": 1, "relativeFundingRate": 2}]})
        if "funding" in r.url.path else fake.handler(r)), sleep=lambda s: None, max_rps=1000)
    assert kr.fetch_funding("PF_XBTUSD", tmp_path, cl)["rows"] == 1
    assert kr.fetch_funding("PF_XBTUSD", tmp_path, cl)["cached"]
    d = kr.fetch_daily_trade("PF_XBTUSD", tmp_path, cl)
    assert d["rows"] == (CUT - kr.DAILY_START_MS) // kr.DAY
    assert kr.KrakenStore(tmp_path).funding("PF_XBTUSD")["relative_rate"].tolist() == [2.0]


# ── export ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_export_refuses_existing_and_manifest_sha(tmp_path):
    import hashlib

    cl = make_client(Fake())
    src = tmp_path / "src"
    p = _events(tmp_path, [("BTCUSDT", "PF_XBTUSD", "2025-03-01T10:00:00Z")])
    kr.fetch_event_windows(p, src, cl, workers=1)
    (src / "labelcheck.json").write_text(json.dumps({"x": 1}))
    (src / "instruments.json").write_text(json.dumps({"fetch_date": "2026-11-14", "instruments": {}}))
    out = tmp_path / "ffkraken_v1"
    man = ex.export(out, src_root=src)
    assert (out / "MANIFEST.json").exists() and man["files"]
    for f in man["files"] + man["metadata_files"]:
        assert hashlib.sha256((out / f["path"]).read_bytes()).hexdigest() == f["sha256"]
    f0 = [f for f in man["files"] if f["kind"] == "executions"][0]
    assert f0["rows"] == 12 and f0["first_ts"] < f0["last_ts"] and f0["fetch_date"]
    assert max(f["bytes"] for f in man["files"]) < ex.MAX_FILE_BYTES
    with pytest.raises(FileExistsError):
        ex.export(out, src_root=src)
    with pytest.raises(FileExistsError):
        ex.export(tmp_path, src_root=src)
