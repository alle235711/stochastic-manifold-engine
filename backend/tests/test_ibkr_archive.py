"""agent/data/ibkr_archive.py on a fake IB and a fake clock (zero network,
no real sleeps): backward pagination over several blocks, resume after an
interruption, idempotent upserts, the pacing limiter, the head-timestamp
bound, the bar in progress dropped, the forex mapping, 162 handling and
the CLI. Test 7 of the IBKR data layer."""

import contextlib
import csv
from datetime import datetime, timedelta, timezone

import pytest

from agent.data import ibkr_archive as arc_mod
from agent.data.ibkr_archive import (
    ArchivePuller, IbkrArchive, Pacer, ib_end,
)
from ibkr_fakes import FakeIB, bar, block_network

UTC = timezone.utc
SPANS = {"1 D": 1, "1 W": 7, "2 W": 14, "1 M": 30, "1 Y": 365}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    block_network(monkeypatch)


class FakeTime:
    def __init__(self):
        self.t = 1000.0
        self.slept = []

    def clock(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def session_grid(start, end, step=timedelta(minutes=5)):
    """Winter (EST) regular-session bar starts in [start, end), weekdays,
    14:30-21:00 UTC."""
    t = start.replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    while t < end:
        if t >= start and t.weekday() < 5 and \
                (14, 30) <= (t.hour, t.minute) < (21, 0):
            out.append(t)
        t += step
    return out


def grid_history(data_start, step=timedelta(minutes=5), now=None):
    def hist(kw):
        end = datetime.strptime(kw["endDateTime"], "%Y%m%d-%H:%M:%S") \
            .replace(tzinfo=UTC)
        if now is not None:
            end = min(end, now)
        start = max(end - timedelta(days=SPANS[kw["durationStr"]]),
                    data_start)
        return [bar(t, 100 + 0.001 * i)
                for i, t in enumerate(session_grid(start, end, step))]
    return hist


def puller(archive, ib, now, ft=None, **kw):
    ft = ft or FakeTime()
    return ArchivePuller(archive, ib,
                         pacer=Pacer(clock=ft.clock, sleep=ft.sleep),
                         clock=lambda: now, sleep=ft.sleep,
                         contract_factory=lambda s: f"<{s}>", **kw)


NOW = datetime(2026, 2, 10, 12, 0, tzinfo=UTC)
FROM = datetime(2026, 1, 5, 5, 0, tzinfo=UTC)          # 00:00 New York
TO = datetime(2026, 2, 1, 5, 0, tzinfo=UTC)


@pytest.fixture
def archive(tmp_path):
    a = IbkrArchive(tmp_path / "bars.db")
    yield a
    a.close()


def stored_starts(archive, symbol="AAPL", interval="5m", what="TRADES",
                  rth=True, start=None, end=None):
    df = archive.bars(symbol, interval, what, rth, start, end)
    return [t.to_pydatetime() for t in df.index]


def test_pagination_over_several_blocks(archive):
    ib = FakeIB(history=grid_history(datetime(2025, 1, 1, tzinfo=UTC)))
    p = puller(archive, ib, NOW)
    out = p.pull("AAPL", "5m", FROM, TO)
    assert len(ib.hist_requests) >= 4 and out["blocks"] == \
        len(ib.hist_requests)
    kw = ib.hist_requests[0]
    assert kw["endDateTime"] == ib_end(TO) == "20260201-05:00:00"
    assert kw["durationStr"] == "1 W" and kw["barSizeSetting"] == "5 mins"
    assert kw["formatDate"] == 2 and kw["useRTH"] is True
    assert kw["whatToShow"] == "TRADES"
    ends = [r["endDateTime"] for r in ib.hist_requests]
    assert ends == sorted(ends, reverse=True)           # backwards
    assert stored_starts(archive, start=FROM, end=TO) == \
        session_grid(FROM, TO)
    assert len(ib.head_requests) == 1


def test_resume_after_an_interruption(archive):
    full = grid_history(datetime(2025, 1, 1, tzinfo=UTC))
    calls = {"n": 0}

    def flaky(kw):
        calls["n"] += 1
        if calls["n"] == 3:
            raise KeyboardInterrupt
        return full(kw)
    ib1 = FakeIB(history=flaky)
    with pytest.raises(KeyboardInterrupt):
        puller(archive, ib1, NOW).pull("AAPL", "5m", FROM, TO)
    done_ends = [r["endDateTime"] for r in ib1.hist_requests[:2]]
    interrupted = ib1.hist_requests[2]["endDateTime"]
    n_before = len(stored_starts(archive))
    assert n_before > 0                                   # two whole blocks
    ib2 = FakeIB(history=full)
    puller(archive, ib2, NOW).pull("AAPL", "5m", FROM, TO)
    ends2 = [r["endDateTime"] for r in ib2.hist_requests]
    assert ends2[0] == interrupted                        # resumes there
    assert not set(done_ends) & set(ends2)                # no re-request
    assert ib2.head_requests == []                        # head cached
    assert stored_starts(archive, start=FROM, end=TO) == \
        session_grid(FROM, TO)


def test_idempotent(archive):
    hist = grid_history(datetime(2025, 1, 1, tzinfo=UTC))
    puller(archive, FakeIB(history=hist), NOW).pull("AAPL", "5m", FROM, TO)
    rows = archive.conn.execute(
        "SELECT symbol, interval, bar_start_utc, open, close FROM bars "
        "ORDER BY bar_start_utc").fetchall()
    ib2 = FakeIB(history=hist)
    out = puller(archive, ib2, NOW).pull("AAPL", "5m", FROM, TO)
    assert ib2.hist_requests == [] and out["skipped"] >= 1
    assert archive.conn.execute(
        "SELECT symbol, interval, bar_start_utc, open, close FROM bars "
        "ORDER BY bar_start_utc").fetchall() == rows
    # the same block written twice: no duplicate rows (upsert)
    row = ("AAPL", "5m", "2026-01-05 14:30:00", 1.0, 2.0, 0.5, 1.5, 10.0,
           1.2, 3, "TRADES", 1, "2026-02-10 12:00:00")
    pull = {"symbol": "AAPL", "interval": "5m", "what_to_show": "TRADES",
            "use_rth": 1, "end_utc": "x", "duration": "1 W",
            "requested_utc": "x", "status": "ok"}
    n = archive.conn.execute("SELECT COUNT(*) FROM bars").fetchone()[0]
    archive.record(pull, [row])
    archive.record(pull, [row])
    assert archive.conn.execute("SELECT COUNT(*) FROM bars").fetchone()[0] \
        == n
    assert archive.conn.execute(
        "SELECT open FROM bars WHERE bar_start_utc='2026-01-05 14:30:00'"
    ).fetchone()[0] == 1.0


def test_pacing_limits():
    ft = FakeTime()
    p = Pacer(clock=ft.clock, sleep=ft.sleep)
    for i in range(120):
        with p.request(("req", i), f"C{i % 30}"):
            assert p.busy                         # one request open
    times = [h[0] for h in p.history]
    for i, t in enumerate(times):                 # <= 50 per 600 s
        assert sum(1 for u in times[i:] if u - t < 600) <= 50
    ft2 = FakeTime()
    p2 = Pacer(clock=ft2.clock, sleep=ft2.sleep)
    with p2.request("same", "AAPL"):
        pass
    with p2.request("same", "AAPL"):
        pass
    assert p2.history[1][0] - p2.history[0][0] >= 15     # identical gap
    ft3 = FakeTime()
    p3 = Pacer(clock=ft3.clock, sleep=ft3.sleep)
    for i in range(6):
        with p3.request(("k", i), "AAPL"):
            pass
    t = [h[0] for h in p3.history]
    assert t[5] - t[0] >= 2.0 and t[4] - t[0] < 2.0       # 5 per 2 s


def test_archive_requests_go_through_the_pacer(archive):
    ft = FakeTime()
    pacer = Pacer(clock=ft.clock, sleep=ft.sleep)
    seen = []
    ib = FakeIB(history=grid_history(datetime(2025, 1, 1, tzinfo=UTC)),
                on_request=lambda kw: seen.append(pacer.busy))
    ArchivePuller(archive, ib, pacer=pacer, clock=lambda: NOW,
                  sleep=ft.sleep, contract_factory=lambda s: s) \
        .pull("AAPL", "5m", FROM, TO)
    assert seen and all(seen)
    assert len(pacer.history) == len(ib.hist_requests) + 1     # + head


def test_head_timestamp_bounds_the_start(archive):
    head = datetime(2026, 1, 20, 14, 30, tzinfo=UTC)
    ib = FakeIB(history=grid_history(head), head=head)
    out = puller(archive, ib, NOW).pull("AAPL", "5m", FROM, TO)
    assert out["head"] == "2026-01-20 14:30:00"
    ends = [datetime.strptime(r["endDateTime"], "%Y%m%d-%H:%M:%S")
            .replace(tzinfo=UTC) for r in ib.hist_requests]
    assert min(ends) > head                         # nothing before head
    assert len(ib.hist_requests) <= 2
    assert min(stored_starts(archive)) == head
    assert ib.head_requests[0]["formatDate"] == 2


def test_bar_in_progress_is_dropped_and_refetched_later(archive):
    now = datetime(2026, 1, 30, 15, 2, tzinfo=UTC)
    ib = FakeIB(history=grid_history(datetime(2026, 1, 1, tzinfo=UTC),
                                     now=now))
    p = puller(archive, ib, now)
    p.pull("AAPL", "5m", datetime(2026, 1, 29, tzinfo=UTC), now)
    starts = stored_starts(archive)
    assert max(starts) == datetime(2026, 1, 30, 14, 55, tzinfo=UTC)
    assert datetime(2026, 1, 30, 15, 0, tzinfo=UTC) not in starts
    cov = archive.coverage("AAPL", "5m", "TRADES", True)
    assert cov[-1][1] <= "2026-01-30 14:32:00"     # now - 30 min margin
    ib2 = FakeIB(history=grid_history(datetime(2026, 1, 1, tzinfo=UTC),
                                      now=now))
    puller(archive, ib2, now).pull("AAPL", "5m",
                                   datetime(2026, 1, 29, tzinfo=UTC), now)
    assert len(ib2.hist_requests) == 1             # only the recent block


def test_forex_mapping_and_midpoint(archive):
    ib = FakeIB(history=lambda kw: [bar(datetime(2026, 1, d).date(), 1.08,
                                        volume=-1) for d in (5, 6, 7)])
    ft = FakeTime()
    p = ArchivePuller(archive, ib, pacer=Pacer(clock=ft.clock,
                                               sleep=ft.sleep),
                      clock=lambda: NOW, sleep=ft.sleep)
    p.pull("EURUSD=X", "1d", datetime(2026, 1, 5, tzinfo=UTC),
           datetime(2026, 1, 8, tzinfo=UTC))
    kw = ib.hist_requests[0]
    c = kw["contract"]
    assert type(c).__name__ == "Forex" and c.symbol == "EUR" and \
        c.currency == "USD"
    assert kw["whatToShow"] == "MIDPOINT" and kw["barSizeSetting"] == "1 day"
    assert ib.head_requests[0]["whatToShow"] == "MIDPOINT"
    df = archive.bars("EURUSD=X", "1d", "MIDPOINT", True)
    assert len(df) == 3 and df["volume"].isna().all()
    assert str(df.index[0]) == "2026-01-05 00:00:00+00:00"


def test_162_pacing_backs_off_and_no_data_ends_the_block(archive):
    tries = {"n": 0}

    def errors(kw):
        tries["n"] += 1
        if tries["n"] == 1:
            return [(162, "Historical Market Data Service error message:"
                          "Historical data request pacing violation")]
        return []
    hist = grid_history(datetime(2025, 1, 1, tzinfo=UTC))
    ib = FakeIB(history=lambda kw: [] if tries["n"] == 1 else hist(kw),
                errors_for=errors)
    ft = FakeTime()
    puller(archive, ib, NOW, ft=ft).pull("AAPL", "5m", FROM, TO)
    assert 60.0 in ft.slept                       # backoff, then resumed
    assert ib.hist_requests[0]["endDateTime"] == \
        ib.hist_requests[1]["endDateTime"]
    assert stored_starts(archive, start=FROM, end=TO) == \
        session_grid(FROM, TO)

    nodata = FakeIB(errors_for=lambda kw: [(162, "HMDS query returned no "
                                                 "data: AAPL")])
    out = puller(archive, nodata, NOW).pull("MSFT", "5m", FROM, TO)
    assert out["empty"] == out["blocks"] >= 1
    assert archive.coverage("MSFT", "5m", "TRADES", True)


def test_non_pacing_error_raises(archive):
    ib = FakeIB(errors_for=lambda kw: [(200, "No security definition")])
    with pytest.raises(arc_mod.ArchiveError, match="200"):
        puller(archive, ib, NOW).pull("ZZZZ", "5m", FROM, TO)


def test_unsupported_symbol_is_refused(archive):
    with pytest.raises(ValueError):
        puller(archive, FakeIB(), NOW).pull("SWDA.MI", "1d", FROM, TO)


def test_cli_pull_status_export(tmp_path, capsys):
    db = tmp_path / "cli.db"
    ib = FakeIB(history=grid_history(datetime(2025, 1, 1, tzinfo=UTC)))

    @contextlib.contextmanager
    def connect(cid, timeout=10):
        assert cid == 55
        yield ib
    ft = FakeTime()
    rc = arc_mod.main(["--db", str(db), "pull", "--tickers", "aapl",
                       "--interval", "5m", "--from", "2026-01-26", "--to",
                       "2026-01-30"], connect=connect,
                      pacer=Pacer(clock=ft.clock, sleep=ft.sleep))
    assert rc == 0 and ib.hist_requests
    assert ib.hist_requests[0]["endDateTime"] == "20260131-05:00:00"
    capsys.readouterr()
    assert arc_mod.main(["--db", str(db), "status"]) == 0
    assert '"symbol": "AAPL"' in capsys.readouterr().out
    out_csv = tmp_path / "aapl.csv"
    assert arc_mod.main(["--db", str(db), "export", "--ticker", "AAPL",
                         "--interval", "5m", "--csv", str(out_csv)]) == 0
    rows = list(csv.DictReader(out_csv.open()))
    assert rows and rows[0]["source"] == "ibkr" and \
        rows[0]["what_to_show"] == "TRADES"


def test_cli_ctrl_c_is_safe(tmp_path, capsys):
    db = tmp_path / "cli.db"

    def boom(kw):
        raise KeyboardInterrupt

    @contextlib.contextmanager
    def connect(cid, timeout=10):
        yield FakeIB(history=boom)
    ft = FakeTime()
    rc = arc_mod.main(["--db", str(db), "pull", "--tickers", "AAPL",
                       "--interval", "5m", "--from", "2026-01-26", "--to",
                       "2026-01-30"], connect=connect,
                      pacer=Pacer(clock=ft.clock, sleep=ft.sleep))
    assert rc == 130 and '"interrupted": true' in capsys.readouterr().out
    a = IbkrArchive(db)
    assert a.conn.execute("SELECT COUNT(*) FROM bars").fetchone()[0] == 0
    a.close()
