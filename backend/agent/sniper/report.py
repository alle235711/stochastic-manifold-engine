"""
agent/sniper/report.py — report of a sniper database (live or replay).
================================================================================
Per ticker and book: net return of every session (NAV at the last mark of
the session / NAV at the end of the previous one), turnover, costs
(commissions + half-spread slippage), round trips and hit rate (net P&L of
a round trip > 0), time in the market.

Endpoints (sniper protocol v1, one-sided HAC test of H1: E[d] > 0 at 5%,
lag floor(4 (T/100)^(2/9)), agent.report.hac_mean_test):
  S0 - BH   value of the deterministic risk filter, evaluation sessions;
  S  - S0   contribution of the LLM, sessions run in full mode;
the same contrasts on the optimistic-fill followers (S0_opt - BH,
S_opt - S0_opt) are the latency sensitivity (approval 7).

Costs: the break-even move per round trip at the current nav_usd,
commission_eur, EURUSD and frozen spread (also at 1 and 2 bps), in bps, in
bar sigmas and against the median |bar return|; the GPU cost of a full-mode
session in bps of the NAV; the minimum detectable effect as a function of
the number of sessions.

The database is opened read-only.

CLI (from backend/): ../venv/bin/python -m agent.sniper.report --db PATH
    [--out DIR] [--config F]
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from agent.nyse import NY
from agent.report import ALPHA, hac_mean_test
from agent.sniper.config import load_sniper_config

KINDS = ("BH", "S0", "S", "S0_opt", "S_opt")
CONTRASTS = (("S0", "BH", "S0 − BH (filtro di rischio deterministico)"),
             ("S", "S0", "S − S0 (contributo dell'LLM)"),
             ("S0_opt", "BH", "S0_opt − BH (fill ottimistico)"),
             ("S_opt", "S0_opt", "S_opt − S0_opt (fill ottimistico)"))
MDE_SESSIONS = (20, 35, 60, 120, 250, 500)
POWER = 0.80


def _ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)


def _df(conn, sql: str) -> pd.DataFrame:
    try:
        return pd.read_sql_query(sql, conn)
    except Exception:
        return pd.DataFrame()


def load(path: Path) -> Dict[str, pd.DataFrame]:
    conn = _ro(path)
    try:
        return {t: _df(conn, f"SELECT * FROM {t}") for t in (
            "books", "nav_snapshots", "fills", "orders", "sessions",
            "events", "llm_calls", "decisions", "s0_calibration", "meta")} | \
            {"payloads": _df(conn, "SELECT ticker, bar_end, session, "
                                   "diagnostics, compute_ms FROM payloads")}
    finally:
        conn.close()


def ny_session(as_of: str) -> str:
    ts = pd.Timestamp(as_of.split(" late")[0].split(" flat")[0])
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return str(ts.tz_convert(NY).date())


def mde(sd: Optional[float], n: int, alpha: float = ALPHA,
        power: float = POWER) -> Optional[float]:
    """Minimum detectable mean (one-sided test, iid approximation)."""
    from scipy.stats import norm
    if sd is None or not np.isfinite(sd) or n < 2:
        return None
    return float((norm.ppf(1 - alpha) + norm.ppf(power)) * sd / math.sqrt(n))


def mde_table(sd: Optional[float], sessions: Sequence[int] = MDE_SESSIONS
              ) -> List[Dict[str, Any]]:
    return [{"sessions": n, "mde": mde(sd, n)} for n in sessions]


# ── per book ─────────────────────────────────────────────────────────────
def session_returns(d: Dict[str, pd.DataFrame], book: str) -> pd.DataFrame:
    nav = d["nav_snapshots"]
    nav = nav[nav.book == book].copy()
    if nav.empty:
        return pd.DataFrame(columns=["session", "nav_start", "nav_end", "r"])
    nav["session"] = nav["as_of"].map(ny_session)
    end = nav.sort_values("as_of").groupby("session")["nav"].last()
    init = float(d["books"].set_index("book").loc[book, "initial_nav"])
    start = end.shift(1).fillna(init)
    return pd.DataFrame({"session": end.index, "nav_start": start.values,
                         "nav_end": end.values,
                         "r": (end / start - 1.0).values})


def round_trips(fills: pd.DataFrame) -> pd.DataFrame:
    rows, open_buy = [], None
    for f in fills.sort_values(["session", "order_key"]).itertuples():
        if f.qty > 0:
            open_buy = f
        elif open_buy is not None:
            rows.append({"session": ny_session(f.session),
                         "entry": open_buy.fill_price, "exit": f.fill_price,
                         "qty": -f.qty,
                         "net_usd": f.realized_usd - f.commission_usd -
                         open_buy.commission_usd})
            open_buy = None
    return pd.DataFrame(rows, columns=["session", "entry", "exit", "qty",
                                       "net_usd"])


def book_stats(d: Dict[str, pd.DataFrame], book: str,
               ret: pd.DataFrame) -> Dict[str, Any]:
    fills = d["fills"]
    fills = fills[fills.book == book] if not fills.empty else fills
    n = len(ret)
    out: Dict[str, Any] = {"sessions": n}
    if n == 0:
        return out
    r = ret["r"].to_numpy(float)
    w = np.cumprod(1 + r)
    peak = np.maximum.accumulate(np.concatenate([[1.0], w]))[1:]
    sd = float(np.std(r, ddof=1)) if n > 1 else None
    turnover, comm, slip = 0.0, 0.0, 0.0
    if not fills.empty:
        f = fills.assign(sess=fills["session"].map(ny_session))
        start = ret.set_index("session")["nav_start"]
        notional = (f.qty.abs() * f.fill_price).groupby(f.sess).sum()
        turnover = float((notional / start.reindex(notional.index))
                         .mean())
        comm = float(f.commission_usd.sum())
        slip = float(f.slippage_usd.sum())
    rt = round_trips(fills) if not fills.empty else round_trips(
        pd.DataFrame(columns=["session", "order_key", "qty"]))
    out.update({
        "mean_bps": float(r.mean() * 1e4), "sd_bps": None if sd is None
        else sd * 1e4, "total_return": float(w[-1] - 1),
        "sharpe_ann": float(np.sqrt(252) * r.mean() / sd) if sd else None,
        "max_drawdown": float(np.max(1 - w / peak)),
        "turnover_per_session": turnover,
        "orders": int(len(fills)), "orders_per_session": len(fills) / n,
        "commission_usd": comm, "spread_cost_usd": slip,
        "costs_usd": comm + slip,
        "costs_bps_per_session": (comm + slip) / n /
        float(ret["nav_start"].mean()) * 1e4,
        "round_trips": int(len(rt)),
        "hit_rate": float((rt.net_usd > 0).mean()) if len(rt) else None,
        "nav_end": float(ret["nav_end"].iloc[-1])})
    return out


def exposure(d: Dict[str, pd.DataFrame], book: str) -> Optional[float]:
    dec = d["decisions"]
    if dec.empty:
        return None
    x = dec[dec.book == book]
    return float((x.stance == "LONG").mean()) if len(x) else None


def _diff(rets: Dict[str, pd.DataFrame], a: str, b: str) -> pd.Series:
    if a not in rets or b not in rets or rets[a].empty or rets[b].empty:
        return pd.Series(dtype=float)
    x = rets[a].set_index("session")["r"]
    y = rets[b].set_index("session")["r"]
    return (x - y).dropna().sort_index()


# ── costs ────────────────────────────────────────────────────────────────
def breakeven(cfg, d: Dict[str, pd.DataFrame], ticker: str
              ) -> Dict[str, Any]:
    ses = d["sessions"]
    ses = ses[ses.ticker == ticker] if not ses.empty else ses
    fx = float(ses.sort_values("session")["eurusd"].dropna().iloc[-1]) \
        if len(ses) and ses["eurusd"].notna().any() else None
    spread = float(ses.sort_values("session")["spread"].iloc[-1]) \
        if len(ses) else None
    notional = cfg.book.position_frac * cfg.book.nav_usd
    comm = cfg.costs.commission_eur * fx if fx else None
    pl = d["payloads"]
    sig = med = None
    if not pl.empty:
        pl = pl[(pl.ticker == ticker) & pl.session.isin(set(ses.session))]
        diag = [json.loads(x) for x in pl.diagnostics.dropna()]
        s = [x.get("sigma_bar") for x in diag if x.get("sigma_bar")]
        m = [x.get("abs_ret_median") for x in diag
             if x.get("abs_ret_median")]
        sig = float(np.median(s)) * 1e4 if s else None
        med = float(np.median(m)) * 1e4 if m else None

    def rt(sp: Optional[float]) -> Optional[Dict[str, Any]]:
        if comm is None or sp is None:
            return None
        bps = 2.0 * (comm / notional + 0.5 * sp) * 1e4
        return {"spread_bps": sp * 1e4, "round_trip_bps": bps,
                "in_sigma_bar": bps / sig if sig else None,
                "in_median_abs_bar": bps / med if med else None}
    gpu = cfg.gpu.usd_per_hour * cfg.gpu.pod_hours_per_session
    return {"eurusd": fx, "commission_usd": comm, "notional_usd": notional,
            "commission_bps_per_order": comm / notional * 1e4 if comm
            else None,
            "sigma_bar_bps": sig, "median_abs_bar_bps": med,
            "frozen_spread": rt(spread), "spread_1bp": rt(1e-4),
            "spread_2bp": rt(2e-4),
            "gpu": {"usd_per_session": gpu,
                    "bps_of_nav_per_session": gpu / cfg.book.nav_usd * 1e4,
                    "usd_per_year": gpu * 252}}


def llm_stats(d: Dict[str, pd.DataFrame], book: str) -> Dict[str, Any]:
    c = d["llm_calls"]
    c = c[c.book == book] if not c.empty else c
    if c.empty:
        return {"calls": 0}
    tel = [json.loads(x) if x else {} for x in c.telemetry]
    lat = [t.get("latency_s") for t in tel if t.get("latency_s")]
    fb = pd.Series([t.get("fallback") for t in tel if t.get("fallback")])
    return {"calls": int(len(c)), "valid_share": float(c.valid.mean()),
            "fallbacks": fb.value_counts().to_dict(),
            "latency_p50_s": float(np.median(lat)) if lat else None,
            "latency_p95_s": float(np.percentile(lat, 95)) if lat else None,
            "prompt_tokens_mean": float(np.mean(
                [t["prompt_tokens"] for t in tel if t.get("prompt_tokens")]
            )) if any(t.get("prompt_tokens") for t in tel) else None,
            "fingerprints": sorted({t.get("fingerprint") for t in tel
                                    if t.get("fingerprint")})}


# ── report ───────────────────────────────────────────────────────────────
def build_report(path: Path, cfg=None) -> Dict[str, Any]:
    cfg = cfg or load_sniper_config()
    d = load(path)
    meta = {r.key: json.loads(r.value) for r in d["meta"].itertuples()} \
        if not d["meta"].empty else {}
    rep: Dict[str, Any] = {
        "db": str(path), "generated_utc": datetime.now(timezone.utc)
        .isoformat(timespec="seconds"), "alpha": ALPHA, "meta": meta,
        "calibrations": d["s0_calibration"].assign(
            thresholds=d["s0_calibration"]["thresholds"].map(json.loads))
        .to_dict("records") if not d["s0_calibration"].empty else [],
        "tickers": {}}
    from agent.sniper.protocol import (
        check_protocol, code_drift, load_sniper_protocol,
    )
    proto = load_sniper_protocol()
    rep["protocol"] = {
        "version": proto.get("version") if proto else None,
        "mismatches": check_protocol(cfg, proto),
        "code_drift": code_drift(cfg, proto)}
    books = d["books"]["book"].tolist() if not d["books"].empty else []
    for tk in sorted({b.split(":")[1] for b in books}):
        rets = {k: session_returns(d, f"{k}:{tk}") for k in KINDS
                if f"{k}:{tk}" in books}
        ses = d["sessions"]
        ses = ses[ses.ticker == tk]
        ev = d["events"]
        ev = ev[ev.ticker == tk] if not ev.empty else ev
        entry = {
            "sessions": [ses.session.min(), ses.session.max(), len(ses)],
            "modes": ses["mode"].value_counts().to_dict(),
            "protocols": sorted({json.dumps(json.loads(x).get("protocol"))
                                 for x in ses["detail"].dropna()}),
            "spread_frozen": sorted(set(ses.spread.round(8))),
            "books": {k: {**book_stats(d, f"{k}:{tk}", r),
                          "exposure": exposure(d, f"{k}:{tk}")}
                      for k, r in rets.items()},
            "contrasts": {}, "events": ev.groupby(["book", "kind"]).size()
            .rename("n").reset_index().to_dict("records")
            if not ev.empty else [],
            "breakeven": breakeven(cfg, d, tk),
            "llm": llm_stats(d, f"S:{tk}"),
            "returns": {k: r.assign(r_bps=r.r * 1e4)[["session", "r_bps"]]
                        .to_dict("records") for k, r in rets.items()}}
        for a, b, lab in CONTRASTS:
            x = _diff(rets, a, b)
            sd = float(x.std(ddof=1)) if len(x) > 1 else None
            test = hac_mean_test(x.to_numpy()) if len(x) else \
                {"T": 0, "status": "insufficient"}
            entry["contrasts"][f"{a}-{b}"] = {
                "label": lab, "test": test, "sd": sd,
                "mde": mde_table(sd)}
        rep["tickers"][tk] = entry
    return rep


def _p(x: Any, f: str = "{:+.2f}") -> str:
    return "—" if x is None or (isinstance(x, float) and
                                not np.isfinite(x)) else f.format(x)


def _bps(x: Optional[float]) -> Optional[float]:
    return None if x is None else x * 1e4


def render_markdown(rep: Dict[str, Any]) -> str:
    L = ["# Intraday Sniper — report", "", f"- Database: `{rep['db']}`",
         f"- Generato: {rep['generated_utc']}",
         f"- Test: HAC unilaterale, H1 E[d] > 0, α = {rep['alpha']}"]
    pr = rep.get("protocol") or {}
    L += [f"- Protocollo sniper v{pr.get('version')}: configurazione e "
          f"prompt {'coincidono' if not pr.get('mismatches') else 'DIVERSI'}"
          f"; moduli decisionali modificati dopo il congelamento: "
          f"{pr.get('code_drift') or 'nessuno'}", ""]
    rp = rep["meta"].get("replay")
    if rp:
        sp = rp["split"]
        L += [f"- Replay {rp['ticker']} {rp['from']} → {rp['to']}, backend "
              f"`{rp['backend']}`, peers {', '.join(rp['peers'])}",
              f"- Sedute: riscaldamento {len(sp['warmup'])} "
              f"({sp['warmup'][0]}…{sp['warmup'][-1]}), taratura "
              f"{len(sp['calibration'])} ({sp['calibration'][0]}…"
              f"{sp['calibration'][-1]}), valutazione "
              f"{len(sp['evaluation'])} ({sp['evaluation'][0]}…"
              f"{sp['evaluation'][-1]})",
              f"- Hash dati `{rp['data_hash'][:16]}`, config "
              f"`{rp['config_hash'][:16]}`", ""]
    for c in rep["calibrations"]:
        th = c["thresholds"]
        L.append(f"- Taratura S0 `{c['version']}` ({c['window_from']}…"
                 f"{c['window_to']}, {c['n_obs']} barre): θ_shock = "
                 f"{th['shock']:.4f} (q{th['q_shock']:.2f}), θ_gap = "
                 f"{th['gap']:.4f} (q{th['q_gap']:.2f}), spread congelato "
                 f"{c['spread'] * 1e4:.2f} bps (CS mediano "
                 f"{_p(_bps(th['spread_detail']['cs_median']), '{:.2f}')}"
                 f" bps, pavimento "
                 f"{'sì' if th['spread_detail']['floored'] else 'no'})")
    L.append("")
    for tk, e in rep["tickers"].items():
        L += [f"## {tk}", "",
              f"Sedute con book: {e['sessions'][2]} ({e['sessions'][0]} → "
              f"{e['sessions'][1]}); modalità {e['modes']}", "",
              "| Book | sedute | media (bps/seduta) | dev. std (bps) | "
              "rendimento totale | Sharpe ann. | max DD | ordini/seduta | "
              "turnover/seduta | costi (bps/seduta) | A/R | hit rate | "
              "esposizione* |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for k, s in e["books"].items():
            if not s.get("sessions"):
                continue
            L.append(f"| {k} | {s['sessions']} | {_p(s['mean_bps'])} | "
                     f"{_p(s['sd_bps'], '{:.1f}')} | "
                     f"{_p(s['total_return'], '{:+.2%}')} | "
                     f"{_p(s['sharpe_ann'], '{:.2f}')} | "
                     f"{_p(s['max_drawdown'], '{:.2%}')} | "
                     f"{s['orders_per_session']:.2f} | "
                     f"{_p(s['turnover_per_session'], '{:.2f}')} | "
                     f"{_p(s['costs_bps_per_session'], '{:.1f}')} | "
                     f"{s['round_trips']} | "
                     f"{_p(s['hit_rate'], '{:.0%}')} | "
                     f"{_p(s['exposure'], '{:.0%}')} |")
        L += ["", "\\* quota delle barre decisionali con obiettivo LONG (solo "
              "book che decidono).", "",
              "| Contrasto | T | media (bps) | SE HAC (bps) | lag | t | "
              "p (unilaterale) | rifiuto H0 | MDE a T sedute (bps) |",
              "|---|---|---|---|---|---|---|---|---|"]
        for c in e["contrasts"].values():
            t = c["test"]
            m = mde(c["sd"], t.get("T") or 0)
            L.append(f"| {c['label']} | {t.get('T')} | "
                     f"{_p(_bps(t.get('mean')))} | "
                     f"{_p(_bps(t.get('se')), '{:.2f}')}"
                     f" | {t.get('lag')} | {_p(t.get('t'))} | "
                     f"{_p(t.get('p_one_sided'), '{:.3f}')} | "
                     f"{t.get('reject')} | "
                     f"{_p(_bps(m), '{:.1f}')} |")
        b = e["breakeven"]
        L += ["", "### Soglia di pareggio (parametri correnti)", "",
              f"NAV {b['notional_usd']:.0f} USD × position_frac, "
              f"commissione {_p(b['commission_usd'], '{:.2f}')} USD per "
              f"ordine ({_p(b['commission_bps_per_order'], '{:.2f}')} bps), "
              f"EURUSD {_p(b['eurusd'], '{:.4f}')}; σ di barra "
              f"{_p(b['sigma_bar_bps'], '{:.1f}')} bps, |r| mediano di "
              f"barra {_p(b['median_abs_bar_bps'], '{:.1f}')} bps.", "",
              "| Spread | A/R (bps) | in σ di barra | in mediane di abs(r) |",
              "|---|---|---|---|"]
        for lab, key in (("congelato (taratura)", "frozen_spread"),
                         ("1 bp", "spread_1bp"), ("2 bps", "spread_2bp")):
            x = b[key]
            if x:
                L.append(f"| {lab}: {x['spread_bps']:.2f} bps | "
                         f"{x['round_trip_bps']:.1f} | "
                         f"{_p(x['in_sigma_bar'], '{:.2f}')} | "
                         f"{_p(x['in_median_abs_bar'], '{:.2f}')} |")
        g = b["gpu"]
        L += ["", f"GPU (modalità piena): {g['usd_per_session']:.2f} $ per "
              f"seduta = {g['bps_of_nav_per_session']:.2f} bps del NAV, "
              f"{g['usd_per_year']:.0f} $ l'anno.", ""]
        ll = e["llm"]
        if ll.get("calls"):
            L += [f"LLM: {ll['calls']} chiamate, valide "
                  f"{ll['valid_share']:.0%}, fallback {ll['fallbacks']}, "
                  f"latenza p50 {_p(ll['latency_p50_s'], '{:.2f}')} s, "
                  f"fingerprint {ll['fingerprints']}", ""]
        if e["events"]:
            L += ["Eventi: " + ", ".join(f"{x['book']}/{x['kind']} ×{x['n']}"
                                         for x in e["events"]), ""]
    return "\n".join(L)


def write_outputs(rep: Dict[str, Any], out_dir: Path) -> Dict[str, str]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"markdown": out_dir / "report.md",
             "json": out_dir / "report.json"}
    paths["markdown"].write_text(render_markdown(rep))
    paths["json"].write_text(json.dumps(rep, indent=2, default=str) + "\n")
    return {k: str(v) for k, v in paths.items()}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Intraday Sniper report")
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--config", default=None,
                    help="sniper_config.json of the run (default: current)")
    args = ap.parse_args(argv)
    db = Path(args.db)
    out = Path(args.out) if args.out else db.with_name(db.stem + "_report")
    cfg = load_sniper_config(Path(args.config) if args.config else None)
    print(json.dumps(write_outputs(build_report(db, cfg), out), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
