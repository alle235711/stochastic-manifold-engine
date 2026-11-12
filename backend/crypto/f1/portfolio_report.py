# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""crypto/f1/portfolio_report.py — runs a grid of portfolio simulations and renders them (EXPLORATORY, development window)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd

from . import portfolio as pf


def _pct(x: Optional[float], d: int = 3) -> str:
    return "–" if x is None or x != x else f"{100 * x:+.{d}f}%"


def _share(x: Optional[float], d: int = 0) -> str:
    return "–" if x is None or x != x else f"{100 * x:.{d}f}%"


def tag_of(p: pf.PortfolioParams) -> str:
    b = f"_b{p.borrow_rate_ann * 100:g}" if p.variant == "dn" else ""
    return f"{p.variant}_{p.mode}_p{p.pct:g}_H{p.horizon_h}_K{p.K}{b}"


def run_grid(
    ev: pd.DataFrame,
    store: Mapping[str, Any],
    *,
    dev_end_ms: int,
    fee_perp: Optional[float],
    fee_spot: Optional[float],
    pcts: Sequence[float] = (1.0, 5.0),
    horizons: Sequence[int] = (8, 24, 72),
    K: int = 10,
    participation: float = 0.01,
    capital: float = 1000.0,
    spread_mult: float = 1.0,
    borrow_rates: Sequence[float] = (0.0, 0.1, 0.2, 0.3, 0.5),
    with_dn: bool = True,
    progress=lambda m: None,
) -> List[Dict[str, Any]]:
    perp, spot, funding = store["perp"], store["spot"], store["funding"]
    btc = perp.get("BTCUSDT")
    runs: List[Dict[str, Any]] = []

    def go(p: pf.PortfolioParams) -> None:
        res = pf.run(ev, p, perp, spot, funding, dev_end_ms)
        runs.append({"tag": tag_of(p), "params": p, "summary": pf.summarize_result(res, btc), "nav": res.nav})
        progress(f"portfolio {tag_of(p)}: {runs[-1]['summary'].get('days', 0)} days")

    for pct in pcts:
        for h in horizons:
            base = dict(
                pct=pct,
                horizon_h=h,
                K=K,
                participation=participation,
                capital=capital,
                spread_mult=spread_mult,
                end_ms=dev_end_ms,
            )
            go(pf.PortfolioParams(variant="perp", mode="gross", fee_perp=fee_perp, **base))
            if fee_perp is not None:
                go(pf.PortfolioParams(variant="perp", mode="net", fee_perp=fee_perp, **base))
            if with_dn and spot:
                for r in borrow_rates:
                    go(
                        pf.PortfolioParams(
                            variant="dn", mode="gross", fee_perp=fee_perp, fee_spot=fee_spot, borrow_rate_ann=r, **base
                        )
                    )
                    if fee_perp is not None and fee_spot is not None:
                        go(
                            pf.PortfolioParams(
                                variant="dn",
                                mode="net",
                                fee_perp=fee_perp,
                                fee_spot=fee_spot,
                                borrow_rate_ann=r,
                                **base,
                            )
                        )
    return runs


def render_md(runs: Sequence[Mapping[str, Any]], meta: Mapping[str, Any]) -> str:
    L = [
        "# F1 — daily portfolio simulation of the LOW-funding rule  (EXPLORATORY, development window only)\n",
        f"- window: {meta.get('start')} .. {meta.get('end')} (UTC midnights; the holdout from {meta.get('holdout_start')} is never read)",
        f"- rule: enter every event of the (pct, lo) cell at the entry Open, hold H hours; weight = NAV / max(positions after entry, K), "
        f"K = {meta.get('K')}; participation cap {_pct(meta.get('participation'), 1)} of the trailing hourly volume; leverage 1; one position per symbol; capital {meta.get('capital'):g} USDT",
        f"- costs: perp taker fee {('unknown' if meta.get('fee_perp') is None else _pct(meta['fee_perp'], 3))} per trade + {meta.get('spread_mult'):g} x half the spread proxy per crossing "
        f"(`net` rows); `gross` rows charge nothing; delta-neutral borrow cost is an explicit annual rate; spot taker fee "
        f"{('unknown: no delta-neutral NET row exists' if meta.get('fee_spot') is None else _pct(meta['fee_spot'], 3))}",
        "- daily NAV at 00:00 UTC; days without positions are cash days (return 0, no interest); mean = arithmetic mean of daily "
        "simple returns, SE Newey–West (lag floor(4 (T/100)^(2/9))), MDE = (z.975 + z.80) x SE; p is two-sided.",
        "- EXPLORATORY: every row is one more configuration (all are logged in the research registry); no success threshold.\n",
        "| run | days | mean daily [95% HAC CI] | MDE | p | total return | max DD | days invested | mean exposure | BTC b&h mean daily | excess vs BTC [CI] |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in runs:
        s = r["summary"]
        if "mean_daily_net" not in s:
            L.append(f"| {r['tag']} | – | no data ({s.get('note', 'no executable events')}) | | | | | | | | |")
            continue
        h = s["mean_daily_net"]
        b = s.get("vs_btc_buy_and_hold") or {}
        ex = b.get("excess_mean_daily_hac") or {}
        L.append(
            f"| {r['tag']} | {s['days']} | {_pct(h['mean'], 4)} [{_pct(h['lo'], 4)}, {_pct(h['hi'], 4)}] | {_pct(h['mde'], 4)} | {h['p']:.3f} | "
            f"{_pct(s['total_return'], 1)} | {_pct(s['max_drawdown'], 1)} | {_share(s['share_days_invested'])} | "
            f"{_share(s['mean_exposure_midnight'])} | {_pct(b.get('mean_daily'), 4)} | {_pct(ex.get('mean'), 4)} [{_pct(ex.get('lo'), 4)}, {_pct(ex.get('hi'), 4)}] |"
        )
    L += ["", "## Skipped events and trades (per run)", ""]
    for r in runs:
        c = r["summary"].get("counters") or {}
        L.append(
            f"- `{r['tag']}`: "
            + ", ".join(f"{k} {v}" for k, v in c.items() if v)
            + f"; trades {r['summary'].get('n_trades', 0)}"
        )
    L += [
        "",
        "## Reading guide",
        "",
        "- compare `perp_gross` with `perp_net`: the gap is fees + spread proxy (the cost the rule has to beat); the portfolio mean is per day on the whole capital (cash days included).",
        "- `dn_gross` rows move with the borrow rate only through the short leg's cost; with an unknown spot fee they are NOT net figures.",
        "- turnover, funding received and costs paid per run are in `summary.json`.",
        "- one development path only (a single history): the mean daily return has an MDE, not a confidence in the future.",
    ]
    return "\n".join(L) + "\n"
