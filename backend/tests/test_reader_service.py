"""Archiver: disabled sources, isolation between sources, secrets never in logs / DB."""
# flake8: noqa: E501

import asyncio
import json
import logging

import httpx
import pytest
from pydantic import ValidationError
from reader_helpers import (ATOM_FEED, COMPANY_TICKERS, HANDSHAKE, KEY, SECRET, UA, FakeClock, FakeRest, FakeSleep,
                            ScriptedConnect, full_secrets, news_msg, reader_cfg, run_until)

from reader.archiver.service import Archiver
from reader.archiver.store import NewsStore
from reader.config import (DEFAULT_CONFIG_PATH, ReaderConfig, Secrets, install_redaction, load_config, load_secrets,
                           resolve_db_path, source_status, uninstall_redaction)


def boom_factory():
    def f():
        raise AssertionError("no network client may be created for a disabled source")
    return f


def edgar_ok_factory():
    def handler(request):
        if request.url.path.endswith("company_tickers.json"):
            return httpx.Response(200, json=COMPANY_TICKERS)
        return httpx.Response(200, text=ATOM_FEED if request.url.params.get("start") == "0"
                              else '<feed xmlns="http://www.w3.org/2005/Atom"/>')
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def arun(archiver, cond, box, timeout=5.0):
    async def go():
        box["stop"] = asyncio.Event()
        await run_until(archiver.run, box["stop"], cond, timeout)
    asyncio.run(go())


def test_without_any_credential_everything_is_disabled_and_the_process_idles(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    store = NewsStore(tmp_path / "d.db")
    box = {}
    a = Archiver(reader_cfg(), Secrets(), store, ws_connect=boom_factory(), alpaca_http=boom_factory(),
                 edgar_http=boom_factory(), sleep=FakeSleep(lambda: box.get("stop")))
    assert a.enabled_sources() == [] and a.alpaca is None and a.edgar is None
    arun(a, lambda: store.count("connection_events") == 2, box)             # reached, ran, stopped cleanly
    ev = store.recent_events(None, 10)
    assert {(e["source"], e["event"]) for e in ev} == {("alpaca_news", "disabled"), ("sec_edgar_8k", "disabled")}
    assert "ALPACA_API_KEY_ID" in json.dumps(ev) and "READER_EDGAR_USER_AGENT" in json.dumps(ev)


def test_missing_edgar_user_agent_disables_only_edgar(tmp_path):
    st = source_status(reader_cfg(), full_secrets(ua=None))
    assert st["alpaca_news"][0] is True and st["sec_edgar_8k"][0] is False
    assert "user agent" in st["sec_edgar_8k"][1]


def test_alpaca_credentials_missing_keeps_edgar_running(tmp_path):
    store = NewsStore(tmp_path / "e.db")
    box = {}
    a = Archiver(reader_cfg(), Secrets(edgar_user_agent=UA), store, alpaca_http=boom_factory(), ws_connect=boom_factory(),
                 edgar_http=edgar_ok_factory(), clock=FakeClock(), sleep=FakeSleep(lambda: box.get("stop"), block_over=30))
    assert a.enabled_sources() == ["sec_edgar_8k"]
    arun(a, lambda: store.count("news_raw", "sec_edgar_8k") == 2, box)
    assert store.count("news_raw", "alpaca_news") == 0


def test_edgar_disabled_keeps_alpaca_running(tmp_path):
    store = NewsStore(tmp_path / "a.db")
    box = {}
    a = Archiver(reader_cfg(), full_secrets(ua=None), store, ws_connect=ScriptedConnect([HANDSHAKE + [[news_msg(1)]]]),
                 alpaca_http=FakeRest().factory(), edgar_http=boom_factory(), clock=FakeClock(),
                 sleep=FakeSleep(lambda: box.get("stop")))
    arun(a, lambda: store.count() == 1, box)


def test_a_crashing_source_is_restarted_and_does_not_stop_the_others(tmp_path):
    store = NewsStore(tmp_path / "c.db")
    box = {}
    a = Archiver(reader_cfg(), full_secrets(), store, ws_connect=ScriptedConnect([HANDSHAKE + [[news_msg(1)]]]),
                 alpaca_http=FakeRest().factory(), edgar_http=edgar_ok_factory(), clock=FakeClock(),
                 sleep=FakeSleep(lambda: box.get("stop"), block_over=30), rng=lambda: 1.0)
    real_run, calls = a.edgar.run, {"n": 0}

    async def flaky(stop):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("bug in edgar parser")
        await real_run(stop)

    a.edgar.run = flaky
    arun(a, lambda: store.count("news_raw", "alpaca_news") == 1 and store.count("news_raw", "sec_edgar_8k") == 2, box)
    crashed = [e for e in store.recent_events("sec_edgar_8k", 20) if e["event"] == "crashed"]
    assert crashed and "bug in edgar parser" in crashed[0]["detail"]["error"] and calls["n"] >= 2


def test_secrets_never_appear_in_logs_events_or_repr(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    secrets = full_secrets()
    install_redaction(secrets)
    try:
        store = NewsStore(tmp_path / "s.db")
        box = {}
        # a hostile server echoing our credentials back, and an exception carrying them
        echo = [{"T": "error", "code": 402, "msg": f"bad credentials {KEY}/{SECRET}"}]
        a = Archiver(reader_cfg(), secrets, store, ws_connect=ScriptedConnect([HANDSHAKE[:1] + [echo]]),
                     alpaca_http=FakeRest(handler=lambda r: httpx.Response(500, text=f"{SECRET}")).factory(),
                     edgar_http=edgar_ok_factory(), clock=FakeClock(), sleep=FakeSleep(lambda: box.get("stop"), block_over=30))
        logging.getLogger("reader.test").error("manual: key=%s", KEY)
        try:
            raise RuntimeError(f"failure with {SECRET} and {UA}")
        except RuntimeError:
            logging.getLogger("reader.test").exception("caught")
        arun(a, lambda: any(e["event"] == "auth_failed" for e in store.recent_events("alpaca_news", 50)), box)
        blob = "\n".join([caplog.text, json.dumps(store.recent_events(None, 500)), json.dumps(store.recent_gaps()),
                          repr(secrets), str(secrets), repr(a.cfg), repr(a.status)])
        for secret in (KEY, SECRET, UA):
            assert secret not in blob
        assert "***" in caplog.text                                         # the scrubber did act
    finally:
        uninstall_redaction()


def test_packaged_config_is_valid_strict_and_has_no_secret():
    cfg = load_config(DEFAULT_CONFIG_PATH, environ={})
    assert cfg.edgar.user_agent is None and cfg.db_path is None
    text = DEFAULT_CONFIG_PATH.read_text()
    raw = json.loads(text)
    assert not any(k in json.dumps(raw).lower() for k in ("secret", "password", "token", "apca"))
    with pytest.raises(ValidationError):
        ReaderConfig.model_validate({**raw, "surprise": 1})                 # extra keys forbidden
    with pytest.raises(ValidationError):
        ReaderConfig.model_validate({**raw, "alpaca": {**raw["alpaca"], "enabled": "true"}})   # no coercion
    with pytest.raises(ValidationError):
        ReaderConfig.model_validate({**raw, "alpaca": {**raw["alpaca"], "rest_page_limit": 500}})


def test_environment_overrides_and_blank_values():
    cfg = reader_cfg()
    env = {"ALPACA_API_KEY_ID": " k ", "ALPACA_API_SECRET_KEY": "", "READER_EDGAR_USER_AGENT": "From Env a@b.c"}
    s = load_secrets(cfg, env)
    assert s.alpaca_key_id == "k" and s.alpaca_secret is None and s.edgar_user_agent == "From Env a@b.c"
    assert source_status(cfg, s)["alpaca_news"][0] is False                  # blank secret = missing
    from reader.config import EdgarConfig
    cfg2 = ReaderConfig(edgar=EdgarConfig(user_agent="From File x@y.z"))
    assert load_secrets(cfg2, {}).edgar_user_agent == "From File x@y.z"
    assert load_secrets(cfg2, {"READER_EDGAR_USER_AGENT": "From Env a@b.c"}).edgar_user_agent == "From Env a@b.c"


def test_db_path_resolution(tmp_path):
    cfg = reader_cfg()
    assert resolve_db_path(cfg, {}).name == "reader_news.db" and resolve_db_path(cfg, {}).parent.name == "data"
    assert str(resolve_db_path(cfg, {"READER_NEWS_DB": str(tmp_path / "x.db")})) == str(tmp_path / "x.db")


def test_secrets_repr_masks_values():
    r = repr(full_secrets())
    assert KEY not in r and SECRET not in r and UA not in r and "set" in r
