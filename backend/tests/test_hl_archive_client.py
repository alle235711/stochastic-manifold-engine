"""Hyperliquid info client: documented weights, rate limiter, HTTP 429 back-off on a real loopback mock server, resume,
atomic writes."""

import ast
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest

from research.datakit.hyperliquid_archive import fetch, guard, hl_client
from research.datakit.hyperliquid_archive.io_utils import read_json_gz, write_json_gz_atomic

PKG = Path(__file__).resolve().parents[1] / "research" / "datakit" / "hyperliquid_archive"
D0 = 1759968000000  # 2025-10-09T00:00:00Z


class FakeClock:
    def __init__(self):
        self.t = 1000.0
        self.sleeps = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def candle(i, step=86_400_000):
    t = D0 + i * step
    return {"t": t, "T": t + step - 1, "s": "BTC", "i": "1d", "o": "1", "c": "1", "h": "1", "l": "1", "v": "1", "n": 1}


class MockHL:
    """Loopback info endpoint. `plan` is a list of status codes consumed in order (200 afterwards)."""

    def __init__(self, plan=()):
        self.plan = list(plan)
        self.bodies = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.bodies.append(body)
                code = outer.plan.pop(0) if outer.plan else 200
                if code == 429:
                    self.send_response(429)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if body["type"] == "candleSnapshot":
                    out = [candle(i) for i in range(5)]
                elif body["type"] == "fundingHistory":
                    out = [
                        {"coin": body["coin"], "fundingRate": "0.0000125", "premium": "0", "time": D0 + 3_600_000 * i}
                        for i in range(24)
                    ]
                else:
                    out = {"universe": [{"name": "BTC", "szDecimals": 5, "maxLeverage": 40}]}
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/info"
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def mock():
    m = MockHL()
    yield m
    m.close()


def test_documented_weights():
    b = {
        "type": "candleSnapshot",
        "req": {"coin": "BTC", "interval": "4h", "startTime": D0, "endTime": D0 + 86_400_000 * 100 - 1},
    }
    assert hl_client.max_items(b) == 601 and hl_client.info_weight(b) == 20 + 11  # 20 + ceil(601 / 60)
    assert hl_client.info_weight(b, 60) == 21 and hl_client.info_weight(b, 61) == 22
    f = {"type": "fundingHistory", "coin": "BTC", "startTime": D0, "endTime": D0 + 500 * 3_600_000}
    assert hl_client.max_items(f) == 500 and hl_client.info_weight(f) == 20 + 25
    assert hl_client.info_weight({"type": "meta"}) == 20
    assert hl_client.WEIGHT_BUDGET_PER_MIN <= hl_client.WEIGHT_LIMIT_PER_MIN == 1200


def test_consecutive_requests_are_at_least_1_15_s_apart():
    clk = FakeClock()
    lim = hl_client.RateLimiter(clock=clk.now, sleep=clk.sleep)
    times = []
    for _ in range(6):
        lim.acquire(20)
        times.append(clk.t)
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert min(gaps) >= 1.15 - 1e-9 and max(gaps) < 1.2


def test_the_sliding_window_never_exceeds_the_weight_budget():
    clk = FakeClock()
    lim = hl_client.RateLimiter(budget=1000, min_interval_s=0.0, clock=clk.now, sleep=clk.sleep)
    sent = []
    for _ in range(60):
        lim.acquire(45)
        sent.append((clk.t, 45))
    for i, (t, _) in enumerate(sent):
        window = sum(w for s, w in sent if t - 60.0 < s <= t)
        assert window <= 1000, (i, window)
    assert clk.t - 1000.0 >= (60 * 45 - 1000) / 1000 * 60 - 60  # it actually had to wait
    with pytest.raises(ValueError):
        hl_client.RateLimiter(budget=1201)
    with pytest.raises(ValueError):
        lim.acquire(1001)


def test_a_429_is_retried_with_exponential_backoff_and_deterministic_jitter(mock):
    mock.plan = [429, 429, 200]
    clk = FakeClock()
    c = hl_client.HLClient(
        mock.url, limiter=hl_client.RateLimiter(clock=clk.now, sleep=clk.sleep), sleep=clk.sleep, seed=7
    )
    rows = c.candles("BTC", "1d", D0, D0 + 5 * 86_400_000 - 1)
    assert len(rows) == 5 and c.n_429 == 2 and len(mock.bodies) == 3
    waits = [s for s in clk.sleeps if s >= 4.0]  # the back-offs (the spacing sleeps are ~1.15 s)
    assert len(waits) == 2 and 5.0 <= waits[0] <= 5.0 * 1.25 and 10.0 <= waits[1] <= 10.0 * 1.25
    # same seed -> same waits
    mock.plan = [429, 429, 200]
    clk2 = FakeClock()
    c2 = hl_client.HLClient(
        mock.url, limiter=hl_client.RateLimiter(clock=clk2.now, sleep=clk2.sleep), sleep=clk2.sleep, seed=7
    )
    c2.candles("BTC", "1d", D0, D0 + 5 * 86_400_000 - 1)
    assert [s for s in clk2.sleeps if s >= 4.0] == waits


def test_persistent_429_ends_in_a_typed_error_after_max_retries(mock):
    mock.plan = [429] * 20
    clk = FakeClock()
    c = hl_client.HLClient(
        mock.url, limiter=hl_client.RateLimiter(clock=clk.now, sleep=clk.sleep), sleep=clk.sleep, max_retries=4
    )
    with pytest.raises(hl_client.HLRateLimitError):
        c.meta()
    assert len(mock.bodies) == 4 and c.n_429 == 4
    assert max(clk.sleeps) <= hl_client.HLClient().backoff_cap_s * 1.25 + 1e-9


def test_the_limiter_is_frozen_during_a_429_back_off(mock):
    mock.plan = [429, 200]
    clk = FakeClock()
    lim = hl_client.RateLimiter(clock=clk.now, sleep=clk.sleep)
    c = hl_client.HLClient(
        mock.url, limiter=lim, sleep=lambda s: None, seed=1
    )  # the client does not advance time; the limiter must
    c.meta()
    assert lim._frozen_until > 1000.0 and lim.waited_s >= 4.0


def test_other_4xx_is_not_retried(mock):
    mock.plan = [400]

    # the mock only knows 429/200: emulate with a transport error path instead
    class Resp:
        status_code = 422
        headers = {}

    class C:
        def post(self, *a, **k):
            return Resp()

    c = hl_client.HLClient(
        client=C(), sleep=lambda s: None, limiter=hl_client.RateLimiter(min_interval_s=0, sleep=lambda s: None)
    )
    with pytest.raises(hl_client.HLClientError) as e:
        c.meta()
    assert e.value.status == 422


def test_whitelist_and_pinned_base_url():
    with pytest.raises(ValueError, match="whitelist"):
        hl_client.HLClient(client=httpx.Client()).info({"type": "userFills", "user": "0x0"})
    with pytest.raises(ValueError, match="loopback"):
        hl_client.HLClient("https://example.com/info")
    hl_client.HLClient("http://127.0.0.1:9/info")
    hl_client.HLClient(hl_client.HL_INFO_URL)


def test_one_post_call_in_the_whole_package():
    posts = []
    for f in PKG.glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if (
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr in {"post", "put", "patch", "delete"}
            ):
                posts.append(f"{f.name}:{n.lineno}")
    assert len(posts) == 1 and posts[0].startswith("hl_client.py")
    forbidden = ("/order", "newOrder", "apiKey", "api_key", "X-MBX-APIKEY", "/exchange", "/account", "listenKey")
    for f in PKG.glob("*.py"):
        tree = ast.parse(f.read_text())
        docstrings = {
            id(n.body[0].value)
            for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
            and n.body
            and isinstance(n.body[0], ast.Expr)
            and isinstance(getattr(n.body[0], "value", None), ast.Constant)
        }
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings:
                for w in forbidden:
                    assert w not in n.value, (f.name, n.lineno, w)


# ── resume and atomic writes ───────────────────────────────────────────────────────────────────────────────────
def test_fetch_resumes_and_never_asks_twice(mock, tmp_path):
    clk = FakeClock()
    c = hl_client.HLClient(mock.url, limiter=hl_client.RateLimiter(clock=clk.now, sleep=clk.sleep), sleep=clk.sleep)
    assert fetch.fetch_candles(tmp_path, c, "BTC", "1d", "2025-10-09") == "ok"
    n = len(mock.bodies)
    assert fetch.fetch_candles(tmp_path, c, "BTC", "1d", "2025-10-09") == "cached" and len(mock.bodies) == n
    p = fetch.candles_path(tmp_path, "1d", "BTC")
    assert read_json_gz(p)["rows"][0]["t"] == D0 and not list(p.parent.glob("*.tmp"))
    s, e = D0, D0 + 24 * 3_600_000
    assert fetch.fetch_funding_window(tmp_path, c, "BTC", s, e) == "ok"
    assert fetch.fetch_funding_window(tmp_path, c, "BTC", s, e) == "cached"
    assert len(mock.bodies) == n + 1
    assert mock.bodies[0]["req"]["endTime"] < guard.LIMIT_MS


def test_gzip_files_are_deterministic(tmp_path):
    write_json_gz_atomic(tmp_path / "a.json.gz", {"x": [1, 2, 3]})
    write_json_gz_atomic(tmp_path / "b.json.gz", {"x": [1, 2, 3]})
    assert (tmp_path / "a.json.gz").read_bytes() == (tmp_path / "b.json.gz").read_bytes()


def test_funding_windows_cover_every_day_within_500_rows_and_stay_before_the_start():
    days = sorted({19_000, 19_001, 19_003, 19_030, 19_031, 20_453, 20_454})  # 20_454 = 2025-12-31
    wins = fetch.plan_funding_windows(days)
    for d in days:
        assert any(s <= d * 86_400_000 and (d + 1) * 86_400_000 <= e + 1 or e == guard.LAST_ALLOWED_MS for s, e in wins)
    for s, e in wins:
        assert (e - s) // 3_600_000 + 1 <= 500 and e <= guard.LAST_ALLOWED_MS
    assert wins[-1][1] == guard.LAST_ALLOWED_MS  # the stamp of 2026-01-01T00:00 is never requested
