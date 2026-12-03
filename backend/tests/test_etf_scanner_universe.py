"""etf_scanner.universe: catalogue, hard filter, quoteType check with cache, ISIN de-duplication."""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

pytest.importorskip("exchange_calendars")

from etf_scanner import universe as U  # noqa: E402


def test_isin_check_digit():
    assert U.isin_is_valid("IE00B4L5Y983")          # iShares Core MSCI World
    assert U.isin_is_valid("DE0005933931")          # iShares Core DAX
    assert U.isin_is_valid("US81369Y7040")          # XLI
    assert not U.isin_is_valid("US81369Y7046")      # wrong check digit
    assert not U.isin_is_valid("IE00B4L5Y98")       # too short
    assert U.isin_check_digit("IE000I8KRLL") == "9"


def test_shipped_catalogue_is_valid_and_sized():
    cat = U.load_catalogue()
    assert set(U.REQUIRED) <= set(cat.columns)
    assert cat["isin"].map(U.isin_is_valid).all()
    kept, dropped = U.apply_hard_filter(cat)
    assert {d.ticker for d in dropped} == {"LQQ.PA", "XS2L.MI", "XSD2.L", "XSPS.L", "TQQQ"}   # leveraged or inverse
    funds, dup = U.dedupe_isin(kept)
    assert 60 <= len(funds) <= 90
    assert funds["isin"].is_unique
    assert {"DFNS.MI", "XMME.MI", "VVSM.DE", "SEC0.DE"} <= {d.ticker for d in dup}       # siblings of one fund
    assert not {"ZPRR.DE", "SPY", "QQQ", "EEM"} & set(cat["ticker"])
    # US benchmarks do not overlap any UCITS exposure
    ucits_keys = set(funds.loc[funds["ucits"], "index_key"])
    assert not set(funds.loc[~funds["ucits"], "index_key"]) & ucits_keys
    for sector in ("technology", "semiconductors", "healthcare", "industrials", "energy", "financials", "defense",
                   "small_cap", "emerging_markets"):
        assert (funds.loc[funds["ucits"], "sector"] == sector).any(), sector
    for sector in ("defense", "small_cap", "emerging_markets", "healthcare", "energy", "financials", "technology"):
        assert (funds.loc[~funds["ucits"], "sector"] == sector).any(), sector


def test_catalogue_validation_errors():
    good = U.load_catalogue().head(2)
    bad = good.copy()
    bad.loc[0, "isin"] = "IE00B4L5Y984"
    bad.loc[1, "venue"] = "MIL"                        # SWDA.MI is fine; make it contradict the suffix
    bad.loc[1, "ticker"] = "SWDA.DE"
    with pytest.raises(U.CatalogueError) as e:
        U.validate_catalogue(bad)
    assert "invalid ISIN" in str(e.value) and "suffix .DE is XETRA" in str(e.value)
    with pytest.raises(U.CatalogueError):
        U.validate_catalogue(good.drop(columns=["distribution"]))


def _rows():
    return pd.DataFrame([
        # same fund (MSCI World) on four venues
        dict(ticker="EUNL.DE", isin="IE00B4L5Y983", venue="XETRA", currency="EUR", primary_listing=True),
        dict(ticker="SWDA.MI", isin="IE00B4L5Y983", venue="MIL", currency="EUR", primary_listing=False),
        dict(ticker="SWDA.L", isin="IE00B4L5Y983", venue="LSE", currency="GBX", primary_listing=False),
        dict(ticker="IWDA.AS", isin="IE00B4L5Y983", venue="EAM", currency="EUR", primary_listing=False),
        # a fund with no EUR listing: LSE USD vs LSE GBX
        dict(ticker="AAAA.L", isin="IE0005042456", venue="LSE", currency="USD", primary_listing=False),
        dict(ticker="BBBB.L", isin="IE0005042456", venue="LSE", currency="GBX", primary_listing=True),
    ]).assign(ucits="true", distribution="ACC", asset_class="equity", sector="broad",
              leveraged_or_inverse="false", role="tradable", index_key=lambda d: d["isin"])


def test_isin_dedup_prefers_eur_then_liquidity_then_primary():
    cat = U.validate_catalogue(_rows())
    funds, dropped = U.dedupe_isin(cat)
    assert set(funds["ticker"]) == {"EUNL.DE", "BBBB.L"}               # primary flag when no liquidity
    funds, dropped = U.dedupe_isin(cat, liquidity={"SWDA.MI": 9e6, "EUNL.DE": 4e6, "SWDA.L": 1e9})
    assert "SWDA.MI" in set(funds["ticker"])                            # most liquid EUR listing wins
    assert "SWDA.L" not in set(funds["ticker"])                         # GBX volume is never compared
    reasons = {d.ticker: d.reason for d in dropped}
    assert "kept SWDA.MI" in reasons["EUNL.DE"] and "liquidity" in reasons["EUNL.DE"]
    assert len(funds) == 2 and funds["isin"].is_unique


def test_dedup_without_primary_falls_back_to_venue_order():
    rows = _rows()
    rows["primary_listing"] = False
    funds, _ = U.dedupe_isin(U.validate_catalogue(rows))
    assert "EUNL.DE" in set(funds["ticker"])                            # XETRA first in VENUE_PRIORITY


def test_quote_type_validation_with_cache_and_fallback(tmp_path):
    cat = U.validate_catalogue(_rows())
    calls = {"tl": [], "chart": []}

    def tl(t):
        calls["tl"].append(t)
        if t == "IWDA.AS":
            return {"type": "EQUITY", "currency": "EUR"}
        return None                                                    # rate-limited

    def chart(t):
        calls["chart"].append(t)
        if t == "BBBB.L":
            return None
        cur = {"SWDA.L": "GBp", "AAAA.L": "GBP"}.get(t, "EUR")           # AAAA.L declared USD: mismatch
        return {"type": "ETF", "currency": cur}

    cache = tmp_path / "qt.json"
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    lookups = [("ticker_lookup", tl), ("chart_meta", chart)]
    kept, dropped, checks = U.validate_quote_types(cat, cache_path=cache, lookups=lookups, now=now)
    reasons = {d.ticker: d.reason for d in dropped}
    assert set(kept["ticker"]) == {"EUNL.DE", "SWDA.MI", "SWDA.L"}
    assert reasons["IWDA.AS"].startswith("quoteType EQUITY")
    assert reasons["AAAA.L"].startswith("currency")
    assert reasons["BBBB.L"].startswith("quote type unverified")
    assert checks["EUNL.DE"]["source"] == "chart_meta"
    # second call within the TTL: served from the cache, no lookup at all
    calls["tl"].clear(), calls["chart"].clear()
    U.validate_quote_types(cat, cache_path=cache, lookups=[("ticker_lookup", tl), ("chart_meta", chart)],
                           now=now + timedelta(days=1))
    assert calls["tl"] == ["BBBB.L"] and calls["chart"] == ["BBBB.L"]   # only the uncached one
    # expired cache: looked up again
    calls["tl"].clear()
    U.validate_quote_types(cat, cache_path=cache, lookups=[("ticker_lookup", tl), ("chart_meta", chart)],
                           now=now + timedelta(days=U.CACHE_TTL_DAYS + 1))
    assert len(calls["tl"]) == len(cat)


def test_default_lookup_uses_ticker_lookup(monkeypatch):
    import services.ticker_lookup as tl
    monkeypatch.setattr(tl, "validate_ticker", lambda t: {"valid": True, "type": "ETF", "currency": "EUR",
                                                          "exchange": "GER", "name": "x"})
    assert U.lookup_ticker_lookup("SXR8.DE")["type"] == "ETF"
    monkeypatch.setattr(tl, "validate_ticker", lambda t: {"valid": False, "error": "Not found"})
    assert U.lookup_ticker_lookup("SXR8.DE") is None


def test_build_universe_end_to_end_offline(tmp_path):
    lse = {"SWDA.L": "GBp", "ISF.L": "GBp", "VUSA.L": "GBP"}

    def fake(t):
        cur = lse.get(t, "USD") if t.endswith(".L") else ("EUR" if "." in t else "USD")
        return {"type": "ETF", "currency": cur}

    uni = U.build_universe(cache_path=tmp_path / "c.json", lookups=[("fake", fake)])
    assert uni.listings["isin"].is_unique
    tick = set(uni.tickers())
    assert {"EUNL.DE", "SXR8.DE", "EXS1.DE", "IWM"} <= tick
    assert not {"SWDA.MI", "SWDA.L", "IWDA.AS", "CSSPX.MI", "LQQ.PA"} & tick
    assert set(uni.tickers("benchmark")) == set(uni.listings.loc[uni.listings["role"] == "benchmark", "ticker"])
    reasons = {a["ticker"]: a["reason"] for a in uni.audit()}
    assert reasons["LQQ.PA"] == "leveraged_or_inverse"
    assert reasons["SWDA.MI"].startswith("duplicate ISIN: kept EUNL.DE")


def test_exposure_dedup_keeps_ucits_and_longest_history():
    cat = U.load_catalogue()
    funds, _ = U.dedupe_isin(U.apply_hard_filter(cat)[0])
    one, dropped = U.dedupe_exposure(funds, first_dates={"SXR8.DE": "2010-05-19", "VUSA.DE": "2017-10-26"})
    assert "SXR8.DE" in set(one["ticker"]) and "VUSA.DE" not in set(one["ticker"])
    assert one["index_key"].is_unique
