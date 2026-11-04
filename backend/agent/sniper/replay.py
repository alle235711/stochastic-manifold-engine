"""
agent/sniper/replay.py — causal replay of the Intraday Sniper.
================================================================================
The same run_step() as the live process, over a frozen history in its own
database (backend/data/sniper_replay/<ticker>_<from>_<to>_<backend>.db; the
live agent_sniper.db is never touched):

  1. data: 60 sessions of yfinance bars (target + peers at the decision
     interval, target at the 5m fill interval) and daily EURUSD, stored and
     content-hashed (meta "replay");
  2. split (approval 3): the first warmup_sessions sessions feed the feature
     window only, the next calibration_sessions sessions calibrate S0
     (quantile thresholds + Corwin-Schultz spread, frozen), the rest are the
     evaluation sessions — the only ones where books trade;
  3. evaluation: one run_step per bar_end + grace of every session, through
     FrozenBarProvider (AssertionError on any bar past now - grace or past
     the horizon). BH, S0 and S0_opt always; S and S_opt only with
     --backend ollama.

  4. signals (--signals 5m|15m, optional): the target's frozen bars of that
     interval are copied into signal_bars (source "yahoo"), the signal
     spread is calibrated on the same calibration sessions, and in the
     evaluation sessions the signal step runs at every bar_end + grace of
     its grid, after the books' step when both fall on the same instant
     (the books' steps are exactly those of a run without signals). The
     forward statistics of the resolved signals go to the output.

Data source (--data-source yahoo|ibkr, default yahoo: exactly the path
above). ibkr reads the bars from the IBKR historical archive
(agent/data/ibkr_archive.py, read-only connection, clientId "archive"),
pulling the missing ranges; each request also reaches back to --from minus
30 days, so the replay window is not limited to the config's 60-session
history_period. IBKR TRADES bars are split-adjusted but not
dividend-adjusted (Yahoo adjusts both): the two sources are never mixed in
one replay database, and the signal bars carry source "ibkr".

CLI (from backend/):
    ../venv/bin/python -m agent.sniper.replay --ticker AAPL \
        --from 2026-07-08 --to 2026-09-30 [--backend none|ollama] \
        [--db PATH] [--offline] [--force] [--peers A,B,...] [--config F] \
        [--signals 5m|15m] [--data-source yahoo|ibkr]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import pandas as pd

from agent.data.market_cache import yf_fetcher
from agent.ledger import Ledger
from agent.sniper import data
from agent.sniper.books import SniperDeps, default_peers, run_step
from agent.sniper.calibrate import calibrate, split_sessions
from agent.sniper.clock import SessionClock
from agent.sniper.config import backend_path, load_sniper_config, \
    sniper_config_hash
from agent.sniper.store import SniperStore

log = logging.getLogger("agent.sniper.replay")


def replay_path(cfg, ticker: str, date_from: str, date_to: str,
                backend: str) -> Path:
    return backend_path(cfg.storage.replay_dir) / \
        f"{ticker}_{date_from}_{date_to}_{backend}.db"


def load_history(store: SniperStore, cfg, ticker: str, peers: Sequence[str],
                 fetcher: Callable = yf_fetcher,
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    inst = cfg.instrument
    now = now or datetime.now(timezone.utc)
    grace = timedelta(minutes=cfg.schedule.grace_minutes)
    return {"bars": data.refresh_bars(store, [ticker, *peers], inst.interval,
                                      inst.minutes, now, inst.history_period,
                                      grace, fetcher),
            "fill_bars": data.refresh_bars(store, [ticker],
                                           inst.fill_interval,
                                           inst.fill_minutes, now,
                                           inst.history_period, grace,
                                           fetcher),
            "fx": data.refresh_fx(store, cfg.costs.fx_symbol, now, grace,
                                  period="1y", fetcher=fetcher)}


def frozen_inputs(path: Path) -> Dict[str, Any]:
    """Bars and FX of an earlier replay database (a fresh run reuses them
    and recomputes everything else)."""
    import sqlite3
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return {"bars": conn.execute("SELECT * FROM bars").fetchall(),
                "fx": conn.execute("SELECT * FROM fx").fetchall()}
    finally:
        conn.close()


def restore_inputs(store: SniperStore, kept: Dict[str, Any]) -> None:
    with store._lock, store._conn:
        store._conn.executemany("INSERT INTO bars VALUES "
                                "(?,?,?,?,?,?,?,?,?)", kept["bars"])
        store._conn.executemany("INSERT INTO fx VALUES (?,?)", kept["fx"])


def copy_signal_bars(store: SniperStore, sig_store, ticker: str,
                     interval: str, source: str = "yahoo") -> int:
    """Frozen bars of the target at `interval` -> signal_bars (tagged with
    the replay's data source)."""
    df = store.bars(ticker, interval)
    if df.empty:
        return 0
    out = pd.DataFrame({"open": df["Open"], "high": df["High"],
                        "low": df["Low"], "close": df["Close"],
                        "volume": df["Volume"], "bar_end": df["bar_end"],
                        "source": source, "fetched_utc": None},
                       index=df.index)
    return sig_store.put_bars(ticker, interval, out)


def signal_report(sig_store, ticker: str, interval: str, scfg
                  ) -> Dict[str, Any]:
    from agent.sniper import outcomes as oc
    rows = [r for r in sig_store.signals(ticker, interval,
                                         status=["resolved"])
            if r.get("out_reason")]
    rows.sort(key=lambda r: r["bar_end"])
    flat = [{"tp_hit": r["tp_hit"], "p_tp_T": r["p_tp_T"],
             "ret_net_log": r["ret_net_log"], "ambiguous": r["ambiguous"],
             "reason": r["out_reason"], "r_multiple": r["r_multiple"]}
            for r in rows]
    allsig = sig_store.signals(ticker, interval)
    return {"interval": interval, "rule": scfg.direction_rule,
            "n_signals": len(allsig),
            "n_void": sum(1 for r in allsig if r["status"] == "void"),
            "stats": oc.forward_stats(flat, scfg.stats_min_n,
                                      scfg.stats_exact_max_n),
            "exits": oc.summarize_outcomes(flat),
            "mean_ev_h0_bps": (float(sum(r["ev_h0"] for r in rows) /
                                     len(rows) * 1e4) if rows else None),
            "content_hash": sig_store.content_hash()}


def _fmt(x: Any, spec: str = "{:.4g}") -> str:
    if x is None:
        return "—"
    try:
        return spec.format(x)
    except (TypeError, ValueError):
        return str(x)


def render_signal_report(out: Dict[str, Any]) -> str:
    """Markdown of the signal statistics of a replay (spec §3.6)."""
    sig = out["signals"]
    st = sig["stats"]
    ex = sig["exits"]
    lines = [
        f"# Segnali simulati — replay {out['db']}",
        "",
        "Segnali **simulati**, nessun ordine. Regola e soglia sono ipotesi "
        "dichiarate (`uncalibrated`); il replay è descrittivo.",
        "",
        "| Voce | Valore |", "|---|---|",
        f"| Intervallo · regola | {sig['interval']} · {sig['rule']} |",
        f"| Split (riscaldamento / taratura / valutazione) | "
        f"{out['split']['warmup'][2]} / {out['split']['calibration'][2]} / "
        f"{out['split']['evaluation'][2]} sedute |",
        f"| Segnali (risolti / nulli) | {sig['n_signals']} "
        f"({st['n']} / {sig['n_void']}) |",
        f"| Esiti TP / SL / scadenza | {ex.get('tp', 0)} / {ex.get('sl', 0)}"
        f" / {ex.get('expiry', 0)} (ambigui {st['ambiguous']}, contati SL) |",
        f"| R medio | {_fmt(ex.get('mean_r'), '{:+.3f}')} |",
        f"| Valore atteso sotto H0 (−costi), medio | "
        f"{_fmt(sig.get('mean_ev_h0_bps'), '{:+.2f}')} bps |",
        f"| Hash del contenuto (signals + outcomes) | "
        f"`{sig['content_hash'][:16]}…` |", ""]
    if st["status"] != "ok":
        lines += [f"**Campione insufficiente** (n = {st['n']} < "
                  f"{st['min_n']}): nessuna statistica inferenziale.", ""]
        return "\n".join(lines)
    t, m = st["tp_test"], st["net_return_bps"]
    lines += [
        "## Frequenza di TP contro il nullo", "",
        "| n | TP | atteso Σp | frequenza | p̄ nulla | Z | p (H1: più TP) "
        "| metodo |", "|---|---|---|---|---|---|---|---|",
        f"| {t['n']} | {t['tp']} | {_fmt(t['expected'], '{:.2f}')} | "
        f"{_fmt(t['freq'], '{:.3f}')} | {_fmt(t['p_bar'], '{:.3f}')} | "
        f"{_fmt(t['z'], '{:+.2f}')} | {_fmt(t['p_value'], '{:.4f}')} | "
        f"{t['method']} |", "",
        "## Rendimento netto medio (log, bps)", "",
        "| media | SE HAC | t | p (H1: > 0) | lag |", "|---|---|---|---|---|",
        f"| {_fmt(m['mean'], '{:+.2f}')} | {_fmt(m['se_hac'], '{:.2f}')} | "
        f"{_fmt(m['t'], '{:+.2f}')} | {_fmt(m['p_one_sided'], '{:.4f}')} | "
        f"{m['lag']} |", ""]
    return "\n".join(lines)


def run_replay(cfg, ticker: str, date_from: str, date_to: str,
               backend_name: str = "none", db: Optional[Path] = None,
               offline: bool = False, force: bool = False,
               fetcher: Callable = yf_fetcher, backend: Any = None,
               peers: Optional[List[str]] = None,
               progress: Optional[Callable[[str], None]] = None,
               signals_interval: Optional[str] = None, scfg=None,
               data_source: str = "yahoo"
               ) -> Dict[str, Any]:
    path = Path(db) if db else replay_path(cfg, ticker, date_from, date_to,
                                           backend_name)
    kept = None
    if path.exists():
        if offline:
            kept = frozen_inputs(path)
        elif not force:
            raise FileExistsError(f"{path} exists (use --force, or "
                                  "--offline to reuse its bars)")
        for suffix in ("", "-wal", "-shm"):
            Path(str(path) + suffix).unlink(missing_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    store = SniperStore(path, cfg.storage.busy_timeout_ms)
    if kept is not None:
        restore_inputs(store, kept)
    ledger = Ledger(store.path)
    t0 = time.monotonic()
    sig_store = None
    try:
        inst = cfg.instrument
        if peers is None:
            peers = list(inst.peers) if inst.peers is not None else \
                default_peers(ticker, inst.max_peers)
        peers = [p for p in peers if p != ticker][:inst.max_peers]
        loaded = None if offline else load_history(store, cfg, ticker,
                                                   peers, fetcher)
        sessions = [s for s in store.bar_sessions(ticker, inst.interval)
                    if date_from <= s <= date_to]
        split = split_sessions(sessions, cfg.s0.warmup_sessions,
                               cfg.s0.calibration_sessions)
        if not split["evaluation"]:
            raise ValueError(f"{len(sessions)} sessions in [{date_from}, "
                             f"{date_to}]: need more than "
                             f"{cfg.s0.warmup_sessions} + "
                             f"{cfg.s0.calibration_sessions}")
        grace = pd.Timedelta(minutes=cfg.schedule.grace_minutes)
        horizon = SessionClock.of(sessions[-1], cfg).close_utc + \
            pd.Timedelta(hours=1)
        keys = [(t, inst.interval) for t in [ticker, *peers]] + \
            [(ticker, inst.fill_interval)]
        provider = data.FrozenBarProvider(store, grace, keys, horizon)
        store.put_meta("replay", {
            "ticker": ticker, "peers": peers, "from": date_from,
            "to": date_to, "backend": backend_name, "split": split,
            "config_hash": sniper_config_hash(cfg),
            "data_hash": store.content_hash(("bars", "fx")),
            "download": loaded})
        cal = calibrate(store, provider, cfg, ticker, peers,
                        split["calibration"])
        if progress:
            progress(f"calibration {cal['version']}: "
                     f"{json.dumps(cal['thresholds'], default=str)}")
        if backend_name == "ollama" and backend is None:
            from services.local_llm import default_backend
            backend = default_backend()
        deps = SniperDeps(cfg, ticker, store, ledger, provider,
                          backend=backend if backend_name == "ollama"
                          else None, peers=peers)
        engine = None
        if signals_interval:
            from agent.sniper.signal_config import load_signal_config
            from agent.sniper.signal_store import SignalStore
            from agent.sniper.signals import SignalEngine
            scfg = scfg or load_signal_config()
            sig_store = SignalStore(path, cfg.storage.busy_timeout_ms)
            copy_signal_bars(store, sig_store, ticker, signals_interval,
                             source=data_source)
            engine = SignalEngine(cfg, scfg, sig_store, ticker,
                                  signals_interval, source=None)
            engine.calibrate(split["calibration"],
                             SessionClock.of(split["evaluation"][0],
                                             cfg).open_utc)
        n_steps = n_sig = 0
        for s in split["evaluation"]:
            clock = SessionClock.of(s, cfg)
            books_times = set(clock.step_times(grace))
            times = set(books_times)
            if engine is not None:
                from agent.sniper.signals import session_grid
                times |= {e + grace for e in
                          session_grid(s, engine.minutes)[1]}
            for tm in sorted(times):
                if tm in books_times:
                    run_step(deps, tm)
                    n_steps += 1
                if engine is not None:
                    engine.step(tm)
                    n_sig += 1
            if progress:
                navs = {b: round(ledger.last_snapshot(b)["nav"], 2)
                        for b in (x["book"] for x in ledger.books())}
                progress(f"{s}: {navs}")
        out = {"db": str(path), "sessions": len(sessions),
               "split": {k: [v[0], v[-1], len(v)] if v else [None, None, 0]
                         for k, v in split.items()},
               "calibration": cal["version"],
               "thresholds": cal["thresholds"], "spread": cal["spread"],
               "steps": n_steps, "state_hash": ledger.state_hash(),
               "seconds": round(time.monotonic() - t0, 1)}
        if engine is not None:
            out["signals"] = {**signal_report(sig_store, ticker,
                                              signals_interval, scfg),
                              "signal_steps": n_sig}
        store.put_meta("replay_result", out)
        return out
    finally:
        if sig_store is not None:
            sig_store.close()
        ledger.close()
        store.close()


DATA_SOURCES = ("yahoo", "ibkr")
IBKR_LOOKBACK = timedelta(days=30)


def ibkr_replay_fetcher(date_from: str) -> Callable:
    """yf.download look-alike over the IBKR archive, reaching back to
    date_from - 30 days (features need history before the window)."""
    from agent.data.ibkr_archive import make_ibkr_fetcher
    start = datetime.strptime(date_from, "%Y-%m-%d").replace(
        tzinfo=timezone.utc) - IBKR_LOOKBACK
    return make_ibkr_fetcher(min_start=start)


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(message)s")
    ap = argparse.ArgumentParser(description="Intraday Sniper replay")
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--from", dest="date_from", required=True)
    ap.add_argument("--to", dest="date_to", required=True)
    ap.add_argument("--backend", choices=("none", "ollama"), default="none")
    ap.add_argument("--db", default=None)
    ap.add_argument("--offline", action="store_true",
                    help="reuse the bars already in --db")
    ap.add_argument("--force", action="store_true",
                    help="overwrite an existing replay database")
    ap.add_argument("--peers", default=None,
                    help="comma-separated basket (default: config, else "
                    "resolve_peers_safe)")
    ap.add_argument("--config", default=None,
                    help="alternative sniper_config.json")
    ap.add_argument("--signals", default=None, choices=("5m", "15m"),
                    help="also replay the simulated signals at this "
                    "interval (sniper_signals_config.json)")
    ap.add_argument("--signal-config", default=None,
                    help="alternative sniper_signals_config.json (e.g. "
                    "another direction_rule)")
    ap.add_argument("--data-source", default="yahoo",
                    choices=DATA_SOURCES,
                    help="bars from Yahoo (default) or from the IBKR "
                    "historical archive (agent/data/ibkr_archive.py)")
    args = ap.parse_args(argv)
    cfg = load_sniper_config(Path(args.config) if args.config else None)
    scfg = None
    if args.signal_config:
        from agent.sniper.signal_config import load_signal_config
        scfg = load_signal_config(Path(args.signal_config))
    peers = [p.strip().upper() for p in args.peers.split(",")] \
        if args.peers else None
    extra: Dict[str, Any] = {}
    if args.data_source == "ibkr":       # yahoo: the default path, untouched
        extra = {"fetcher": ibkr_replay_fetcher(args.date_from),
                 "data_source": "ibkr"}
    out = run_replay(cfg, args.ticker.upper(), args.date_from, args.date_to,
                     args.backend, Path(args.db) if args.db else None,
                     args.offline, args.force, peers=peers,
                     progress=log.info, signals_interval=args.signals,
                     scfg=scfg, **extra)
    if extra:
        out["data_source"] = "ibkr"
    if args.signals:
        md = Path(out["db"]).with_name(Path(out["db"]).stem +
                                       "_signals.md")
        md.write_text(render_signal_report(out) + "\n")
        out["signals_report"] = str(md)
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
