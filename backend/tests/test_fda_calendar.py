"""Tests of research/fda_calendar (synthetic data only, no network)."""

from __future__ import annotations

import ast
import io
import json
import zipfile
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import pytest

from crypto.holdout import HoldoutViolation
from research.fda_calendar import build, calendar, cutoff, extract, fda, parse, rules, text, validate

PKG = Path(__file__).resolve().parents[1] / "research" / "fda_calendar"


# ----------------------------------------------------------------------------- cut-off (sentinel rows)
def test_cutoff_is_2026_08_01_or_earlier():
    assert cutoff.cutoff_date() <= date(2026, 8, 1)


def test_keep_drops_sentinel_and_counts():
    c = Counter()
    assert cutoff.keep("2026-07-31", c)
    assert not cutoff.keep("2026-08-01", c, "x")
    assert not cutoff.keep(None, c, "x")
    assert c == Counter({"x:after_cutoff": 1, "x:undated": 1})


def test_assert_clean_raises():
    cutoff.assert_clean(["2026-07-31", None])
    with pytest.raises(HoldoutViolation):
        cutoff.assert_clean(["2020-01-01", "2026-08-01"])
    with pytest.raises(HoldoutViolation):
        cutoff.assert_window("2026-07-01", "2026-08-01")


def _efts(rows):
    return json.dumps(
        {"hits": {"total": {"value": len(rows)}, "hits": [
            {"_id": f"{r[0]}:ex991.htm", "_source": {"ciks": ["0000000001"], "file_date": r[1], "form": "8-K",
                                                       "root_forms": ["8-K"], "file_type": "EX-99.1",
                                                       "display_names": ["ACME BIO INC  (ACME)  (CIK 0000000001)"]}}
            for r in rows]}}
    ).encode()


def test_parse_efts_sentinel_row_never_enters():
    c = Counter()
    rows, total = parse.parse_efts(_efts([("0000000001-26-000001", "2026-07-31"),
                                          ("0000000001-26-000002", "2026-08-01")]), c)
    assert [r["adsh"] for r in rows] == ["0000000001-26-000001"]
    assert rows[0]["efts_ticker"] == "ACME"
    assert c["efts_hit:after_cutoff"] == 1 and total == 2


def test_parse_submissions_sentinel():
    blob = {"cik": "1", "name": "ACME", "filings": {"recent": {
        "accessionNumber": ["a1", "a2", "a3"], "filingDate": ["2026-07-31", "2026-08-01", "2026-07-31"],
        "acceptanceDateTime": ["2026-07-31T20:00:00.000Z", "2026-08-01T10:00:00.000Z", "2026-08-01T02:00:00.000Z"],
        "form": ["8-K"] * 3, "primaryDocument": ["x"] * 3, "items": [""] * 3}, "files": []}}
    c = Counter()
    meta, filings, files = parse.parse_submissions(json.dumps(blob).encode(), c)
    assert [f["adsh"] for f in filings] == ["a1"]
    assert c["filing:after_cutoff"] == 1 and c["filing:accepted_after_cutoff"] == 1


def test_parse_frame_sentinel():
    blob = {"data": [{"cik": 1, "entityName": "A", "end": "2026-07-31", "val": 1, "accn": "0000000001-26-000001"},
                     {"cik": 2, "entityName": "B", "end": "2026-08-01", "val": 2, "accn": "0000000002-26-000001"}]}
    rows = parse.parse_frame(json.dumps(blob).encode())
    assert [r["cik"] for r in rows] == ["0000000001"]


def _drugsfda_zip(subs):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Applications.txt", "ApplNo\tApplType\tApplPublicNotes\tSponsorName\n000001\tNDA\t\tACME PHARMS INC\n")
        z.writestr("Products.txt", "ApplNo\tProductNo\tForm\tStrength\tReferenceDrug\tDrugName\tActiveIngredient\t"
                   "ReferenceStandard\n000001\t001\tTAB\t1MG\t0\tACMEX\tACMEXIN\t0\n")
        z.writestr("SubmissionClass_Lookup.txt", "SubmissionClassCodeID\tSubmissionClassCode\tSubmissionClassCodeDescription\n"
                   "7\tTYPE 1\tNew Molecular Entity\n")
        z.writestr("Submissions.txt", "ApplNo\tSubmissionClassCodeID\tSubmissionType\tSubmissionNo\tSubmissionStatus\t"
                   "SubmissionStatusDate\tSubmissionsPublicNotes\tReviewPriority\n" + "".join(
                       f"000001\t7\tORIG\t{i}\tAP\t{d} 00:00:00\t\tSTANDARD\n" for i, d in enumerate(subs)))
    return buf.getvalue()


def test_drugsfda_sentinel_row_dropped_in_parser():
    c = Counter()
    d = fda.parse_drugsfda(_drugsfda_zip(["2026-07-31", "2026-08-01", "2027-01-01"]), c)
    assert [a["action_date"] for a in d["approvals"]] == ["2026-07-31"]
    assert c["fda_submission:after_cutoff"] == 2
    assert d["approvals"][0]["drug_names"] == ["ACMEX"]


# ----------------------------------------------------------------------------- text and extraction
def test_html_to_text_and_tickers():
    raw = b"<html><body><p>ACME Bio, Inc. (Nasdaq: ACME) today announced&nbsp;that</p><p>the FDA set a PDUFA date of " \
          b"March 1, 2020.</p></body></html>"
    t = text.html_to_text(raw)
    assert "PDUFA date of March 1, 2020" in t
    assert text.exchange_tickers(t) == ["ACME"]
    s = text.keyword_sentences(t, text.GOAL_KEYWORDS)
    assert len(s) == 1 and "March 1, 2020" in s[0]["text"]


@pytest.mark.parametrize(
    "sentence, accepted, expect",
    [
        ("The FDA assigned a Prescription Drug User Fee Act (PDUFA) target action date of March 15, 2019 for the NDA "
         "for Rhopressa® (netarsudil).", date(2018, 6, 1), ("2019-03-15", "day", None, "Rhopressa", "NDA")),
        ("The FDA extended the PDUFA goal date for AR-13324 from February 28, 2018 to May 28, 2018 following a major "
         "amendment.", date(2018, 1, 10), ("2018-05-28", "day", "2018-02-28", "AR-13324", None)),
        ("We expect a decision ahead of the November 3, 2019 PDUFA date for SAGE-217.", date(2019, 8, 1),
         ("2019-11-03", "day", None, "SAGE-217", None)),
        ("The BLA was granted Priority Review with a PDUFA date in the first quarter of 2020.", date(2019, 9, 1),
         ("2020-01-01", "quarter", None, None, "BLA")),
        ("The FDA set a target action date of 12/23/2019 for the sNDA for zuranolone.", date(2019, 1, 7),
         ("2019-12-23", "day", None, "zuranolone", "sNDA")),
    ],
)
def test_mentions(sentence, accepted, expect):
    ms = extract.mentions(sentence, "", accepted)
    assert len(ms) == 1
    m = ms[0]
    assert (m.goal_date, m.precision, m.old_date, m.drug, m.application) == expect


def test_no_mention_for_law_and_old_dates():
    assert extract.mentions("Under PDUFA VI, the FDA has a goal of reviewing NDAs within ten months.", "",
                            date(2019, 1, 1)) == []
    # a goal date older than 400 days before the document is historical background
    assert extract.mentions("The PDUFA date of March 1, 2015 was met.", "", date(2019, 1, 1)) == []
    # COVID-19 is not a drug code
    m = extract.mentions("Due to COVID-19, the FDA missed the PDUFA date of 4/15/2020.", "", date(2020, 5, 1))
    assert m[0].drug is None


# ----------------------------------------------------------------------------- calendar (point in time)
def _m(cik, goal, inst, ext=False, old=None, drug="X-101", adsh="a"):
    return {"cik": cik, "goal_date": goal, "precision": "day", "instant_utc": inst, "extension": ext,
            "old_date": old, "drug": drug, "drug_key": extract.drug_key(drug), "application": "NDA",
            "confidence": "high", "adsh": adsh, "filename": "f", "form": "8-K", "sentence": "s"}


def test_extension_chain_and_point_in_time():
    ms = [
        _m("1", "2020-03-01", "2019-05-01T12:00:00+00:00", adsh="a1"),
        _m("1", "2020-03-01", "2019-08-01T12:00:00+00:00", adsh="a2"),
        _m("1", "2020-06-01", "2020-02-10T21:00:00+00:00", ext=True, old="2020-03-01", adsh="a3"),
        _m("1", "2021-01-15", "2020-07-01T12:00:00+00:00", drug="Y-202", adsh="a4"),  # new cycle (>100 d)
    ]
    ev = calendar.build_events(ms)
    assert len(ev) == 2
    e = [x for x in ev if x["T_first"] == "2020-03-01"][0]
    assert e["T"] == "2020-06-01" and e["n_extensions"] == 1 and e["n_sources"] == 3
    assert calendar.operative_date(e, "2019-04-01T00:00:00+00:00") is None
    assert calendar.operative_date(e, "2020-01-01T00:00:00+00:00") == "2020-03-01"
    assert calendar.operative_date(e, "2020-02-11T00:00:00+00:00") == "2020-06-01"
    assert calendar.lead_days(e) == (date(2020, 6, 1) - date(2020, 2, 10)).days


def test_no_supersession_without_extension_language():
    ms = [_m("1", "2020-03-01", "2019-05-01T12:00:00+00:00"),
          _m("1", "2020-05-01", "2019-06-01T12:00:00+00:00", drug="Z-9")]
    assert len(calendar.build_events(ms)) == 2


def test_build_mentions_requires_instant_and_uses_document_ticker():
    hits = [{"adsh": "0000000001-19-000001", "filename": "ex991.htm", "cik": "0000000001", "file_date": "2019-05-01",
             "root_form": "8-K", "efts_ticker": "OLD"}]
    docs = [{"adsh": "0000000001-19-000001", "filename": "ex991.htm", "tickers_in_text": ["ACME"],
             "sentences": [{"text": "The FDA set a PDUFA target action date of March 1, 2020 for ACM-101.",
                            "prev": "", "offset": 0}]}]
    ms, c = build.mentions_from(hits, docs, [])
    assert ms == [] and c["doc:no_acceptance_instant"] == 1
    filings = [{"adsh": "0000000001-19-000001", "acceptance_utc": "2019-05-01T20:05:00+00:00", "filing_date": "2019-05-01"}]
    ms, _ = build.mentions_from(hits, docs, filings)
    assert ms[0]["ticker_at_time"] == "ACME" and ms[0]["ticker_source"] == "document_text"
    assert ms[0]["instant_utc"] == "2019-05-01T20:05:00+00:00"


# ----------------------------------------------------------------------------- FDA matching and validation maths
def test_normalize_name_matches_fda_abbreviations():
    assert fda.normalize_name("AERIE PHARMS INC") == fda.normalize_name("AERIE PHARMACEUTICALS INC")
    assert fda.normalize_name("Heron Therapeutics, Inc. /DE/") == fda.normalize_name("HERON THERAP")
    assert fda.normalize_name("ACME LABS LLC") == fda.normalize_name("Acme Laboratories, Inc.")
    assert fda.normalize_name("ACME PHARMS") != fda.normalize_name("ACME BIOPHARMA")


def test_frames_drop_filings_from_cutoff_year():
    frames = {"CY2024Q2I": [{"cik": "1", "name": "A", "end": "2024-06-30", "val": 10, "accn": "0000000001-25-000001"}],
              "CY2025Q2I": [{"cik": "1", "name": "A", "end": "2025-06-30", "val": 20, "accn": "0000000001-26-000001"}]}
    best = fda.frames_for_year(frames, 2026)
    assert best["1"]["val"] == 10


def test_v0_timezones():
    # EST (winter) and EDT (summer) wall clock -> UTC
    r = validate.v0_compare([("2019-01-07T11:04:20+00:00", datetime(2019, 1, 7, 6, 4, 20)),
                             ("2019-07-08T20:30:00+00:00", datetime(2019, 7, 8, 16, 30, 0))])
    assert r["agree"] == 2


def test_wilson_and_recall():
    lo, hi = validate.wilson(95, 100)
    assert 0.88 < lo < 0.90 and 0.97 < hi < 0.99
    approvals = [{"appl_no": "1", "appl_type": "NDA", "sponsor": "ACME PHARMS INC", "submission_type": "ORIG",
                  "action_date": "2020-02-28", "drug_names": ["X"], "submission_class": "TYPE 1",
                  "review_priority": "STANDARD"},
                 {"appl_no": "2", "appl_type": "ANDA", "sponsor": "ACME PHARMS INC", "submission_type": "ORIG",
                  "action_date": "2020-02-28", "drug_names": ["X"], "submission_class": None, "review_priority": ""}]
    frames = {"CY2019Q2I": [{"cik": "0000000001", "name": "Acme Pharmaceuticals, Inc.", "end": "2019-06-30",
                             "val": 1e8, "accn": "0000000001-19-000001"}]}
    ev = calendar.build_events([_m("0000000001", "2020-03-01", "2019-05-01T12:00:00+00:00")])
    res = validate.v2_v3(approvals, frames, ev)
    assert res["V2"]["n"] == 1 and res["V2"]["hits"] == 1 and res["V3"]["accurate"] == 1
    assert res["rows"][0]["gap_days"] == -2


def test_v4_counts_lead():
    ev = calendar.build_events([_m("1", "2022-03-01", "2022-01-01T12:00:00+00:00"),
                                _m("2", "2022-03-01", "2022-02-15T12:00:00+00:00"),
                                _m("3", "2020-03-01", "2019-01-01T12:00:00+00:00")])
    assert validate.v4_count(ev)["n"] == 1


# ----------------------------------------------------------------------------- boundaries
def test_no_forbidden_imports_and_no_order_strings():
    for p in PKG.glob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.split(".")[0] in {"agent", "services", "execution"}, p
            if isinstance(node, ast.Import):
                for a in node.names:
                    assert a.name.split(".")[0] not in {"agent", "services", "execution", "ib_insync"}, p
        src = p.read_text(encoding="utf-8")
        assert ".post(" not in src and "placeOrder" not in src, p


def test_rules_prereg_is_json_and_frozen():
    cfg = rules.prereg_d0()
    json.dumps(cfg)
    assert cfg["frozen"] is True and cfg["no_prices"] is True


def test_exclusivity_extension_is_not_a_postponement():
    s = ("o FDA marketing approval received on PDUFA date, December 7, 2021 o FDA granted 5-year exclusivity extension:"
         " data exclusivity period expires December 7, 2029 o Entered into license agreement, March 31, 2022 o U.S.")
    ms = extract.mentions(s, "", date(2022, 3, 31))
    assert [(m.goal_date, m.old_date) for m in ms] == [("2021-12-07", None)]


def test_third_party_mentions_do_not_make_events():
    m = extract.mentions("TransCon PTH developed by Ascendis Pharma (PDUFA date of April 30, 2023, for adults)", "",
                         date(2023, 3, 31))[0]
    assert "third_party" in m.notes and m.confidence == "low"
    row = _m("1", "2023-04-30", "2023-03-31T20:00:00+00:00")
    row["notes"] = m.notes
    assert build.events_from([row]) == []


def test_yearless_date_inferred_forward():
    m = extract.mentions("We filed an NDA for DSUVIA and have a PDUFA date of October 12.", "", date(2017, 3, 7))[0]
    assert m.goal_date == "2017-10-12" and "year_inferred" in m.notes and m.drug == "DSUVIA"


# ----------------------------------------------------------------------------- outcome, survivorship, export
from research.fda_calendar import outcome, survival  # noqa: E402


def test_outcome_classification():
    assert outcome.classify_sentence("The FDA issued a Complete Response Letter for the NDA of X-101.") == "CRL"
    assert outcome.classify_sentence("The U.S. FDA has approved X-101 for adults with Y.") == "APPROVED"
    assert outcome.classify_sentence("If approved by the FDA, X-101 could launch in 2020.") is None
    assert outcome.classify_sentence("We expect FDA approval of X-101 in 2020.") is None


def test_pick_outcome_requires_drug_or_proximity_and_never_before_first_instant():
    ev = {"T": "2020-03-01", "first_instant_utc": "2019-06-01T12:00:00+00:00", "drugs_all": ["X-101"]}
    docs = [
        {"instant_utc": "2019-05-01T12:00:00+00:00", "adsh": "a0", "sentences": ["The FDA has approved X-101."]},
        {"instant_utc": "2020-01-01T12:00:00+00:00", "adsh": "a1", "sentences": ["The FDA has approved Z-9."]},
        {"instant_utc": "2020-02-27T21:00:00+00:00", "adsh": "a2", "sentences": ["The FDA has approved X-101."]},
    ]
    o = outcome.pick_outcome(ev, docs)
    assert o["outcome"] == "APPROVED" and o["outcome_adsh"] == "a2"


def test_survivorship_counts_only_later_deregistration():
    ev = calendar.build_events([_m("1", "2022-03-01", "2022-01-01T12:00:00+00:00"),
                                _m("2", "2022-03-01", "2022-01-01T12:00:00+00:00")])
    fil = [{"cik": "1", "form": "15-12B", "filing_date": "2023-05-01"},
           {"cik": "2", "form": "15-12G", "filing_date": "2021-05-01"}]  # before the event: not "later"
    d = survival.delisting_dates(fil)
    s = survival.survivorship(ev, d, "2021-01-01", "2026-08-01")
    assert s["events"] == 2 and s["events_of_companies_delisted_before_cutoff"] == 1


def test_export_refuses_existing_folder(tmp_path):
    from research.fda_calendar import export

    (tmp_path / "x").mkdir()
    with pytest.raises(FileExistsError):
        export.export(tmp_path / "x", {}, {})
