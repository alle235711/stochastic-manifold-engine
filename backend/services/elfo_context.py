"""
services.elfo_context — read-only context provider of the Elfo -> Advisor
bridge (ADR-06) and the grounding validator.
================================================================================
Deterministic retrieval on the structured state, no free SQL and no
function calling: the v2 archives are opened with SQLite mode=ro
(agent.readonly_v2) and a compact JSON context with provenance is assembled
from the PERSISTED records only (principle 3, invariant F2):
  * global: regime, gross multiplier, Elfo summary and fallback, global
    features of the cycle;
  * per ticker named in the question (deterministic extraction against the
    frozen universe, at most 3): the decision waterfall of books B and A
    (and C, A0, X, H when there is room), the Elfo stance, the features with
    labels and null reasons, the exit levels, the pulse events, the last 10
    decisions on book B, the ticker's review items;
  * without a ticker: the global context and the top 5 review items;
  * a glossary excerpt (frontend/src/lib/agentGlossary.json, the single
    source of the interface glossary) for the names in the context.
The context is capped at max_context_tokens (estimated as ceil(chars / 3))
by dropping whole entries (older decisions and events first, then the
optional books), never by editing a record; what was dropped is listed
under "truncated".

The Advisor never sees the anonymous ids and nothing flows back to the Elfo;
answers are not written to journal/entries.json. The audit log
(storage.advisor_audit, JSON lines) keeps metadata and hashes only (ADR-10).

Grounding: every number of the answer is compared with the numbers of the
context (equality after rounding to the decimals shown, or relative gap <=
0.5%; a percentage is also compared divided by 100; a price may match a log
level; Italian and English decimal separators); integers up to 31 without a
percent sign (counts of sessions or days), dates, times and identifiers such
as A001 or P3 are not checked. The final SSE event lists the unverified
numbers.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, \
    Tuple

from agent.readonly_v2 import (
    BOOKS_V2, DISCLAIMER, Paths, ReadOnlyV2,
)

GLOSSARY_PATH = Path(__file__).resolve().parents[2] / "frontend" / "src" \
    / "lib" / "agentGlossary.json"
CORE_BOOKS = ("B", "A")
EXTRA_BOOKS = ("C", "A0", "X", "H")
TICKER_RE = re.compile(r"(\$?)\b([A-Z]{1,5}(?:\.[A-Z])?)\b")


# ── tickers ──────────────────────────────────────────────────────────────
def extract_tickers(question: str, universe: Sequence[str],
                    max_n: int = 3) -> List[str]:
    """Upper-case tokens of the question that are universe tickers, in
    order of appearance, at most max_n. A one-letter ticker (C, T, V) counts
    only when written with a dollar sign ($C), since single capitals are
    also book names and words."""
    uni = set(universe)
    out: List[str] = []
    for dollar, tok in TICKER_RE.findall(question or ""):
        if tok not in uni or tok in out:
            continue
        if len(tok.replace(".", "")) == 1 and not dollar:
            continue
        out.append(tok)
        if len(out) >= max_n:
            break
    return out


# ── glossary ─────────────────────────────────────────────────────────────
def load_glossary(path: Path = GLOSSARY_PATH) -> Dict[str, Any]:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def cited_names(ctx: Dict[str, Any]) -> Set[str]:
    """Names the explanation can cite: the assets' features, stance, reason
    code and evidence, exit kinds, the waterfall steps that moved the
    weight, pulse event and review item types, the global features and
    regime."""
    out: Set[str] = set()
    g = ctx.get("global") or {}
    out |= set((g.get("features") or {}).keys())
    if g.get("regime"):
        out |= {g["regime"], "GROSS_MULTIPLIER"}
    for a in (ctx.get("assets") or {}).values():
        out |= set((a.get("features") or {}).keys())
        st = a.get("stance") or {}
        out |= {x for x in (st.get("stance"), st.get("reason_code")) if x}
        out |= set(st.get("evidence") or [])
        for w in (a.get("waterfall") or {}).values():
            out |= {x["step"] for x in w["steps"] if x["delta"] != 0}
        out |= {e["kind"] for e in (a.get("exits") or {}).values()
                if e.get("kind")}
        out |= {e["type"] for e in a.get("pulse_events") or []}
        out |= {i["type"] for i in a.get("review") or []}
    out |= {i["type"] for i in ctx.get("review_top") or []}
    return out


def glossary_excerpt(ctx: Dict[str, Any], glossary: Dict[str, Any]
                     ) -> Dict[str, Any]:
    """Label and definition of every cited name with a glossary entry."""
    entries = glossary.get("entries", glossary)
    return {k: {"label": entries[k].get("label"),
                "what": entries[k].get("what")}
            for k in sorted(cited_names(ctx) & set(entries))}


# ── context ──────────────────────────────────────────────────────────────
def estimate_tokens(obj: Any) -> int:
    return math.ceil(len(json.dumps(obj, ensure_ascii=False,
                                    sort_keys=True)) / 3)


def canonical_hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), default=str)
                          .encode()).hexdigest()


def asset_context(ro: ReadOnlyV2, as_of: str, ticker: str,
                  history: int = 10) -> Dict[str, Any]:
    doc = ro.features_doc(as_of) or {"features": {}}
    cyc = ro.cycles(as_of)
    stances = ((cyc.get("B") or {}).get("detail") or {}).get("stances") \
        or {}
    wf = {r["book"]: {k: r[k] for k in ("w_core", "w_final", "action",
                                        "steps")}
          for r in ro.waterfall(as_of, ticker=ticker)}
    exits = {r["book"]: {k: r[k] for k in ("kind", "level_s", "level_t",
                                           "state", "provenance")}
             for r in ro.exit_levels(as_of, ticker=ticker)}
    dec = [{k: r[k] for k in ("as_of", "stance", "reason_code", "evidence",
                              "w_a", "w_b", "w_final", "action", "binding")}
           for r in ro.decisions(ticker, "B", history)]
    pulse = [{k: e[k] for k in ("session", "bar_end", "type", "z", "z_star",
                                "magnitude", "price", "detail")}
             for e in ro.pulse_events(ticker=ticker, limit=20)]
    review = [{k: i[k] for k in ("id", "session", "type", "status",
                                 "priority", "reason", "terms")}
              for i in ro.review_items(ticker=ticker, limit=10)]
    return {"ticker": ticker, "features": doc["features"].get(ticker, {}),
            "stance": stances.get(ticker),
            "waterfall": {b: wf[b] for b in BOOKS_V2 if b in wf},
            "exits": {b: exits[b] for b in BOOKS_V2 if b in exits},
            "decisions_B": dec, "pulse_events": pulse, "review": review}


def build_context(question: str, cfg=None, paths: Optional[Paths] = None,
                  as_of: Optional[str] = None,
                  glossary: Optional[Dict[str, Any]] = None
                  ) -> Dict[str, Any]:
    """The compact, read-only, provenance-carrying context of a question."""
    with ReadOnlyV2(cfg, paths) as ro:
        cfg = ro.cfg
        adv = cfg.advisor
        as_of = as_of or ro.last_as_of()
        tickers = extract_tickers(question, cfg.symbols, adv.max_tickers)
        ctx: Dict[str, Any] = {"disclaimer": DISCLAIMER, "as_of": as_of,
                               "question_tickers": tickers,
                               "epoch": ro.epoch(), "truncated": []}
        if as_of is None:
            ctx["note"] = "nessun ciclo EOD v2 registrato"
            return ctx
        cyc = ro.cycles(as_of)
        b = (cyc.get("B") or {}).get("detail") or {}
        doc = ro.features_doc(as_of) or {}
        ctx["global"] = {"regime": (b.get("elfo_global") or {}).get(
            "regime"), "gross_multiplier": b.get("g_elfo"),
            "elfo_global": b.get("elfo_global"),
            "summary": b.get("elfo_summary"), "fallback": b.get("fallback"),
            "excluded": b.get("excluded"), "features": doc.get("global")}
        if tickers:
            ctx["assets"] = {t: asset_context(ro, as_of, t,
                                              adv.history_decisions)
                             for t in tickers}
        else:
            ctx["review_top"] = [
                {k: i[k] for k in ("id", "session", "type", "ticker",
                                   "status", "priority", "reason")}
                for i in ro.review_items(limit=10_000)
                if i["status"] in ("new", "acknowledged")][
                :adv.queue_items_without_ticker]
    ctx["glossary"] = glossary_excerpt(ctx, glossary if glossary is not None
                                       else load_glossary())
    return cap_context(ctx, adv.max_context_tokens)


def cap_context(ctx: Dict[str, Any], max_tokens: int) -> Dict[str, Any]:
    """Drop whole entries until the estimate fits, never editing a record:
    shorter lists, then the optional books, then the exits of A, then even
    shorter lists, then the glossary, then the last named assets."""
    def over():
        return estimate_tokens(ctx) > max_tokens
    assets = ctx.get("assets") or {}

    def cut_lists(limits):
        for key, cut in limits:
            for t, a in assets.items():
                if over() and len(a[key]) > cut:
                    ctx["truncated"].append(f"{t}.{key}[{cut}:]")
                    a[key] = a[key][:cut]

    def drop_book(part, bk):
        for t, a in assets.items():
            if over() and bk in a[part]:
                del a[part][bk]
                ctx["truncated"].append(f"{t}.{part}.{bk}")
    cut_lists((("pulse_events", 5), ("decisions_B", 5), ("review", 3)))
    for bk in EXTRA_BOOKS:
        drop_book("waterfall", bk)
        drop_book("exits", bk)
    drop_book("exits", "A")
    cut_lists((("pulse_events", 2), ("decisions_B", 3), ("review", 1)))
    if over() and ctx.get("glossary"):
        ctx["glossary"] = {}
        ctx["truncated"].append("glossary")
    for t in list(assets)[::-1]:
        if over() and len(assets) > 1:
            del assets[t]
            ctx["truncated"].append(f"assets.{t}")
    if ctx.get("glossary"):             # only the names still cited
        cited = cited_names(ctx)
        ctx["glossary"] = {k: v for k, v in ctx["glossary"].items()
                           if k in cited}
    ctx["estimated_tokens"] = estimate_tokens(ctx)
    return ctx


# ── grounding ────────────────────────────────────────────────────────────
NUM_RE = re.compile(
    r"(?<![\w.,])([-+−]?\d{1,3}(?:\.\d{3})+(?:,\d+)?|[-+−]?\d+(?:[.,]\d+)?)"
    r"(\s?%)?")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{2}:\d{2}\b")
ID_RE = re.compile(r"\b[A-Z]\d+\b|\bP[1-5]\b|\bv\d\b")


def _interpretations(tok: str) -> List[Tuple[float, int]]:
    """(value, decimals shown) readings of a number token."""
    t = tok.replace("−", "-")
    out = []
    if re.fullmatch(r"[-+]?\d{1,3}(?:\.\d{3})+(?:,\d+)?", t):
        ip, _, dp = t.partition(",")
        out.append((float(ip.replace(".", "") + ("." + dp if dp else "")),
                    len(dp)))
        if not dp and t.count(".") == 1:          # 1.234 read as decimal
            out.append((float(t), len(t.split(".")[1])))
    elif "," in t:
        ip, dp = t.split(",")
        out.append((float(f"{ip}.{dp}"), len(dp)))
    elif "." in t:
        out.append((float(t), len(t.split(".")[1])))
    else:
        out.append((float(t), 0))
    return out


def context_numbers(obj: Any, acc: Optional[List[float]] = None
                    ) -> List[float]:
    acc = [] if acc is None else acc
    if isinstance(obj, bool) or obj is None:
        return acc
    if isinstance(obj, (int, float)):
        if math.isfinite(obj):
            acc.append(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            context_numbers(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            context_numbers(v, acc)
    elif isinstance(obj, str):
        for tok, pct in NUM_RE.findall(obj):
            for v, _d in _interpretations(tok):
                acc.append(v)
    return acc


def _matches(x: float, dec: int, pool: Sequence[float],
             rel_tol: float) -> bool:
    """x (shown with `dec` decimals) is a context number: equal after
    rounding, within rel_tol, or the price of a log level (0 < c < 20)."""
    for c in pool:
        if round(c, dec) == round(x, dec):
            return True
        if c != 0 and abs(x - c) <= rel_tol * abs(c):
            return True
        if 0 < c < 20 and x > 0 and abs(math.exp(c) - x) <= \
                rel_tol * math.exp(c):
            return True
    return False


def grounding(text: str, ctx: Dict[str, Any], rel_tol: float = 0.005,
              ignore_small_int: int = 31) -> Dict[str, Any]:
    """Numbers of the answer not found in the context."""
    clean = DATE_RE.sub(" ", ID_RE.sub(" ", text or ""))
    pool = context_numbers(ctx)
    checked, unverified = 0, []
    for tok, pct in NUM_RE.findall(clean):
        reads = _interpretations(tok)
        if all(float(v).is_integer() and abs(v) <= ignore_small_int
               and not pct for v, _d in reads):
            continue                 # counts of sessions, days, P-numbers
        checked += 1
        ok = False
        for v, d in reads:
            cands = [(v, d)]
            if pct:
                cands.append((v / 100.0, d + 2))
            if any(_matches(c, dd, pool, rel_tol) for c, dd in cands):
                ok = True
                break
        if not ok:
            unverified.append(tok + (pct or "").strip())
    return {"checked": checked, "unverified": unverified,
            "rel_tol": rel_tol}


# ── guard: rate limit and cache ──────────────────────────────────────────
class AskGuard:
    """Token bucket (requests per minute) and a TTL cache of answers keyed
    by (question hash, context hash). Thread-safe, in memory."""

    def __init__(self, per_minute: int = 10, ttl_s: int = 600,
                 clock=time.monotonic):
        self.capacity = float(per_minute)
        self.tokens = float(per_minute)
        self.rate = per_minute / 60.0
        self.ttl = ttl_s
        self.clock = clock
        self.last = clock()
        self.cache: Dict[Tuple[str, str], Tuple[float, List[Dict]]] = {}
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            now = self.clock()
            self.tokens = min(self.capacity, self.tokens
                              + (now - self.last) * self.rate)
            self.last = now
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return True
            return False

    @staticmethod
    def key(question: str, ctx: Dict[str, Any]) -> Tuple[str, str]:
        return (hashlib.sha256((question or "").strip().encode())
                .hexdigest(), canonical_hash(ctx))

    def get(self, key) -> Optional[List[Dict[str, Any]]]:
        with self._lock:
            hit = self.cache.get(key)
            if hit is None or self.clock() - hit[0] > self.ttl:
                self.cache.pop(key, None)
                return None
            return list(hit[1])

    def put(self, key, events: Iterable[Dict[str, Any]]) -> None:
        with self._lock:
            self.cache[key] = (self.clock(), list(events))


def audit(path: Path, record: Dict[str, Any]) -> None:
    """Append metadata and hashes of one explanation (never the text)."""
    rec = {"ts_utc": datetime.now(timezone.utc).isoformat(
        timespec="seconds"), **record}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")


def asset_explain(ticker: str, cfg=None, paths: Optional[Paths] = None,
                  as_of: Optional[str] = None, book: str = "B"
                  ) -> Dict[str, Any]:
    """The asset drawer's payload: the persisted records of one ticker
    (the same builder as the Advisor's context) plus the exit history of
    `book` for the price-and-levels chart."""
    with ReadOnlyV2(cfg, paths) as ro:
        if ticker not in ro.cfg.symbols:
            raise KeyError(ticker)
        as_of = as_of or ro.last_as_of()
        if as_of is None:
            return {"ticker": ticker, "as_of": None}
        out = asset_context(ro, as_of, ticker,
                            ro.cfg.advisor.history_decisions)
        out["as_of"] = as_of
        out["book"] = book
        out["exit_history"] = ro.exit_history(book, ticker)
        out["prices"] = _closes(ro, ticker, as_of)
        return out


def _closes(ro: ReadOnlyV2, ticker: str, as_of: str, n: int = 90
            ) -> List[Dict[str, Any]]:
    if ro.market is None:
        return []
    rows = ro.market.execute(
        "SELECT date, close FROM daily WHERE ticker = ? AND date <= ? "
        "ORDER BY date DESC LIMIT ?", (ticker, as_of, n)).fetchall()
    return [{"date": r["date"], "close": r["close"]} for r in rows[::-1]]
