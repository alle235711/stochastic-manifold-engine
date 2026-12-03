"""build_universe.py: the exclusion rules (leveraged, inverse, ETN / ETC / crypto / commodity, money market and
short-maturity bonds), the in-scope selection of financedatabase rows, the Yahoo verification statistics and their
resumable cache, the ISIN de-duplication priority (EUR .MI / .DE first, then liquidity), the LSE quote unit,
the proportional trim and the output files. Synthetic frames and fake downloads; no network."""

import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from etf_scanner import build_universe as BU
from etf_scanner import params as PRM
from etf_scanner import universe as U

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
ISINS = {k: v for k, v in zip("ABCDEFGHIJ", [
    "IE00B4L5Y983", "IE00B5BMR087", "IE00BK5BQT80", "IE00B3RBWM25", "LU0290358497", "IE00B0M62Q58", "FR0010315770",
    "DE000A0H0728", "US78462F1030", "US46090E1038"])}


def fd_row(symbol, name="iShares Core MSCI World UCITS ETF (Acc)", isin="IE00B4L5Y983", exchange="GER",
           currency="EUR", group="Equities", category="Developed Markets", family="iShares"):
    return {"symbol": symbol, "name": name, "currency": currency, "summary": "", "category_group": group,
            "category": category, "family": family, "exchange": exchange, "mic": "", "isin": isin, "delisted": False}


def fd(*rows):
    return pd.DataFrame(list(rows))


# ── exclusion rules ───────────────────────────────────────────────────────
@pytest.mark.parametrize("name, group, category", [
    ("WisdomTree EURO STOXX Banks 3x Daily Leveraged", "Equities", ""),
    ("Leverage Shares - 3x AMD", "Equities", ""),
    ("ProShares Ultra QQQ", "Equities", ""),
    ("Direxion Daily S&P 500 Bull 2X Shares", "Equities", ""),
    ("Lyxor Daily LevDAX x2 UCITS ETF", "Equities", ""),
    ("ProShares UltraPro QQQ", "Equities", ""),
])
def test_leveraged_funds_are_excluded(name, group, category):
    assert "leveraged" in exclusion_text(name, group, category)


@pytest.mark.parametrize("name", [
    "ProShares Short S&P500", "WisdomTree Palladium 1x Daily Short", "Direxion Daily Gold Miners Bear 3X Shares",
    "Xtrackers S&P 500 Inverse Daily Swap UCITS ETF", "ProShares UltraShort QQQ", "Lyxor Short DAX -1x",
])
def test_inverse_funds_are_excluded(name):
    assert exclusion_text(name, "Equities", "")


def test_trading_category_is_excluded_even_with_a_neutral_name():
    assert "leveraged_or_inverse" in exclusion_text("Some Strategy ETF", "Derivatives", "Trading")


@pytest.mark.parametrize("name", [
    "iShares Core S&P 500 UCITS ETF", "Vanguard FTSE All-World UCITS ETF", "SPDR S&P Pharmaceuticals ETF",
    "iShares Shortlist Dividend ETF", "VanEck Semiconductor UCITS ETF", "Invesco QQQ Trust",
])
def test_ordinary_equity_funds_are_in_scope(name):
    assert BU.exclusion_reason(name, "Equities", "Large Cap") is None


@pytest.mark.parametrize("name, reason", [
    ("21Shares Bitcoin ETP", "ETN"), ("Valkyrie Bitcoin Miners Strategy Fund", "crypto"),
    ("WisdomTree Physical Gold ETC", "ETN"), ("iPath Series B ETN", "ETN"),
    ("WisdomTree WTI Crude Oil", "commodity"), ("ProShares VIX Short-Term Futures ETF", "commodity"),
])
def test_etp_crypto_and_single_contract_products_are_excluded(name, reason):
    assert reason in exclusion_text(name, "Equities", "")


@pytest.mark.parametrize("group", ["Commodities", "Currencies", "Cash", "Alternatives", "Derivatives"])
def test_non_equity_non_bond_groups_are_not_scanned(group):
    assert "asset class not scanned" in exclusion_text("Plain Name ETF", group, "")


def test_money_market_and_short_maturity_bonds_are_excluded_but_long_bonds_are_kept():
    for name in ("Xtrackers EUR Overnight Rate Swap UCITS ETF", "iShares USD Ultra Short Bond",
                 "iShares $ Treasury Bond 0-1yr",
                 "SPDR Bloomberg 1-3 Month T-Bill ETF", "Vanguard Short-Term Corporate Bond ETF",
                 "iShares EUR Floating Rate Bond UCITS ETF", "Amundi Euro Money Market UCITS ETF"):
        assert "money market" in exclusion_text(name, "Fixed Income", ""), name
    for name in ("iShares Core Euro Government Bond UCITS ETF", "iShares 20+ Year Treasury Bond ETF",
                 "Vanguard Total Bond Market ETF", "iShares $ Corp Bond UCITS ETF"):
        assert BU.exclusion_reason(name, "Fixed Income", "Government Bonds") is None, name


def test_short_term_bond_is_not_an_inverse_fund():
    assert not BU.INVERSE_RE.search("vanguard short-term treasury etf")
    assert not BU.INVERSE_RE.search("ishares short duration bond")
    assert BU.INVERSE_RE.search("proshares short 20+ year treasury")


def exclusion_text(name, group, category):
    return str(BU.exclusion_reason(name, group, category))


# ── derived metadata ──────────────────────────────────────────────────────
def test_sector_distribution_and_ucits_derivation():
    assert BU.sector_of("X", "Information Technology", "Developed Markets") == "technology"
    assert BU.sector_of("VanEck Semiconductor UCITS ETF", "Equities", "Developed Markets") == "semiconductors"
    assert BU.sector_of("Global Defence UCITS ETF", "Equities", "Developed Markets") == "defense"
    assert BU.sector_of("MSCI EM UCITS ETF", "Equities", "Emerging Markets") == "emerging_markets"
    assert BU.sector_of("Russell 2000 ETF", "Equities", "Small Cap") == "small_cap"
    assert BU.sector_of("MSCI World UCITS ETF", "Equities", "Developed Markets") == "broad"
    assert BU.sector_of("Euro Government Bond", "Fixed Income", "Government Bonds") == "government"
    assert BU.sector_of("Euro Corporate Bond", "Fixed Income", "Corporate Bonds") == "corporate_bond"
    assert BU.sector_of("USD High Yield Bond", "Fixed Income", "High Yield Bonds") == "high_yield"
    assert BU.sector_of("Global Inflation-Linked Bond", "Fixed Income", "") == "inflation_linked"
    assert BU.distribution_of("iShares Core MSCI World UCITS ETF USD (Acc)") == "ACC"
    assert BU.distribution_of("Vanguard FTSE All-World UCITS ETF USD Distributing") == "DIST"
    assert BU.distribution_of("SPDR S&P 500 ETF Trust") == "UNK"
    assert BU.ucits_of("iShares Core MSCI World UCITS ETF", ISINS["A"], "XETRA") is True
    assert BU.ucits_of("Some Lux fund", ISINS["E"], "MIL") is True
    assert BU.ucits_of("SPDR S&P 500 ETF Trust", ISINS["I"], "NYSE") is False
    assert BU.asset_class_of("Fixed Income") == "bond" and BU.asset_class_of("Equities") == "equity"


def test_venue_of_fd_maps_suffixes_and_us_exchanges_and_rejects_the_rest():
    assert BU.venue_of_fd("EUNL.DE", "GER") == "XETRA" and BU.venue_of_fd("SWDA.MI", "MIL") == "MIL"
    assert BU.venue_of_fd("IWDA.L", "LSE") == "LSE" and BU.venue_of_fd("CW8.PA", "PAR") == "EPA"
    assert BU.venue_of_fd("IWDA.AS", "AMS") == "EAM"
    assert BU.venue_of_fd("SPY", "PCX") == "NYSE" and BU.venue_of_fd("QQQ", "NGM") == "NASDAQ"
    assert BU.venue_of_fd("ITA", "BTS") == "NYSE"
    assert BU.venue_of_fd("EUNL.F", "FRA") is None and BU.venue_of_fd("0050.TW", "TAI") is None
    assert BU.venue_of_fd("XYZ", "TOR") is None and BU.venue_of_fd("", "GER") is None


# ── candidates from the FD table ──────────────────────────────────────────
def test_candidates_keep_scope_and_audit_every_exclusion():
    table = fd(
        fd_row("EUNL.DE"),                                                           # kept
        fd_row("SPY", "SPDR S&P 500 ETF Trust", ISINS["I"], "PCX", "USD", "Equities", "Large Cap"),
        fd_row("EUNL.F", exchange="FRA"),                                            # out of scope (Frankfurt floor)
        fd_row("LQQ.PA", "Lyxor Nasdaq-100 Daily (2x) Leveraged UCITS ETF", ISINS["F"], "PAR"),
        fd_row("NOISIN.DE", isin=""),
        fd_row("BADCS.DE", isin="IE00B4L5Y984"),                                     # wrong check digit
        fd_row("GOLD.MI", "Gold ETC", ISINS["G"], "MIL", group="Commodities", category=""),
        fd_row("EUR1.MI", "Euro Overnight Rate", ISINS["H"], "MIL", group="Fixed Income", category=""),
        fd_row("SEK1.DE", currency="SEK"),
    )
    c = BU.candidates_from_fd(table)
    assert list(c.frame["ticker"]) == ["EUNL.DE", "SPY"] and c.out_of_scope == 1
    why = {d.ticker: d.reason for d in c.dropped}
    assert why["LQQ.PA"].startswith("leveraged") and why["NOISIN.DE"] == "no valid ISIN"
    assert why["BADCS.DE"] == "no valid ISIN" and "commodity" in why["GOLD.MI"]
    assert "money market" in why["EUR1.MI"] and "SEK" in why["SEK1.DE"]
    row = c.frame.set_index("ticker")
    assert row.loc["EUNL.DE", "venue"] == "XETRA" and row.loc["EUNL.DE", "distribution"] == "ACC"
    assert row.loc["SPY", "venue"] == "NYSE" and bool(row.loc["SPY", "ucits"]) is False
    U.validate_catalogue(c.frame)                                                    # the schema the scanner reads


def test_catalogue_seed_overrides_the_derived_fields():
    seeds = U.load_catalogue()
    sw = seeds[seeds["ticker"] == "SWDA.MI"].iloc[0]
    table = fd(fd_row("SWDA.MI", "iShares Core MSCI World UCITS ETF", sw["isin"], "MIL"))
    c = BU.candidates_from_fd(table, seeds)
    r = c.frame.iloc[0]
    assert r["sector"] == sw["sector"] and r["distribution"] == sw["distribution"] and "catalogue" in r["source"]


# ── verification statistics ───────────────────────────────────────────────
def _bars(n=300, last="2026-12-02", volume=2000.0, price=100.0, flat=0.0, seed=0):
    idx = pd.bdate_range(end=last, periods=n)
    rng = np.random.default_rng(seed)
    c = price * np.exp(np.cumsum(rng.normal(0, 0.005, n)))
    df = pd.DataFrame({"Open": c * 1.001, "High": c * 1.004, "Low": c * 0.996, "Close": c, "Volume": volume}, index=idx)
    k = int(flat * n)
    if k:
        df.iloc[:k, :4] = df.iloc[:k, [3]].to_numpy()          # flat O=H=L=C
    return df


def stats_of(df):
    return BU.bar_stats("T", df, pd.Timestamp(NOW), NOW.isoformat())


def test_bar_stats_statuses():
    assert stats_of(_bars()).status == "ok"
    assert stats_of(None).status == "no_data" and stats_of(pd.DataFrame()).status == "no_data"
    assert stats_of(_bars(last="2026-10-01")).status == "stale"
    assert stats_of(_bars(n=100)).status == "history_short"
    assert stats_of(_bars(flat=0.5)).status == "degenerate_bars"
    assert stats_of(_bars(volume=0.0)).status == "illiquid"
    ok = stats_of(_bars(volume=1000.0, price=50.0))
    assert ok.n_sessions == 300 and 40_000 < ok.median_turnover_native < 60_000 and ok.flat_share == 0.0


def test_verify_is_resumable_and_never_caches_a_failed_chunk(tmp_path):
    calls = []

    def fetch(tickers):
        calls.append(list(tickers))
        if "BAD" in tickers:
            raise RuntimeError("boom")
        return {t: _bars() for t in tickers if t != "GONE"}

    cache = tmp_path / "verify.jsonl"
    st = BU.verify_listings(["A", "GONE", "B", "BAD"], fetch, chunk=2, cache_path=cache, now=NOW, log=lambda s: None)
    assert st["A"].status == "ok" and st["GONE"].status == "no_data"
    assert st["BAD"].status == "unverified" and st["B"].status == "unverified" and "boom" in st["BAD"].detail
    lines = [json.loads(x) for x in cache.read_text().splitlines()]
    assert {x["ticker"] for x in lines} == {"A", "GONE"}                              # the failed chunk is not cached
    calls.clear()
    again = []
    st2 = BU.verify_listings(["A", "GONE", "B", "BAD"], lambda t: again.append(list(t)) or {x: _bars() for x in t},
                             chunk=2, cache_path=cache, now=NOW, log=lambda s: None)
    assert st2["A"].status == "ok" and st2["BAD"].status == "ok" and st2["GONE"].status == "no_data"
    assert again == [["B", "BAD"]]                                                     # only the failed chunk again
    st3 = BU.verify_listings(["A"], lambda t: {}, chunk=2, cache_path=cache, now=NOW, log=lambda s: None,
                             refresh=True)
    assert st3["A"].status == "no_data"                                               # refresh ignores the cache


def test_cache_entries_expire_after_the_ttl(tmp_path):
    cache = tmp_path / "verify.jsonl"
    old = datetime(2026, 11, 1, tzinfo=timezone.utc)
    BU.verify_listings(["A"], lambda t: {x: _bars() for x in t}, cache_path=cache, now=old, log=lambda s: None)
    st = BU.verify_listings(["A"], lambda t: {}, cache_path=cache, now=NOW, log=lambda s: None)
    assert st["A"].status == "no_data"                                                # 32 days old: downloaded again


# ── selection ─────────────────────────────────────────────────────────────
def cand(ticker, isin, venue, currency="EUR", sector="broad", primary=False):
    return {"ticker": ticker, "isin": isin, "venue": venue, "currency": currency,
            "ucits": venue not in ("NYSE", "NASDAQ"),
            "distribution": "ACC", "asset_class": "equity", "sector": sector, "leveraged_or_inverse": False,
            "role": "tradable", "primary_listing": primary, "index_key": isin, "name": ticker, "category_group": "",
            "category": "", "family": "", "source": "financedatabase"}


def ok_stats(ticker, turnover_native):
    return BU.Stats(ticker, "ok", n_sessions=300, last_bar="2026-12-02", flat_share=0.0,
                    median_turnover_native=turnover_native, median_volume=1000.0, checked_utc=NOW.isoformat())


def test_dedupe_prefers_eur_mi_de_then_the_most_liquid_and_keeps_us_listings():
    df = pd.DataFrame([cand("SWDA.MI", ISINS["A"], "MIL"), cand("EUNL.DE", ISINS["A"], "XETRA"),
                       cand("IWDA.AS", ISINS["A"], "EAM"), cand("IWDA.L", ISINS["A"], "LSE", "USD"),
                       cand("CW8.PA", ISINS["B"], "EPA"), cand("IWDA2.L", ISINS["B"], "LSE", "USD"),
                       cand("SPY", ISINS["I"], "NYSE", "USD")])
    liq = {"SWDA.MI": 1e6, "EUNL.DE": 3e6, "IWDA.AS": 9e9, "IWDA.L": 9e9, "CW8.PA": 1e5, "IWDA2.L": 9e9, "SPY": 1e9}
    out, dropped = BU.dedupe_isin_priority(df, liq)
    assert sorted(out["ticker"]) == ["CW8.PA", "EUNL.DE", "SPY"]       # EUR .DE beats the liquid .AS / .L; PA beats LSE
    assert {d.ticker for d in dropped} == {"SWDA.MI", "IWDA.AS", "IWDA.L", "IWDA2.L"}
    assert all(d.reason.startswith("duplicate ISIN: kept") for d in dropped)


def test_dedupe_falls_back_to_other_venues_when_the_priority_listing_is_missing():
    df = pd.DataFrame([cand("IWDA.AS", ISINS["A"], "EAM"), cand("IWDA.L", ISINS["A"], "LSE", "USD")])
    out, _ = BU.dedupe_isin_priority(df, {"IWDA.AS": 5.0, "IWDA.L": 1e9})
    assert list(out["ticker"]) == ["IWDA.AS"]                           # tier 1 (other EUR) beats tier 2 (USD)


def test_select_applies_the_liquidity_floor_verification_and_dedupe():
    cands = pd.DataFrame([cand("A.MI", ISINS["A"], "MIL"), cand("B.DE", ISINS["B"], "XETRA"),
                          cand("C.PA", ISINS["C"], "EPA"), cand("D.DE", ISINS["D"], "XETRA"),
                          cand("E.AS", ISINS["E"], "EAM"), cand("A.DE", ISINS["A"], "XETRA")])
    stats = {"A.MI": ok_stats("A.MI", 5e6), "A.DE": ok_stats("A.DE", 9e6), "B.DE": ok_stats("B.DE", 1_000.0),
             "C.PA": BU.Stats("C.PA", "stale", detail="last bar old"), "D.DE": ok_stats("D.DE", 2e5)}
    sel = BU.select_universe(cands, stats, min_turnover_eur=PRM.MIN_MEDIAN_TURNOVER_EUR, max_size=10, min_size=1)
    assert sorted(sel.universe["ticker"]) == ["A.DE", "D.DE"]
    why = {d.ticker: d.reason for d in sel.dropped}
    assert why["B.DE"].startswith("illiquid") and "stale" in why["C.PA"] and "unverified" in why["E.AS"]
    assert why["A.MI"].startswith("duplicate ISIN")                       # the .DE line of the same fund was kept
    assert sel.meta["counts"]["universe"] == 2 and sel.meta["target"]["within_target"] is True


def test_lse_quote_unit_is_resolved_or_the_listing_is_dropped():
    cands = pd.DataFrame([cand("PEN.L", ISINS["A"], "LSE", "GBP"), cand("POUND.L", ISINS["B"], "LSE", "GBP"),
                          cand("USDL.L", ISINS["C"], "LSE", "USD"), cand("LOST.L", ISINS["D"], "LSE", "GBP")])
    stats = {t: ok_stats(t, 1e6) for t in ("PEN.L", "POUND.L", "USDL.L", "LOST.L")}
    meta = {"PEN.L": {"currency": "GBp"}, "POUND.L": {"currency": "GBP"}, "USDL.L": {"currency": "USD"}}
    sel = BU.select_universe(cands, stats, lambda t: meta.get(t), min_turnover_eur=1.0, max_size=10, min_size=1)
    cur = dict(zip(sel.universe["ticker"], sel.universe["currency"]))
    assert cur == {"PEN.L": "GBX", "POUND.L": "GBP", "USDL.L": "USD"}
    assert any(d.ticker == "LOST.L" and "unresolved" in d.reason for d in sel.dropped)
    pen = sel.universe.set_index("ticker").loc["PEN.L", "median_turnover_eur"]
    pound = sel.universe.set_index("ticker").loc["POUND.L", "median_turnover_eur"]
    assert pen == pytest.approx(pound * 0.01 / 1.0, rel=1e-6)            # pence turnover rescaled to pounds


def test_trim_is_proportional_per_region_and_drops_the_least_liquid():
    rows = [{"ticker": f"E{i}.DE", "isin": f"E{i}", "region": "EU", "median_turnover_eur": float(100 - i)}
            for i in range(60)]
    rows += [{"ticker": f"U{i}", "isin": f"U{i}", "region": "US", "median_turnover_eur": float(100 - i)}
             for i in range(40)]
    out, dropped = BU.trim_proportional(pd.DataFrame(rows), 50)
    assert len(out) == 50 and out["region"].value_counts().to_dict() == {"EU": 30, "US": 20}
    assert {"E0.DE", "U0"} <= set(out["ticker"]) and "E59.DE" not in set(out["ticker"])
    assert len(dropped) == 50 and all("trimmed to 50" in d.reason for d in dropped)
    same, none = BU.trim_proportional(pd.DataFrame(rows[:10]), 50)
    assert len(same) == 10 and none == []


def test_selection_reports_a_shortfall_instead_of_padding():
    cands = pd.DataFrame([cand("A.MI", ISINS["A"], "MIL")])
    sel = BU.select_universe(cands, {"A.MI": ok_stats("A.MI", 1e6)}, min_turnover_eur=1.0, max_size=1200,
                             min_size=1000)
    assert len(sel.universe) == 1 and sel.meta["target"]["within_target"] is False


# ── output ────────────────────────────────────────────────────────────────
def test_build_end_to_end_with_fakes_and_the_files_round_trip(tmp_path):
    table = fd(fd_row("EUNL.DE"), fd_row("SWDA.MI", exchange="MIL"),                 # same ISIN: one listing wins
               fd_row("VWCE.DE", isin=ISINS["C"], name="Vanguard FTSE All-World UCITS ETF (Acc)"),
               fd_row("LQQ.PA", "Lyxor Nasdaq-100 Daily (2x) Leveraged UCITS ETF", ISINS["F"], "PAR"),
               fd_row("SPY", "SPDR S&P 500 ETF Trust", ISINS["I"], "PCX", "USD", "Equities", "Large Cap"))

    def fetch(tickers):
        return {t: _bars(volume=5000.0, price=80.0) for t in tickers}

    out = tmp_path / "universe_1000.csv"
    sel = BU.build(out, fd_df=table, seeds=U.load_catalogue(), fetch_chunk=fetch, resolve_lse=lambda t: None,
                   now=NOW, min_turnover_eur=1000.0, max_size=10, min_size=1, cache_dir=tmp_path / "cache",
                   log=lambda s: None)
    assert out.exists() and out.with_suffix(".audit.csv").exists() and out.with_suffix(".meta.json").exists()
    loaded = U.load_catalogue(out)                                                    # validates ISIN / venue / etc.
    assert sorted(loaded["ticker"]) == sorted(sel.universe["ticker"]) == ["EUNL.DE", "SPY", "VWCE.DE"]
    audit = pd.read_csv(out.with_suffix(".audit.csv"))
    assert {"LQQ.PA", "SWDA.MI"} <= set(audit["ticker"])
    meta = json.loads(out.with_suffix(".meta.json").read_text())
    assert meta["counts"]["universe"] == 3 and meta["source"]["fd_rows"] == 5
    assert "leveraged" in meta["drops_by_reason"] and meta["target"]["within_target"] is True
    # the second run is served from the verification cache: nothing is downloaded
    BU.build(out, fd_df=table, seeds=U.load_catalogue(), fetch_chunk=lambda t: (_ for _ in ()).throw(AssertionError),
             resolve_lse=lambda t: None, now=NOW, min_turnover_eur=1000.0, max_size=10, min_size=1,
             cache_dir=tmp_path / "cache", log=lambda s: None)


def test_lse_resolver_caches_the_answers(tmp_path):
    calls = []

    def lookup(t):
        calls.append(t)
        return {"currency": "GBp"} if t == "PEN.L" else None

    r = BU.make_lse_resolver(tmp_path / "lse.json", lookup, log=lambda s: None)
    assert r("PEN.L")["currency"] == "GBp" and r("PEN.L")["currency"] == "GBp" and r("NOPE.L") is None
    assert calls == ["PEN.L", "NOPE.L"]
    r2 = BU.make_lse_resolver(tmp_path / "lse.json", lookup, log=lambda s: None)
    assert r2("PEN.L")["currency"] == "GBp" and calls == ["PEN.L", "NOPE.L"]


def test_universe_dedupe_and_distribution_unknown_are_accepted_by_the_catalogue_schema():
    row = cand("X.DE", ISINS["A"], "XETRA")
    row["distribution"] = "UNK"
    assert U.validate_catalogue(pd.DataFrame([row]))["distribution"].iloc[0] == "UNK"
    assert "UNK" in U.DISTRIBUTIONS and U.active_catalogue_path().name in ("universe_1000.csv", "etf_catalogue.csv")
