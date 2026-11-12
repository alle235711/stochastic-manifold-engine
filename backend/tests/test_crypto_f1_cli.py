# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""F1 CLI end to end on a synthetic archive: stages, outputs, registry, holdout never requested, unknown vs known fees."""

import json
from datetime import date

import pandas as pd

import crypto_f1_helpers as W
from crypto.f1 import __main__ as cli
from crypto.fees import FeeBook
from crypto_helpers import FakeBulk
from research import registry as reg

TODAY = date(2026, 11, 8)


def _fees(spot_taker=None):
    return FeeBook(
        {
            "binance": {
                "usdm": {"maker": 0.0002, "taker": 0.0005, "symbol_overrides": {}},
                "spot": {"maker": None, "taker": spot_taker, "symbol_overrides": {}},
            }
        }
    )


def _world():
    files, _ = W.make_world(("AAAUSDT", "BBBUSDT"), days=200, spot=("AAAUSDT",), extreme_every=30)
    # a symbol that only exists in the holdout, and one with far too little history
    files["data/futures/um/monthly/fundingRate/LATEUSDT/LATEUSDT-fundingRate-2026-09.zip"] = __import__(
        "crypto_helpers"
    ).funding_zip([(1788220800000, 8, 1e-4)])
    return files


ARGS = [
    "--min-history",
    "40",
    "--bootstrap",
    "100",
    "--workers",
    "1",
    "--borrow-rates",
    "0",
    "0.3",
    "--horizons",
    "8",
    "24",
]


def test_all_stages_write_the_outputs_log_every_run_and_never_touch_the_holdout(tmp_path):
    fake = FakeBulk(_world())
    out, regp = tmp_path / "f1", tmp_path / "r.jsonl"
    rc = cli.main(["all", *ARGS, "--out", str(out)], client=fake, fees=_fees(), registry_path=regp, today=TODAY)
    assert rc == 0
    for f in (
        "f1_events.csv",
        "f1_store.npz",
        "f1_symbols.csv",
        "meta.json",
        "report.md",
        "summary_report.json",
        "portfolio_report.md",
        "portfolio_nav.csv",
        "portfolio_summary.json",
    ):
        assert (out / f).exists(), f
    assert not [
        k for k in fake.fetched if any(f"-{y}-{m:02d}" in k for y, m in [(2026, 8), (2026, 9), (2026, 10), (2026, 11)])
    ]
    meta = json.loads((out / "meta.json").read_text())
    assert (
        meta["meta"]["holdout_start"] == "2026-08-01"
        and meta["meta"]["symbol_status_counts"]["no_allowed_funding_months"] == 1
    )
    assert meta["survivorship"]["n_ok"] == 3  # AAA, BBB and BTCUSDT (listed in the archive, so part of the sample)
    md = (out / "report.md").read_text()
    assert "EXPLORATORY" in md and "Survivorship" in md and "unknown — fees.json has null" in md
    pmd = (out / "portfolio_report.md").read_text()
    assert (
        "perp_net_p1_H24_K10" in pmd and "dn_gross_p1_H24_K10_b30" in pmd and "dn_net" not in pmd
    )  # spot fee unknown: no DN net row
    trials = reg.read_trials(regp)
    studies = [t["study"] for t in trials]
    assert studies[0] == cli.STUDY_BUILD and studies[1] == cli.STUDY_REPORT
    assert studies.count(cli.STUDY_PORTFOLIO) == len(studies) - 2 > 8  # EVERY portfolio configuration is logged
    assert all(t["label"] == "exploratory" for t in trials) and reg.verify(regp) == len(trials)
    ev = pd.read_csv(out / "f1_events.csv")
    assert (ev["entry_ms"] > ev["calc_time"]).all() and set(ev["symbol"]) <= {"AAAUSDT", "BBBUSDT", "BTCUSDT"}
    nav = pd.read_csv(out / "portfolio_nav.csv", index_col=0)
    assert nav.shape[1] >= 8 and (nav.dropna() > 0).all().all()


def test_stages_can_run_separately_and_a_known_spot_fee_adds_the_net_delta_neutral_rows(tmp_path):
    fake = FakeBulk(_world())
    out, regp = tmp_path / "f1", tmp_path / "r.jsonl"
    cli.main(
        ["build", "--min-history", "40", "--workers", "1", "--out", str(out)],
        client=fake,
        fees=_fees(0.001),
        registry_path=regp,
        today=TODAY,
    )
    assert (out / "f1_events.csv").exists() and not (out / "report.md").exists()
    cli.main(["report", "--in", str(out), "--bootstrap", "80"], fees=_fees(0.001), registry_path=regp, today=TODAY)
    md = (out / "report.md").read_text()
    assert "DN net of both legs" in md and "Break-even spot taker fee" not in md
    cli.main(
        ["portfolio", "--in", str(out), "--horizons", "24", "--pcts", "5", "--borrow-rates", "0.2"],
        fees=_fees(0.001),
        registry_path=regp,
        today=TODAY,
    )
    summ = json.loads((out / "portfolio_summary.json").read_text())
    assert {"perp_gross_p5_H24_K10", "perp_net_p5_H24_K10", "dn_gross_p5_H24_K10_b20", "dn_net_p5_H24_K10_b20"} == set(
        summ
    )


def test_unknown_perp_fee_means_no_net_row_anywhere(tmp_path):
    fake = FakeBulk(_world())
    out, regp = tmp_path / "f1", tmp_path / "r.jsonl"
    nofee = FeeBook(
        {
            "binance": {
                "usdm": {"maker": None, "taker": None, "symbol_overrides": {}},
                "spot": {"maker": None, "taker": None, "symbol_overrides": {}},
            }
        }
    )
    cli.main(["all", *ARGS, "--out", str(out)], client=fake, fees=nofee, registry_path=regp, today=TODAY)
    assert "| perp_net_p" not in (out / "portfolio_report.md").read_text()  # table rows, not the reading guide
    summ = json.loads((out / "summary_report.json").read_text())
    assert all(c["legs"]["net"]["mean"] is None for c in summ["cells"].values() if c["legs"]["n"])


def test_no_spot_flag_skips_the_spot_download_and_the_dn_rows(tmp_path):
    fake = FakeBulk(_world())
    out = tmp_path / "f1"
    cli.main(
        ["all", *ARGS, "--no-spot", "--out", str(out)],
        client=fake,
        fees=_fees(),
        registry_path=tmp_path / "r.jsonl",
        today=TODAY,
    )
    assert not [k for k in fake.fetched if "data/spot" in k]
    assert "| dn_gross_p" not in (out / "portfolio_report.md").read_text()
