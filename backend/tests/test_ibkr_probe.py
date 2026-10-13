"""integrations/ibkr/probe.py on a fake IB (zero network): 10089 means
delayed quotes, the intraday latency classifies realtime / delayed /
unknown, a closed market gives latency "unknown", the account is always
masked, the capabilities file is written only after a successful probe and
TWS unreachable exits non-zero. Test 4 of the IBKR data layer."""

import contextlib
import json
from datetime import date, timedelta

import pytest

from ibkr_fakes import FakeIB, bar, block_network, minute_bars, utc
from integrations.ibkr import probe
from integrations.ibkr.probe import classify_latency, mask_account, run_probe

OPEN_NOW = utc(2026, 10, 9, 15, 0)        # Friday 11:00 New York (session)
CLOSED_NOW = utc(2026, 10, 10, 15, 0)     # Saturday


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    block_network(monkeypatch)


def history_for(now, latency_s):
    def hist(kw):
        size = kw["barSizeSetting"]
        if size == "1 day":
            return [bar(date(2026, 10, d)) for d in (5, 6, 7, 8, 9)]
        if size == "5 mins":
            return minute_bars(now - timedelta(hours=1), 156, minutes=5)
        if size == "1 min":
            assert kw["useRTH"] is False and kw["formatDate"] == 2
            return minute_bars(now - timedelta(seconds=latency_s), 30)
        return []
    return hist


def fake(now=OPEN_NOW, latency_s=900, **kw):
    return FakeIB(history=history_for(now, latency_s), **kw)


def test_10089_means_delayed_quotes_and_delayed_quotes_work():
    ib = fake(rt_error=10089)
    r = run_probe(ib, "AAPL", now=OPEN_NOW, contract=object())
    q = r["quotes"]
    assert q["realtime_permission"] is False and q["mode"] == "delayed"
    assert q["error"]["code"] == 10089
    assert q["delayed_quotes"] is True
    assert ib.md_types == [1, 3]                   # real-time, then delayed
    assert 10167 in r["info_codes"]                # informational only


@pytest.mark.parametrize("code", [354, 10089])
def test_no_subscription_codes(code):
    r = run_probe(fake(rt_error=code), now=OPEN_NOW, contract=object())
    assert r["quotes"]["mode"] == "delayed"


def test_realtime_permission_when_a_live_price_arrives():
    r = run_probe(fake(rt_price=187.5, latency_s=30), now=OPEN_NOW,
                  contract=object())
    assert r["quotes"]["realtime_permission"] is True
    assert r["quotes"]["mode"] == "realtime"


@pytest.mark.parametrize("latency,mode", [(900, "delayed"), (30, "realtime"),
                                          (300, "unknown"),
                                          (4000, "unknown")])
def test_intraday_latency_classification(latency, mode):
    r = run_probe(fake(latency_s=latency, rt_error=10089), now=OPEN_NOW,
                  contract=object())
    i = r["intraday"]
    assert i["latency_s"] == pytest.approx(latency)
    assert i["mode"] == mode == classify_latency(latency)


def test_market_closed_latency_unknown_without_a_request():
    ib = fake(now=CLOSED_NOW, rt_error=10089)
    r = run_probe(ib, now=CLOSED_NOW, contract=object())
    assert r["intraday"]["latency"] == "unknown"
    assert r["intraday"]["mode"] == "unknown"
    assert [k["barSizeSetting"] for k in ib.hist_requests] == ["1 day",
                                                                "5 mins"]


def test_history_checks():
    r = run_probe(fake(rt_error=10089), now=OPEN_NOW, contract=object())
    h = r["history"]
    assert h["daily"] and h["bars_daily"] == 5
    assert h["intraday_5m"] and h["bars_5m"] == 156


def test_account_is_masked_everywhere():
    assert mask_account("U12348370") == "U****8370"
    assert mask_account("DU1234567") == "DU****4567"
    assert mask_account(None) is None
    r = run_probe(fake(rt_error=10089), now=OPEN_NOW, contract=object())
    assert r["account"] == {"type": "live", "masked": "U****8370",
                            "n_accounts": 1}
    assert "12348370" not in json.dumps(r)
    paper = run_probe(fake(accounts=("DU7654321",), rt_error=10089),
                      now=OPEN_NOW, contract=object())
    assert paper["account"]["type"] == "paper"


def test_informational_codes_are_not_errors():
    ib = fake(rt_price=10.0, latency_s=30)
    orig = ib.reqMktData

    def chatty(*a, **k):
        for code in (2104, 2106, 2158):
            ib.errorEvent.emit(-1, code, "Market data farm connection is OK",
                               None)
        return orig(*a, **k)
    ib.reqMktData = chatty
    r = run_probe(ib, now=OPEN_NOW, contract=object())
    assert r["quotes"]["mode"] == "realtime" and r["quotes"]["error"] is None
    assert {2104, 2106, 2158} <= set(r["info_codes"])


def test_main_writes_the_file_and_exit_code_zero(tmp_path, monkeypatch,
                                                 capsys):
    ib = fake(rt_error=10089)

    @contextlib.contextmanager
    def connect(cid, timeout=10):
        assert cid == 59
        ib.connected = True
        yield ib
        ib.connected = False
    monkeypatch.setattr(probe, "run_probe",
                        lambda ib, t, now=None, wait=4.0:
                        run_probe(ib, t, now=OPEN_NOW, wait=wait,
                                  contract=object()))
    out = tmp_path / "caps.json"
    rc = probe.main(["--json", "--out", str(out)], connect=connect)
    assert rc == 0 and not ib.connected
    data = json.loads(out.read_text())
    assert data["quotes"]["mode"] == "delayed"
    assert data["intraday"]["mode"] == "delayed"
    assert data["probed_utc"].startswith("2026-10-09T15:00")
    assert data["client_id"] == 59
    assert "12348370" not in out.read_text()
    assert json.loads(capsys.readouterr().out)["schema"] == \
        "ibkr_capabilities.v1"


def test_main_unreachable_exits_non_zero_and_keeps_the_file(tmp_path):
    out = tmp_path / "caps.json"
    out.write_text('{"previous": true}')

    def connect(cid, timeout=10):
        raise ConnectionRefusedError("TWS not running")
    assert probe.main(["--out", str(out)], connect=connect) == 2
    assert json.loads(out.read_text()) == {"previous": True}
