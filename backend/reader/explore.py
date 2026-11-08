"""Exploratory trial E0 ("the first real number"): does an LLM score of company news predict
the daily cross-sectional return? DEVELOPMENT DATA ONLY.

    python -m reader.explore e0 [--plan-only] [--no-gemini] [--lm-dictionary PATH] ...
    python -m reader.explore gemini-probe [--thinking-budget N | --thinking-level L]

Pipeline (all choices are the design's; deviations are listed in the report):
  1. window guard   ``research.holdout_guard``: refuses any date outside [safe_start, development
                    end] and any date inside the holdout, INCLUDING the exit dates of the positions;
                    no override flag exists.
  2. news           Benzinga items (``item.source == "benzinga"``) from the news database; relevance
                    filter (<= 3 symbols); price-movement regex on headline and summary; one row per
                    (item, ticker) with the ticker in that month's FILTERED universe.
  3. timing         ``reader.timing.assign_auction`` (delta = 5 min, deadlines 09:00 / 15:30 / 12:30),
                    only auctions whose session lies in the window; items before ``safe_start`` dropped.
  4. de-duplication per (ticker, auction), normalised OSA similarity > 0.6, earliest kept.
  5. plan           number of Gemini requests = ceil(items / batch). If it exceeds ``--budget-requests``
                    (default two days of the free tier = 2 x requests/day) a FIXED-SEED random sample of
                    stock-auctions that fits is drawn (the sample is the same on every rerun and is
                    the common set of every scorer).
  6. scores         Gemini (resumable across days: the persisted quota stops it cleanly), Loughran-
                    McDonald (user-provided dictionary), seeded random control (its distribution is the
                    frozen empirical distribution of the Gemini scores of this run).
  7. aggregate      S_{i,a} = mean of the item scores of the stock-auction (null -> 0, counted).
  8. returns        holding return from the auction price (Open for OPEN(d), Close for CLOSE(d)) to the
                    Close of the exit session (OPEN(d)->CLOSE(d+h-1), CLOSE(d)->CLOSE(d+h)), plus the
                    cash dividends with ex-date in (d, exit]. The initial reaction is excluded.
  9. IC             daily cross-sectional Spearman IC (OPEN(d) and CLOSE(d) cohorts pooled per session,
                    >= 10 names), ``measure_v4.mean_test`` with lag max(floor(4(T/100)^(2/9)), h-1).
 10. registry       one line per (scorer, horizon) in the append-only trial log, label ``exploratory``.
With T of about 22 sessions the result is DESCRIPTIVE (T < 60): T and the MDE are always printed and
no number is a discovery. The universe is the current constituents (survivorship bias, flagged)."""
# flake8: noqa: E501  (report / message strings)

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import math
import os
import random
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from research import nyse_calendar as nyse
from research.holdout_guard import (WindowGuardError, assert_development_only)
from research.ic import ic_summary
from research.trial_log import TrialLog, config_hash, git_state

from . import filters as flt
from . import timing
from .archiver.alpaca_news import SOURCE as NEWS_SOURCE
from .archiver.store import NewsStore
from .config import (DEFAULT_EXPLORE_DIR, DEFAULT_HISTORY_DIR, ReaderConfig, install_redaction, load_config,
                     load_secrets, resolve_db_path, resolve_prices_db_path, resolve_scores_db_path)
from .history import universe as uni
from .history.prices import PricePanel, PriceStore
from .lm_dictionary import LMDictionary, LMDictionaryError, load_master_csv, load_word_lists
from .ratelimit import PersistentQuotaLimiter
from .score_store import ScoreStore
from .scorers import (GeminiScorer, LMScorer, PromptTemplate, RandomScorer, ScoreItem, default_gemini_call,
                      parse_reply, requests_needed)
from .timeutil import iso_utc, parse_utc, utc_now

log = logging.getLogger("reader.explore")

STUDY_ID = "reader"
TRIAL_NAME = "E0"
TRIAL_NUMBER = 0
TRIAL_LABEL = "exploratory"
DEFAULT_FROM, DEFAULT_TO = "2025-07-01", "2025-07-31"
HORIZONS = (1, 5)
SAMPLE_SEED = 20261218            # same seed as the other pre-registered draws (protocol draft)
MIN_CROSS_SECTION = 10


# ------------------------------------------------------------------------------ data model
@dataclass(frozen=True)
class Row:
    """One (news item, ticker) assigned to an auction."""
    source_id: str
    ticker: str
    company: str
    bucket: str
    auction: timing.Auction
    created_utc: str
    headline: str
    summary: str

    def item(self) -> ScoreItem:
        return ScoreItem(self.source_id, self.ticker, self.company, self.headline, self.summary)


GroupKey = Tuple[str, timing.Auction]


@dataclass
class Funnel:
    benzinga_items_in_range: int = 0
    after_relevance: int = 0
    excluded_price_move_headline: int = 0
    excluded_price_move_summary_only: int = 0
    item_ticker_pairs_in_universe: int = 0
    pairs_outside_window_or_auction: int = 0     # (item, ticker) whose auction session is not in the window
    pairs_before_safe_start: int = 0
    after_dedup_items: int = 0
    dropped_by_dedup: int = 0
    stock_auctions: int = 0
    stock_auctions_by_kind: Dict[str, int] = field(default_factory=dict)


# ------------------------------------------------------------------------------ 2-4: news -> rows
def load_universe_maps(hist_dir: Path, months: Sequence[str]) -> Tuple[Dict[str, Dict[str, Dict[str, str]]], List[str], bool]:
    """month -> {ticker: {bucket, company}}, the snapshot sha256 list, survivorship flag."""
    out: Dict[str, Dict[str, Dict[str, str]]] = {}
    shas, surv = [], False
    for m in months:
        snap = uni.load_snapshot(hist_dir / "universe", m, filtered=True)
        out[m] = {x["ticker"]: {"bucket": x["bucket"], "company": x["company"]} for x in snap["members"]}
        shas.append(snap["sha256"])
        surv = surv or bool(snap.get("survivorship_bias"))
    return out, shas, surv


def build_rows(store: NewsStore, universe: Dict[str, Dict[str, Dict[str, str]]], first: date, last: date, *,
               safe_start: date, delta_minutes: float = timing.DELTA_MINUTES,
               max_symbols: int = flt.MAX_SYMBOLS, source_field: str = "benzinga"
               ) -> Tuple[List[Row], Funnel]:
    """News -> filtered, auction-assigned, de-duplicated rows for the sessions in ``[first, last]``."""
    f = Funnel()
    start_utc = iso_utc(timing.safe_start_instant(safe_start))
    end_utc = iso_utc(timing.safe_start_instant(last + timedelta(days=2)))
    sql = ("SELECT source_id, source_timestamp, symbols, headline, summary FROM news_raw WHERE source=? "
           "AND ts_status='ok' AND source_timestamp>=? AND source_timestamp<? "
           "AND json_extract(raw_json,'$.source') = ? ORDER BY source_timestamp, source_id")
    pairs: List[Row] = []
    for r in store.raw_connection().execute(sql, (NEWS_SOURCE, start_utc, end_utc, source_field)):
        f.benzinga_items_in_range += 1
        syms = sorted({uni.canonical_symbol(s) for s in json.loads(r["symbols"]) if isinstance(s, str)})
        if not flt.passes_relevance(syms, max_symbols):
            continue
        f.after_relevance += 1
        headline, summary = r["headline"] or "", r["summary"] or ""
        if flt.describes_price_move(headline):
            f.excluded_price_move_headline += 1
            continue
        if flt.describes_price_move(summary):
            f.excluded_price_move_summary_only += 1
            continue
        if not headline.strip():
            continue
        t = parse_utc(r["source_timestamp"])
        auction = timing.assign_auction(t, delta_minutes)
        month = f"{auction.session.year:04d}-{auction.session.month:02d}"
        for s in syms:
            if not (first <= auction.session <= last):
                f.pairs_outside_window_or_auction += 1
                continue
            meta = universe.get(month, {}).get(s)
            if meta is None:
                continue
            f.item_ticker_pairs_in_universe += 1
            pairs.append(Row(r["source_id"], s, meta["company"], meta["bucket"], auction, r["source_timestamp"],
                             headline, summary))
    groups: Dict[GroupKey, List[Row]] = {}
    for row in pairs:
        groups.setdefault((row.ticker, row.auction), []).append(row)
    kept: List[Row] = []
    for key in sorted(groups, key=lambda k: (k[1].order_key(), k[0])):
        rows = groups[key]
        keep_ids = set(flt.dedup_earliest((x.created_utc, x.source_id, x.headline) for x in rows))
        seen = set()
        for x in rows:
            if x.source_id in keep_ids and x.source_id not in seen:
                seen.add(x.source_id)
                kept.append(x)
        f.dropped_by_dedup += len(rows) - len(seen)
    f.after_dedup_items = len(kept)
    f.stock_auctions = len({(x.ticker, x.auction) for x in kept})
    f.stock_auctions_by_kind = {k: len({(x.ticker, x.auction) for x in kept if x.auction.kind == k})
                                for k in ("OPEN", "CLOSE")}
    return kept, f


# ------------------------------------------------------------------------------ 5: plan / sample
@dataclass
class Plan:
    n_items: int
    n_stock_auctions: int
    batch_size: int
    requests_full: int
    budget_requests: int
    sampled: bool
    sample_seed: int
    n_items_sample: int
    n_stock_auctions_sample: int
    requests_sample: int
    sample_fraction_stock_auctions: float
    days_of_free_quota_full: float
    requests_per_day: int
    selected: List[GroupKey] = field(default_factory=list, repr=False)

    def as_dict(self) -> Dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if k != "selected"}
        d["sample_digest"] = hashlib.sha256(
            "|".join(f"{t}@{a}" for t, a in sorted(self.selected, key=lambda k: (k[1].order_key(), k[0]))).encode()
        ).hexdigest()
        return d


def make_plan(rows: Sequence[Row], *, batch_size: int, budget_requests: int, requests_per_day: int,
              seed: int = SAMPLE_SEED) -> Plan:
    groups: Dict[GroupKey, int] = {}
    for x in rows:
        groups[(x.ticker, x.auction)] = groups.get((x.ticker, x.auction), 0) + 1
    n_items = sum(groups.values())
    full = requests_needed(n_items, batch_size)
    keys = sorted(groups, key=lambda k: (k[1].order_key(), k[0]))
    if full <= budget_requests:
        selected, sampled = keys, False
    else:
        order = list(keys)
        random.Random(seed).shuffle(order)
        capacity = budget_requests * batch_size
        selected, used = [], 0
        for k in order:
            if used + groups[k] > capacity:
                break
            selected.append(k)
            used += groups[k]
        sampled = True
    n_sel_items = sum(groups[k] for k in selected)
    return Plan(n_items=n_items, n_stock_auctions=len(keys), batch_size=batch_size, requests_full=full,
                budget_requests=budget_requests, sampled=sampled, sample_seed=seed, n_items_sample=n_sel_items,
                n_stock_auctions_sample=len(selected), requests_sample=requests_needed(n_sel_items, batch_size),
                sample_fraction_stock_auctions=(len(selected) / len(keys)) if keys else 0.0,
                days_of_free_quota_full=full / requests_per_day, requests_per_day=requests_per_day,
                selected=selected)


# ------------------------------------------------------------------------------ 7: aggregate
def aggregate(rows: Sequence[Row], item_scores: Dict[Tuple[str, str], Optional[int]],
              selected: Optional[set] = None) -> pd.DataFrame:
    """Stock-auction table: ticker, auction (object), session, kind, bucket, n_items, n_null, S."""
    acc: Dict[GroupKey, List[Optional[int]]] = {}
    bucket: Dict[GroupKey, str] = {}
    for x in rows:
        k = (x.ticker, x.auction)
        if selected is not None and k not in selected:
            continue
        if x.item().key not in item_scores:
            continue
        acc.setdefault(k, []).append(item_scores[x.item().key])
        bucket[k] = x.bucket
    recs = []
    for (t, a), vals in acc.items():
        n_null = sum(v is None for v in vals)
        recs.append({"ticker": t, "auction": a, "session": a.session, "kind": a.kind, "bucket": bucket[(t, a)],
                     "n_items": len(vals), "n_null": n_null, "S": sum((v or 0) for v in vals) / len(vals)})
    return pd.DataFrame(recs, columns=["ticker", "auction", "session", "kind", "bucket", "n_items", "n_null", "S"])


# ------------------------------------------------------------------------------ 8: returns
def holding_returns(table: pd.DataFrame, panel: PricePanel, h: int) -> pd.Series:
    """Holding return of every stock-auction row (NaN where a price is missing).

    ``(Close[exit] + cash dividends with ex-date in (entry session, exit]) / entry - 1``: a dividend whose
    ex-date is the entry session itself is NOT received (the entry price is already ex-dividend)."""
    close, opn = panel.close, panel.open
    cum_div = panel.dividend_by_session().cumsum()
    idx = close.index
    out = []
    for t, a in zip(table["ticker"], table["auction"]):
        ex = pd.Timestamp(timing.exit_session(a, h))
        d0 = pd.Timestamp(a.session)
        if t not in close.columns or d0 not in idx or ex not in idx:
            out.append(float("nan"))
            continue
        entry = opn.at[d0, t] if a.kind == "OPEN" else close.at[d0, t]
        exit_px = close.at[ex, t]
        cash = float(cum_div.at[ex, t] - cum_div.at[d0, t])
        ok = bool(np.isfinite(entry) and np.isfinite(exit_px) and entry)
        out.append((exit_px + cash) / entry - 1.0 if ok else float("nan"))
    return pd.Series(out, index=table.index, dtype=float)


# ------------------------------------------------------------------------------ 9: evaluation
def evaluate(table: pd.DataFrame, panel: PricePanel, scorer_label: str, horizons: Sequence[int]
             ) -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}
    for h in horizons:
        ret = holding_returns(table, panel, h)
        df = pd.DataFrame({"session": table["session"], "score": table["S"], "ret": ret})
        n_missing = int(ret.isna().sum())
        res = ic_summary(df, h, min_n=MIN_CROSS_SECTION)
        res.update(scorer=scorer_label, n_stock_auctions=int(len(table)), n_missing_prices=n_missing,
                   share_missing_prices=(n_missing / len(table)) if len(table) else None,
                   n_sessions_in_window=None)
        out[h] = res
    return out


# ------------------------------------------------------------------------------ orchestration
def e0_config(args, plan: Plan, funnel: Funnel, cfg: ReaderConfig, template: PromptTemplate,
              universe_shas: List[str], panel: PricePanel, lm: Optional[LMDictionary]) -> Dict[str, Any]:
    g = cfg.scorer.gemini
    return {"study": STUDY_ID, "trial": TRIAL_NAME, "window": [args.from_, args.to], "horizons": list(HORIZONS),
            "delta_minutes": timing.DELTA_MINUTES,
            "deadlines": {"OPEN": "09:00", "CLOSE": "15:30", "CLOSE_early": "12:30"},
            "aggregation": "mean", "ic": {"min_cross_section": MIN_CROSS_SECTION, "pooled_auctions_per_session": True},
            "filters_sha256": flt.filters_sha256(), "universe_snapshots_sha256": universe_shas,
            "price_source": panel.source, "price_basis": panel.basis,
            "gemini": {"model": g.model, "temperature": g.temperature, "batch_size": g.batch_size,
                       "prompt_sha256": template.sha256, "summary_max_chars": g.summary_max_chars,
                       "thinking_config": g.thinking_config, "shuffle_seed": g.shuffle_seed},
            "lm_dictionary_sha256": lm.sha256 if lm else None,
            "random": {"seed": cfg.scorer.gemini.random_score_seed},
            "sample": {"sampled": plan.sampled, "seed": plan.sample_seed, "digest": plan.as_dict()["sample_digest"]}}


def _load_lm(args, cfg: ReaderConfig) -> Optional[LMDictionary]:
    try:
        if args.lm_positive and args.lm_negative:
            return load_word_lists(args.lm_positive, args.lm_negative)
        path = args.lm_dictionary or cfg.scorer.lm_dictionary_path
        return load_master_csv(path) if path else None
    except LMDictionaryError as exc:
        print(f"LM dictionary: {exc}", file=sys.stderr)
        raise


def say(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def run_e0(args, cfg: ReaderConfig, *, gemini_call=None) -> int:
    """``gemini_call`` replaces ``QuantAgentService.score_headlines`` (tests only)."""
    first, last = date.fromisoformat(args.from_), date.fromisoformat(args.to)
    sessions = nyse.sessions_between(first, last)
    if not sessions:
        say("no NYSE session in the window")
        return 2
    last_exit = nyse.add_sessions(sessions[-1], max(HORIZONS))
    try:
        windows = assert_development_only(first, last_exit, what="E0 window including the exit dates")
    except WindowGuardError as exc:
        say(f"REFUSED: {exc}")
        return 4
    months = sorted({f"{s.year:04d}-{s.month:02d}" for s in sessions})
    hist = Path(args.history_dir) if args.history_dir else DEFAULT_HISTORY_DIR

    try:
        universe, uni_shas, survivorship = load_universe_maps(hist, months)
    except uni.UniverseError as exc:
        say(f"{exc}\n-> run: python -m reader.history universe build --month {months[0]} && "
            f"python -m reader.history universe filter --month {months[0]}   (after loading the prices)")
        return 2
    news_db = Path(args.news_db) if args.news_db else resolve_db_path(cfg)
    if not news_db.exists():
        say(f"no news database at {news_db}: run python -m reader.history news --from {first} --to {last}")
        return 2
    store = NewsStore(news_db, readonly=True)
    rows, funnel = build_rows(store, universe, first, last, safe_start=windows.safe_start,
                              max_symbols=cfg.history.coverage.max_symbols_relevance,
                              source_field=cfg.history.coverage.source_field)
    if not rows:
        say("no scorable news in the window (is the news loaded? universe filtered?)")
        return 2

    g = cfg.scorer.gemini
    template = PromptTemplate.load()
    budget = args.budget_requests or 2 * g.requests_per_day
    plan = make_plan(rows, batch_size=g.batch_size, budget_requests=budget, requests_per_day=g.requests_per_day)
    say(f"\nfunnel: {json.dumps(funnel.__dict__)}")
    say(f"\nGEMINI PLAN: {plan.n_items} items in {plan.n_stock_auctions} stock-auctions -> {plan.requests_full} requests "
        f"of {plan.batch_size} ({plan.days_of_free_quota_full:.1f} days of {plan.requests_per_day}/day). "
        + (f"Over the budget of {budget} requests: a fixed-seed SAMPLE is used: {plan.n_stock_auctions_sample} "
           f"stock-auctions ({plan.sample_fraction_stock_auctions:.1%}), {plan.n_items_sample} items, "
           f"{plan.requests_sample} requests." if plan.sampled else "Within the budget: no sampling."))

    scores_db = ScoreStore(resolve_scores_db_path(cfg))
    scorer_id = f"gemini/{g.model}"
    limiter = PersistentQuotaLimiter(scores_db, scorer_id, rpm=g.requests_per_minute, rpd=g.requests_per_day,
                                     timezone=g.quota_day_timezone)
    selected = set(plan.selected)
    sel_rows = [x for x in rows if (x.ticker, x.auction) in selected]
    sel_items = list({x.item().key: x.item() for x in sel_rows}.values())
    gem = GeminiScorer(cfg.scorer.gemini, scores_db, limiter, template=template, call=gemini_call, progress=say)
    pending = gem.pending(sel_items)
    pend_requests = requests_needed(len(pending), g.batch_size)
    say(f"already scored: {len(sel_items) - len(pending)}; pending: {len(pending)} items = {pend_requests} requests; "
        f"quota used today: {limiter.used_today()}/{g.requests_per_day}")
    if args.plan_only:
        say("--plan-only: nothing was scored.")
        print(json.dumps({"funnel": funnel.__dict__, "plan": plan.as_dict()}, default=str, indent=1))
        return 0

    if not args.no_gemini and pending:
        if gemini_call is None and not os.environ.get("READER_GEMINI_API_KEY", "").strip():
            say("READER_GEMINI_API_KEY is not set in this shell (read -rs READER_GEMINI_API_KEY; export ...)")
            return 2
        res = asyncio.run(gem.score(sel_items, max_requests=args.max_requests))
        say(f"gemini run: requests={res.requests} scored={res.scored} valid={res.valid} nulls={res.nulls} "
            f"remaining={res.remaining} stopped={res.stopped}")
        if res.remaining:
            say(f"INCOMPLETE ({res.stopped}). Scores so far are saved; rerun the same command after the quota "
                f"reset (daily quota resets at midnight {g.quota_day_timezone}). No evaluation was written.")
            return 3
    elif not args.no_gemini:
        say("all selected items already scored: nothing to request")

    # ---- scorers -------------------------------------------------------------------------------
    sel_keys = {i.key for i in sel_items}
    gem_scores = {k: v[0] for k, v in scores_db.get_scores(scorer_id, template.sha256).items() if k in sel_keys}
    lm_dict = None
    try:
        lm_dict = _load_lm(args, cfg)
    except LMDictionaryError:
        return 2
    all_items = list({x.item().key: x.item() for x in rows}.values())
    scorer_scores: Dict[str, Dict[Tuple[str, str], Optional[int]]] = {}
    scorer_meta: Dict[str, Dict[str, Any]] = {}
    if not args.no_gemini:
        scorer_scores["gemini"] = gem_scores
        scorer_meta["gemini"] = {"scorer_id": scorer_id, "model": g.model, "prompt_sha256": template.sha256}
    if lm_dict:
        lm = LMScorer(lm_dict)
        scorer_scores["lm"] = lm.score_items(sel_items)
        scorer_scores["lm_full"] = lm.score_items(all_items)
        scorer_meta["lm"] = scorer_meta["lm_full"] = {"scorer_id": lm.scorer_id, "dictionary_sha256": lm_dict.sha256,
                                                      "dictionary": lm_dict.source}
    else:
        say("LM dictionary not provided: the LM baseline is skipped (see the docstring of reader.lm_dictionary).")
    if gem_scores:
        counts = RandomScorer.freeze([v for v in gem_scores.values() if v is not None])
        if sum(counts.values()):
            rnd = RandomScorer(counts, g.random_score_seed)
            scorer_scores["random"] = rnd.score_items(sel_items)
            scorer_meta["random"] = {"scorer_id": rnd.scorer_id, "seed": rnd.seed, "reference_counts": counts,
                                     "digest": rnd.digest()}
    if not scorer_scores:
        say("nothing to evaluate (no Gemini scores, no dictionary)")
        return 2

    # ---- prices and evaluation ------------------------------------------------------------------
    pdb = Path(args.prices_db) if args.prices_db else resolve_prices_db_path()
    if not pdb.exists():
        say(f"no prices database at {pdb}: run python -m reader.history prices --from {first} --to {last}")
        return 2
    pstore = PriceStore(pdb, readonly=True)
    tickers = sorted({x.ticker for x in rows})
    panel = pstore.panel(tickers, (first - timedelta(days=7)).isoformat(), (last_exit + timedelta(days=4)).isoformat())
    config = e0_config(args, plan, funnel, cfg, template, uni_shas, panel, lm_dict)
    chash = config_hash(config)
    tlog = TrialLog(args.trial_log)
    code = git_state()
    results: Dict[str, Dict[int, Dict[str, Any]]] = {}
    tables: Dict[str, pd.DataFrame] = {}
    for name, sc in scorer_scores.items():
        sel = None if name == "lm_full" else selected
        table = aggregate(rows, sc, sel)
        if table.empty:
            continue
        tables[name] = table
        results[name] = evaluate(table, panel, name, HORIZONS)
        for h, res in results[name].items():
            tlog.append({"study_id": STUDY_ID, "trial": TRIAL_NUMBER, "trial_name": TRIAL_NAME, "label": TRIAL_LABEL,
                         "window": {"kind": "dev", "from": args.from_, "to": args.to}, "unit": "nyse_session",
                         "scorer": name, "scorer_meta": scorer_meta.get(name, {}), "horizon": h,
                         "config_sha256": chash, "code_commit": code["commit"], "code_dirty": code["dirty"],
                         "stats": {k: res.get(k) for k in ("mean", "se_hac", "t", "p_two_sided", "ci_boot", "T", "mde",
                                                           "lag", "regime", "n_obs", "n_days", "n_days_skipped",
                                                           "mean_cross_section", "n_stock_auctions",
                                                           "n_missing_prices", "status", "reason")}})
    outdir = Path(args.out) if args.out else DEFAULT_EXPLORE_DIR
    outdir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    report = {"trial": TRIAL_NAME, "label": TRIAL_LABEL, "generated_utc": iso_utc(utc_now()), "code": code,
              "window": [args.from_, args.to], "sessions_in_window": len(sessions), "last_exit_date": str(last_exit),
              "config_sha256": chash, "config": config, "funnel": funnel.__dict__, "plan": plan.as_dict(),
              "survivorship_bias": survivorship, "scorers": scorer_meta,
              "gemini_usage": scores_db.usage_totals(scorer_id, template.sha256),
              "model_version_events": scores_db.events(scorer_id),
              "gemini_null_stats": _null_stats(scores_db, scorer_id, template.sha256, selected_keys=sel_keys),
              "results": {n: {str(h): _clean(r) for h, r in d.items()} for n, d in results.items()},
              "tables_summary": {n: _table_summary(t) for n, t in tables.items()}}
    (outdir / f"e0_{stamp}.json").write_text(json.dumps(report, indent=1, default=str, sort_keys=True), encoding="utf-8")
    md = render_report(report)
    (outdir / f"e0_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
    say(f"report: {outdir / f'e0_{stamp}.md'} (+ .json); trial log: {tlog.path}")
    return 0


def _null_stats(store: ScoreStore, scorer_id: str, sha: str, selected_keys: set) -> Dict[str, Any]:
    sc = store.get_scores(scorer_id, sha)
    cnt: Dict[str, int] = {}
    for k, (s, st) in sc.items():
        if k in selected_keys:
            cnt[st] = cnt.get(st, 0) + 1
    vals: Dict[str, int] = {"-1": 0, "0": 0, "1": 0}
    for k, (s, st) in sc.items():
        if k in selected_keys and s is not None:
            vals[str(s)] += 1
    return {"by_status": cnt, "by_value": vals}


def _clean(r: Dict[str, Any]) -> Dict[str, Any]:
    keep = ("mean", "se_hac", "t", "p_two_sided", "ci_boot", "ci_hac_normal", "T", "mde", "lag", "regime", "status",
            "reason", "horizon", "n_obs", "n_days", "n_days_skipped", "mean_cross_section", "n_stock_auctions",
            "n_missing_prices", "share_missing_prices")
    return {k: r.get(k) for k in keep}


def _table_summary(t: pd.DataFrame) -> Dict[str, Any]:
    return {"stock_auctions": int(len(t)), "items": int(t["n_items"].sum()), "null_items": int(t["n_null"].sum()),
            "share_S_positive": float((t["S"] > 0).mean()), "share_S_negative": float((t["S"] < 0).mean()),
            "share_S_zero": float((t["S"] == 0).mean()), "sessions": int(t["session"].nunique()),
            "by_bucket": {b: int(n) for b, n in t.groupby("bucket").size().items()}}


def _f(x: Any, fmt: str = "{:+.4f}") -> str:
    return "n/a" if x is None or (isinstance(x, float) and not math.isfinite(x)) else fmt.format(x)


def render_report(rep: Dict[str, Any]) -> str:
    L = [f"# E0 - exploratory trial #0 ({rep['label']})", "",
         f"Generated {rep['generated_utc']}; code `{(rep['code'].get('commit') or 'unknown')[:10]}`"
         f"{' (DIRTY tree)' if rep['code'].get('dirty') else ''}; config `{rep['config_sha256'][:12]}`.",
         f"Window {rep['window'][0]} .. {rep['window'][1]} ({rep['sessions_in_window']} sessions; exits up to "
         f"{rep['last_exit_date']}). DEVELOPMENT data only; the holdout is locked.", "",
         "**Read this first.** T is about 22 sessions: the result is DESCRIPTIVE (T < 60), not a discovery. "
         "The MDE is printed next to every estimate: an IC below it cannot be told from zero with this window. "
         "Price source/basis: " + f"`{rep['config']['price_source']}` / `{rep['config']['price_basis']}`."]
    if rep["survivorship_bias"]:
        L += ["", "**SURVIVORSHIP BIAS.** The universe is today's index constituents applied to 2025-07 "
              "(exits during the window are missing, later joiners are included, buckets are today's)."]
    p = rep["plan"]
    L += ["", "## Gemini plan and sample", "",
          f"{p['n_items']} items / {p['n_stock_auctions']} stock-auctions -> {p['requests_full']} requests of {p['batch_size']} "
          f"= {p['days_of_free_quota_full']:.1f} days of the {p['requests_per_day']}/day free quota."]
    if p["sampled"]:
        L.append(f"**SAMPLED** (budget {p['budget_requests']} requests): fixed seed {p['sample_seed']}, "
                 f"{p['n_stock_auctions_sample']} stock-auctions ({p['sample_fraction_stock_auctions']:.1%}), "
                 f"{p['n_items_sample']} items, {p['requests_sample']} requests. All scorers below use this SAME sample "
                 f"(`lm_full` = LM on the whole window, for reference).")
    else:
        L.append("Within the budget: every stock-auction is scored.")
    fu = rep["funnel"]
    L += ["", "## Funnel", "", "| step | n |", "|---|---|",
          f"| Benzinga items in range | {fu['benzinga_items_in_range']} |",
          f"| after relevance (<= 3 symbols) | {fu['after_relevance']} |",
          f"| excluded: price-move text in headline | {fu['excluded_price_move_headline']} |",
          f"| excluded: price-move text in summary only | {fu['excluded_price_move_summary_only']} |",
          f"| (item, ticker) pairs: auction outside the window | {fu['pairs_outside_window_or_auction']} |",
          f"| (item, ticker) pairs in the window and in the filtered universe | {fu['item_ticker_pairs_in_universe']} |",
          f"| dropped by de-duplication | {fu['dropped_by_dedup']} |",
          f"| items kept | {fu['after_dedup_items']} |",
          f"| stock-auctions | {fu['stock_auctions']} {fu['stock_auctions_by_kind']} |"]
    L += ["", "## Mean daily IC (Spearman) - score S vs holding return", "",
          "| scorer | h | mean IC | HAC t | boot 95% CI | T (days) | MDE | obs (stock-auctions) | mean names/day | missing prices |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for name, d in rep["results"].items():
        for h, r in d.items():
            ci = r.get("ci_boot")
            L.append(f"| {name} | {h} | {_f(r.get('mean'))} | {_f(r.get('t'), '{:+.2f}')} | "
                     f"{('[' + _f(ci[0]) + ', ' + _f(ci[1]) + ']') if ci else 'n/a'} | {r.get('T')} | {_f(r.get('mde'), '{:.4f}')} | "
                     f"{r.get('n_obs')} | {_f(r.get('mean_cross_section'), '{:.1f}')} | {_f(r.get('share_missing_prices'), '{:.1%}')} |")
            if r.get("status") != "ok":
                L.append(f"|  | | _{r.get('status')}: {r.get('reason')}_ | | | | | | | |")
    L += ["", "HAC: Newey-West, lag max(floor(4(T/100)^(2/9)), h-1); CI: studentized circular block bootstrap "
          "(B=2000, seed from `measure_v4`); MDE = (z_0.975 + z_0.80) x SE_HAC.", "",
          "## Gemini scoring", "", f"usage: `{json.dumps(rep['gemini_usage'], sort_keys=True)}`",
          f"answers: `{json.dumps(rep['gemini_null_stats'], sort_keys=True)}`"]
    if rep["model_version_events"]:
        L.append(f"model_version events: `{json.dumps(rep['model_version_events'], default=str)}`")
    L += ["", "## Deviations and limits (declared)", "",
          "- Scorers read headline + summary (design D.1: headline only); the price-move regex is applied to both.",
          "- Universe: current constituents (no point-in-time source); filters of design B.3 at the first session of the month.",
          "- Prices: one source per database; Open/Close of the source stand for the auction prices (to verify).",
          "- Aggregation: mean of the item scores per (ticker, auction); null answers count as 0 and are reported.",
          "- Random control: distribution frozen from this run's Gemini scores; LM: user-provided dictionary.",
          "- No cost model, no book, no Rule 201: this is an IC study (slice R4/R5 build the book)."]
    return "\n".join(L) + "\n"


PROBE_ITEMS = [ScoreItem("probe-1", "AAPL", "Apple Inc.", "Apple announces record quarterly revenue and raises guidance", ""),
               ScoreItem("probe-2", "XYZ", "XYZ Corp", "XYZ discloses SEC investigation into its accounting practices", ""),
               ScoreItem("probe-3", "ABC", "ABC Inc.", "ABC schedules its annual shareholder meeting", "")]


def run_gemini_probe(args, cfg: ReaderConfig, *, gemini_call=None) -> int:
    """ONE real request with three invented headlines: checks key, model id, ``modelVersion``, token usage
    (including thinking tokens) and, with --thinking-budget / --thinking-level, whether the thinking
    parameter is accepted. Costs one request of the daily quota. Persists nothing but the quota row."""
    g = cfg.scorer.gemini
    thinking = dict(g.thinking_config) if g.thinking_config else None
    if args.thinking_budget is not None:
        thinking = {"thinkingBudget": args.thinking_budget}
    if args.thinking_level:
        thinking = {"thinkingLevel": args.thinking_level}
    if gemini_call is None and not os.environ.get("READER_GEMINI_API_KEY", "").strip():
        say("READER_GEMINI_API_KEY is not set in this shell")
        return 2
    template = PromptTemplate.load()
    scorer_id = f"gemini/{g.model}"
    store = ScoreStore(resolve_scores_db_path(cfg))
    limiter = PersistentQuotaLimiter(store, scorer_id, rpm=g.requests_per_minute, rpd=g.requests_per_day,
                                     timezone=g.quota_day_timezone)
    user, mapping = template.render_user(PROBE_ITEMS, g.summary_max_chars)
    if gemini_call is None:
        gemini_call = default_gemini_call()
    try:
        out = asyncio.run(gemini_call(user, model=g.model, system_instruction=template.system,
                                      temperature=g.temperature, max_output_tokens=g.output_cap,
                                      thinking_config=thinking, api_base=g.api_base, timeout_s=g.request_timeout_s,
                                      max_attempts=1, limiter=limiter))
    except Exception as exc:
        say(f"PROBE FAILED: {type(exc).__name__}: {str(exc)[:300]}  (http_status={getattr(exc, 'http_status', None)})")
        return 1
    parsed, info = parse_reply(out.get("text"), list(mapping), block_reason=out.get("block_reason"))
    say(f"model requested : {out.get('model_requested')}\nmodel_version   : {out.get('model_version')}\n"
        f"finish_reason   : {out.get('finish_reason')}   latency: {out.get('latency_s')} s\n"
        f"usage           : {json.dumps(out.get('usage'), sort_keys=True)}\n"
        f"thinking_config : {thinking}\nreply_error     : {info['reply_error']}")
    for bid, it in mapping.items():
        pa = parsed[bid]
        say(f"  {it.headline[:70]!r:75} -> {pa.answer} (score {pa.score}, {pa.status})")
    say(f"quota used today: {limiter.used_today()}/{g.requests_per_day}")
    return 0 if not info["reply_error"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m reader.explore", description=__doc__.split("\n")[0])
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("e0", help="exploratory trial #0 on the development window")
    e.add_argument("--from", dest="from_", default=DEFAULT_FROM)
    e.add_argument("--to", default=DEFAULT_TO)
    e.add_argument("--plan-only", action="store_true", help="print funnel, requests needed and the sample; no scoring")
    e.add_argument("--no-gemini", action="store_true", help="skip Gemini (and the random control that depends on it)")
    e.add_argument("--budget-requests", type=int, help="max Gemini requests (default: 2 x requests per day)")
    e.add_argument("--max-requests", type=int, help="stop after this many requests in THIS run")
    e.add_argument("--lm-dictionary", help="Loughran-McDonald Master Dictionary CSV (user-provided)")
    e.add_argument("--lm-positive")
    e.add_argument("--lm-negative")
    e.add_argument("--history-dir")
    e.add_argument("--news-db")
    e.add_argument("--prices-db")
    e.add_argument("--trial-log", help="trial log path (default backend/data/research/trials.jsonl)")
    e.add_argument("--out", help="report folder (default backend/data/reader_explore)")
    g = sub.add_parser("gemini-probe", help="ONE request with 3 invented headlines: model id, modelVersion, usage")
    g.add_argument("--thinking-budget", type=int, help="try generationConfig.thinkingConfig.thinkingBudget=N")
    g.add_argument("--thinking-level", help="try generationConfig.thinkingConfig.thinkingLevel=X (e.g. minimal)")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(Path(args.config) if args.config else None)
    install_redaction(load_secrets(cfg))
    logging.basicConfig(level=getattr(logging, cfg.log_level.upper(), logging.INFO), stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return run_gemini_probe(args, cfg) if args.cmd == "gemini-probe" else run_e0(args, cfg)


if __name__ == "__main__":
    sys.exit(main())
