"""
research/bad_news/amend.py — amendment A3 to the text rules (decided on a dry look at the window TEXTS and the regex
hits only, before validation V1 and before any post-event return; logged in the registry freeze line).

rules.py stays byte-identical (its sha256 is in line 1); the classifier reads the effective pattern lists from here.
Changes, each a bug seen in the hits, not a tuning toward a result:
  A3.1 'restat…' no longer matches 'amended and restated' (bylaws, credit agreements, plans: a legal phrase, not a
       restatement of accounts), nor 'restated/restatement of the certificate/articles/bylaws/charter';
  A3.2 'covenant(s)' only with a financial context (financial/debt/leverage/loan/credit covenant, or covenant near
       waiver/breach/violation/non-compliance): employment agreements' 'restrictive covenants' are not debt news;
  A3.3 the 'guidance/outlook/forecast … below' pattern loses 'below' ('outlook: see the table below'); 'below
       expectations / consensus / guidance' stays covered by its own pattern.
"""

from __future__ import annotations

from . import rules

_RESTAT_OLD = r"\brestat(e|es|ed|ing|ement|ements)\b"
_RESTAT_NEW = (r"(?<!amended and )(?<!amended & )\brestat(e|es|ed|ing|ement|ements)\b"
               r"(?!\s+(of\s+(the\s+|its\s+)?)?(certificate|articles|by-?laws|charter|memorandum))")
_COV_OLD = r"\bcovenants?\b"
_COV_NEW = (r"\b(financial|debt|leverage|loan|credit|maintenance) covenants?\b|"
            r"\bcovenants?\b[^.]{0,40}\b(waiver|waive|breach\w*|violat\w*|non-?compliance|default)\b")
_OUT_OLD = r"\b(guidance|outlook|forecast)\b[^.]{0,60}\b(lowered|reduced|below|cut|withdrawn|suspended)\b"
_OUT_NEW = r"\b(guidance|outlook|forecast)\b[^.]{0,60}\b(lowered|reduced|cut|withdrawn|suspended)\b"

REPLACE = {_RESTAT_OLD: _RESTAT_NEW, _COV_OLD: _COV_NEW, _OUT_OLD: _OUT_NEW}
assert all(k in rules.STRUCT_TEXT for k in REPLACE), "A3 must replace existing patterns only"

STRUCT_TEXT = tuple(REPLACE.get(p, p) for p in rules.STRUCT_TEXT)
NONFUND_TEXT = tuple(rules.NONFUND_TEXT)
A3 = {"id": "A3", "replace": REPLACE, "why": __doc__.strip().split("\n", 3)[-1]}
