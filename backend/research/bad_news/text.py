"""
research/bad_news/text.py — complete EDGAR submission (.txt, SGML) -> cleaned text of the 8-K and EX-99 docs (pure).
"""

from __future__ import annotations

import html
import re
from typing import List, Tuple

from . import rules

_DOC = re.compile(r"<DOCUMENT>(.*?)</DOCUMENT>", re.S | re.I)
_TYPE = re.compile(r"<TYPE>([^\n<]+)", re.I)
_TEXT = re.compile(r"<TEXT>(.*?)</TEXT>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_BOILER = re.compile("|".join(f"(?:{p})" for p in rules.BOILERPLATE), re.I)


def documents(sgml: str) -> List[Tuple[str, str]]:
    """(TYPE, raw text) for every <DOCUMENT> of a complete submission."""
    out = []
    for m in _DOC.finditer(sgml):
        block = m.group(1)
        t = _TYPE.search(block)
        x = _TEXT.search(block)
        if t and x:
            out.append((t.group(1).strip().upper(), x.group(1)))
    return out


def wanted(doc_type: str) -> bool:
    return doc_type in rules.TEXT_DOC_TYPES or doc_type.startswith(rules.TEXT_DOC_TYPE_PREFIX)


def clean(raw: str) -> str:
    """Strip tags and entities, collapse whitespace, lower-case, truncate, delete boilerplate sentences."""
    x = _TAG.sub(" ", raw)
    x = html.unescape(x).replace("\xa0", " ")
    x = _WS.sub(" ", x).strip().lower()[: rules.TEXT_MAX_CHARS_PER_DOC]
    sentences = x.split(". ")
    return ". ".join(s for s in sentences if not _BOILER.search(s))


def submission_text(sgml: str) -> str:
    parts = [clean(raw) for typ, raw in documents(sgml) if wanted(typ)]
    return " \n ".join(p for p in parts if p)
