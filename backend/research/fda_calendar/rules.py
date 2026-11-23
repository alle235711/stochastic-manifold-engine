"""
research/fda_calendar/rules.py — THE pre-registration of stage D0 (FDA decision calendar from EDGAR; no prices).
================================================================================
Everything that decides what enters the calendar and how the calendar is validated is a constant here. The dict
`PREREG_D0` is written verbatim (with its sha256) as line 1 of `docs/research/fda_calendar/registry.jsonl` and pushed
BEFORE the validation is run. Any later change is an amendment (a new registry line), never an edit of a past line.

Pure module: no I/O, no network.

Source: docs/research/SCENARIOS_INFORMATION.md §5.D and §7.2 (draft), with the differences listed in
`DIFFERENCES_FROM_DRAFT`.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

STUDY = "fda_calendar"
PREREG_VERSION = "fda_calendar.d0.v1"

# ----------------------------------------------------------------------------------------------- windows (ET dates)
WINDOW_START = date(2016, 1, 1)  # first acceptance date of a source document
CUTOFF = date(2026, 8, 1)  # exclusive: no document accepted, no FDA row dated, on/after this day is read
TZ_EDGAR = "America/New_York"  # EDGAR acceptance clock (the JSON `acceptanceDateTime` is UTC, verified V0)

# ----------------------------------------------------------------------------------------------- harvest (EDGAR)
EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
# EDGAR full-text search phrases (exact phrase, case-insensitive on the EDGAR side)
EFTS_QUERIES = ('"PDUFA"', '"target action date"', '"goal date"')
# root forms searched (the hits include their exhibits, e.g. EX-99.1 of an 8-K); amendments are not searched
FORMS = ("8-K", "10-Q", "10-K", "S-1")
EFTS_SLICE = "quarter"  # one query per (phrase, form, calendar quarter), paginated by 100
# outcome harvest: 8-K documents of the calendar's registrants only
OUTCOME_QUERIES = ('"complete response letter"', '"approved"')
OUTCOME_FORMS = ("8-K",)
OUTCOME_WINDOW_DAYS = (-120, 45)  # outcome documents accepted in [T-120 d, T+45 d] of some event of the CIK

# ----------------------------------------------------------------------------------------------- extraction (rules)
# A "mention" = one (document, PDUFA-like date) pair found by the deterministic extractor `extract.py`:
#   * a sentence containing a goal-date keyword (PDUFA | target action date | goal date | action date) and an
#     FDA context word (FDA | PDUFA | NDA | BLA | sNDA | sBLA | Food and Drug Administration) within the sentence;
#   * a date expression inside the same sentence, AFTER the first keyword and within KEYWORD_DATE_MAX_CHARS of it;
#   * precision: "day" (Month D, YYYY | MM/DD/YYYY | D Month YYYY), "month" (Month YYYY), "quarter" (Q3 2019,
#     third quarter of 2019), "half" (first half of 2020), "year" (2020 alone is NOT accepted);
#   * a date earlier than the document's acceptance date - 400 days is discarded (historical background);
#   * extension language (extend|extension|extended|three-month|major amendment) in the sentence flags the mention.
KEYWORD_DATE_MAX_CHARS = 220
# Drug name: code names ([A-Z]{1,6}-?\d{2,6}[A-Z]?), names followed by (R)/(TM)/®/™, or INN-like words with a known
# stem, in the same sentence, nearest to the keyword; application type from NDA/BLA/sNDA/sBLA/505(b)(2)/MAA tokens.
# Ticker at the time: "(Nasdaq: XXXX)" / "(NYSE: XXX)" / "(NYSE American: XXX)" in the document text, else the
# ticker shown by EDGAR full-text search for that filing (flagged `ticker_source`).

# ----------------------------------------------------------------------------------------------- calendar (events)
# Event = (CIK, application cycle). Built point-in-time from mentions with precision "day":
#   * mentions of the same CIK whose dates are within SAME_DATE_TOL_DAYS are the same announced date;
#   * a date first revealed by a mention flagged `extension`, or by a document that also mentions an earlier
#     announced date of the same CIK with the same drug key, supersedes that earlier date (rinvio) when it is later by
#     EXTENSION_MIN_DAYS..EXTENSION_MAX_DAYS; the earlier date's event gets `superseded_at` = the instant;
#   * information instant of an announced date = the earliest EDGAR acceptance instant among the documents that
#     reveal it (UTC and ET stored);
#   * month/quarter/half-precision mentions are kept in a side table (`imprecise`), never used as T.
SAME_DATE_TOL_DAYS = 0
EXTENSION_MIN_DAYS = 28
EXTENSION_MAX_DAYS = 100

# ----------------------------------------------------------------------------------------------- validation (D0)
SEED = 20261123
V0_N_FILINGS = 30  # acceptance instants: JSON (UTC) vs the filing's SGML header (ET), must agree to the second
V1_N_EVENTS = 100  # second-reader sample of calendar events (exact-day T), uniform without replacement
V1_MIN_PRECISION = 0.95  # adjudicated share of sampled events whose T is the goal date stated in the source text
V1_USER_CHECK_N = 20  # subset prepared for the user's own check (cannot be done tonight: pending)
# V2 recall against Drugs@FDA (FDA data files, rows dated >= CUTOFF dropped in the parser):
#   denominator = original NDA/BLA approvals (SubmissionType ORIG, status AP, ApplType NDA|BLA) with action date in
#   [RECALL_FROM, CUTOFF) whose sponsor name matches, after `fda.normalize_name`, exactly one registrant of the XBRL
#   frames dei:EntityPublicFloat CY<approval year - 1>Q1I..Q4I (latest value per CIK) with public float
#   < SMALL_FLOAT_MAX_USD;
#   hit = the calendar holds an event of that CIK whose information instant precedes the approval day and whose T
#   satisfies approval in [T - RECALL_EARLY_DAYS, T + RECALL_LATE_DAYS].
RECALL_FROM = date(2017, 1, 1)
SMALL_FLOAT_MAX_USD = 5_000_000_000
RECALL_EARLY_DAYS = 90
RECALL_LATE_DAYS = 7
V2_MIN_RECALL = 0.70
# V3 external date accuracy: among V2 hits, share with approval in [T - 30 d, T + 3 d] (T = nearest qualifying date)
V3_EARLY_DAYS = 30
V3_LATE_DAYS = 3
V3_MIN_ACCURACY = 0.80
# V4 size of the D1 confirmation window: exact-day events with T in [2021-01-01, CUTOFF) whose information instant
# is >= COUNT_LEAD_DAYS calendar days before T (about 20 sessions), counted BEFORE any price is read.
COUNT_FROM = date(2021, 1, 1)
COUNT_LEAD_DAYS = 30
V4_MIN_EVENTS = 300

GATE_D0 = (
    "D0 passes iff V0 = 30/30 AND V1 adjudicated precision >= 0.95 AND V2 recall >= 0.70 AND V3 accuracy >= 0.80 "
    "AND V4 count >= 300. If it fails, stop: no prices are read and D1 is not run."
)

DIFFERENCES_FROM_DRAFT = (
    "draft §7.2: full-text search for PDUFA in 8-K/EX-99.1 2016-01..2026-07 with LLM extraction; here: three phrases "
    "(PDUFA, target action date, goal date) in 8-K (+exhibits), 10-Q, 10-K, S-1, deterministic regular expressions "
    "(no LLM in the extraction; an LLM is only the second reader of V1)",
    "draft: user check on 20 events; the user is absent tonight: the 20 are prepared and the check is pending",
    "draft: recall >= 70% 'of small companies' via openFDA; here the Drugs@FDA data files (same content) and 'small' "
    "= public float < 5 bn USD from the XBRL frames (a 10-K cover fact, no price series read)",
    "added: V0 (acceptance instant), V3 (date accuracy against FDA action dates), V4 counts T with a >= 30-day lead",
    "foreign private issuers (6-K / 20-F) are not searched: the calendar and the recall denominator are both "
    "restricted to 10-K/10-Q/8-K filers",
)


def prereg_d0() -> Dict[str, Any]:
    """The D0 pre-registration as a JSON-able dict (registry config). `frozen` marks it as a pre-registration."""
    return {
        "frozen": True,
        "prereg_version": PREREG_VERSION,
        "stage": "D0",
        "no_prices": True,
        "window": {"from": WINDOW_START.isoformat(), "cutoff_exclusive": CUTOFF.isoformat(), "tz": TZ_EDGAR},
        "harvest": {
            "efts_url": EFTS_URL,
            "queries": list(EFTS_QUERIES),
            "forms": list(FORMS),
            "slice": EFTS_SLICE,
            "outcome_queries": list(OUTCOME_QUERIES),
            "outcome_forms": list(OUTCOME_FORMS),
            "outcome_window_days": list(OUTCOME_WINDOW_DAYS),
        },
        "extraction": {
            "method": "deterministic regular expressions (research/fda_calendar/extract.py), code hash frozen "
            "in the registry before validation",
            "keyword_date_max_chars": KEYWORD_DATE_MAX_CHARS,
            "precisions": ["day", "month", "quarter", "half"],
            "historical_discard_days": 400,
        },
        "calendar": {
            "same_date_tol_days": SAME_DATE_TOL_DAYS,
            "extension_days": [EXTENSION_MIN_DAYS, EXTENSION_MAX_DAYS],
            "information_instant": "earliest EDGAR acceptance instant of a document revealing the date",
        },
        "validation": {
            "seed": SEED,
            "V0": {"n_filings": V0_N_FILINGS, "pass": "30/30 equal to the second"},
            "V1": {
                "n_events": V1_N_EVENTS,
                "second_reader": "Claude Sonnet subagent, prompt pinned by sha256, reads only the stored source "
                "excerpts (not the extraction); disagreements adjudicated by the main session on the source "
                "document with a written reason; raw agreement also reported",
                "min_precision": V1_MIN_PRECISION,
                "user_check_n": V1_USER_CHECK_N,
            },
            "V2": {
                "source": "Drugs@FDA data files (fda.gov/media/89850/download), rows dated >= cutoff dropped in the "
                "parser",
                "denominator": "ORIG NDA/BLA approvals in [2017-01-01, cutoff) whose sponsor matches exactly one "
                "XBRL-frame registrant with public float < 5e9 USD (frames CY<year-1>Q1I..Q4I, latest per CIK)",
                "hit_window_days": [-RECALL_EARLY_DAYS, RECALL_LATE_DAYS],
                "min_recall": V2_MIN_RECALL,
            },
            "V3": {"window_days": [-V3_EARLY_DAYS, V3_LATE_DAYS], "min_accuracy": V3_MIN_ACCURACY},
            "V4": {"from": COUNT_FROM.isoformat(), "lead_days": COUNT_LEAD_DAYS, "min_events": V4_MIN_EVENTS},
            "report_always": ["coverage by year (T year, instant year)", "recall by approval year",
                              "typical errors (V1 disagreements, V2 misses inspected)", "Wilson 95% intervals"],
        },
        "gate": GATE_D0,
        "differences_from_draft": list(DIFFERENCES_FROM_DRAFT),
    }
