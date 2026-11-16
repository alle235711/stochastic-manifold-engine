"""annwatch: latency recorder of Binance announcements. Fake server only (no network), no price ever requested."""
import ast
from pathlib import Path

import httpx
import pytest

from crypto.annreact import annwatch as aw


def _payload(arts):
    return {"data": {"catalogs": [{"total": len(arts), "articles": [{"id": i, "code": "c", "title": t, "releaseDate": r} for i, t, r in arts]}]}}


class Fake:
    def __init__(self, script):
        self.script, self.requests, self.now = script, [], 1_800_000_000.0

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        cat = int(req.url.params["catalogId"])
        status, arts = self.script[cat].pop(0) if self.script[cat] else (200, [])
        return httpx.Response(status, json=_payload(arts), headers={"age": "7", "x-cache": "Hit from cloudfront",
                                                                     "date": "Sat, 15 Jan 2027 08:00:00 GMT"})

    def watcher(self):
        return aw.Watcher(httpx.Client(transport=httpx.MockTransport(self.handler)), clock=lambda: self.now)


def test_baseline_is_not_recorded_and_a_new_announcement_gets_its_latency_and_family():
    t = 1_800_000_000_000
    old = (1, "Binance Will List Foo (FOO)", t - 5_000_000)
    new = (2, "Binance Futures Will Launch USDⓈ-Margined BARUSDT Perpetual Contract", t + 1_000)
    gone = (9, "Binance Will Delist ABC, XYZ on 2027-01-20", t + 2_000)
    f = Fake({48: [(200, [old]), (200, [old]), (200, [new, old])], 161: [(200, []), (200, []), (200, [gone])]})
    w = f.watcher()
    assert w.poll_once() == []                                  # baseline of catalogue 48; 161 answered empty: no baseline yet
    f.now += 2
    assert w.poll_once() == []
    f.now += 2                                                  # local clock: t + 4 s
    recs = w.poll_once()
    assert [r["id"] for r in recs] == [2]                       # the delisting list had no baseline before: its first content is baseline
    r = recs[0]
    assert r["latency_ms"] == 3_000 and r["family"] == "FL" and r["catalog"] == 48 and r["poll_gap_ms"] == 2_000
    assert r["age"] == "7" and r["x_cache"] == "Hit from cloudfront" and "title" not in r
    assert w.poll_once() == []                                  # seen once, never recorded twice
    assert all(q.method == "GET" for q in f.requests)
    sizes = [int(q.url.params["pageSize"]) for q in f.requests if q.url.params["catalogId"] == "48"]
    assert sizes == [1, 2, 3, 4]                                # rotating cache keys
    assert all("cms/article/list/query" in str(q.url) for q in f.requests)


def test_three_refusals_in_a_row_stop_the_watcher():
    f = Fake({48: [(429, []), (200, []), (429, []), (418, []), (403, [])], 161: [(200, [])] * 5})
    w = f.watcher()
    w.poll_once()
    w.poll_once()                                               # a good answer resets the strikes
    w.poll_once()
    w.poll_once()
    with pytest.raises(aw.Blocked):
        w.poll_once()


def test_family_rules_and_parser_skip_malformed_rows():
    assert aw.family("Binance Will Delist ABC on 2027-01-20", 161) == "DL"
    assert aw.family("Binance Will Delist Margin Pairs", 161) == "OTHER"
    assert aw.family("Introducing Foo (FOO) on Binance HODLer Airdrops", 48) == "AD"
    assert aw.family("Binance Will List Foo (FOO)", 48) == "SL" and aw.family("Notice", 48) == "OTHER"
    rows = aw.parse_articles({"data": {"catalogs": [{"articles": [{"id": 1, "releaseDate": 5, "title": "x"}, {"id": "bad"}, {"releaseDate": 3}]}]}})
    assert rows == [{"id": 1, "release_ms": 5, "title": "x"}] and aw.parse_articles({}) == []


def test_summary_quantiles_exclusions_and_verdicts():
    base = {"seen_local_ms": 10_000, "server_date_ms": 9_000, "family": "SL"}
    recs = [{**base, "latency_ms": 1_000 * k, "poll_gap_ms": 2_000} for k in range(1, 21)]
    recs.append({**base, "latency_ms": 9_999_999, "poll_gap_ms": 600_000})      # seen after a silence: excluded
    recs.append({**base, "latency_ms": 9_999_999, "poll_gap_ms": None})
    s = aw.summarise(recs)
    assert s["valid"] == 20 and s["excluded_after_a_silence"] == 2 and s["latency_ms"]["p50"] == 10_500
    assert s["verdict"].startswith("5 s < p90 <= 30 s") and s["median_local_minus_server_clock_ms"] == 1_000
    fast = aw.summarise([{**base, "latency_ms": 2_000, "poll_gap_ms": 2_000}] * 25)
    assert fast["verdict"].startswith("p90 <= 5 s") and fast["share_within_3s"] == 1.0
    slow = aw.summarise([{**base, "latency_ms": 44_000, "poll_gap_ms": 2_000}] * 5)
    assert slow["verdict"].startswith("p90 > 30 s") and "keep recording" in slow["verdict"]
    assert aw.summarise([])["verdict"] == "no valid record yet"


def test_annwatch_names_one_host_one_path_and_never_a_market_data_endpoint():
    src = Path(aw.__file__).read_text()
    urls = [n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("http")]
    assert urls == [aw.URL]
    for word in ("klines", "aggTrades", "ticker", "depth", "data.binance.vision", "fapi", "/api/v3"):
        assert word not in src
