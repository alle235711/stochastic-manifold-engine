"""Headline filters of the study (design B.1): relevance, price-movement text, de-duplication.

Pre-registered and versioned: ``FILTERS_VERSION`` and ``filters_sha256()`` (hash of the regex
sources and the constants) go into the protocol at the freeze. A change is a new version.

1. relevance      keep the items with at most ``MAX_SYMBOLS`` symbols (more = market roundups).
                  The list of roundup CHANNELS to drop is built on development data in a later
                  registered trial: NOT applied here.
2. price movement drop the items whose text describes the stock move itself (the paper dropped
                  "stock-gain / stock-loss"). A frozen regular expression on the HEADLINE and, since
                  the scorer also reads it, on the SUMMARY. The residual leakage (movement told with
                  other words) is a declared limit (invariant I4).
3. de-duplication per (ticker, auction): normalised optimal-string-alignment similarity > 0.6
                  against an already kept headline -> dropped; the earliest is kept.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Iterable, List, Sequence, Tuple

FILTERS_VERSION = 1
MAX_SYMBOLS = 3
DEDUP_SIMILARITY = 0.6

_MOVE_VERBS = (r"jump(?:s|ed|ing)?|falls|falling|fell|surg(?:e|es|ed|ing)|plung(?:e|es|ed|ing)|"
               r"rall(?:y|ies|ied|ying)|slid(?:e|es|ing)|slid|soar(?:s|ed|ing)?|tumbl(?:e|es|ed|ing)|"
               r"gaps|gapped|gapping")
PRICE_MOVE_SOURCE = (
    r"\b(?:shares?|stocks?)\b[^.;:]{0,60}?\b(?:higher|lower|up|down)\b"   # "shares are trading higher"
    rf"|\b(?:{_MOVE_VERBS})\b"                                             # "jumps", "plunges", ...
    r"|\b52[- ]?week\b"
    r"|\bmovers?\b"
    r"|\btrading\s+halt(?:ed)?\b")
PRICE_MOVE_RE = re.compile(PRICE_MOVE_SOURCE, re.IGNORECASE)


def filters_sha256() -> str:
    spec = {"version": FILTERS_VERSION, "max_symbols": MAX_SYMBOLS, "dedup_similarity": DEDUP_SIMILARITY,
            "price_move_regex": PRICE_MOVE_SOURCE, "flags": "IGNORECASE"}
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


def passes_relevance(symbols: Sequence[str], max_symbols: int = MAX_SYMBOLS) -> bool:
    return 1 <= len(symbols) <= max_symbols


def describes_price_move(*texts: str) -> bool:
    return any(t and PRICE_MOVE_RE.search(t) for t in texts)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", text.lower())).strip()


def osa_distance(a: str, b: str) -> int:
    """Optimal string alignment distance (Levenshtein + adjacent transposition, each substring
    edited at most once)."""
    la, lb = len(a), len(b)
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[la][lb]


def osa_similarity(a: str, b: str) -> float:
    """``1 - osa(a, b) / max(len)`` on the normalised strings; 1.0 for two empty strings."""
    na, nb = _norm(a), _norm(b)
    m = max(len(na), len(nb))
    return 1.0 if m == 0 else 1.0 - osa_distance(na, nb) / m


def dedup_earliest(items: Iterable[Tuple[str, str, str]], threshold: float = DEDUP_SIMILARITY) -> List[str]:
    """``items`` = ``(sort_key, id, headline)`` of ONE (ticker, auction) group. Returns the ids kept,
    earliest first: an item is dropped when its similarity to a kept one is > ``threshold``."""
    kept: List[Tuple[str, str]] = []
    for _, ident, headline in sorted(items, key=lambda x: (x[0], x[1])):
        if all(osa_similarity(headline, h) <= threshold for _, h in kept):
            kept.append((ident, headline))
    return [i for i, _ in kept]
