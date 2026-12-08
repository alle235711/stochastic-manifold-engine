"""Sizing and net-of-cost levels (etf_scanner/sizing.py, fx.py, sizing_service.py, runner flags). No network."""

from __future__ import annotations

import json
import pytest

from etf_scanner import fx as FXM
from etf_scanner import params as PRM
from etf_scanner import runner as R
from etf_scanner import sizing as SZ
from etf_scanner import sizing_service as SS


def P(**kw):
    return SZ.SizingParams(**{"capital": 700.0, "capital_currency": "EUR", "commission_per_order": 0.0,
                              "spread_bps": 10.0, **kw})


# ── boundaries ─────────────────────────────────────────────────────────────
def test_price_below_equal_and_above_capital():
    below = SZ.size_position(100.0, "EUR", 1.0, P())
    assert below["affordable_shares"] == 7 and below["is_affordable"] is True
    assert below["invested_amount"] == pytest.approx(700.0) and below["capital_utilization_pct"] == pytest.approx(100.0)
    exact = SZ.size_position(700.0, "EUR", 1.0, P())
    assert exact["affordable_shares"] == 1 and exact["is_affordable"] is True          # P_c == K
    above = SZ.size_position(700.01, "EUR", 1.0, P())
    assert above["affordable_shares"] == 0 and above["is_affordable"] is False
    assert above["sizing_note"] == SZ.NOTE_PRICE_GT_CAPITAL and above["breakeven_pct"] is None
    assert above["price_net_05pct"] is None and above["net_tp_amount"] is None


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf"), None])
def test_invalid_price_gives_zero_shares(bad):
    r = SZ.size_position(bad, "EUR", 1.0, P(), p_tp_raw=10.0)
    assert r["affordable_shares"] == 0 and r["is_affordable"] is False and r["sizing_note"] == SZ.NOTE_INVALID_PRICE
    assert r["invested_amount"] is None and r["net_tp_amount"] is None


def test_exact_multiple_with_floating_point_noise():
    price = 0.1 + 0.2                                    # 0.30000000000000004
    r = SZ.size_position(price, "EUR", 1.0, P(capital=price * 3))
    assert r["affordable_shares"] == 3
    r2 = SZ.size_position(7.0, "EUR", 1.0, P(capital=700.0))
    assert r2["affordable_shares"] == 100
    r3 = SZ.size_position(1.1, "EUR", 1.0, P(capital=3.3))                           # 3.3 / 1.1 = 2.9999999999999996
    assert r3["affordable_shares"] == 3


# ── the net-price identity ─────────────────────────────────────────────────
@pytest.mark.parametrize("ccy,p_raw,fx,x", [("EUR", 23.45, 1.0, 0.005), ("EUR", 23.45, 1.0, 0.010),
                                            ("USD", 87.12, 0.8613, 0.005), ("USD", 87.12, 0.8613, 0.010),
                                            ("GBX", 4321.0, 1.1544, 0.005), ("GBX", 4321.0, 1.1544, 0.010)])
@pytest.mark.parametrize("commission", [0.5, 1.25])
def test_price_net_identity(ccy, p_raw, fx, x, commission):
    pr = P(commission_per_order=commission, spread_bps=12.0)
    r = SZ.size_position(p_raw, ccy, fx, pr)
    scale = 0.01 if ccy == "GBX" else 1.0
    net = r["price_net_05pct" if x == 0.005 else "price_net_10pct"]
    gain = r["affordable_shares"] * (net - p_raw) * scale * fx - r["cost_total"]
    assert gain == pytest.approx(x * r["invested_amount"], rel=1e-9)


def test_hand_computed_net_tp_and_sl():
    # 100 EUR, K = 700 -> N = 7, I = 700; c = 1 -> C = 2 + 700 * 10 / 1e4 = 2.7; b = 2.7 / 700
    r = SZ.size_position(100.0, "EUR", 1.0, P(commission_per_order=1.0), p_tp_raw=103.0, p_sl_raw=97.0)
    assert r["cost_total"] == pytest.approx(2.7) and r["breakeven_pct"] == pytest.approx(100 * 2.7 / 700)
    assert r["net_tp_amount"] == pytest.approx(7 * 3.0 - 2.7) and r["net_tp_pct"] == pytest.approx(100 * 18.3 / 700)
    assert r["net_sl_amount"] == pytest.approx(7 * -3.0 - 2.7) and r["net_sl_pct"] == pytest.approx(-100 * 23.7 / 700)
    assert r["price_net_05pct"] == pytest.approx(100.0 * (1 + 0.005 + 2.7 / 700))
    assert r["fx_exposure_note"] is None and r["sizing_note"] == "ok"


def test_zero_costs_net_equals_gross():
    r = SZ.size_position(50.0, "EUR", 1.0, P(spread_bps=0.0), p_tp_raw=51.0)
    assert r["cost_total"] == 0.0 and r["breakeven_pct"] == 0.0 and r["price_net_05pct"] == pytest.approx(50.25)
    assert r["net_tp_pct"] == pytest.approx(2.0)


# ── pence vs pounds ────────────────────────────────────────────────────────
def test_gbx_and_gbp_are_the_same_position():
    gbx = SZ.size_position(5000.0, "GBX", 1.15, P(commission_per_order=0.4), p_tp_raw=5100.0, p_sl_raw=4850.0)
    gbp = SZ.size_position(50.0, "GBP", 1.15, P(commission_per_order=0.4), p_tp_raw=51.0, p_sl_raw=48.5)
    for k in ("affordable_shares", "invested_amount", "net_tp_amount", "net_tp_pct", "net_sl_amount", "breakeven_pct"):
        assert gbx[k] == pytest.approx(gbp[k], rel=1e-12), k
    assert gbx["price_net_05pct"] == pytest.approx(100.0 * gbp["price_net_05pct"], rel=1e-12)
    assert gbx["price_net_10pct"] == pytest.approx(100.0 * gbp["price_net_10pct"], rel=1e-12)
    assert SZ.size_position(5000.0, "GBp", 1.15, P())["affordable_shares"] == gbx["affordable_shares"]
    assert gbx["price_currency"] == "GBX" and gbp["price_currency"] == "GBP"


def test_scale_never_depends_on_the_price_size():
    assert SZ.scale_factor("GBP") == 1.0 and SZ.scale_factor("GBX") == 0.01 and SZ.scale_factor("GBp") == 0.01
    # a 5000 GBP "price" is 5000 pounds, not pence: it is not affordable with 700 EUR
    assert SZ.size_position(5000.0, "GBP", 1.15, P())["is_affordable"] is False


# ── missing information is never invented ──────────────────────────────────
def test_currency_and_fx_missing():
    c = SZ.size_position(100.0, None, 1.0, P())
    assert c["sizing_note"] == "currency_unknown" and c["is_affordable"] is None and c["affordable_shares"] is None
    f = SZ.size_position(100.0, "USD", None, P())
    assert f["sizing_note"] == "fx_unavailable" and f["is_affordable"] is None and f["invested_amount"] is None
    assert f["price_net_05pct"] is None and f["net_tp_amount"] is None
    assert SZ.size_position(100.0, "USD", float("nan"), P())["sizing_note"] == "fx_unavailable"


def test_fx_exposure_note_only_when_fx_differs_from_one():
    assert SZ.size_position(10.0, "USD", 0.86, P())["fx_exposure_note"] == SZ.FX_EXPOSURE_NOTE
    assert SZ.size_position(10.0, "EUR", 1.0, P())["fx_exposure_note"] is None


def test_params_validation():
    for kw in ({"capital": 0}, {"capital": -5}, {"capital": float("nan")}, {"spread_bps": -1.0},
               {"commission_per_order": -0.1}):
        with pytest.raises(ValueError):
            P(**kw)


# ── FxRates ────────────────────────────────────────────────────────────────
class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Fetch:
    def __init__(self, table, fail=False):
        self.table, self.fail, self.calls = dict(table), fail, []

    def __call__(self, symbol):
        self.calls.append(symbol)
        if self.fail:
            raise RuntimeError("yahoo down")
        return self.table[symbol]


def fx_layer(tmp_path, fetch, clock=None, **kw):
    return FXM.FxRates(fetch=fetch, clock=clock or Clock(), cache_path=tmp_path / "fx.json", background=False, **kw)


def test_fx_identity_and_direction(tmp_path):
    f = Fetch({"EURUSD=X": 1.16, "EURGBP=X": 0.87})
    fx = fx_layer(tmp_path, f)
    assert fx.rate("EUR", "EUR").rate == 1.0 and f.calls == []
    assert fx.rate("USD", "EUR").rate == pytest.approx(1 / 1.16)         # EUR per USD
    assert fx.rate("EUR", "USD").rate == pytest.approx(1.16)
    assert fx.rate("USD", "GBP").rate == pytest.approx(0.87 / 1.16)      # through EUR


def test_fx_memory_ttl_and_persistence(tmp_path):
    clock, f = Clock(), Fetch({"EURUSD=X": 1.16})
    fx = fx_layer(tmp_path, f, clock)
    assert fx.rate("USD", "EUR").source == "live"
    assert fx.rate("USD", "EUR").source == "memory" and len(f.calls) == 1
    clock.t += PRM.FX_TTL_S + 1
    f.table["EURUSD=X"] = 1.20
    q = fx.rate("USD", "EUR")
    assert q.source == "live" and q.rate == pytest.approx(1 / 1.20) and len(f.calls) == 2
    assert json.loads((tmp_path / "fx.json").read_text())["EURUSD=X"]["px"] == 1.20


def test_fx_failed_fetch_uses_the_persisted_rate_with_a_timestamp(tmp_path):
    clock = Clock()
    fx_layer(tmp_path, Fetch({"EURUSD=X": 1.16}), clock).rate("USD", "EUR")       # writes the persistent cache
    clock.t += 3 * 3600
    fx2 = fx_layer(tmp_path, Fetch({}, fail=True), clock)                           # a new process, Yahoo down
    q = fx2.rate("USD", "EUR")
    assert q.source == "cached_fallback" and q.is_fallback and q.rate == pytest.approx(1 / 1.16) and q.ts
    r = SZ.size_position(100.0, "USD", q.rate, P(), fx_rate_ts=q.ts, fx_note=SZ.NOTE_FX_CACHED)
    assert r["sizing_note"] == "fx_cached_fallback" and r["fx_rate_ts"] == q.ts and r["is_affordable"] is True


def test_fx_no_rate_at_all_is_none_and_never_one(tmp_path):
    fx = fx_layer(tmp_path, Fetch({}, fail=True))
    assert fx.rate("USD", "EUR") is None
    assert SS.SizingService(P(), fx).size_row({"ticker": "AAA", "venue": "NYSE", "currency": "USD",
                                               "entry_price": 10.0})["sizing_note"] == "fx_unavailable"


def test_fx_negative_cache_stops_retrying(tmp_path):
    clock, f = Clock(), Fetch({}, fail=True)
    fx = fx_layer(tmp_path, f, clock)
    for _ in range(5):
        assert fx.rate("USD", "EUR") is None
    assert len(f.calls) == 1
    clock.t += PRM.FX_NEGATIVE_TTL_S + 1
    fx.rate("USD", "EUR")
    assert len(f.calls) == 2


def test_fx_implausible_values_are_rejected(tmp_path):
    for bad in (0.0, -1.0, float("nan"), float("inf")):
        assert fx_layer(tmp_path, Fetch({"EURUSD=X": bad})).rate("USD", "EUR") is None


def test_fx_api_path_does_not_block_when_a_cache_exists(tmp_path):
    clock = Clock()
    fx_layer(tmp_path, Fetch({"EURUSD=X": 1.16}), clock).rate("USD", "EUR")
    clock.t += 5 * 3600
    f = Fetch({"EURUSD=X": 1.30})
    fx = FXM.FxRates(fetch=f, clock=clock, cache_path=tmp_path / "fx.json", background=True)
    q = fx.rate("USD", "EUR", allow_fetch=False)                  # served from the cache, refreshed in the background
    assert q.source == "cached_fallback" and q.rate == pytest.approx(1 / 1.16)
    for t in list(fx._inflight.values()):
        t.join(2)
    assert fx.rate("USD", "EUR", allow_fetch=False).source == "memory"


# ── CurrencyResolver ───────────────────────────────────────────────────────
def test_currency_hierarchy(tmp_path):
    calls = []

    def fetch(t):
        calls.append(t)
        return "GBp" if t == "ABC.L" else None

    r = FXM.CurrencyResolver(fetch_currency=fetch, cache_path=tmp_path / "c.json", clock=Clock())
    assert r.resolve("SPY", "NYSE", "USD") == ("USD", "metadata")
    assert r.resolve("SPY", "NYSE", None) == ("USD", "venue_map") and r.resolve("X.MI", "MIL", "")[0] == "EUR"
    assert r.resolve("X.DE", "XETRA", None) == (None, None) and calls == ["X.DE"]      # XETRA is not single-currency
    assert r.resolve("ABC.L", "LSE", None) == ("GBp", "fetched")
    assert r.resolve("ABC.L", "LSE", None) == ("GBp", "cache") and calls == ["X.DE", "ABC.L"]
    assert r.resolve("X.DE", "XETRA", None) == (None, None) and calls.count("X.DE") == 1     # negative cache
    assert FXM.iso_for_scanner_prices("GBp") == "GBP" and FXM.iso_for_scanner_prices("USD") == "USD"


def test_lse_without_metadata_is_currency_unknown_and_no_price_guess(tmp_path):
    r = FXM.CurrencyResolver(fetch_currency=lambda t: None, cache_path=tmp_path / "c.json", clock=Clock())
    svc = SS.SizingService(P(), fx_layer(tmp_path, Fetch({"EURGBP=X": 0.87})), r)
    out = svc.size_row({"ticker": "ZZ.L", "venue": "LSE", "currency": None, "entry_price": 5000.0})
    assert out["sizing_note"] == "currency_unknown" and out["is_affordable"] is None
    assert out["affordable_shares"] is None
    assert out["price_currency"] is None


def test_fetch_budget_limits_lookups_per_call(tmp_path):
    calls = []
    r = FXM.CurrencyResolver(fetch_currency=lambda t: calls.append(t), cache_path=tmp_path / "c.json", clock=Clock(),
                             max_fetch=2)
    svc = SS.SizingService(P(), fx_layer(tmp_path, Fetch({})), r)
    rows = [{"ticker": f"T{i}.L", "venue": "LSE", "currency": None, "entry_price": 10.0} for i in range(6)]
    svc.enrich(rows)
    assert len(calls) == 2


# ── SizingService ──────────────────────────────────────────────────────────
def svc(tmp_path, **pk):
    return SS.SizingService(P(**pk), fx_layer(tmp_path, Fetch({"EURUSD=X": 1.16, "EURGBP=X": 0.87})))


def signal_row(**kw):
    base = {"ticker": "ITA", "venue": "NYSE", "currency": "USD", "entry_price": 140.0, "take_profit_price": 144.0,
            "stop_loss_price": 135.8, "isin": "US4642887529"}
    return {**base, **kw}


def test_enrich_is_additive_and_converts_currency(tmp_path):
    row = signal_row()
    out = svc(tmp_path).enrich([row])[0]
    assert all(out[k] == v for k, v in row.items())                       # nothing renamed, removed or retyped
    assert set(SZ.SIZING_FIELDS) <= set(out)
    # 140 USD = 120.69 EUR -> 5 shares
    assert out["affordable_shares"] == 5 and out["fx_rate"] == pytest.approx(1 / 1.16)
    assert out["invested_amount"] == pytest.approx(5 * 140.0 / 1.16)
    assert out["net_tp_amount"] == pytest.approx(5 * 4.0 / 1.16 - out["cost_total"])
    assert out["net_sl_amount"] < 0 and out["fx_exposure_note"]


def test_enrich_gbp_row_from_the_database_is_already_in_main_units(tmp_path):
    out = svc(tmp_path).enrich([signal_row(ticker="X.L", venue="LSE", currency="GBP", entry_price=50.0,
                                           take_profit_price=51.0, stop_loss_price=48.5)])[0]
    assert out["price_currency"] == "GBP" and out["affordable_shares"] == int(700 // (50.0 / 0.87))


def test_candidate_rows_use_live_price_else_last_close(tmp_path):
    base = {"ticker": "EUNL.DE", "venue": "XETRA", "currency": "EUR", "last_close": 100.0, "peak_price": 104.0}
    s = svc(tmp_path)
    closed = s.size_row({**base, "live_bar_status": "disabled", "live_price": None})
    live = s.size_row({**base, "live_bar_status": "used", "live_price": 98.0})
    assert closed["affordable_shares"] == 7 and live["affordable_shares"] == 7
    assert closed["net_tp_amount"] == pytest.approx(7 * (104.0 * 0.995 - 100.0) - closed["cost_total"])
    assert live["net_tp_amount"] == pytest.approx(7 * (104.0 * 0.995 - 98.0) - live["cost_total"])
    assert live["net_sl_amount"] == pytest.approx(7 * (98.0 * (1 - PRM.STOP_PCT) - 98.0) - live["cost_total"])
    stale = s.size_row({**base, "live_bar_status": "stale", "live_price": 90.0})        # only a USED live price counts
    assert stale["net_tp_amount"] == closed["net_tp_amount"]


def test_affordable_only_filters_and_summary_counts(tmp_path):
    rows = [signal_row(ticker="A", entry_price=100.0, currency="EUR", venue="MIL"),
            signal_row(ticker="B", entry_price=900.0, currency="EUR", venue="MIL"),
            signal_row(ticker="C", currency="USD", venue="NYSE", entry_price=10.0)]
    s = SS.SizingService(P(), fx_layer(tmp_path, Fetch({}, fail=True)))        # no FX at all
    allrows = s.enrich(rows)
    assert [r["ticker"] for r in allrows] == ["A", "B", "C"]                 # default filters nothing
    assert SS.SizingService.summarize(allrows) == {"total": 3, "affordable": 1, "price_gt_capital": 1,
                                                   "currency_or_fx_missing": 1}
    only = s.enrich(rows, affordable_only=True)
    assert [r["ticker"] for r in only] == ["A"]


# ── runner flags and notification text ─────────────────────────────────────
def test_runner_parser_defaults_and_sizing_line():
    a = R._parser().parse_args(["scan"])
    assert (a.capital, a.commission_per_order, a.spread_bps, a.affordable_only) == (700.0, 0.0, 10.0, False)
    b = R._parser().parse_args(["scan", "--capital", "1500", "--commission-per-order", "1.5", "--spread-bps", "7",
                                "--affordable-only"])
    assert (b.capital, b.commission_per_order, b.spread_bps, b.affordable_only) == (1500.0, 1.5, 7.0, True)
    assert R.sizing_service(b).params.capital == 1500.0
    bad = R._parser().parse_args(["scan", "--capital", "0"])
    with pytest.raises(SystemExit):
        R.sizing_service(bad)
    line = R.format_sizing(SZ.size_position(100.0, "EUR", 1.0, P(), p_tp_raw=103.0))
    assert "quote 7" in line and "break-even" in line and "TP netto" in line
    assert "n/d" in R.format_sizing(SZ.size_position(100.0, None, 1.0, P()))
    assert R.format_sizing({"ticker": "x"}) == ""


def test_cmd_scan_notifies_sized_rows_and_keeps_the_database_unfiltered(tmp_path):
    from etf_scanner import storage as ST
    from types import SimpleNamespace

    class Ev:
        def __init__(self, d):
            self.d = d

        def notification(self):
            return dict(self.d)

    evs = [Ev(signal_row(ticker="A", currency="EUR", venue="MIL", entry_price=100.0)),
           Ev(signal_row(ticker="B", currency="EUR", venue="MIL", entry_price=900.0))]
    scanner = SimpleNamespace(scan=lambda t: SimpleNamespace(
        signals=evs, evaluations=[], errors={}, venues=[], stage=None, as_dict=lambda: {"errors": {}}))
    got = []
    notifier = SimpleNamespace(send=lambda items: got.append(list(items)), name="x")
    out = R.cmd_scan(None, None, None, None, [notifier], now="2026-03-02 16:10", scanner=scanner, dry_run=True,
                     sizing=svc(tmp_path), affordable_only=True, log=lambda *_: None)
    assert [n["ticker"] for n in got[0]] == ["A"] and out["new"][0]["affordable_shares"] == 7
    assert ST is not None


# ── API: additive fields, parameters, 422 ──────────────────────────────────
def _api_client(tmp_path, monkeypatch, fetch=None):
    import pandas as pd
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from etf_scanner import prefilter as PF
    from etf_scanner import storage as ST
    from routes import etf_scanner as route

    path = tmp_path / "etf.db"
    monkeypatch.setenv(ST.DB_ENV, str(path))
    conn = ST.connect(path)

    def ev(**kw):
        d = {"ticker": "EUNL.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "sector": "broad", "name": "World",
             "currency": "EUR", "session": "2026-09-01", "now_utc": "2026-09-01T15:10:00+00:00", "k": 3,
             "price": 96.0, "entry_price": 96.0, "peak_price": 100.0, "take_profit_price": 99.5,
             "stop_loss_price": 93.12, "tp_gap": 0.005, "sl_pct": 0.03, "stop_mode": "close", "drawdown": 0.04,
             "range_pos": 0.1, "minutes_to_close": 20.0, "reasons": [], "triggered": True}
        d.update(kw)
        return d

    ST.record_trigger(conn, ev())                                                                  # 96 EUR
    ST.record_trigger(conn, ev(ticker="ITA", isin="US4642887529", venue="NYSE", currency="USD",
                               entry_price=140.0, peak_price=146.0, take_profit_price=145.27, stop_loss_price=135.8))
    ST.record_trigger(conn, ev(ticker="BIG.DE", isin="IE0000000099", entry_price=900.0, peak_price=940.0,
                               take_profit_price=935.3, stop_loss_price=873.0))                     # > capital
    ST.record_trigger(conn, ev(ticker="UKX.L", isin="IE0000000098", venue="LSE", currency="GBP",
                               entry_price=50.0, peak_price=52.0, take_profit_price=51.74, stop_loss_price=48.5))
    rows = []
    for tk, isin, venue, ccy, last, peak in (("DEEP.DE", "IE1", "XETRA", "EUR", 97.0, 100.0),
                                             ("ITA", "US4642887529", "NYSE", "USD", 140.0, 146.0)):
        r = PF.Stage1Row(ticker=tk, isin=isin, venue=venue, sector="broad", name=tk, currency=ccy,
                         target_session="2026-09-01", last_session="2026-08-31", last_close=last, peak_price=peak,
                         drawdown=1 - last / peak, slope_ann=0.1, r2=0.8, pct_pos_months=0.7, trend_max_dd=0.1,
                         trend_regular=True, trend_basis="adj_close")
        rows.append(r)
    ST.record_stage1_rows(conn, "XETRA", "2026-09-01", [rows[0]], started=pd.Timestamp("2026-09-01 06:00", tz="UTC"))
    ST.record_stage1_rows(conn, "NYSE", "2026-09-01", [rows[1]], started=pd.Timestamp("2026-09-01 06:00", tz="UTC"))
    conn.commit()
    conn.close()
    rates = fetch or Fetch({"EURUSD=X": 1.16, "EURGBP=X": 0.87})
    monkeypatch.setattr(route, "_FX", FXM.FxRates(fetch=rates, cache_path=tmp_path / "fx.json", background=False))
    monkeypatch.setattr(route, "_RESOLVER",
                        FXM.CurrencyResolver(fetch_currency=lambda t: None, cache_path=tmp_path / "c.json"))
    api = APIRouter(prefix="/api")
    api.include_router(route.router)
    app = FastAPI()
    app.include_router(api)
    return TestClient(app)


def _json(r):
    def bad(c):
        raise AssertionError(f"{c} in the JSON")
    return json.loads(r.text, parse_constant=bad)


def test_api_without_params_keeps_every_field_and_adds_the_sizing_ones(tmp_path, monkeypatch):
    c = _api_client(tmp_path, monkeypatch)
    from etf_scanner import query as Q
    body = _json(c.get("/api/etf-scanner/signals"))
    assert body["n"] == 4 and body["sizing"]["capital"] == 700.0 and body["sizing"]["spread_bps"] == 10.0
    for row in body["signals"]:
        assert set(Q.SIGNAL_FIELDS) <= set(row) and {"expires_on", "risk_pct", "reward_risk"} <= set(row)
        assert set(SZ.SIZING_FIELDS) <= set(row)
    by = {r["ticker"]: r for r in body["signals"]}
    assert by["EUNL.DE"]["affordable_shares"] == 7 and by["EUNL.DE"]["entry_price"] == 96.0
    assert by["BIG.DE"]["is_affordable"] is False and by["BIG.DE"]["sizing_note"] == "price_gt_capital"
    assert by["ITA"]["price_currency"] == "USD" and by["ITA"]["fx_rate"] == pytest.approx(1 / 1.16)
    assert body["sizing"]["summary"] == {"total": 4, "affordable": 3, "price_gt_capital": 1,
                                         "currency_or_fx_missing": 0}


def test_api_params_change_the_sizing_and_affordable_only_filters(tmp_path, monkeypatch):
    c = _api_client(tmp_path, monkeypatch)
    body = _json(c.get("/api/etf-scanner/signals",
                       params={"capital": "300", "spread_bps": "20", "commission_per_order": "1",
                               "affordable_only": "true"}))
    assert {r["ticker"] for r in body["signals"]} == {"EUNL.DE", "ITA", "UKX.L"} and body["n"] == 3   # BIG.DE out
    eun = next(r for r in body["signals"] if r["ticker"] == "EUNL.DE")
    assert eun["affordable_shares"] == 3 and eun["cost_total"] == pytest.approx(2.0 + 3 * 96.0 * 20 / 1e4)
    assert all(r["is_affordable"] is True for r in body["signals"])
    assert body["sizing"]["affordable_only"] is True and body["sizing"]["summary"]["total"] == 4
    assert body["sizing"]["summary"]["price_gt_capital"] >= 1                       # counted before the filter
    full = _json(c.get("/api/etf-scanner/signals", params={"capital": "300"}))
    assert full["n"] == 4


@pytest.mark.parametrize("params", [{"capital": "0"}, {"capital": "-5"}, {"capital": "abc"}, {"capital": "nan"},
                                    {"spread_bps": "-1"}, {"commission_per_order": "-0.5"},
                                    {"affordable_only": "maybe"}])
@pytest.mark.parametrize("path", ["signals", "candidates", "outcomes"])
def test_api_invalid_sizing_params_are_422_with_the_disclaimer(tmp_path, monkeypatch, path, params):
    from etf_scanner import query as Q
    c = _api_client(tmp_path, monkeypatch)
    r = c.get(f"/api/etf-scanner/{path}", params=params)
    assert r.status_code == 422 and _json(r)["disclaimer"] == Q.DISCLAIMER


def test_api_candidates_carry_live_fields_and_sizing(tmp_path, monkeypatch):
    c = _api_client(tmp_path, monkeypatch)
    body = _json(c.get("/api/etf-scanner/candidates"))
    assert body["n"] == 2 and set(SZ.SIZING_FIELDS) <= set(body["candidates"][0])
    row = next(r for r in body["candidates"] if r["ticker"] == "DEEP.DE")
    assert row["live_bar_status"] == "disabled" and row["live_volume_missing"] is False
    assert row["affordable_shares"] == 7 and row["net_tp_amount"] == pytest.approx(
        7 * (100.0 * 0.995 - 97.0) - row["cost_total"])
    assert _json(c.get("/api/etf-scanner/outcomes"))["sizing"]["capital"] == 700.0


def test_api_without_fx_reports_unavailable_never_one_to_one(tmp_path, monkeypatch):
    c = _api_client(tmp_path, monkeypatch, fetch=Fetch({}, fail=True))
    body = _json(c.get("/api/etf-scanner/signals", params={"affordable_only": "1"}))
    assert "ITA" not in {r["ticker"] for r in body["signals"]}                  # USD without a rate: not "affordable"
    full = _json(c.get("/api/etf-scanner/signals"))
    ita = next(r for r in full["signals"] if r["ticker"] == "ITA")
    assert ita["is_affordable"] is None and ita["sizing_note"] == "fx_unavailable" and ita["invested_amount"] is None
    assert full["sizing"]["summary"]["currency_or_fx_missing"] == 2            # ITA (USD) and UKX.L (GBP)


def test_api_repeated_calls_do_not_refetch_fx(tmp_path, monkeypatch):
    f = Fetch({"EURUSD=X": 1.16, "EURGBP=X": 0.87})
    c = _api_client(tmp_path, monkeypatch, fetch=f)
    for cap in ("300", "500", "700", "900"):
        c.get("/api/etf-scanner/signals", params={"capital": cap})
    assert f.calls.count("EURUSD=X") == 1
