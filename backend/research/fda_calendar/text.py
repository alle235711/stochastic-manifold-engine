"""
research/fda_calendar/text.py — HTML/SGML document -> plain text -> keyword sentences (pure).
"""

from __future__ import annotations

import html
import re
from typing import Dict, List, Sequence

GOAL_KEYWORDS = ("pdufa", "target action date", "goal date", "action date")
OUTCOME_KEYWORDS = ("complete response", "approved", "approval")

_SCRIPT = re.compile(r"<(script|style)\b.*?</\1\s*>", re.I | re.S)
_BLOCK = re.compile(r"<\s*(br|/p|/div|/tr|/li|/h[1-6]|/td|p|div|tr|li|h[1-6])\b[^>]*>", re.I)
_TAG = re.compile(r"<[^>]+>", re.S)
_WS = re.compile(r"[ \t\r\f\v   ​]+")
_NL = re.compile(r"\n\s*\n+")
_TICKER = re.compile(
    r"\(\s*(?:NASDAQ|Nasdaq|NYSE American|NYSE MKT|NYSE|NYSEAMERICAN|AMEX|OTCQB|OTCQX|OTC)(?:\s*(?:Global|Capital|"
    r"Global Select)?\s*(?:Market)?)?\s*[:：]\s*([A-Z]{1,5}(?:\.[A-Z])?)\s*[,;)]"
)


def html_to_text(raw: bytes) -> str:
    s = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    s = _SCRIPT.sub(" ", s)
    s = _BLOCK.sub("\n", s)
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-").replace("‑", "-")
    s = _WS.sub(" ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = _NL.sub("\n\n", s)
    return s.strip()


# sentence split: a period/semicolon-free run is too coarse for long filings; split on ". " followed by a capital,
# on line breaks between paragraphs, but never inside common abbreviations or dates.
_ABBR = re.compile(r"\b(Inc|Corp|Co|Ltd|No|Nos|U\.S|e\.g|i\.e|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|vs|St|Dr|"
                   r"Mr|Ms|approx|Fig|al|L\.P|N\.V|S\.A|plc)\.$", re.I)


def sentences(text: str) -> List[Dict[str, int]]:
    """Return [{start, end}] spans. Paragraph breaks always split; '. X' splits unless an abbreviation precedes."""
    spans = []
    for pm in re.finditer(r"[^\n]+(?:\n(?!\n)[^\n]+)*", text):
        para_start = pm.start()
        para = pm.group(0)
        start = 0
        for m in re.finditer(r"[.!?]['\")]?\s+(?=[A-Z(\"'])", para):
            head = para[start : m.start() + 1]
            tail_word = re.search(r"\S+$", head)
            if tail_word and _ABBR.search(tail_word.group(0)):
                continue
            spans.append({"start": para_start + start, "end": para_start + m.end()})
            start = m.end()
        spans.append({"start": para_start + start, "end": para_start + len(para)})
    return spans


def keyword_sentences(text: str, keywords: Sequence[str], max_chars: int = 1500) -> List[Dict[str, object]]:
    """Sentences containing any keyword (case-insensitive), with the previous and next sentence as context."""
    low = text.lower()
    if not any(k in low for k in keywords):
        return []
    spans = sentences(text)
    out = []
    for i, sp in enumerate(spans):
        seg = low[sp["start"] : sp["end"]]
        if any(k in seg for k in keywords):
            s = text[sp["start"] : sp["end"]].strip()
            if len(s) > max_chars:  # tables flattened into one "sentence": keep a window around the first keyword
                k0 = min(seg.find(k) for k in keywords if k in seg)
                s = text[sp["start"] + max(0, k0 - 600) : sp["start"] + k0 + 900].strip()
            prev = text[spans[i - 1]["start"] : spans[i - 1]["end"]].strip()[-400:] if i > 0 else ""
            nxt = text[spans[i + 1]["start"] : spans[i + 1]["end"]].strip()[:400] if i + 1 < len(spans) else ""
            out.append({"i": i, "offset": sp["start"], "text": s, "prev": prev, "next": nxt})
    return out


def exchange_tickers(text: str) -> List[str]:
    """Tickers stated as '(Nasdaq: XXXX)' etc. in the document, in order of first appearance."""
    seen: List[str] = []
    for m in _TICKER.finditer(text[:200000]):
        t = m.group(1)
        if t not in seen:
            seen.append(t)
    return seen[:5]
