"""
etf_scanner/twostage.py — the two-stage live scan: daily prefilter, then the pre-close intraday check.
================================================================================
`TwoStageScanner.scan(now)` replaces the single-stage `PreCloseScanner` in the runner:

  1. venues whose T-25..T-5 window contains `now` (`preclose_scanner.venues_in_window`);
  2. for each of them, the Stage-1 candidates of its target session (prefilter.py): read from the database
     (`stage1_candidates`) when a run exists, otherwise computed on demand with ONE batch download of the
     venue's listings and stored; a venue whose Stage 1 fails has no candidates and the error is reported;
  3. Stage 2 = `PreCloseScanner` over the candidates only (5m / 15m bars of ~15-60 listings instead of
     ~1,100): live drawdown >= 4 % from P_peak, price in the low part of the session range, regular trend,
     cross-listing coherence;
  4. each trigger gets the idiosyncratic flag (benchmark of the region over the same k-session window) and
     the size of the universe; `idiosyncratic_only` turns a systemic drop into the reason `systemic_drop`
     (the default is to report it, flagged);
  5. one `scan_runs` row per scan.

Live bar (live_bar.py, `stage1_cfg.include_live_bar`): the closed-bar Stage 1 is computed once per target session
and its rows are kept in memory (`_base`); at every scan inside a venue's pre-close window the rows are refreshed
with the bar of the session in progress (`prefilter.refresh_live`: one batched request for the near-miss and
candidate listings only), so a crash entirely inside today's session reaches Stage 2. Without a cached base
(a one-shot `scan` in a new process) Stage 1 is recomputed on demand with the live bar, never read from the
database, because a stored run cannot be refreshed. With the flag off nothing of this runs.

No result of a backtest is applied as a gate here: the scan extracts and reports every listing that satisfies
the filter. The benchmark is a single ETF per region (SWDA.MI for XETRA / MIL / LSE / EPA / EAM, SPY for
NYSE / NASDAQ), a simplification of the "market drawdown on the same window" definition of the exploration
study (docs/research/ETF_PEAK_RECOVERY_EXPLORATION.md): it is a flag, not the study's classification.
"""

from __future__ import annotations

import time
from typing import Callable, Dict, List, Mapping, Optional, Sequence

import pandas as pd

from etf_scanner import params as PRM
from etf_scanner import preclose_scanner as P
from etf_scanner import prefilter as PF
from etf_scanner import signals as S
from etf_scanner import storage as ST
from etf_scanner import venues as V
from services.intraday_bars import utc_now


def benchmark_for(venue: str, eu: str = PRM.BENCHMARK_EU, us: str = PRM.BENCHMARK_US) -> str:
    return eu if venue in PRM.EU_VENUES else us


def market_drawdown(source, benchmark: str, now, cfg: P.PreCloseConfig) -> Optional[float]:
    """Live k-session drawdown of the benchmark at `now` (same definition as the listing's: its current price
    against the max of its last k closed raw closes, dividend-corrected); None when it cannot be evaluated
    (its market is not in session, no bar, stale daily history)."""
    t = pd.Timestamp(now)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    try:
        venue = V.venue_for(benchmark, getattr(source, "venue_hints", {}).get(benchmark.upper()))
    except V.VenueError:
        return None
    sess = V.session_at(venue, t)
    if sess is None:
        return None
    try:
        intraday = source.bars(benchmark, cfg.interval, 2, now=t)
        ext = P.session_extremes(intraday, sess)
        if ext is None or (t - ext["last_bar_end"]).total_seconds() / 60.0 > cfg.max_price_age_min:
            return None
        start = sess - pd.Timedelta(days=45)
        r = source.daily([benchmark], start, sess, adjusted=False)
        raw = r.frames.get(benchmark)
    except Exception:                                  # noqa: BLE001 — a flag never stops a scan
        return None
    if raw is None or raw.empty:
        return None
    hist = raw.loc[raw.index < pd.Timestamp(sess)]
    prev = V.offset_session(venue, sess, -1)
    if hist.empty or prev is None or hist.index[-1] != prev:
        return None
    dd = S.provisional_drawdown(float(ext["last"]), hist["close"].astype(float), cfg.k, 0.0,
                                hist["dividend"] if "dividend" in hist.columns else None)
    return None if dd is None else float(dd)


class TwoStageScanner:
    """Daily prefilter + pre-close intraday scan over a large universe.

    universe    tradable listings (ticker, isin, venue, currency, sector, name, ...): the Stage-1 input
    catalogue   all listings (cross-listing siblings for Stage 2; default: the universe)
    source      `daily(...)` and `bars(...)` provider (bars.MultiVenueYahooSource, ideally built with
                batch_fetch.backoff_source so Stage 1 downloads in chunks with a 429 back-off)
    conn        SQLite connection (storage.connect): Stage-1 candidates and scan runs are stored; None keeps
                Stage 1 in memory only
    """

    def __init__(self, universe: pd.DataFrame, source, cfg: P.PreCloseConfig = P.PreCloseConfig(),
                 stage1_cfg: Optional[PF.Stage1Config] = None, catalogue: Optional[pd.DataFrame] = None, conn=None,
                 idiosyncratic_only: bool = False, benchmarks: Optional[Mapping[str, str]] = None,
                 benchmark_drop: float = PRM.BENCHMARK_DROP, clock: Callable = utc_now,
                 log: Callable[[str], None] = print, live_source=None):
        self.universe = universe.reset_index(drop=True)
        self.source = source
        self.cfg = cfg
        self.stage1_cfg = stage1_cfg or PF.Stage1Config(k=cfg.k, trend_window=cfg.trend_window)
        self.catalogue = (catalogue if catalogue is not None else universe).reset_index(drop=True)
        self.conn = conn
        self.idiosyncratic_only = idiosyncratic_only
        self.benchmarks = dict(benchmarks or {})
        self.benchmark_drop = benchmark_drop
        self.clock = clock
        self.log = log
        self.live_source = live_source
        self._mem: Dict[tuple, List[Dict]] = {}
        self._base: Dict[tuple, List[PF.Stage1Row]] = {}      # (venue, session) -> closed-bar rows (live runs only)

    # ── Stage 1 ───────────────────────────────────────────────────────────
    def stage1_tickers(self, venue: str, session: str) -> Optional[List[str]]:
        """Candidate tickers stored (or cached) for (venue, session); None when Stage 1 has not run."""
        if (venue, session) in self._mem:
            return [r["ticker"] for r in self._mem[(venue, session)]]
        if self.conn is not None:
            got = ST.stage1_for(self.conn, venue, session)
            if got is not None:
                self._mem[(venue, session)] = got["candidates"]
                return [r["ticker"] for r in got["candidates"]]
        return None

    def run_stage1(self, now, venues: Optional[Sequence[str]] = None) -> PF.Stage1Result:
        """Run Stage 1 for `venues` (default: every venue of the universe), store and remember the result."""
        res = PF.run_stage1(self.universe, self.source, now, self.stage1_cfg, venues=venues, log=self.log,
                            live_source=self.live_source)
        if self.conn is not None:
            ST.record_stage1(self.conn, res, params=self.stage1_cfg.as_dict(), now=now)
            self.conn.commit()
        for code, session in res.sessions.items():
            self._mem[(code, session)] = [r.as_dict() for r in res.candidates if r.venue == code]
            if code in res.closed_rows:
                self._base[(code, session)] = res.closed_rows[code]
        return res

    def refresh_live_candidates(self, venue: str, session: str, now) -> Optional[List[PF.Stage1Row]]:
        """The Stage-1 rows of (venue, session) with the live bar applied at `now`, from the cached closed-bar
        rows; None when there is no cache (Stage 1 has to run first). The refreshed run is stored (newest run of
        the pair) and becomes the in-memory candidate list."""
        base = self._base.get((venue, session))
        if base is None:
            return None
        t = P._utc(now)
        t0 = time.monotonic()
        rows = PF.refresh_live(base, self.live_source, V.VENUES[venue], pd.Timestamp(session), t, self.stage1_cfg)
        self._mem[(venue, session)] = [r.as_dict() for r in rows if r.candidate]
        if self.conn is not None:
            counts: Dict[str, int] = {}
            for r in rows:
                counts[r.live_bar_status] = counts.get(r.live_bar_status, 0) + 1
            ST.record_stage1_rows(self.conn, venue, session, rows, started=t, finished=self.clock(),
                                  duration_s=time.monotonic() - t0, params=self.stage1_cfg.as_dict(),
                                  detail={"live_refresh": True, "live_bar": dict(sorted(counts.items()))})
            self.conn.commit()
        return rows

    # ── the scan ──────────────────────────────────────────────────────────
    def scan(self, now=None) -> P.ScanResult:
        t0 = time.monotonic()
        t = P._utc(now if now is not None else self.clock())
        wins = P.venues_in_window(t, self.cfg)
        res = P.ScanResult(t.isoformat(), wins, [])
        n_universe = int(len(self.universe))
        stage: Dict = {"universe_size": n_universe, "stage1": {}, "stage2": {}}
        res.stage = stage
        if not wins:
            return res
        cand_tickers: List[str] = []
        todo_venues = []
        for w in wins:
            code, session = w["venue"], str(pd.Timestamp(w["session"]).date())
            if not (self.universe["venue"] == code).any():
                continue
            todo_venues.append(code)
            live_info: Optional[Dict[str, int]] = None
            if self.stage1_cfg.include_live_bar:
                rows = self.refresh_live_candidates(code, session, t)
                source_of = "live_refresh"
                if rows is None:                       # no closed-bar cache: Stage 1 with the live bar, on demand
                    source_of = "on_demand_live"
                    r1 = self.run_stage1(t, venues=[code])
                    res.errors.update({k: v for k, v in r1.errors.items()})
                    rows = [r for r in r1.rows if r.venue == code]
                tickers = [r.ticker for r in rows if r.candidate]
                live_info = {}
                for r in rows:
                    live_info[r.live_bar_status] = live_info.get(r.live_bar_status, 0) + 1
            else:
                tickers = self.stage1_tickers(code, session)
                source_of = "stored"
                if tickers is None:
                    source_of = "on_demand"
                    r1 = self.run_stage1(t, venues=[code])
                    res.errors.update({k: v for k, v in r1.errors.items()})
                    tickers = self.stage1_tickers(code, session) or []
            stage["stage1"][code] = {"session": session, "candidates": len(tickers), "source": source_of}
            if live_info is not None:
                stage["stage1"][code]["live_bar"] = dict(sorted(live_info.items()))
            cand_tickers += tickers
        listings = self.universe[self.universe["ticker"].isin(cand_tickers)]
        scanner = P.PreCloseScanner(listings, self.source, self.cfg, catalogue=self.catalogue, clock=self.clock)
        inner = scanner.scan(t)
        res.evaluations, res.venues = inner.evaluations, inner.venues
        res.errors.update(inner.errors)
        self._annotate(res, t, n_universe)
        stage["stage2"] = {"candidates": len(listings), "evaluated": len(res.evaluations),
                           "signals": len(res.signals), "idiosyncratic_only": self.idiosyncratic_only}
        if self.conn is not None:
            ST.record_scan_run(self.conn, "stage2", started=t, finished=self.clock(), venue=",".join(todo_venues),
                               universe_size=n_universe, n_candidates=len(listings),
                               n_evaluated=len(res.evaluations), n_signals=len(res.signals),
                               n_errors=len(res.errors), duration_s=time.monotonic() - t0,
                               params={**self.cfg.__dict__, "idiosyncratic_only": self.idiosyncratic_only},
                               detail=stage["stage1"])
            self.conn.commit()
        return res

    def _annotate(self, res: P.ScanResult, t: pd.Timestamp, n_universe: int) -> None:
        cache: Dict[str, Optional[float]] = {}
        for ev in res.evaluations:
            ev.universe_size = n_universe
            if not ev.triggered:
                continue
            bench = self.benchmarks.get(ev.venue) or benchmark_for(ev.venue)
            if bench not in cache:
                cache[bench] = market_drawdown(self.source, bench, t, self.cfg)
            mdd = cache[bench]
            ev.benchmark = bench
            ev.market_drawdown = mdd
            ev.idiosyncratic_flag = None if mdd is None else bool(mdd < self.benchmark_drop)
            if self.idiosyncratic_only and ev.idiosyncratic_flag is False:
                ev.reasons.append("systemic_drop")
