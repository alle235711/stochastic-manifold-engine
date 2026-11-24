"""
research/fda_calendar/extract.py — deterministic extraction of FDA goal dates from sentences (pure).

`mentions(sentence, prev, accepted_day)` returns zero or more `Mention`s: one per goal date stated in the sentence.
Rules (rules.py §extraction):
  * keyword: PDUFA (followed within 60 chars by "date"), "target action date", "goal date", "action date"
    (the last two need an FDA context word in the sentence);
  * the date is the first date expression starting within KEYWORD_DATE_MAX_CHARS after the keyword, or a date that
    ends at most 30 chars before it ("the March 15, 2019 PDUFA date");
  * extension language + two dates after the keyword -> the later is the goal date, the earlier `old_date`;
  * dates older than accepted_day - 400 d or later than accepted_day + 3 y are discarded;
  * drug: nearest code name / registered name / INN-like word in the sentence (else the previous sentence);
  * application type: sNDA, sBLA, NDA, BLA, 505(b)(2), MAA (first in the sentence, else previous sentence).
"""

from __future__ import annotations

import calendar as _cal
import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import List, Optional, Tuple

from . import rules

_MONTHS = {m.lower(): i for i, m in enumerate(_cal.month_name) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(_cal.month_abbr) if m})
_MONTHS["sept"] = 9
_MON = r"(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|" \
       r"Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)\.?"
_ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4}

DATE_PATTERNS = [
    # Month D, YYYY  |  Month D YYYY  |  Month Dth, YYYY
    ("day_mdy", re.compile(_MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")),
    # D Month YYYY
    ("day_dmy", re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+" + _MON + r",?\s+(\d{4})\b")),
    # MM/DD/YYYY or MM/DD/YY
    ("day_num", re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b")),
    # Month D with no year (transcripts, slides): year inferred from the document date (note `year_inferred`)
    ("day_md", re.compile(_MON + r"\s+(\d{1,2})(?:\s?(?:st|nd|rd|th))?\b(?!\s*,?\s*\d{4})(?![\d/])")),
    # quarter: first quarter of 2020 | Q1 2020 | 1Q 2020 | 1Q20 | Q1 of 2020 | first calendar quarter of 2020
    ("quarter_words", re.compile(r"\b(first|second|third|fourth|1st|2nd|3rd|4th)\s+(?:calendar\s+)?quarter\s+"
                                 r"(?:of\s+)?(\d{4})\b", re.I)),
    ("quarter_q", re.compile(r"\b(?:Q([1-4])\s*(?:of\s+)?'?(\d{4}|\d{2})|([1-4])Q\s*'?(\d{4}|\d{2}))\b")),
    # half: first half of 2020 | 1H 2020 | H1 2020 | second half of 2020
    ("half_words", re.compile(r"\b(first|second)\s+half\s+(?:of\s+)?(\d{4})\b", re.I)),
    ("half_h", re.compile(r"\b(?:H([12])\s*'?(\d{4}|\d{2})|([12])H\s*'?(\d{4}|\d{2}))\b")),
    # Month YYYY (month precision) — must not be followed by a day (handled by ordering + overlap removal)
    ("month", re.compile(_MON + r",?\s+(\d{4})\b")),
]

_KW = re.compile(
    r"(PDUFA|Prescription Drug User Fee Act)(?:[^.;]{0,60}?)\bdates?\b|target action dates?|goal dates?|"
    r"action dates?|PDUFA\s*[:\-]\s*(?=[A-Z0-9])",
    re.I,
)
_ADJ_GAP = re.compile(r"^[\s(]*(?:(?:the|its|our|their|a|an|previously|announced|disclosed|assigned|scheduled|"
                      r"anticipated|expected|upcoming|original|originally|current|new|revised|extended|target|\(|\))"
                      r"[\s()]*){0,4}$", re.I)
_FDA_CTX = re.compile(r"\bFDA\b|PDUFA|\bs?NDAs?\b|\bs?BLAs?\b|Food and Drug Administration|505\(b\)\(2\)", re.I)
_EXT = re.compile(r"\bextend(?!ed[- ]release)|\bextension|three[- ]month|\bmajor amendment|\bdelay|\bpostpone|"
                  r"\bnew (?:PDUFA|target|goal|action) date|\brevised (?:PDUFA|target|goal|action) date", re.I)
_EXT_NOT = re.compile(r"exclusivity|patent|term|warrant|lease|credit|loan|maturity|runway|license", re.I)
_THIRD = re.compile(r"\b(?:developed|being developed|marketed|sponsored|submitted|filed|owned) by (?!us\b|the Company|"
                    r"our\b|we\b)|\bcompetitor|\bcompeting\b|\bcompete\b", re.I)
_APP = re.compile(r"\b(sNDA|sBLA|NDA|BLA|MAA|505\(b\)\(2\)|supplemental New Drug Application|supplemental Biologics "
                  r"License Application|New Drug Application|Biologics License Application)s?\b")
_APP_NORM = {
    "supplemental new drug application": "sNDA",
    "supplemental biologics license application": "sBLA",
    "new drug application": "NDA",
    "biologics license application": "BLA",
}
_CODE = re.compile(r"\b([A-Z][A-Za-z]{0,5}(?:-|\s)?\d{2,6}[A-Za-z]?(?:-\d{1,3})?)\b")
_CODE_BAD = re.compile(r"^(COVID|SARS|Form|Item|Rule|Section|Q[1-4]|H[12]|FY|CY|Phase|Part|Note|Table|PDUFA|Exhibit|"
                       r"No|Nos|Schedule|Annex|Fiscal|Year|Act|Day|Days|Week|Weeks|Month|Months|Hour|Level|Grade|"
                       r"Class|Type|Stage|Cohort|Study|Trial|Arm|Dose|Group|Page|Version|Unit|Units|Model|ISO|USD|"
                       r"US|Article|Title|Chapter|ASC|ASU|IFRS|GAAP|Series|Tier|Suite|Floor|Box|Route|Highway|"
                       r"Amendment|Region|Zone|Visit|Cycle|Patients|Patient|Subject|PD|CT|CR|MR)\b", re.I)
_BRAND = re.compile(r"\b([A-Z][A-Za-z0-9\-]{2,}(?:\s[A-Z][A-Za-z0-9\-]{2,})?)\s?(?:®|\(R\)|™|\(TM\)|™|®)")
_INN_STEMS = (
    "mab", "tinib", "rafenib", "ciclib", "parib", "lisib", "degib", "metinib", "zomib", "glutide", "previr", "asvir",
    "buvir", "tegravir", "navir", "vudine", "olol", "pril", "sartan", "conazole", "prazole", "cycline", "mycin",
    "floxacin", "oxacin", "leucel", "gene", "ersen", "irsen", "siran", "dronate", "setron", "lukast", "parin",
    "dipine", "cept", "lutamide", "platin", "taxel", "rubicin", "fungin", "azepam", "zolam", "tidine", "triptan",
    "gliptin", "gliflozin", "statin", "sertib", "kinra", "poetin", "grastim", "cogin", "plasmin", "vedotin",
    "dotin", "tecan", "stat", "tide", "nib", "vec", "parvovec", "orvec", "sudil", "pidem", "perone", "piprazole",
    "xetine", "pramine", "barbital", "caine", "fentanil", "orphan", "morphan", "trexate", "lumab", "zumab", "ximab",
    "umab", "kinase", "plase", "teplase", "ertide", "relix", "gestrel", "sterone", "olone", "onide", "metasone",
    "ifene", "fensine", "racetam", "glinide", "vaptan", "imod", "ozanimod", "tinostat", "lukin", "ermin", "terol",
)
_CAPS = re.compile(r"\b([A-Z][A-Z\-]{3,13})\b")
_CAPS_STOP = {
    "PDUFA", "SNDA", "SBLA", "NDAS", "BLAS", "CHMP", "NASDAQ", "NYSE", "AMEX", "REMS", "ODAC", "FDAAA", "FDASIA",
    "HHS", "CDER", "CBER", "THE", "AND", "FOR", "WITH", "FROM", "THAT", "THIS", "WILL", "DATE", "TARGET", "ACTION",
    "GOAL", "UPDATE", "UPDATES", "ANNOUNCES", "REPORTS", "PHASE", "FIRST", "SECOND", "THIRD", "FOURTH", "QUARTER",
    "YEAR", "FULL", "FINANCIAL", "RESULTS", "HIGHLIGHTS", "CORPORATE", "BUSINESS", "PRIORITY", "REVIEW", "STANDARD",
    "APPROVAL", "APPROVED", "COMPLETE", "RESPONSE", "LETTER", "NEW", "DRUG", "APPLICATION", "BIOLOGICS", "LICENSE",
    "INC", "CORP", "LTD", "PLC", "LLC", "USA", "COVID", "SARS", "NOTE", "ITEM", "FORM", "PART", "RISK", "FACTORS",
    "PIPELINE", "CLINICAL", "TRIAL", "STUDY", "DATA", "TOPLINE", "EXHIBIT", "PRESS", "RELEASE", "SEC", "GAAP",
    "EBITDA", "NOTES", "TABLE", "TOTAL", "NASDAQGS", "NASDAQGM", "NASDAQCM", "OTCQB", "OTCQX", "EMEA", "MHRA",
    "PMDA", "NMPA", "TGA", "IRB", "DSMB", "SPA", "BTD", "RMAT", "PRV", "ORPHAN", "FAST", "TRACK", "BREAKTHROUGH",
    "ACCELERATED", "MARKET", "MARKETS", "NEWS", "EVENTS", "KEY", "MILESTONES", "EXPECTED", "ANTICIPATED", "EPS",
}
_INN = re.compile(r"\b([a-z]{3,}(?:" + "|".join(sorted(_INN_STEMS, key=len, reverse=True)) + r"))\b")
_INN_STOP = {"database", "release", "increase", "decrease", "purchase", "statin", "estat", "gene", "orphan",
             "peptide", "nucleotide", "oligonucleotide", "tide", "stat", "polypeptide", "dipeptide", "kinase",
             "protein kinase", "antigene", "transgene", "homostat", "thermostat", "rheostat", "photostat"}


@dataclass
class Mention:
    goal_date: str  # ISO day for precision "day"; first day of the period otherwise
    precision: str  # day | month | quarter | half
    period_end: str  # last day of the period (== goal_date for "day")
    keyword: str
    date_text: str
    date_before_keyword: bool
    extension: bool
    old_date: Optional[str]
    drug: Optional[str]
    drug_kind: Optional[str]
    application: Optional[str]
    confidence: str
    notes: List[str] = field(default_factory=list)

    def as_dict(self):
        return asdict(self)


def _yr(s: str) -> int:
    y = int(s)
    return y + 2000 if y < 100 else y


def _infer_year(month: int, day: int, accepted: Optional[date]) -> date:
    if accepted is None:
        raise ValueError("no reference date")
    for y in (accepted.year, accepted.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if d >= accepted - timedelta(days=7):
            return d
    raise ValueError("no plausible year")


def _parse_dates(s: str, accepted: Optional[date] = None) -> List[Tuple[int, int, str, date, date, str]]:
    """All date expressions in s: (start, end, precision, first_day, last_day, text); overlaps removed."""
    found = []
    for name, rx in DATE_PATTERNS:
        for m in rx.finditer(s):
            try:
                if name == "day_mdy":
                    d = date(int(m.group(3)), _MONTHS[m.group(1).lower().rstrip(".")], int(m.group(2)))
                    found.append((m.start(), m.end(), "day", d, d, m.group(0)))
                elif name == "day_dmy":
                    d = date(int(m.group(3)), _MONTHS[m.group(2).lower().rstrip(".")], int(m.group(1)))
                    found.append((m.start(), m.end(), "day", d, d, m.group(0)))
                elif name == "day_md":
                    d = _infer_year(_MONTHS[m.group(1).lower().rstrip(".")], int(m.group(2)), accepted)
                    found.append((m.start(), m.end(), "day", d, d, m.group(0) + " [year inferred]"))
                elif name == "day_num":
                    d = date(_yr(m.group(3)), int(m.group(1)), int(m.group(2)))
                    found.append((m.start(), m.end(), "day", d, d, m.group(0)))
                elif name in ("quarter_words", "quarter_q"):
                    if name == "quarter_words":
                        q, y = _ORD[m.group(1).lower()], int(m.group(2))
                    else:
                        q = int(m.group(1) or m.group(3))
                        y = _yr(m.group(2) or m.group(4))
                    a = date(y, 3 * q - 2, 1)
                    b = date(y + (q == 4), (3 * q) % 12 + 1, 1) - timedelta(days=1)
                    found.append((m.start(), m.end(), "quarter", a, b, m.group(0)))
                elif name in ("half_words", "half_h"):
                    if name == "half_words":
                        h, y = (1 if m.group(1).lower() == "first" else 2), int(m.group(2))
                    else:
                        h = int(m.group(1) or m.group(3))
                        y = _yr(m.group(2) or m.group(4))
                    a = date(y, 1 if h == 1 else 7, 1)
                    b = date(y, 6, 30) if h == 1 else date(y, 12, 31)
                    found.append((m.start(), m.end(), "half", a, b, m.group(0)))
                elif name == "month":
                    mo = _MONTHS[m.group(1).lower().rstrip(".")]
                    y = int(m.group(2))
                    a = date(y, mo, 1)
                    b = date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)
                    found.append((m.start(), m.end(), "month", a, b, m.group(0)))
            except (ValueError, KeyError):
                continue
    rank = {"day": 0, "quarter": 1, "half": 1, "month": 2}
    found.sort(key=lambda t: (t[0], -(t[1] - t[0]), rank[t[2]]))
    out: List[Tuple[int, int, str, date, date, str]] = []
    for f in found:
        if any(not (f[1] <= g[0] or f[0] >= g[1]) for g in out):
            continue
        out.append(f)
    out.sort(key=lambda t: t[0])
    return out


def _drug(s: str, pos: int) -> Tuple[Optional[str], Optional[str]]:
    cands = []
    for m in _BRAND.finditer(s):
        cands.append((abs(m.start() - pos), "brand", m.group(1).split()[-1]))
    for m in _CODE.finditer(s):
        tok = m.group(1)
        if _CODE_BAD.match(tok) or re.fullmatch(r"[A-Za-z]+\s?(19|20)\d\d", tok):
            continue
        digits = sum(c.isdigit() for c in tok)
        letters = sum(c.isalpha() for c in tok)
        if digits < 2 or letters < 1 or not tok[0].isupper():
            continue
        if " " in tok and (letters < 2 or digits < 3):
            continue
        cands.append((abs(m.start() - pos), "code", tok))
    for m in _INN.finditer(s):
        w = m.group(1)
        if w in _INN_STOP or len(w) < 7:
            continue
        cands.append((abs(m.start() - pos), "inn", w))
    letters = [c for c in s if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) < 0.5:
        for m in _CAPS.finditer(s):
            w = m.group(1).strip("-")
            if w in _CAPS_STOP or len(w) < 4:
                continue
            cands.append((abs(m.start() - pos) + 40, "caps", w))  # weaker than a code/brand/INN at equal distance
    if not cands:
        return None, None
    cands.sort(key=lambda t: (t[0], {"brand": 0, "code": 1, "inn": 2, "caps": 3}[t[1]]))
    return cands[0][2], cands[0][1]


def drug_key(drug: Optional[str]) -> Optional[str]:
    if not drug:
        return None
    return re.sub(r"[^a-z0-9]", "", drug.lower()) or None


def _app(s: str) -> Optional[str]:
    m = _APP.search(s)
    if not m:
        return None
    t = m.group(1)
    return _APP_NORM.get(t.lower(), t)


def mentions(sentence: str, prev: str, accepted: date) -> List[Mention]:
    s = sentence
    kws = list(_KW.finditer(s))
    if not kws:
        return []
    if not _FDA_CTX.search(s) and not _FDA_CTX.search(prev or ""):
        return []
    low = s.lower()
    if re.search(r"reauthoriz|user fee (?:goal|program|amendments)|pdufa (?:v|vi|vii|iv)\b", low) and not re.search(
        r"pdufa (?:target |goal )?(?:action )?date (?:of|is|for|set)", low
    ):
        return []
    dates = _parse_dates(s, accepted)
    if not dates:
        return []
    third = bool(_THIRD.search(s))
    lo, hi = accepted - timedelta(days=400), accepted + timedelta(days=3 * 366)
    used = set()
    out: List[Mention] = []
    for k in kws:
        kw_text = k.group(0)
        kw_kind = "pdufa" if kw_text.lower().startswith(("pdufa", "prescription")) else kw_text.lower().split()[0]
        if kw_kind in ("goal", "action") and not _FDA_CTX.search(s):
            continue
        after = [d for d in dates if d[0] >= k.start() and d[0] - k.end() <= rules.KEYWORD_DATE_MAX_CHARS]
        # a date before the keyword counts only when adjacent ("the March 15, 2019 PDUFA date")
        before = [d for d in dates if d[1] <= k.start() and _ADJ_GAP.match(s[d[1] : k.start()])]
        adj = before[-1] if before else None
        # extension language counts only within 150 chars of the keyword and not about exclusivity, patents, loans
        ext = any(abs(e.start() - k.start()) <= 150 and not _EXT_NOT.search(s[max(0, e.start() - 40): e.end() + 40])
                  for e in _EXT.finditer(s))
        pick = None
        old = None
        before_kw = False
        if after:
            if ext and len(after) >= 2 and 0 < (after[1][3] - after[0][3]).days <= 120:
                pick, old = after[1], after[0]
            elif ext and adj is not None and 0 < (after[0][3] - adj[3]).days <= 120:
                pick, old = after[0], adj
            elif adj is not None and after[0][0] - k.end() > 25:
                pick, before_kw = adj, True
            else:
                pick = after[0]
        elif adj is not None:
            pick, before_kw = adj, True
        if pick is None:
            continue
        if not (lo <= pick[3] <= hi):
            continue
        key = (pick[0], pick[1])
        if key in used:
            continue
        used.add(key)
        drug, kind = _drug(s, k.start())
        if drug is None and prev:
            drug, kind = _drug(prev, len(prev))
        app = _app(s) or (_app(prev) if prev else None)
        conf = "high"
        notes: List[str] = []
        if kw_kind in ("goal", "action"):
            conf = "medium"
            notes.append(f"keyword:{kw_kind}")
        if before_kw:
            conf = "medium" if conf == "high" else "low"
            notes.append("date_before_keyword")
        if drug is None:
            conf = {"high": "medium", "medium": "low"}.get(conf, conf)
            notes.append("no_drug")
        if pick[2] != "day":
            notes.append(f"precision:{pick[2]}")
        if third:
            notes.append("third_party")
            conf = "low"
        if pick[5].endswith("[year inferred]"):
            notes.append("year_inferred")
            conf = "medium" if conf == "high" else "low"
        out.append(
            Mention(
                goal_date=pick[3].isoformat(),
                precision=pick[2],
                period_end=pick[4].isoformat(),
                keyword=kw_text[:60],
                date_text=pick[5],
                date_before_keyword=before_kw,
                extension=ext,
                old_date=old[3].isoformat() if old and old[2] == "day" else None,
                drug=drug,
                drug_kind=kind,
                application=app,
                confidence=conf,
                notes=notes,
            )
        )
    return out
