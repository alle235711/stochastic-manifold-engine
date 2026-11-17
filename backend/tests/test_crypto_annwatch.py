"""annwatch: latency recorder of Binance announcements. Fake server only (no network), no price ever requested."""
import ast
from pathlib import Path

import httpx
import pytest

from crypto.annreact import annwatch as aw


def _payload(arts):
    return {"data": {"catalogs": [{"total": len(arts), "articles": [{"id": i, "code": "c", "title": t, "releaseDate": r} for i, t, r in arts]}]}}


class Fake:
    """A fake list endpoint: `feed[catalog]` is the list of articles newest first; like the real one it returns the
    first `pageSize` of them. `status[catalog]` is an optional script of HTTP statuses (one per request)."""

    def __init__(self, feed, status=None):
        self.feed, self.status, self.requests, self.now = feed, status or {}, [], 1_800_000_000.0

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        cat, k = int(req.url.params["catalogId"]), int(req.url.params["pageSize"])
        script = self.status.get(cat) or []
        code = script.pop(0) if script else 200
        return httpx.Response(code, json=_payload(self.feed[cat][:k]), headers={"age": "7", "x-cache": "Hit from cloudfront",
                                                                               "date": "Sat, 15 Jan 2027 08:00:00 GMT"})

    def watcher(self, **kw):
        self.slept = []
        kw.setdefault("sleep", self.slept.append)
        return aw.Watcher(httpx.Client(transport=httpx.MockTransport(self.handler)), clock=lambda: self.now, **kw)


T = 1_800_000_000_000
OLD = [(i, f"Binance Will List Old{i} (OLD{i})", T - 3_600_000 * i) for i in range(1, 61)]      # 60 old listings, hourly


def test_baseline_uses_the_largest_page_and_old_articles_are_never_new():
    f = Fake({48: list(OLD), 161: []})
    w = f.watcher()
    assert w.poll_once() == []                                  # baseline request
    assert [int(q.url.params["pageSize"]) for q in f.requests] == [50, 50]
    for _ in range(20):                                         # the rotation over the accepted sizes, twice and more
        f.now += 5
        assert w.poll_once() == []
    sizes = [int(q.url.params["pageSize"]) for q in f.requests if q.url.params["catalogId"] == "48"]
    assert sizes[1:9] == [1, 2, 3, 5, 10, 15, 20, 50] and sizes[9:17] == sizes[1:9] and w.counts["new"] == 0
    assert set(sizes) <= set(aw.PAGE_SIZES) and aw.PAGE_SIZES == (1, 2, 3, 5, 10, 15, 20, 50)
    assert all(q.method == "GET" and "cms/article/list/query" in str(q.url) for q in f.requests)


def test_an_old_article_scrolling_into_the_page_is_ignored_not_recorded():
    f = Fake({48: list(OLD), 161: []})
    w = f.watcher()
    w.poll_once()
    del f.feed[48][3]                                           # an article is removed: the 51st scrolls into the top 50
    w.fresh_until[48] = {k: (0.0 if k == 50 else 9e18) for k in aw.PAGE_SIZES}   # next request of catalogue 48: pageSize 50
    f.now += 2
    assert w.poll_once() == [] and w.counts["ignored_old"] == 1 and w.counts["new"] == 0


def test_a_new_announcement_gets_its_latency_family_and_headers_once():
    f = Fake({48: list(OLD), 161: [(900, "Binance Will Delist AAA on 2027-01-10", T - 86_400_000)]})
    w = f.watcher()
    w.poll_once()
    f.now += 2
    assert w.poll_once() == []
    f.feed[48].insert(0, (1000, "Binance Futures Will Launch USDⓈ-Margined BARUSDT Perpetual Contract", T + 3_000))
    f.feed[161].insert(0, (901, "Binance Will Delist ABC, XYZ on 2027-01-20", T + 3_500))
    f.now += 2                                                  # local clock: T + 4 s
    recs = w.poll_once()
    assert [(r["id"], r["family"], r["latency_ms"], r["catalog"]) for r in recs] == [(1000, "FL", 1_000, 48), (901, "DL", 500, 161)]
    r = recs[0]
    assert r["poll_gap_ms"] == 2_000 and r["age"] == "7" and r["x_cache"] == "Hit from cloudfront" and "title" not in r
    f.now += 2
    assert w.poll_once() == [] and w.counts["new"] == 2         # seen once, never recorded twice


def test_an_empty_catalogue_does_not_block_the_rotation_of_the_other():
    f = Fake({48: list(OLD), 161: []})
    w = f.watcher()
    for _ in range(4):
        w.poll_once()
    assert [int(q.url.params["pageSize"]) for q in f.requests if q.url.params["catalogId"] == "48"] == [50, 1, 2, 3]
    assert [int(q.url.params["pageSize"]) for q in f.requests if q.url.params["catalogId"] == "161"] == [50, 50, 50, 50]


def test_an_empty_first_answer_is_not_a_baseline():
    f = Fake({48: [], 161: []})
    w = f.watcher()
    w.poll_once()
    assert w.baseline_ms[48] is None
    f.feed[48] = list(OLD)
    f.now += 2
    assert w.poll_once() == [] and w.baseline_ms[48] is not None and w.cycle[48] == 0  # still the baseline request (pageSize 50)
    assert [int(q.url.params["pageSize"]) for q in f.requests if q.url.params["catalogId"] == "48"] == [50, 50]


def test_refusals_back_off_and_three_in_a_row_stop_the_watcher():
    f = Fake({48: list(OLD), 161: []}, status={48: [200, 429, 200, 429, 418, 403]})
    w = f.watcher()
    for _ in range(5):                                          # a good answer in between resets the strikes
        w.poll_once()
    assert f.slept == [60.0, 60.0, 120.0]                       # wait 60 s after the 1st refusal in a row, 120 s after the 2nd
    with pytest.raises(aw.Blocked):
        w.poll_once()


def test_repeated_bad_requests_stop_the_watcher_and_one_good_answer_resets():
    f = Fake({48: list(OLD), 161: list(OLD)}, status={48: [200, 400, 400, 200], 161: [200, 400, 400]})
    w = f.watcher()
    for _ in range(3):
        w.poll_once()
    assert w.bad_requests == 4 and f.slept == []                # a 400 is never waited on
    w.poll_once()                                               # 48 answers 200: the count restarts
    assert w.bad_requests == 0
    g = Fake({48: list(OLD), 161: list(OLD)}, status={48: [200] + [400] * 5, 161: [200] + [400] * 5})
    w = g.watcher()
    w.poll_once()
    with pytest.raises(aw.Blocked, match="400"):
        for _ in range(3):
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


def test_summary_reports_the_cdn_age_of_the_answers_that_carried_the_new_announcements():
    base = {"seen_local_ms": 10_000, "server_date_ms": 9_000, "family": "SL", "poll_gap_ms": 5_000}
    recs = [{**base, "latency_ms": 100_000, "age": "97"}, {**base, "latency_ms": 3_000, "age": None}] * 3
    s = aw.summarise(recs)
    assert s["cdn_age_s"] == {"share_with_age": 0.5, "p50": 97.0, "p90": 97.0}


def test_next_page_size_follows_the_cdn_expiry_not_a_fixed_rotation():
    class Ages(Fake):
        ages = {1: "110", 2: "0", 3: "0", 5: "0", 10: "0", 15: "0", 20: "0", 50: "0"}

        def handler(self, req):
            r = super().handler(req)
            r.headers["age"] = self.ages[int(req.url.params["pageSize"])]
            return r

    f = Ages({48: list(OLD), 161: list(OLD)})
    w = f.watcher()
    for _ in range(9):                                          # baseline + one pass over the 8 keys
        w.poll_once()
        f.now += 5
    sizes = [int(q.url.params["pageSize"]) for q in f.requests if q.url.params["catalogId"] == "48"]
    assert sizes[0] == 50 and sizes[1:8] == [1, 2, 3, 5, 10, 15, 20]   # baseline (50), then the never-seen keys in order
    # key 1 came back 110 s old at t + 5 s: its copy expired at t + 15 s, before the baseline copy of 50 (t + 120 s)
    assert w.fresh_until[48][1] == pytest.approx(1_800_000_000.0 + 5 + aw.CDN_TTL_S - 110)
    assert sizes[8] == 1
