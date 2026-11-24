"""
research/bad_news/rules.py — THE pre-registration of the bad-news-rebound study (pure constants, no I/O).
================================================================================
Hypothesis (the user's, to be tested, not defended): a large, liquid company that crashes on news that does not touch
its earning power (personal scandal of an executive, image controversy, news later denied) rebounds in the following
days; a crash caused by a structural problem (earnings, debt, accounting fraud, regulation) continues.

This file is hashed (sha256) into line 1 of docs/research/bad_news/registry.jsonl and pushed BEFORE any price of the
study is read. Nothing here may change after that push; any change is an amendment logged in the registry before the
data it touches are read (amendments to the text rules are allowed only before validation V1 and before any
post-event return is computed).

Everything is causal: an event is seen at the close of its crash session t by a rule using closes up to t; the
classification uses only EDGAR documents accepted before the entry instant; the entry is an executable price
(the official open of t+1, a market-on-open order decided overnight), never the low of a session.
"""

from __future__ import annotations

from datetime import date

PREREG_VERSION = 1
STUDY = "bad_news_rebound"

# ----------------------------------------------------------------------------------------------- holdout and windows
CUTOFF = date(2026, 8, 1)  # nothing dated on/after this enters any table (also crypto.holdout, never caught)

EXPLORATION = {
    "signal_first": "2006-01-03",
    "signal_last": "2015-12-31",
    "price_request": ["2005-06-01", "2016-03-01"],  # [start, end) — same window as QC-D1 (SCENARIOS_PROBABILITY §4)
    "note": "already looked at by QC-D1 for UNCONDITIONAL crash reversals (current S&P 500 members, 5 sessions): the "
            "exploration is not virgin for the unconditional mean; the cause split has never been measured.",
}
CONFIRMATION_RESERVED = {
    "signal_first": "2016-01-04",
    "signal_last": "2026-07-24",  # last exit (h=5) must be <= 2026-07-31
    "status": "reserved, never read in this study; runs only with a survivorship-free price source (delisted "
              "included) and a frozen confirmation pre-registration written after the quick check",
}

# ----------------------------------------------------------------------------------------------- data
DATA = {
    "stocks": "quantdesk-data scenarios_probability_qc_d1_v1/panel.csv.gz (Yahoo daily bars, auto_adjust=False, 464 "
              "tickers = S&P 500 members of 2026-11-18 with Yahoo data; sha256 10d8c93b…). SURVIVORSHIP-BIASED and its "
              "ticker set reflects a list published after the cut-off (it carries only 'survived to today'): declared, "
              "quantified (step S), and the reason the study stops before any confirmation.",
    "adjustment": "adjusted O,H,L,C = raw * (Adj Close / Close) of the same row; raw Close*Volume for dollar volume",
    "benchmark_and_etfs": "Yahoo daily bars (yfinance, auto_adjust=False) of SPY and the nine Select Sector SPDRs "
                          "XLB XLE XLF XLI XLK XLP XLU XLV XLY, request window [2005-06-01, 2016-03-01); SPY = market "
                          "and buy-and-hold benchmark. Fallback if SPY is unavailable: equal-weight mean of the eligible "
                          "universe (declared in the result).",
    "issuer_id": "CIK from the constituents.csv of the same QC-D1 folder (column CIK); share classes with the same CIK "
                 "are one issuer",
    "sector": "GICS Sector of constituents.csv (2026 classification, declared)",
    "edgar": "data.sec.gov/submissions/CIK##########.json (+ the paginated older files) for forms, items and "
             "acceptanceDateTime (UTC); complete submission text www.sec.gov/Archives/edgar/data/<cik>/<adsh>/<adsh>.txt "
             "for the documents of 8-K / 8-K/A in an event's window. Generic User-Agent without personal data, <= 8 "
             "requests/s. Every filing accepted on/after the cut-off is dropped inside the parser loop and only counted.",
    "news_other_than_edgar": "none: no free source of company news with certain timestamps for 2006-2015 is used "
                             "(declared limitation; a crash whose cause reached the market only through media is "
                             "class NONE at the entry instant)",
}

# ----------------------------------------------------------------------------------------------- events (step E)
EVENTS = {
    "return": "r_{i,t} = adjC_t / adjC_{t-1} - 1",
    "eligible": {
        "raw_close_prev_min_usd": 5.0,
        "median_dollar_volume_60d_min_usd": 20e6,  # raw Close*Volume over t-60..t-1, >= 40 values
        "min_returns_in_250": 200,  # valid joint (stock, SPY) daily returns in t-250..t-1
        "needs": "valid adjusted close at t-1 and t and adjusted open at t+1",
    },
    "beta_sigma": "OLS of r_i on r_SPY over sessions t-250..t-1 (>= 200 joint obs); beta clipped to [0, 3]; sigma = "
                  "std (ddof=1) of the OLS residuals",
    "excess": "e_{i,t} = r_{i,t} - beta * r_SPY,t",
    "sector_excess": "s_{i,t} = r_{i,t} - mean of r_{j,t} over the OTHER eligible members j of the same GICS sector on "
                     "t (>= 5 of them; otherwise s_{i,t} := e_{i,t})",
    "crash": "e_{i,t} <= -max(0.05, 4*sigma) AND s_{i,t} <= -0.05",
    "decluster": "per issuer (CIK): after an event at t, no new event in sessions t+1..t+20",
    "dedup": "one event per (CIK, t): the share class with the larger 60-day median dollar volume",
    "seen_at": "close of t (16:00 America/New_York); an intraday rule could see it earlier: not measured (daily data)",
}
ETF_EVENTS = {
    "universe": ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"],
    "crash": "e_t <= -max(0.03, 4*sigma) with beta/sigma vs SPY as above; no sector condition; decluster 20 sessions",
    "class": "ETF (no issuer filing explains a sector move; report only, never decisive)",
}

# ----------------------------------------------------------------------------------------------- trades (step R)
TRADES = {
    "entry_primary": "adjusted OPEN of session t+1 (market-on-open order decided overnight; executable, never the low)",
    "exit_primary": "adjusted CLOSE of session t+5 (h = 5 sessions counting t+1 as the first)",
    "horizons_secondary": [1, 10, 20],
    "late_entry_secondary": {"entry": "OPEN of t+3", "exit": "CLOSE of t+7",
                             "information_until": "09:00 ET of session t+3 (classification recomputed with that window)"},
    "raw": "R_h = adjC_{t+h} / adjO_{t+1} - 1  (against cash)",
    "excess": "X_h = R_h - (SPY adjC_{t+h} / SPY adjO_{t+1} - 1)  (against buy-and-hold of the market; overlay)",
    "missing_exit": "if the exit close is missing, the last valid close before it is used and the event is flagged",
    "costs_round_trip_bp": {"base": 12, "stress": 30},
    "cost_note": "IBKR Pro tiered at ~1000 USD per position: ~3.5 bp commission per side + half spread; stress for the "
                 "wider spreads after a crash. Data cost (<= 20 EUR/month) enters the arithmetic (step A), not the "
                 "per-trade net.",
    "primary_statistic": "mean of X_5 minus 12 bp, per class",
}

# ----------------------------------------------------------------------------------------------- classifier (step C)
# Information window of event t: filings of the issuer's CIK with acceptanceDateTime in
# (16:00 ET of session t-1, 09:00 ET of session t+1]   (primary)
# (16:00 ET of session t-1, 09:00 ET of session t+3]   (late entry, secondary)
WINDOW = {"start": "16:00 America/New_York of session t-1 (exclusive)",
          "end_primary": "09:00 America/New_York of session t+1 (inclusive)",
          "end_late": "09:00 America/New_York of session t+3 (inclusive)"}

FORMS_8K = ("8-K", "8-K/A")
FORMS_PERIODIC = ("10-K", "10-K/A", "10-Q", "10-Q/A", "10-KT", "NT 10-K", "NT 10-Q", "NT 10-K/A", "NT 10-Q/A")
STRUCT_FORMS = FORMS_PERIODIC  # a periodic report or a late-filing notice in the window = financial information
STRUCT_ITEMS = ("1.02", "1.03", "2.02", "2.04", "2.05", "2.06", "3.01", "4.01", "4.02")
GOV_ITEMS = ("5.02",)
TEXT_DOC_TYPES = ("8-K", "8-K/A", "EX-99", "EX-99.1", "EX-99.2", "EX-99.3", "EX-99.01", "EX-99.02")
TEXT_DOC_TYPE_PREFIX = "EX-99"
TEXT_MAX_CHARS_PER_DOC = 20000
# sentences containing any of these are deleted before matching (safe-harbour boilerplate, cover pages)
BOILERPLATE = (
    r"forward[- ]looking", r"safe harbou?r", r"litigation reform act", r"risk factors", r"could cause actual",
    r"undue reliance", r"annual report on form 10-k", r"quarterly reports? on form 10-q", r"filings? with the",
    r"check the appropriate box", r"rule 14a-12", r"rule 14d-2", r"rule 13e-4", r"rule 425", r"emerging growth company",
)
STRUCT_TEXT = (
    # guidance / results below expectations
    r"\b(lower(s|ed|ing)?|reduc(e|es|ed|ing)|cut(s|ting)?|withdr(aw|aws|ew|awn|awing)|suspend(s|ed|ing)?)\b[^.]{0,60}"
    r"\b(guidance|outlook|forecast|expectations)\b",
    r"\b(guidance|outlook|forecast)\b[^.]{0,60}\b(lowered|reduced|below|cut|withdrawn|suspended)\b",
    r"\bpreliminary\b[^.]{0,40}\b(results|revenues?|earnings|sales)\b",
    r"\b(below|short of|lower than)\b[^.]{0,30}\b(expectations|consensus|guidance)\b",
    r"\b(net loss|loss per share|decline in (revenues?|sales|earnings)|(revenues?|sales|earnings) (declined|decreased|fell))\b",
    # accounting, debt, solvency
    r"\brestat(e|es|ed|ing|ement|ements)\b",
    r"\bimpairment\b",
    r"\bmaterial weakness\b",
    r"\bgoing concern\b",
    r"\bchapter (7|11)\b|\bbankruptcy\b",
    r"\bdefault\b[^.]{0,40}\b(notes|indenture|credit|loan|debt|facility|bonds?)\b",
    r"\bcovenants?\b",
    r"\bdividend\b[^.]{0,40}\b(cut|reduc\w*|suspen\w*|eliminat\w*)\b",
    r"\b(cut|reduc\w*|suspen\w*|eliminat\w*)\b[^.]{0,40}\bdividends?\b",
    r"\bdowngrad\w*\b[^.]{0,60}\b(rating|credit)\b",
    r"\b(moody'?s|standard (&|and) poor'?s|fitch)\b[^.]{0,80}\bdowngrad",
    # regulation, enforcement, product
    r"\bsubpoena",
    r"\bwells notice\b",
    r"\b(securities and exchange commission|department of justice|federal trade commission|attorney general|"
    r"food and drug administration|fda|doj|ftc|cfpb|european commission|regulators?)\b[^.]{0,80}"
    r"\b(investigat\w*|inquir\w*|enforcement|charges?|complaint|lawsuit|sued|warning letter|fines?|penalt\w*)\b",
    r"\bcomplete response letter\b|\bclinical hold\b|\brefuse to file\b",
    r"\b(did not|failed to|does not) (meet|achieve)\b[^.]{0,40}\bendpoints?\b",
    r"\brecall(s|ed|ing)?\b",
    # business: customers, M&A, operations
    r"\b(loss of|lost|terminat\w*|non-renewal of)\b[^.]{0,40}\b(customer|client|supply agreement|license agreement|"
    r"licensing agreement)\b",
    r"\b(definitive )?(merger|acquisition) agreement\b|\bagreed to acquire\b|\btender offer\b|\bbusiness combination\b",
    r"\b(strike|work stoppage|explosion|outage|cyber\w*|data (security|breach)|security breach)\b",
)
NONFUND_TEXT = (
    r"\bmisconduct\b",
    r"\binappropriate\b",
    r"\bcode of (business )?(conduct|ethics)\b",
    r"\b(personal|consensual|romantic|intimate) relationship\b",
    r"\bsexual\b",
    r"\bharass\w*\b",
    r"\bpersonal (conduct|behaviou?r|reasons)\b",
    r"\bleave of absence\b",
    r"\barrest\w*\b",
    r"\bden(y|ies|ied|ying)\b[^.]{0,80}\b(reports?|rumou?rs?|allegations?|articles?|speculation|claims?)\b",
    r"\b(reports?|rumou?rs?|allegations?|articles?|speculation|claims?)\b[^.]{0,80}"
    r"\b(false|untrue|unfounded|inaccurate|baseless|without merit|no basis|misleading)\b",
    r"\bshort[- ]sell(er|ers|ing)?\b[^.]{0,60}\breports?\b",
    r"\b(media|press|news) (reports?|coverage|articles?)\b",
    r"\b(boycott|backlash|controvers\w*)\b",
)
CLASSES = ("STRUCT", "NF", "GOV", "OTHER", "NONE")
CLASS_RULE = (
    "1 STRUCT if any filing in the window has a form in STRUCT_FORMS or an 8-K item in STRUCT_ITEMS, or the cleaned "
    "text of its 8-K/EX-99 documents matches any STRUCT_TEXT pattern; "
    "2 else NF (non-fundamental candidate: the user's 'scandal / image / denied news' class) if the text matches any "
    "NONFUND_TEXT pattern; 3 else GOV if any 8-K in the window has item 5.02 (officer/director departure with no stated "
    "cause); 4 else OTHER if any 8-K is in the window; 5 else NONE (no EDGAR document at the entry instant). "
    "Text = 8-K and EX-99* documents of the complete submission, tags stripped, whitespace collapsed, lower-cased, "
    "first 20000 chars per document, sentences (split on '. ') with a BOILERPLATE pattern deleted; regex flags: "
    "IGNORECASE."
)
LLM_POLICY = ("no LLM classifier: an LLM trained after 2015 knows how these crashes ended (look-ahead) and no key is "
              "used; an LLM (Claude Sonnet subagent, prompt fixed by sha256) is only the second reader of V1")

# ----------------------------------------------------------------------------------------------- validation (step V)
VALIDATION = {
    "V0_timestamps": "acceptanceDateTime (JSON, UTC) vs <ACCEPTANCE-DATETIME> of the SGML header (ET) on 10 random "
                     "window filings: 10/10 equal to the second after the ET->UTC conversion (FDA_CALENDAR V0 found 30/30)",
    "V1_sample": {"seed": 20261124, "NF": "all, at most 40", "GOV": 20, "OTHER": 20, "STRUCT_text_only": 10,
                  "STRUCT_items_or_forms": 10, "NONE": "not sampled (no document to read: class is mechanical)"},
    "V1_reader": "Claude Sonnet subagent; input per event = ticker, company, crash date and the same cleaned window "
                 "text the classifier sees (without the regex hits, the classifier label, any price or return); "
                 "output label in {STRUCTURAL, NON_FUNDAMENTAL, UNCLEAR} + one line; prompt sha256 logged; asked not to "
                 "use outside knowledge of what happened after the documents",
    "V1_gate": {"precision_STRUCT_min": 0.80, "precision_NF_min": 0.60, "NF_min_n_for_gate": 5,
                "definition": "precision = share of the sampled events of that classifier class labelled STRUCTURAL "
                              "(resp. NON_FUNDAMENTAL) by the reader; Wilson 90% intervals reported"},
    "V1_fail": "if the NF precision fails (or NF has < 5 events), every NF-based number is reported as DESCRIPTIVE "
               "with 'classificatore non validato', and no 'promising' verdict can rest on NF",
    "order": "V0 and V1 are computed and logged BEFORE any post-event return of any event is computed",
}

# ----------------------------------------------------------------------------------------------- quick check (step Q)
QUICK_CHECK = {
    "label": "exploratory",
    "classes_reported": list(CLASSES) + ["ALL", "NF+GOV", "ETF"],
    "per_cell": ["n", "mean", "median", "CI90 (week-cluster bootstrap)", "share > 0", "share of the total from the "
                 "5 best events", "per-year mean"],
    "bootstrap": {"cluster": "ISO week of the crash session t", "B": 4000, "seed": 20261124, "ci": 0.90},
    "contrasts": ["NF - STRUCT", "(NF+GOV) - STRUCT", "NONE - STRUCT", "OTHER - STRUCT"],
    "contrast_bootstrap": "the two classes are resampled jointly by week cluster",
    "primary_class": "NF if n(NF) >= 30, else NF+GOV if n(NF+GOV) >= 30, else 'insufficient' (rule on COUNTS, decided "
                     "before returns)",
    "promising_if": [
        "(a) mean net excess X_5 - 12 bp of the primary class > 0 with the lower 90% bound > 0",
        "(b) primary - STRUCT point estimate > 0",
        "(c) V1 passed for NF (else no verdict can rest on NF)",
        "(d) the arithmetic (step A) at the UPPER 90% bound of the primary class reaches ln(1.005) per session",
    ],
    "verdicts": {"promising": "(a)-(d) all true",
                 "effect_possible_objective_excluded": "(a)-(c) true, (d) false",
                 "not_promising": "otherwise",
                 "distinction_changes_result": "the 90% CI of 'primary - STRUCT' excludes 0"},
    "no_variants": "no threshold, window, class or horizon is changed after any number is seen; every extra cut is "
                   "labelled post hoc and cannot change a verdict",
}

# ----------------------------------------------------------------------------------------------- arithmetic (step A)
ARITHMETIC = {
    "target": "g_dagger = ln(1.005) = 0.004988 nat per session, net, against buy-and-hold (overlay)",
    "growth": "g(f) = nu * (f*e - 0.5*f^2*s^2) - d; nu = events of the class per session of the window; e, s = net "
              "mean and sd of X_5 per event; f = fraction of capital per event, f <= L / k with L the leverage cap "
              "(2 = margin, 5 = stock CFD) and k = mean number of open positions of the class (nu*5, at least 1); "
              "d = data cost per session = 20 EUR / (21 * K), K in {1000, 10000} EUR",
    "report": "g* at the point estimate and at the upper 90% bound of e; the gross per event needed for g* = g_dagger",
}

# ----------------------------------------------------------------------------------------------- survivorship (step S)
SURVIVORSHIP = {
    "measure": "point-in-time S&P 500 membership 2006-2015 from a free public list (rows >= cut-off dropped): share of "
               "member-days whose ticker is in the panel; missing companies by exit reason (acquired, distress/"
               "bankruptcy, demotion, other)",
    "pessimistic_bound": "for each class c with rate q_c events per covered member-day: expected missing events "
                         "m_c = q_c * missing member-days; bound on the class mean if those events had the 5th "
                         "percentile of the class's X_5: (n_c*mean_c + m_c*p05_c)/(n_c + m_c)",
    "stop_rule": "no confirmation is run unless a survivorship-free price source is used; without a key (<= 20 EUR "
                 "/month subscription) the study stops before the confirmation and writes which subscription is "
                 "needed",
}

# ----------------------------------------------------------------------------------------------- deflation
DEFLATION = ("if any cell is positive, report it after Bonferroni over this study's cells and over the trials logged "
             "in every docs/research/**/registry*.jsonl and docs/crypto/**/registry*.jsonl line at report time, and "
             "the DISCOVERY_FRONTIER penalty log K")

PREREG = {
    "version": PREREG_VERSION,
    "study": STUDY,
    "cutoff": CUTOFF.isoformat(),
    "exploration": EXPLORATION,
    "confirmation_reserved": CONFIRMATION_RESERVED,
    "data": DATA,
    "events": EVENTS,
    "etf_events": ETF_EVENTS,
    "trades": TRADES,
    "window": WINDOW,
    "struct_forms": list(STRUCT_FORMS),
    "struct_items": list(STRUCT_ITEMS),
    "gov_items": list(GOV_ITEMS),
    "boilerplate": list(BOILERPLATE),
    "struct_text": list(STRUCT_TEXT),
    "nonfund_text": list(NONFUND_TEXT),
    "class_rule": CLASS_RULE,
    "llm_policy": LLM_POLICY,
    "validation": VALIDATION,
    "quick_check": QUICK_CHECK,
    "arithmetic": ARITHMETIC,
    "survivorship": SURVIVORSHIP,
    "deflation": DEFLATION,
}
