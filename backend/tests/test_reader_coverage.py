"""reader.history.coverage: per ticker x month Benzinga counts and the Z1-Z3 flags."""
# flake8: noqa: E501
from reader.archiver.alpaca_news import parse_alpaca_item
from reader.archiver.store import NewsStore
from reader.config import CoverageConfig
from reader.history import coverage as C
from reader_helpers import rest_item

CFG = CoverageConfig()      # sparse_below 5, break_ratio 0.25, break_min_median 8, <= 3 symbols, benzinga


def put(store, i, created, symbols, source="benzinga"):
    item = rest_item(i, symbols=symbols, created=created)
    item["source"] = source
    store.insert_news(parse_alpaca_item(item, receive_ts="2026-11-09T00:00:00.000000Z", origin="historical_rest"))


def world(tmp_path):
    s = NewsStore(tmp_path / "n.db")
    n = 0

    def many(sym, month_day, count, extra=()):
        nonlocal n
        for k in range(count):
            n += 1
            put(s, n, f"{month_day}T15:{k % 60:02d}:00Z", [sym, *extra])
    many("AAA", "2025-07-10", 12)      # July 12, Aug 12, Sep 2  -> Z3 in September (2 <= 0.25 * 12)
    many("AAA", "2025-08-10", 12)
    many("AAA", "2025-09-10", 2)
    many("BBB", "2025-07-10", 3)       # sparse in July (Z2); none in August (Z1); 20 in September
    many("BBB", "2025-09-10", 20)
    many("CCC", "2025-07-10", 6, extra=("X1", "X2", "X3"))      # 4 symbols: counted in n_all, not in n_relevant
    n += 1
    put(s, n, "2025-07-11T15:00:00Z", ["AAA"], source="reuters")     # another provider: ignored
    n += 1
    put(s, n, "2025-06-30T15:00:00Z", ["AAA"])                         # before the first month: ignored
    return s


def test_counts_use_only_benzinga_items_in_the_months_and_split_relevant(tmp_path):
    counts, per_month, scanned = C.count_items(world(tmp_path), CFG, "2025-07", "2025-09")
    assert counts[("AAA", "2025-07")] == [12, 12] and counts[("AAA", "2025-08")] == [12, 12]
    assert counts[("CCC", "2025-07")] == [6, 0]                  # roundups: counted, but not relevant (4 symbols)
    assert counts[("X1", "2025-07")] == [6, 0]
    assert ("BBB", "2025-08") not in counts
    assert per_month == {"2025-07": 12 + 3 + 6, "2025-08": 12, "2025-09": 22}
    assert scanned == 12 + 12 + 2 + 3 + 20 + 6      # Benzinga rows from 2025-07-01 on (Reuters and the Jun-30 item are out)


def test_flags_z1_z2_z3(tmp_path):
    out = C.coverage_table(world(tmp_path), CFG, "2025-07", "2025-09", tickers={"AAA": "large", "BBB": "small", "ZZZ": "mid"})
    by = {(r["ticker"], r["month"]): r for r in out["rows"]}
    assert (by[("AAA", "2025-09")]["Z3"], by[("AAA", "2025-07")]["Z3"]) == (1, 0)       # break only where it dropped
    assert by[("AAA", "2025-09")]["Z2"] == 1                                              # 2 items is also sparse
    assert by[("BBB", "2025-08")]["Z1"] == 1 and by[("BBB", "2025-08")]["n_all"] == 0
    assert by[("BBB", "2025-07")]["Z2"] == 1 and by[("BBB", "2025-07")]["Z1"] == 0
    assert all(by[("ZZZ", m)]["Z1"] == 1 for m in ("2025-07", "2025-08", "2025-09"))    # a universe name with no news at all
    assert by[("BBB", "2025-09")]["Z1"] == by[("BBB", "2025-09")]["Z2"] == 0
    assert len(out["rows"]) == 9 and {r["bucket"] for r in out["rows"]} == {"large", "small", "mid"}


def test_z3_needs_a_meaningful_baseline():
    # median of the other months is 4 < break_min_median (8): a drop is not flagged as a break
    f = C.flag_ticker({"2025-07": 4, "2025-08": 4, "2025-09": 0}, CFG)
    assert f["2025-09"]["Z3"] is False and f["2025-09"]["Z1"] is True
    f = C.flag_ticker({"2025-07": 40, "2025-08": 44, "2025-09": 9}, CFG)
    assert f["2025-09"]["Z3"] is True
    assert C.flag_ticker({"2025-07": 3}, CFG)["2025-07"]["Z3"] is False         # one month: nothing to compare


def test_without_a_universe_every_ticker_seen_is_listed_and_the_summary_is_consistent(tmp_path):
    out = C.coverage_table(world(tmp_path), CFG, "2025-07", "2025-09")
    s = out["summary"]
    assert s["universe_given"] is False and s["tickers"] == len({r["ticker"] for r in out["rows"]})
    assert s["by_month"]["2025-09"]["items_benzinga"] == 22 and s["by_month"]["2025-08"]["Z1"] >= 1
    assert "definition_note" in s and "B.5" in s["definition_note"]
    md = C.render_summary(s)
    assert "| 2025-07 |" in md and "Z1-Z3" in md


def test_summary_counts_news_outside_the_universe_and_marks_market_wide_breaks(tmp_path):
    out = C.coverage_table(world(tmp_path), CFG, "2025-07", "2025-09", tickers={"AAA": "large"})
    assert out["summary"]["tickers_with_news_outside_universe"] >= 4         # BBB, CCC, X1..X3
    assert out["summary"]["months_with_market_wide_break"] == []              # 21 / 12 / 22 are not a break


def test_months_between_and_csv(tmp_path):
    assert C.months_between("2025-11", "2026-02") == ["2025-11", "2025-12", "2026-01", "2026-02"]
    out = C.coverage_table(world(tmp_path), CFG, "2025-07", "2025-09", tickers={"AAA": "large"})
    p = tmp_path / "c.csv"
    C.write_csv(out["rows"], p)
    lines = p.read_text().splitlines()
    assert lines[0] == "ticker,bucket,month,n_all,n_relevant,Z1,Z2,Z3" and len(lines) == 4


def test_the_month_is_the_new_york_month():
    # 2025-08-01T02:00Z is still 31 July evening in New York
    import tempfile, pathlib   # noqa: E401
    with tempfile.TemporaryDirectory() as d:
        s = NewsStore(pathlib.Path(d) / "n.db")
        put(s, 1, "2025-08-01T02:00:00Z", ["AAA"])
        counts, _, _ = C.count_items(s, CFG, "2025-07", "2025-08")
        assert ("AAA", "2025-07") in counts and ("AAA", "2025-08") not in counts
