"""
etf_scanner/runner.py — command line of the ETF pre-close scanner (simulated signals only; no orders).
================================================================================
From the repository root:  python -m backend.etf_scanner.runner <command> ...
From backend/:             python -m etf_scanner.runner <command> ...

  build-universe  build backend/etf_scanner/data/universe_1000.csv (financedatabase + Yahoo verification)
  stage1          the daily prefilter now: regular trend + drawdown >= 2.5 % from P_peak, stored
  scan            one TWO-STAGE scan at --now (default: the clock): Stage 1 candidates (stored, else computed),
                  Stage 2 intraday check in each venue's T-25..T-5 window, new triggers stored as
                  PRE_CLOSE_TRIGGERED, notifications for new ones only
  loop            sleep to the next window, scan every --every-min inside it, run Stage 1 once a day, track the
                  open signals every --track-every-min, archive intraday bars of the day's candidates
  track           advance the open signals on closed daily bars (TP_FILLED / SL_HIT / EXPIRED / CENSORED)
  record          archive the 5m / 15m bars Yahoo still serves (~60 days) into intraday_bars_archive
  monthly         rebuild monthly_history from adjusted daily closes
  export-monthly  monthly_history as CSV or JSON
  signals         list the simulated signals (optionally by state)
  status          counts by state and the intraday archive coverage

Notifications are decoupled from automation/auto_screener.py (nothing is imported from
automation/ or alerts/): stdout, an append-only JSON-lines file, and opt-in e-mail through
Gmail SMTP with EMAIL_SENDER / EMAIL_PASSWORD / EMAIL_RECIPIENT from the environment (or
backend/.env, loaded only when e-mail is requested; values are never printed). A
notification carries objective numbers only: ticker, ISIN, venue, sector, drawdown %,
peak, entry, take profit (peak * (1 - tp_gap)), stop loss (entry * (1 - stop_pct), mode close or
intrabar), expected gain %, minutes to the close, the idiosyncratic flag (isolated vs systemic drop
against SWDA.MI / SPY) and the size of the universe. Defaults: stop 3 % in close mode (--stop-pct,
--stop-mode); `--idiosyncratic-only` withholds the systemic drops, otherwise they are reported flagged.

The live scanner, tracker and recorder read data after 2026-08-01 by construction: they are
operational tools, not a study. Any study on what they store needs its own pre-registration
(research/registry.py) and holdout rules.
"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:                    # python -m backend.etf_scanner.runner from the repo root
    sys.path.insert(0, str(_BACKEND))

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import smtplib  # noqa: E402
import ssl  # noqa: E402
import time as _time  # noqa: E402
from datetime import timedelta  # noqa: E402
from email.message import EmailMessage  # noqa: E402
from typing import Callable, Dict, List, Optional, Sequence  # noqa: E402

import pandas as pd  # noqa: E402

from etf_scanner import bars as B  # noqa: E402
from etf_scanner import batch_fetch as BF  # noqa: E402
from etf_scanner import currency_refresh as CR  # noqa: E402
from etf_scanner import fx as FXM  # noqa: E402
from etf_scanner import live_bar as LB  # noqa: E402
from etf_scanner import params as PRM  # noqa: E402
from etf_scanner import preclose_scanner as P  # noqa: E402
from etf_scanner import prefilter as PF  # noqa: E402
from etf_scanner import sizing as SZ  # noqa: E402
from etf_scanner import sizing_service as SS  # noqa: E402
from etf_scanner import storage as ST  # noqa: E402
from etf_scanner import twostage as TS  # noqa: E402
from etf_scanner import universe as U  # noqa: E402
from etf_scanner import venues as V  # noqa: E402
from services.intraday_bars import utc_now  # noqa: E402

DEFAULT_JSONL = _BACKEND / "data" / "etf_scanner" / "notifications.jsonl"
DISCLAIMER = "Segnale simulato a scopo di ricerca: nessun ordine e' stato inviato; non e' una raccomandazione."
EMAIL_VARS = ("EMAIL_SENDER", "EMAIL_PASSWORD", "EMAIL_RECIPIENT")


# ── notifications ─────────────────────────────────────────────────────────
def format_sizing(n: Dict) -> str:
    """The sizing tail of a notification line (empty when the row has no sizing fields)."""
    if "sizing_note" not in n:
        return ""
    if n.get("is_affordable") is None:
        return f" | quote n/d ({n['sizing_note']})"
    if n["is_affordable"] is False:
        return f" | NON ACQUISTABILE con {n.get('capital_currency')} ({n['sizing_note']})"
    tp = n.get("net_tp_pct")
    return (f" | quote {n['affordable_shares']} = {n['invested_amount']:.2f} {n['capital_currency']} "
            f"({n['capital_utilization_pct']:.1f}% del capitale) | break-even {n['breakeven_pct']:.3f}% | "
            f"TP netto {'n/d' if tp is None else f'{tp:.2f}%'}"
            + (" | " + n["fx_exposure_note"] if n.get("fx_exposure_note") else "")
            + (f" | tasso FX da cache ({n.get('fx_rate_ts')})" if n.get("sizing_note") == SZ.NOTE_FX_CACHED else ""))


def format_signal(n: Dict) -> str:
    def f(x, nd=4):
        return "n/d" if x is None else f"{x:.{nd}f}"
    flag = n.get("idiosyncratic_flag")
    iso = "" if flag is None and not n.get("benchmark") else (
        f" | drop {'isolato' if flag else 'sistemico' if flag is not None else 'n/d'} vs {n.get('benchmark')} "
        f"({f(n.get('market_drawdown_pct'), 2)}%)")
    uni = "" if not n.get("universe_size") else f" | universo {n['universe_size']}"
    return (f"{n['ticker']} {n['isin']} {n['venue']} [{n.get('sector') or '-'}] | drawdown {f(n['drawdown_pct'], 2)}% "
            f"(k={n['k']}) | picco {f(n.get('peak_price'))} | ingresso {f(n.get('entry_price', n.get('price')))} "
            f"{n.get('currency') or ''} | TP {f(n.get('take_profit_price'))} (picco -{n.get('tp_gap_pct')}%) | "
            f"SL {f(n.get('stop_loss_price'))} (ingresso -{n.get('sl_pct')}%, {n.get('stop_mode') or 'close'}) | "
            f"guadagno atteso {f(n.get('expected_gain_pct'), 2)}% | chiusura tra {f(n['minutes_to_close'], 1)} min "
            f"(eta' prezzo {f(n['price_age_min'], 1)} min){iso}{uni}{format_sizing(n)}")


class StdoutNotifier:
    name = "stdout"

    def __init__(self, write: Callable[[str], None] = print):
        self.write = write

    def send(self, items: Sequence[Dict]) -> None:
        for n in items:
            self.write("SEGNALE " + format_signal(n))


class JsonlNotifier:
    name = "jsonl"

    def __init__(self, path: Path = DEFAULT_JSONL):
        self.path = Path(path)

    def send(self, items: Sequence[Dict]) -> None:
        if not items:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            for n in items:
                fh.write(json.dumps({**n, "notified_utc": utc_now().isoformat()}, sort_keys=True) + "\n")


class NotifierConfigError(RuntimeError):
    pass


class EmailNotifier:
    """Gmail SMTP over SSL; the credentials are read from the environment when the notifier is built."""
    name = "email"

    def __init__(self, env: Optional[Dict[str, str]] = None, smtp_factory=None):
        env = dict(os.environ) if env is None else env
        missing = [k for k in EMAIL_VARS if not env.get(k)]
        if missing:
            raise NotifierConfigError("e-mail notifier needs " + ", ".join(missing))
        self._sender, self._password, self._recipient = (env[k] for k in EMAIL_VARS)
        self._smtp = smtp_factory or (lambda: smtplib.SMTP_SSL("smtp.gmail.com", 465,
                                                               context=ssl.create_default_context(), timeout=30))

    def message(self, items: Sequence[Dict]) -> EmailMessage:
        msg = EmailMessage()
        msg["Subject"] = f"ETF pre-close: {len(items)} segnale/i simulato/i"
        msg["From"] = self._sender
        msg["To"] = self._recipient
        msg.set_content("\n".join([format_signal(n) for n in items] + ["", DISCLAIMER]))
        return msg

    def send(self, items: Sequence[Dict]) -> None:
        if not items:
            return
        with self._smtp() as s:
            s.login(self._sender, self._password)
            s.send_message(self.message(items))


def _load_env_for_email() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(_BACKEND / ".env", override=False)


def build_notifiers(kinds: Sequence[str], jsonl: Optional[Path] = None) -> List:
    out = []
    for k in kinds:
        if k == "stdout":
            out.append(StdoutNotifier())
        elif k == "jsonl":
            out.append(JsonlNotifier(jsonl or DEFAULT_JSONL))
        elif k == "email":
            _load_env_for_email()
            out.append(EmailNotifier())
        elif k != "none":
            raise ValueError(f"unknown notifier {k}")
    return out


def notify(notifiers: Sequence, items: Sequence[Dict], log: Callable[[str], None] = print) -> Dict[str, str]:
    """Send to every notifier; a failing one never stops the others. Returns {notifier: "ok" | error}."""
    status = {}
    for n in notifiers:
        try:
            n.send(items)
            status[n.name] = "ok"
        except Exception as exc:                     # noqa: BLE001 — reported, never fatal
            status[n.name] = f"{type(exc).__name__}"
            log(f"notifier {n.name} failed: {type(exc).__name__}")
    return status


# ── context ───────────────────────────────────────────────────────────────
def quote_validation_default(path) -> bool:
    """The per-ticker quoteType check (~1 request each) is on for the small hand catalogue and off for the
    built ~1,100-listing universe, whose members were verified on Yahoo when it was built."""
    return Path(path).resolve() == Path(U.DEFAULT_CATALOGUE).resolve()


def load_listings(catalogue: Optional[str] = None, validate_quotes: Optional[bool] = None,
                  include_benchmarks: bool = False) -> Dict[str, pd.DataFrame]:
    """The live universe: `catalogue` (a CSV path), else env ETF_SCANNER_UNIVERSE, else universe_1000.csv when
    built, else the hand catalogue. `validate_quotes` None = automatic (see quote_validation_default)."""
    path = U.active_catalogue_path(catalogue)
    if validate_quotes is None:
        validate_quotes = quote_validation_default(path)
    cat = U.load_catalogue(path)
    uni = U.build_universe(cat, validate_quotes=validate_quotes)
    lst = uni.listings
    if not include_benchmarks:
        lst = lst[lst["role"] == "tradable"]
    return {"catalogue": cat, "listings": lst.reset_index(drop=True)}


def make_source(catalogue: pd.DataFrame, clock=utc_now, sleep=_time.sleep, **backoff) -> B.MultiVenueYahooSource:
    """Yahoo source for the live scanner: chunks of PRM.STAGE1_CHUNK symbols and the 429-aware fetcher
    (batch_fetch.BackoffFetcher; shorter back-off for intraday requests)."""
    return B.MultiVenueYahooSource(venues=dict(zip(catalogue["ticker"], catalogue["venue"])),
                                   currencies=dict(zip(catalogue["ticker"], catalogue["currency"])), clock=clock,
                                   fetcher_factory=BF.backoff_factory(sleep=sleep, **backoff), batch=PRM.STAGE1_CHUNK,
                                   sleep=sleep)


def _ts(now) -> pd.Timestamp:
    t = pd.Timestamp(now) if now is not None else pd.Timestamp(utc_now())
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


# ── commands ──────────────────────────────────────────────────────────────
def cmd_scan(listings: pd.DataFrame, catalogue: pd.DataFrame, source, conn, notifiers: Sequence, now=None,
             cfg: P.PreCloseConfig = P.PreCloseConfig(), h_max: int = ST.DEFAULT_H_MAX, dry_run: bool = False,
             log: Callable[[str], None] = print, scanner=None, sizing: Optional[SS.SizingService] = None,
             affordable_only: bool = False) -> Dict:
    """One scan. `scanner` (a twostage.TwoStageScanner, built by the CLI) runs Stage 1 + Stage 2; without it the
    legacy single-stage PreCloseScanner evaluates every listing of `listings` (kept for programmatic use).
    `sizing` adds the sizing fields (sizing.py) to the notifications; `affordable_only` then notifies only the
    listings the capital can buy (the database always records every trigger)."""
    t = _ts(now)
    if scanner is None:
        scanner = P.PreCloseScanner(listings, source, cfg, catalogue=catalogue)
    res = scanner.scan(t)
    new = []
    for ev in res.signals:
        if dry_run or conn is None or ST.record_trigger(conn, ev, h_max=h_max, now=t):
            new.append(ev.notification())
    if conn is not None and not dry_run:
        conn.commit()
    if sizing is not None and new:
        new = sizing.enrich(new, affordable_only=affordable_only)
    status = notify(notifiers, new, log) if new else {}
    st = res.stage or {}
    pre = (f"universe {st['universe_size']}, stage1 candidates "
           f"{sum(v['candidates'] for v in st.get('stage1', {}).values())}, ") if st else ""
    log(f"scan {t.isoformat()}: venues {[w['venue'] for w in res.venues] or '-'}, {pre}"
        f"{len(res.evaluations)} evaluated, {len(res.signals)} triggered, {len(new)} new, {len(res.errors)} errors")
    return {"scan": res.as_dict(), "new": new, "notify": status}


def cmd_stage1(scanner: TS.TwoStageScanner, now=None, venues: Optional[Sequence[str]] = None,
               log: Callable[[str], None] = print) -> Dict:
    """Run and store the daily prefilter (Stage 1) for `venues` (default all) with a target session each."""
    t = _ts(now)
    res = scanner.run_stage1(t, venues=venues)
    s = res.summary()
    log(f"stage1 {t.isoformat()}: universe {s['universe_size']}, {s['n_candidates']} candidates, "
        f"{s['errors']} errors, {s['duration_s']} s")
    return {"summary": s, "candidates": [r.as_dict() for r in res.candidates]}


def cmd_track(conn, source, now=None, grace: timedelta = timedelta(minutes=30),
              log: Callable[[str], None] = print) -> Dict:
    """Advance every PRE_CLOSE_TRIGGERED signal on the closed daily bars of its venue."""
    t = _ts(now)
    open_ = ST.list_signals(conn, [ST.TRIGGERED])
    moved: Dict[str, int] = {}
    errors: Dict[str, str] = {}
    for sig in open_:
        v = V.VENUES[sig["venue"]]
        last = V.last_closed_session(v, t, grace)
        start = pd.Timestamp(sig["trigger_date"])
        if last <= start:
            continue
        try:
            r = source.daily([sig["ticker"]], start, last + pd.Timedelta(days=1), adjusted=False)
            bars = r.frames.get(sig["ticker"])
            if bars is None:
                errors[sig["ticker"]] = "no daily rows"
                continue
            state = ST.advance(conn, sig, bars.loc[bars.index <= last], now=t)
        except Exception as exc:                     # noqa: BLE001 — one signal never stops the others
            errors[sig["ticker"]] = f"{type(exc).__name__}: {exc}"
            continue
        moved[state] = moved.get(state, 0) + 1
    conn.commit()
    log(f"track {t.isoformat()}: {len(open_)} open, {moved or '-'}, {len(errors)} errors")
    return {"open": len(open_), "states": moved, "errors": errors}


def cmd_record(conn, source, tickers: Sequence[str], intervals: Sequence[str] = ("5m", "15m"), now=None,
               log: Callable[[str], None] = print) -> List[Dict]:
    t = _ts(now)
    out = []
    for tk in tickers:
        for iv in intervals:
            try:
                df = source.bars(tk, iv, 60, now=t)
                out.append(ST.archive_intraday(conn, tk, iv, df, now=t))
            except Exception as exc:                 # noqa: BLE001
                out.append({"ticker": tk, "interval": iv, "error": f"{type(exc).__name__}: {exc}"})
    conn.commit()
    log(f"record {t.isoformat()}: {sum(r.get('inserted', 0) for r in out)} new bars, "
        f"{sum(1 for r in out if 'error' in r)} errors")
    return out


def cmd_monthly(conn, source, listings: pd.DataFrame, start: str = "2010-01-01", now=None,
                log: Callable[[str], None] = print) -> Dict:
    t = _ts(now)
    n, errors = 0, {}
    for code, grp in listings.groupby("venue"):
        v = V.VENUES[code]
        last = V.last_closed_session(v, t, timedelta(minutes=30))
        try:
            r = source.daily(list(grp["ticker"]), start, last + pd.Timedelta(days=1), adjusted=True)
        except Exception as exc:                     # noqa: BLE001
            for tk in grp["ticker"]:
                errors[tk] = f"{type(exc).__name__}: {exc}"
            continue
        for _, row in grp.iterrows():
            df = r.frames.get(row["ticker"])
            if df is None or df.empty:
                errors[row["ticker"]] = "no daily rows"
                continue
            rows = ST.monthly_rows(row["ticker"], df.loc[df.index <= last, "close"], isin=row["isin"], venue=code,
                                   last_closed=last, now=t)
            n += ST.upsert_monthly(conn, rows)
    conn.commit()
    log(f"monthly {t.isoformat()}: {n} rows, {len(errors)} errors")
    return {"rows": n, "errors": errors}


def cmd_loop(scan: Callable[[pd.Timestamp], Dict], track: Callable[[pd.Timestamp], Dict],
             record: Optional[Callable[[pd.Timestamp], object]] = None, clock=utc_now, sleep=_time.sleep,
             cfg: P.PreCloseConfig = P.PreCloseConfig(), every_min: float = 5.0, track_every_min: float = 60.0,
             max_iterations: Optional[int] = None, log: Callable[[str], None] = print,
             stage1: Optional[Callable[[pd.Timestamp], object]] = None) -> int:
    """The scheduler: sleep to the next window start, scan every `every_min` while some venue is in its window,
    track every `track_every_min`, run Stage 1 once per UTC day outside the windows (a failure is retried at the
    next idle iteration; a scan inside a window computes a missing Stage 1 on demand), record once per UTC day
    after the last window of that day."""
    it = 0
    last_track = None
    recorded_day = None
    stage1_day = None
    while max_iterations is None or it < max_iterations:
        it += 1
        t = _ts(clock())
        if P.venues_in_window(t, cfg):
            scan(t)
            sleep(every_min * 60.0)
            continue
        if stage1 is not None and stage1_day != t.date():
            try:
                stage1(t)
                stage1_day = t.date()
            except Exception as exc:                 # noqa: BLE001 — logged, retried at the next idle iteration
                log(f"loop: stage1 failed: {type(exc).__name__}: {exc}")
        if last_track is None or (t - last_track) >= pd.Timedelta(minutes=track_every_min):
            track(t)
            last_track = t
        nxt = P.next_window_start(t, cfg)
        if record is not None and recorded_day != t.date() and (nxt is None or nxt.date() != t.date()):
            record(t)
            recorded_day = t.date()
        wait = 3600.0 if nxt is None else max(1.0, (nxt - t).total_seconds())
        wait = min(wait, track_every_min * 60.0)
        log(f"loop: next window {nxt.isoformat() if nxt is not None else '-'}, sleeping {wait:.0f} s")
        sleep(wait)
    return it


# ── CLI ───────────────────────────────────────────────────────────────────
def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="etf_scanner.runner", description="ETF pre-close scanner (simulated, no orders)")
    ap.add_argument("--db", default=None, help=f"SQLite path (default {ST.DEFAULT_DB}, env {ST.DB_ENV})")
    ap.add_argument("--catalogue", default=None, help="universe CSV (default: env ETF_SCANNER_UNIVERSE, else "
                    "etf_scanner/data/universe_1000.csv when built, else the hand catalogue)")
    ap.add_argument("--no-validate-quotes", action="store_true", help="skip the quoteType check of the universe")
    ap.add_argument("--validate-quotes", action="store_true",
                    help="force the quoteType check (default: only for the small hand catalogue)")
    ap.add_argument("--include-benchmarks", action="store_true", help="also the US benchmark listings")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def sizing_opts(p):
        p.add_argument("--capital", type=float, default=PRM.CAPITAL,
                       help=f"capital K in {PRM.CAPITAL_CURRENCY} for the sizing (default {PRM.CAPITAL:g})")
        p.add_argument("--affordable-only", action="store_true",
                       help="list only the listings the capital can buy (>= 1 share); default: list all")
        p.add_argument("--commission-per-order", type=float, default=PRM.COMMISSION_PER_ORDER,
                       help=f"commission per order in {PRM.CAPITAL_CURRENCY}, charged twice (default "
                            f"{PRM.COMMISSION_PER_ORDER:g})")
        p.add_argument("--spread-bps", type=float, default=PRM.SPREAD_BPS,
                       help=f"round-trip spread in bps of the invested amount (default {PRM.SPREAD_BPS:g})")

    def scan_opts(p):
        sizing_opts(p)
        p.add_argument("--notify", default="stdout,jsonl", help="comma list of stdout, jsonl, email, none")
        p.add_argument("--jsonl", default=None)
        p.add_argument("--k", type=int, default=3)
        p.add_argument("--tp-gap", type=float, default=PRM.TP_GAP, help="P_tp = P_peak * (1 - tp_gap)")
        p.add_argument("--stop-pct", "--sl-pct", dest="stop_pct", type=float, default=PRM.STOP_PCT,
                       help="P_sl = P_entry * (1 - stop_pct) (default 0.03; --sl-pct is the former name)")
        p.add_argument("--stop-mode", default=PRM.STOP_MODE, choices=list(PRM.STOP_MODES),
                       help="close: exit when a session closes at or below P_sl; intrabar: Low <= P_sl")
        p.add_argument("--idiosyncratic-only", action="store_true",
                       help="withhold the systemic drops (benchmark SWDA.MI / SPY down >= 2 % over the same "
                            "window); default: report them with idiosyncratic_flag = 0")
        p.add_argument("--no-prefilter", action="store_true",
                       help="skip Stage 1 and evaluate every listing intraday (slow, for diagnosis)")
        p.add_argument("--stage1-min-drawdown", type=float, default=PRM.STAGE1_MIN_DRAWDOWN,
                       help="Stage 1: drawdown from P_peak at the last daily close (default 0.025)")
        p.add_argument("--interval", default="5m", choices=list(B.INTRADAY_INTERVALS))
        p.add_argument("--h-max", type=int, default=ST.DEFAULT_H_MAX)
        p.add_argument("--include-live-bar", dest="include_live_bar", action="store_true", default=None,
                       help="Stage 1 also reads the partial bar of the session in progress (live_bar.py): "
                            "drawdown = (P_peak - P_live) / P_peak, trend and P_peak from closed bars only. "
                            "Default: on for scan / loop, off for stage1 and for the studies")
        p.add_argument("--no-include-live-bar", dest="include_live_bar", action="store_false",
                       help="closed-bar Stage 1 only (the convention of the studies)")
        p.add_argument("--live-stale-minutes", type=int, default=PRM.LIVE_STALE_MINUTES,
                       help="discard P_live when its REAL intraday timestamp is older than this many minutes "
                            "(never applied to a date-only daily feed)")

    p = sub.add_parser("refresh-currencies", help="seed the persistent currency cache from the explicit catalogue "
                       "metadata (XETRA, LSE); offline, never part of Stage 1")
    p.add_argument("--venues", nargs="+", default=list(CR.DEFAULT_VENUES))
    p.add_argument("--cache", default=None, help=f"currency cache JSON (default env {FXM.CCY_CACHE_ENV}, else "
                   "backend/data/etf_scanner/currency_cache.json)")
    p.add_argument("--overwrite", action="store_true", help="replace a cached currency that differs from the "
                   "catalogue (default: report the conflict and keep the cache)")
    p.add_argument("--yahoo", action="store_true", help="for catalogue rows with a BLANK currency only: look up the "
                   "explicit Yahoo fast_info currency (network); never inferred from a price")
    p.add_argument("--max-fetch", type=int, default=50)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("build-universe", help="build etf_scanner/data/universe_1000.csv")
    p.add_argument("--out", default=None, help="output CSV (default etf_scanner/data/universe_1000.csv)")
    p.add_argument("--min-size", type=int, default=PRM.UNIVERSE_TARGET_MIN)
    p.add_argument("--max-size", type=int, default=PRM.UNIVERSE_TARGET_MAX)
    p.add_argument("--min-turnover-eur", type=float, default=PRM.MIN_MEDIAN_TURNOVER_EUR,
                   help="median 60-session turnover floor in EUR")
    p.add_argument("--refresh", action="store_true", help="ignore the Yahoo verification cache")
    p.add_argument("--limit", type=int, default=None, help="smoke test: only the first N candidates "
                   "(requires --out different from the default)")
    p = sub.add_parser("stage1", help="the daily prefilter now")
    scan_opts(p)
    p.add_argument("--now", default=None)
    p.add_argument("--venues", nargs="*", default=None, choices=list(V.VENUES))
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("scan")
    scan_opts(p)
    p.add_argument("--now", default=None)
    p.add_argument("--dry-run", action="store_true", help="no database write")
    p = sub.add_parser("loop")
    scan_opts(p)
    p.add_argument("--every-min", type=float, default=5.0)
    p.add_argument("--track-every-min", type=float, default=60.0)
    p.add_argument("--no-record", action="store_true")
    p.add_argument("--record-scope", choices=["candidates", "universe"], default="candidates",
                   help="the daily intraday archive: the Stage-1 candidates (default) or every listing")
    p.add_argument("--max-iterations", type=int, default=None)
    p = sub.add_parser("track")
    p.add_argument("--now", default=None)
    p = sub.add_parser("record")
    p.add_argument("--intervals", nargs="+", default=["5m", "15m"], choices=list(B.INTRADAY_INTERVALS))
    p.add_argument("--tickers", nargs="*", default=None)
    p.add_argument("--with-siblings", action="store_true", help="also the other listings of the same ISIN")
    p = sub.add_parser("monthly")
    p.add_argument("--start", default="2010-01-01")
    p.add_argument("--tickers", nargs="*", default=None)
    p = sub.add_parser("export-monthly")
    p.add_argument("--format", choices=["csv", "json"], default="csv")
    p.add_argument("--out", default=None, help="file path (default: stdout)")
    p.add_argument("--tickers", nargs="*", default=None)
    p.add_argument("--complete-only", action="store_true")
    p = sub.add_parser("signals")
    sizing_opts(p)
    p.add_argument("--state", nargs="*", default=None, choices=list(ST.STATES))
    p.add_argument("--json", action="store_true")
    sub.add_parser("status")
    return ap


def _cfg(a) -> P.PreCloseConfig:
    return P.PreCloseConfig(k=a.k, tp_gap=a.tp_gap, sl_pct=a.stop_pct, stop_mode=a.stop_mode, interval=a.interval)


def live_bar_enabled(a) -> bool:
    """`--include-live-bar` / `--no-include-live-bar` when given; else the live commands (scan, loop) use
    PRM.RUNNER_LIVE_COMMANDS_INCLUDE_LIVE_BAR and every other command PRM.INCLUDE_LIVE_BAR (off)."""
    flag = getattr(a, "include_live_bar", None)
    if flag is not None:
        return bool(flag)
    if getattr(a, "cmd", None) in ("scan", "loop"):
        return PRM.RUNNER_LIVE_COMMANDS_INCLUDE_LIVE_BAR
    return PRM.INCLUDE_LIVE_BAR


def make_live_source(catalogue: pd.DataFrame, sleep=_time.sleep, **backoff) -> LB.YahooLiveBarSource:
    """Live-bar source of the runner: the same 429-aware fetcher and chunking as the daily source."""
    return LB.YahooLiveBarSource(venues=dict(zip(catalogue["ticker"], catalogue["venue"])),
                                 currencies=dict(zip(catalogue["ticker"], catalogue["currency"])),
                                 fetcher_factory=BF.backoff_factory(sleep=sleep, **backoff), batch=PRM.STAGE1_CHUNK,
                                 sleep=sleep)


def _two_stage(a, lst: pd.DataFrame, cat: pd.DataFrame, src, conn, live_source=None) -> TS.TwoStageScanner:
    cfg = _cfg(a)
    live = live_bar_enabled(a)
    if live and live_source is None:
        live_source = make_live_source(cat)
    return TS.TwoStageScanner(lst, src, cfg, PF.Stage1Config(k=cfg.k, min_drawdown=a.stage1_min_drawdown,
                                                             trend_window=cfg.trend_window, include_live_bar=live,
                                                             live_stale_minutes=getattr(
                                                                 a, "live_stale_minutes", PRM.LIVE_STALE_MINUTES)),
                              catalogue=cat, conn=conn, idiosyncratic_only=a.idiosyncratic_only,
                              live_source=live_source if live else None)


def sizing_service(a) -> SS.SizingService:
    """The sizing service of the command line (capital, commission, spread); a blocking FX fetch is fine in the CLI.
    Invalid values (capital <= 0, negative commission or spread) stop the command with exit status 2."""
    try:
        params = SZ.SizingParams(capital=a.capital, commission_per_order=a.commission_per_order,
                                 spread_bps=a.spread_bps)
    except ValueError as exc:
        raise SystemExit(f"invalid sizing option: {exc}")
    return SS.SizingService(params, allow_fx_fetch=True)


def cmd_refresh_currencies(a, log: Callable[[str], None] = print) -> int:
    """Seeds the currency cache from the explicit catalogue metadata. No database, no Yahoo price call, no Stage 1."""
    cat = U.load_catalogue(U.active_catalogue_path(a.catalogue))
    rep = CR.refresh(cat, CR.default_cache_path(a.cache), venues=a.venues, overwrite=a.overwrite,
                     yahoo=FXM.yahoo_currency if a.yahoo else None, max_fetch=a.max_fetch, dry_run=a.dry_run)
    if a.json:
        log(json.dumps(rep, indent=1, default=str))
        return 0
    for phase in ("before", "after"):
        for v, d in rep[phase].items():
            log(f"{phase:<6} {v:<6} listings {d['listings']:>4}  resolved without row metadata {d['resolved']:>4} "
                f"{d['by']}  currency_unknown {d['currency_unknown']}")
    log(f"written {rep['written']}, unchanged {rep['unchanged']}, conflicts {len(rep['conflicts'])}, blank in catalogue "
        f"{len(rep['blank_in_catalogue'])}, yahoo filled {rep['yahoo_filled']} -> {rep['cache_path']}"
        f"{' (dry run: nothing written)' if rep['dry_run'] else ''}")
    return 0


def cmd_build_universe(a, log: Callable[[str], None] = print) -> int:
    from etf_scanner import build_universe as BU
    out = Path(a.out) if a.out else BU.UNIVERSE_PATH
    if a.limit is not None and out.resolve() == BU.UNIVERSE_PATH.resolve():
        log("--limit is a smoke test: give it an --out different from the default universe file")
        return 2
    sel = BU.build(out, limit=a.limit, min_turnover_eur=a.min_turnover_eur, max_size=a.max_size,
                   min_size=a.min_size, refresh=a.refresh, log=log)
    return 0 if sel.meta.get("target", {}).get("within_target") or a.limit is not None else 3


def main(argv: Optional[Sequence[str]] = None) -> int:
    a = _parser().parse_args(argv)
    if a.cmd == "build-universe":                    # no database: it only writes the universe files
        return cmd_build_universe(a)
    if a.cmd == "refresh-currencies":                # no database, no price call: the currency cache only
        return cmd_refresh_currencies(a)
    conn = ST.connect(a.db)
    try:
        if a.cmd == "export-monthly":
            text = ST.export_monthly(conn, a.format, a.out, a.tickers, a.complete_only)
            if a.out is None:
                sys.stdout.write(text)
            else:
                print(f"written {a.out}")
            return 0
        if a.cmd == "signals":
            rows = ST.list_signals(conn, a.state)
            svc = sizing_service(a)
            sized = svc.enrich(rows, affordable_only=a.affordable_only)
            if a.json:
                print(json.dumps(sized, indent=1, default=str))
            else:
                for r in sized:
                    mae = "-" if r["mae"] is None else f"{100 * r['mae']:.2f}%"
                    ret = "-" if r["ret"] is None else f"{100 * r['ret']:.2f}%"
                    days = "-" if r["days_to_exit"] is None else r["days_to_exit"]
                    amb = " (stesso bar: ottimistico " + str(r["outcome_optimistic"]) + ")" \
                        if r["both_touched_same_bar"] else ""
                    print(f"{r['trigger_date']} {r['ticker']:<10} {r['isin']} {r['state']:<20} peak "
                          f"{r['peak_price']:.4f} entry {r['entry_price']:.4f} tp {r['take_profit_price']:.4f} "
                          f"sl {r['stop_loss_price']:.4f} ({r['stop_mode']}) exit {r['exit_date'] or '-'} "
                          f"days {days} ret {ret} mae {mae}{amb}{format_sizing(r)}")
            return 0
        if a.cmd == "status":
            counts = {r["state"]: r["n"] for r in conn.execute(
                "SELECT state, COUNT(*) AS n FROM scanner_signals GROUP BY state")}
            print(json.dumps({"db": str(ST.db_path(a.db)), "schema_version": ST.SCHEMA_VERSION, "signals": counts,
                              "monthly_rows": conn.execute("SELECT COUNT(*) FROM monthly_history").fetchone()[0],
                              "scan_runs": ST.latest_runs(conn, 6),
                              "intraday_archive": ST.archive_status(conn)}, indent=1, default=str))
            return 0
        validate = True if a.validate_quotes else (False if a.no_validate_quotes else None)
        ctx = load_listings(a.catalogue, validate_quotes=validate, include_benchmarks=a.include_benchmarks)
        cat, lst = ctx["catalogue"], ctx["listings"]
        src = make_source(cat)
        if a.cmd == "stage1":
            res = cmd_stage1(_two_stage(a, lst, cat, src, conn), now=a.now, venues=a.venues)
            res["candidates"] = sizing_service(a).enrich(res["candidates"], affordable_only=a.affordable_only)
            if a.json:
                print(json.dumps(res, indent=1, default=str))
            else:
                for c in res["candidates"]:
                    print(f"{c['target_session']} {c['venue']:<7} {c['ticker']:<10} {c['isin']} [{c['sector']}] "
                          f"dd {100 * c['drawdown']:.2f}% peak {c['peak_price']:.4f} last {c['last_close']:.4f} "
                          f"R2 {c['r2']:.2f} slope {100 * c['slope_ann']:.1f}%/y{format_sizing(c)}")
            return 0 if not res["summary"]["errors"] else 1
        if a.cmd == "scan":
            scanner = None if a.no_prefilter else _two_stage(a, lst, cat, src, conn)
            res = cmd_scan(lst, cat, src, conn, build_notifiers(a.notify.split(","), a.jsonl), now=a.now,
                           cfg=_cfg(a), h_max=a.h_max, dry_run=a.dry_run, scanner=scanner,
                           sizing=sizing_service(a), affordable_only=a.affordable_only)
            return 0 if not res["scan"]["errors"] else 1
        if a.cmd == "track":
            cmd_track(conn, src, now=a.now)
            return 0
        if a.cmd == "record":
            tks = a.tickers or list(lst["ticker"])
            if a.with_siblings and not a.tickers:
                isins = set(lst["isin"])
                tks = list(cat.loc[cat["isin"].isin(isins), "ticker"])
            cmd_record(conn, src, tks, a.intervals)
            return 0
        if a.cmd == "monthly":
            sel = lst if not a.tickers else cat[cat["ticker"].isin(a.tickers)]
            cmd_monthly(conn, src, sel, start=a.start)
            return 0
        if a.cmd == "loop":
            notifiers = build_notifiers(a.notify.split(","), a.jsonl)
            cfg = _cfg(a)
            scanner = None if a.no_prefilter else _two_stage(a, lst, cat, src, conn)

            def record_day(t):
                if a.record_scope == "universe" or scanner is None:
                    tks = list(lst["ticker"])
                else:
                    tks = sorted({r["ticker"] for rows in scanner._mem.values() for r in rows})
                return cmd_record(conn, src, tks, now=t)

            svc = sizing_service(a)
            cmd_loop(lambda t: cmd_scan(lst, cat, src, conn, notifiers, now=t, cfg=cfg, h_max=a.h_max,
                                        scanner=scanner, sizing=svc, affordable_only=a.affordable_only),
                     lambda t: cmd_track(conn, src, now=t), None if a.no_record else record_day,
                     cfg=cfg, every_min=a.every_min, track_every_min=a.track_every_min,
                     max_iterations=a.max_iterations,
                     stage1=None if scanner is None else (lambda t: cmd_stage1(scanner, now=t)))
            return 0
    finally:
        conn.close()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
