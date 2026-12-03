"""Live operating parameters of the ETF scanner (params.py): the defaults (TP at P_peak·(1−0.5 %), stop 3 % on the
close, Stage-1 2.5 %), their propagation to the CLI, the evaluation and the stored signal, the stop-on-close
decision of the tracker at 3 %, the additive v2 → v3 schema migration, the `build-universe` / `loop` commands of
the runner. The frozen study modules keep their own constants. tmp_path databases; no network."""

import sqlite3

import pandas as pd
import pytest

from etf_scanner import hitting as HT
from etf_scanner import params as PRM
from etf_scanner import preclose_scanner as P
from etf_scanner import runner as RN
from etf_scanner import storage as ST
from etf_scanner import universe as U
from etf_scanner import venues as V


def _ev(**kw):
    # peak 100, entry 96: TP = 100 * 0.995 = 99.5, SL (3 %) = 96 * 0.97 = 93.12
    d = {"ticker": "EUNL.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "sector": "broad", "name": "World",
         "currency": "EUR", "session": "2026-03-02", "now_utc": "2026-03-02T16:10:00+00:00", "k": 3,
         "price": 96.0, "entry_price": 96.0, "peak_price": 100.0, "take_profit_price": 99.5,
         "stop_loss_price": 96.0 * 0.97, "tp_gap": 0.005, "stop_pct": 0.03, "sl_pct": 0.03, "stop_mode": "close",
         "drawdown": 0.04, "range_pos": 0.1, "minutes_to_close": 20.0, "reasons": [], "triggered": True}
    d.update(kw)
    return d


def _bars(rows, start="2026-03-03"):
    idx = V.sessions(V.VENUES["XETRA"], start, "2026-12-31")[: len(rows)]
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx, dtype=float)
    df["dividend"] = 0.0
    return df


# ── defaults ──────────────────────────────────────────────────────────────
def test_the_live_defaults():
    assert (PRM.TP_GAP, PRM.STOP_PCT, PRM.STOP_MODE, PRM.K, PRM.THRESHOLD) == (0.005, 0.03, "close", 3, 0.04)
    assert PRM.STAGE1_MIN_DRAWDOWN == 0.025 < PRM.THRESHOLD        # the prefilter is looser than the live trigger
    assert PRM.STOP_MODE in PRM.STOP_MODES and set(PRM.STOP_MODES) == set(HT.STOP_MODES)
    assert (PRM.BENCHMARK_EU, PRM.BENCHMARK_US) == ("SWDA.MI", "SPY")
    assert PRM.UNIVERSE_TARGET_MIN == 1000 and PRM.UNIVERSE_TARGET_MAX == 1200


def test_the_barrier_levels_follow_the_live_parameters():
    lv = HT.barrier_levels(100.0, 96.0, tp_gap=PRM.TP_GAP, sl_pct=PRM.STOP_PCT)
    assert float(lv["tp"]) == pytest.approx(99.5) and float(lv["sl"]) == pytest.approx(93.12)
    assert float(lv["expected_gain"]) == pytest.approx(99.5 / 96 - 1)


def test_the_study_constants_are_not_the_live_ones():
    """The closed studies (etf_hitting_time / etf_peak_recovery) hash hitting.py: its 1 % intrabar base grid stays."""
    assert HT.SL_PCT == 0.01 and HT.TP_GAP == 0.005 and "intrabar" in HT.STOP_MODES


def test_the_preclose_config_takes_its_defaults_from_params():
    c = P.PreCloseConfig()
    assert (c.tp_gap, c.sl_pct, c.stop_pct, c.stop_mode, c.k, c.threshold) == (0.005, 0.03, 0.03, "close", 3, 0.04)
    c = P.PreCloseConfig(sl_pct=0.05, stop_mode="intrabar")
    assert c.stop_pct == 0.05 and c.stop_mode == "intrabar"


# ── CLI ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("cmd", ["scan", "loop"])
def test_cli_defaults_and_flags(cmd):
    a = RN._parser().parse_args([cmd])
    assert (a.stop_pct, a.stop_mode, a.tp_gap, a.k) == (0.03, "close", 0.005, 3)
    assert a.idiosyncratic_only is False and a.no_prefilter is False and a.stage1_min_drawdown == 0.025
    cfg = RN._cfg(a)
    assert cfg.sl_pct == 0.03 and cfg.stop_mode == "close" and cfg.tp_gap == 0.005
    a = RN._parser().parse_args([cmd, "--stop-pct", "0.02", "--stop-mode", "intrabar", "--idiosyncratic-only",
                                 "--no-prefilter", "--stage1-min-drawdown", "0.03"])
    assert (a.stop_pct, a.stop_mode, a.idiosyncratic_only, a.no_prefilter, a.stage1_min_drawdown) == \
        (0.02, "intrabar", True, True, 0.03)
    assert RN._parser().parse_args([cmd, "--sl-pct", "0.01"]).stop_pct == 0.01           # the old spelling


def test_cli_rejects_an_unknown_stop_mode():
    with pytest.raises(SystemExit):
        RN._parser().parse_args(["scan", "--stop-mode", "trailing"])


def test_loop_options_and_record_scope():
    a = RN._parser().parse_args(["loop"])
    assert a.record_scope == "candidates" and a.every_min == 5.0
    assert RN._parser().parse_args(["loop", "--record-scope", "universe"]).record_scope == "universe"


# ── what is stored ────────────────────────────────────────────────────────
@pytest.fixture()
def conn(tmp_path):
    c = ST.connect(tmp_path / "etf.db")
    yield c
    c.close()


def test_a_trigger_stores_the_new_parameters(conn):
    assert ST.record_trigger(conn, _ev(idiosyncratic_flag=True, benchmark="SWDA.MI", market_drawdown=0.002,
                                       universe_size=1043)) is True
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert (s["stop_pct"], s["sl_pct"], s["stop_mode"]) == (0.03, 0.03, "close")
    assert (s["idiosyncratic_flag"], s["benchmark"], s["universe_size"]) == (1, "SWDA.MI", 1043)
    assert s["market_drawdown"] == pytest.approx(0.002) and s["stop_loss_price"] == pytest.approx(93.12)
    ev = conn.execute("SELECT detail FROM signal_events").fetchone()[0]
    assert '"stop_pct": 0.03' in ev and '"universe_size": 1043' in ev


def test_flag_and_universe_size_are_optional_and_a_missing_flag_stays_null(conn):
    ST.record_trigger(conn, _ev())
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert s["idiosyncratic_flag"] is None and s["universe_size"] is None and s["benchmark"] is None
    ST.record_trigger(conn, _ev(session="2026-03-03", idiosyncratic_flag=False))
    assert ST.get_signal(conn, "IE00B4L5Y983", "2026-03-03")["idiosyncratic_flag"] == 0


def test_defaults_apply_to_an_event_without_the_new_fields(conn):
    ev = _ev()
    for k in ("stop_pct", "sl_pct", "stop_mode"):
        del ev[k]
    ST.record_trigger(conn, ev)
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert (s["stop_pct"], s["sl_pct"], s["stop_mode"]) == (PRM.STOP_PCT, PRM.STOP_PCT, PRM.STOP_MODE)


# ── tracker at 3 % on the close ───────────────────────────────────────────
def _sig(conn, session="2026-03-02"):
    return ST.get_signal(conn, "IE00B4L5Y983", session)


def test_a_deep_intraday_low_above_the_close_stop_does_not_stop_out(conn):
    ST.record_trigger(conn, _ev())
    sig = _sig(conn)
    d = ST.decide(sig, _bars([[96.5, 97.0, 91.0, 95.0]]))               # low 91 < 93.12 but close 95 > 93.12
    assert d["state"] == ST.TRIGGERED
    assert d["fields"]["mae"] == pytest.approx(91.0 / 96.0 - 1)         # the excursion is still measured
    d = ST.decide(sig, _bars([[96.5, 97.0, 91.0, 95.0], [95.0, 95.5, 92.0, 93.0]]))   # day 2 closes at 93 < 93.12
    assert d["state"] == ST.SL_HIT and d["fields"]["days_to_exit"] == 2
    assert d["fields"]["exit_price"] == 93.0 and d["fields"]["ret"] == pytest.approx(93.0 / 96.0 - 1)


def test_the_same_path_stops_out_at_once_in_intrabar_mode(conn):
    ST.record_trigger(conn, _ev(stop_mode="intrabar"))
    d = ST.decide(_sig(conn), _bars([[96.5, 97.0, 91.0, 95.0]]))
    assert d["state"] == ST.SL_HIT and d["fields"]["exit_price"] == pytest.approx(93.12)


def test_the_take_profit_is_unchanged_by_the_stop_mode(conn):
    ST.record_trigger(conn, _ev())
    d = ST.decide(_sig(conn), _bars([[96.5, 99.7, 95.0, 99.0]]))
    assert d["state"] == ST.TP_FILLED and d["fields"]["exit_price"] == pytest.approx(99.5)


# ── v2 -> v3 migration ────────────────────────────────────────────────────
def _make_v2(path):
    """A schema-2 database: scanner_signals without the v3 columns, no scan_runs / stage1_candidates."""
    ddl = ST.SCHEMA.split("CREATE TABLE IF NOT EXISTS scan_runs")[0]
    v3_line = "stop_pct REAL, idiosyncratic_flag INTEGER, benchmark TEXT, market_drawdown REAL, universe_size INTEGER,"
    assert v3_line in ddl                                  # fails loudly if the schema text is reformatted
    ddl = ddl.replace(v3_line, "")
    raw = sqlite3.connect(path)
    raw.executescript(ddl)
    raw.execute("PRAGMA user_version = 2")
    raw.execute("INSERT INTO scanner_signals (isin, trigger_date, ticker, venue, k, h_max, triggered_utc, "
                "peak_price, entry_price, take_profit_price, stop_loss_price, expected_gain_pct, tp_gap, sl_pct, "
                "stop_mode, state, updated_utc) VALUES ('IE00B4L5Y983', '2026-02-02', 'EUNL.DE', 'XETRA', 3, 20, "
                "'2026-02-02T16:10:00+00:00', 100, 96, 99.5, 95.04, 3.65, 0.005, 0.01, 'intrabar', "
                "'PRE_CLOSE_TRIGGERED', '2026-02-02T16:10:00+00:00')")
    raw.commit()
    cols = [r[1] for r in raw.execute("PRAGMA table_info(scanner_signals)")]
    raw.close()
    return cols


def test_a_v2_database_gets_the_new_columns_and_keeps_its_rows(tmp_path):
    p = tmp_path / "v2.db"
    old_cols = _make_v2(p)
    assert "stop_pct" not in old_cols and "universe_size" not in old_cols       # the fixture really is v2
    c = ST.connect(p)
    assert c.execute("PRAGMA user_version").fetchone()[0] == ST.SCHEMA_VERSION == 3
    cols = [r[1] for r in c.execute("PRAGMA table_info(scanner_signals)")]
    assert set(ST.V3_COLUMNS) <= set(cols)
    row = ST.get_signal(c, "IE00B4L5Y983", "2026-02-02")
    assert row["stop_pct"] == row["sl_pct"] == 0.01 and row["stop_mode"] == "intrabar"      # backfilled, not 3 %
    assert row["idiosyncratic_flag"] is None and row["universe_size"] is None
    assert row["state"] == ST.TRIGGERED and row["stop_loss_price"] == 95.04
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"scan_runs", "stage1_candidates"} <= tables
    assert ST.record_trigger(c, _ev()) is True                                  # new rows use the new defaults
    assert ST.get_signal(c, "IE00B4L5Y983", "2026-03-02")["stop_pct"] == 0.03
    c.commit()
    c.close()


def test_the_v3_migration_is_idempotent(tmp_path):
    p = tmp_path / "v2.db"
    _make_v2(p)
    ST.connect(p).close()
    c = ST.connect(p)
    assert ST.migrate(c) == {"from": 3, "to": 3, "legacy_rows": None}
    assert c.execute("SELECT COUNT(*) FROM scanner_signals").fetchone()[0] == 1
    cols = [r[1] for r in c.execute("PRAGMA table_info(scanner_signals)")]
    assert len(cols) == len(set(cols))
    c.close()


def test_a_read_only_open_refuses_a_schema_older_than_the_code(tmp_path):
    from etf_scanner import query as Q
    p = tmp_path / "v2.db"
    _make_v2(p)
    conn, info = Q.open_ro(p)
    assert info["state"] == "schema_old"
    if conn is not None:
        conn.close()


# ── runner: universe file selection and build-universe ────────────────────
def test_load_listings_reads_the_universe_from_the_environment(tmp_path, monkeypatch):
    cat = pd.read_csv(U.DEFAULT_CATALOGUE).head(6)
    path = tmp_path / "mini.csv"
    cat.to_csv(path, index=False)
    monkeypatch.setenv(U.UNIVERSE_ENV, str(path))
    assert U.active_catalogue_path() == path
    ctx = RN.load_listings(validate_quotes=False)
    assert set(ctx["catalogue"]["ticker"]) == set(cat["ticker"])
    assert set(ctx["listings"]["ticker"]) <= set(cat["ticker"])


def test_an_explicit_path_beats_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv(U.UNIVERSE_ENV, str(tmp_path / "other.csv"))
    assert U.active_catalogue_path(str(U.DEFAULT_CATALOGUE)) == U.DEFAULT_CATALOGUE


def test_quote_validation_default_is_on_only_for_the_hand_catalogue(tmp_path):
    assert RN.quote_validation_default(U.DEFAULT_CATALOGUE) is True
    assert RN.quote_validation_default(tmp_path / "universe_1000.csv") is False


def test_build_universe_limit_needs_a_non_default_out(capsys):
    msgs = []
    a = RN._parser().parse_args(["build-universe", "--limit", "20"])
    assert RN.cmd_build_universe(a, log=msgs.append) == 2
    assert msgs and "--out" in msgs[0]


def test_build_universe_parses_its_options():
    a = RN._parser().parse_args(["build-universe", "--min-size", "900", "--max-size", "1100", "--refresh",
                                 "--min-turnover-eur", "10000"])
    assert (a.min_size, a.max_size, a.refresh, a.min_turnover_eur, a.limit) == (900, 1100, True, 10000.0, None)
    d = RN._parser().parse_args(["build-universe"])
    assert (d.min_size, d.max_size, d.min_turnover_eur) == (1000, 1200, PRM.MIN_MEDIAN_TURNOVER_EUR)


# ── loop: Stage 1 once per UTC day ────────────────────────────────────────
def test_the_loop_runs_stage1_once_per_day_outside_the_windows_and_retries_a_failure():
    times = iter(pd.to_datetime(["2026-03-02 06:00", "2026-03-02 07:00", "2026-03-02 16:10", "2026-03-02 21:30",
                                 "2026-03-03 06:00"], utc=True))
    calls, state = [], {"fail": True}

    def stage1(t):
        calls.append(("stage1", t.isoformat()))
        if state["fail"]:
            state["fail"] = False
            raise RuntimeError("429")

    RN.cmd_loop(lambda t: calls.append(("scan", t)), lambda t: None, None, clock=lambda: next(times),
                sleep=lambda s: None, max_iterations=5, log=lambda s: None, stage1=stage1)
    kinds = [c[0] for c in calls]
    # 06:00 fails and is retried at 07:00 (success); 16:10 scan (no stage 1 in a window); 21:30 already done today;
    # the next UTC day runs it again
    assert kinds == ["stage1", "stage1", "scan", "stage1"]
    assert calls[-1][1].startswith("2026-03-03")
