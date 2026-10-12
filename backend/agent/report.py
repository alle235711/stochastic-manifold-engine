"""
agent/report.py — protocol report of a replay (or live) ledger (Phase 5).
================================================================================
Pre-registered protocol v1 (agent/protocol/elfo_protocol_v1.json, its hash is
recorded with every epoch):
  returns    r_t = NAV_t / NAV_{t-1} - 1 of each book (nav_snapshots, net of
             commissions and slippage);
  primary    mean of d_t = r_B_t - r_A_t over the sessions with
             as_of > llm_training_cutoff; H1: E[d] > 0, one-sided, 5%;
             standard error Newey-West HAC = statsmodels OLS on a constant,
             cov_type "HAC", Bartlett kernel, no small-sample correction
             (the statsmodels defaults), lag floor(4 (T/100)^(2/9)); normal
             reference distribution (statsmodels' default for HAC);
  secondary  the same test on as_of <= cutoff, marked CONTAMINABLE; the mean
             of r_A - r_C with the same test; Sharpe ratio, maximum drawdown
             and turnover of each book; the NAV series (chart data). The
             distillation accuracy is a Phase-3 suite quantity
             (agent.eval.runner), not a ledger one.
Epochs: a return is attributed to the epoch that decided the holdings it is
earned on (the latest cycle with an epoch at or before the previous
snapshot). Statistics are computed per epoch and NEVER aggregated across
epochs. The ledger is opened read-only (SQLite URI mode=ro).

Definitions: Sharpe = sqrt(252) mean(r) / sd(r) (ddof 1, no risk-free);
max drawdown = max_t (1 - W_t / max_{s<=t} W_s) on W = cumprod(1 + r) from
1 at the start of the period; turnover = traded notional (buys + sells, at
the fill price) / previous NAV, averaged per session and annualised x252.

CLI (from backend/): python -m agent.report --ledger PATH [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from agent.config import AgentConfig, load_config
from agent.cycle import BOOKS
from agent.protocol import load_protocol, protocol_hash
from agent.readonly import _connect

ANNUALIZATION = 252
ALPHA = 0.05


def hac_lag(n: int) -> int:
    """Protocol lag: floor(4 (T/100)^(2/9))."""
    return int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0)))


def hac_mean_test(x, alpha: float = ALPHA) -> Dict[str, Any]:
    """One-sided HAC test of H1: E[x] > 0 (see the module docstring)."""
    import statsmodels.api as sm
    from scipy.stats import norm
    x = np.asarray(x, dtype=float)
    n = int(x.size)
    out: Dict[str, Any] = {"T": n, "mean": float(x.mean()) if n else None,
                           "lag": hac_lag(n) if n else None, "se": None,
                           "t": None, "p_one_sided": None, "reject": None,
                           "alpha": alpha, "status": "ok"}
    if n < 3:
        out["status"] = "insufficient"
        return out
    if np.all(x == x[0]):
        out.update(se=0.0, status="degenerate")        # e.g. B identical A
        return out
    res = sm.OLS(x, np.ones(n)).fit(
        cov_type="HAC", cov_kwds={"maxlags": out["lag"],
                                  "use_correction": False}, use_t=False)
    se = float(res.bse[0])
    t = out["mean"] / se
    p = float(norm.sf(t))
    out.update(se=se, t=t, p_one_sided=p, reject=bool(p < alpha))
    return out


def book_stats(r: pd.Series, turnover: pd.Series) -> Dict[str, Any]:
    r = r.astype(float)
    n = int(r.size)
    if n == 0:
        return {"T": 0}
    w = np.cumprod(1.0 + r.to_numpy())
    peak = np.maximum.accumulate(np.concatenate([[1.0], w]))[1:]
    sd = float(r.std(ddof=1)) if n > 1 else float("nan")
    sharpe = (math.sqrt(ANNUALIZATION) * float(r.mean()) / sd
              if n > 1 and sd > 0 else None)
    return {"T": n, "total_return": float(w[-1] - 1.0),
            "mean_ann": float(r.mean()) * ANNUALIZATION,
            "vol_ann": sd * math.sqrt(ANNUALIZATION) if n > 1 else None,
            "sharpe": sharpe, "max_drawdown": float(np.max(1.0 - w / peak)),
            "turnover_ann": float(turnover.mean()) * ANNUALIZATION}


def _load(path: Path) -> Dict[str, pd.DataFrame]:
    conn = _connect(Path(path))
    if conn is None:
        raise FileNotFoundError(path)
    try:
        q = {"nav": "SELECT book, as_of, nav FROM nav_snapshots",
             "cycles": "SELECT as_of, book, epoch_id, status FROM cycles",
             "epochs": "SELECT * FROM epochs",
             "fills": "SELECT book, session, qty, fill_price, commission_usd"
                      " FROM fills",
             "risk": "SELECT as_of, book, kind FROM risk_events"}
        return {k: pd.read_sql_query(sql, conn) for k, sql in q.items()}
    finally:
        conn.close()


def book_returns(nav: pd.DataFrame, cycles: pd.DataFrame,
                 fills: pd.DataFrame, books=BOOKS) -> pd.DataFrame:
    """as_of, book, nav, r, turnover, epoch (decision epoch, see above)."""
    out = []
    for b in books:
        s = nav[nav.book == b].sort_values("as_of").reset_index(drop=True)
        if s.empty:
            continue
        s["prev_as_of"] = s["as_of"].shift(1)
        s["prev_nav"] = s["nav"].shift(1)
        s["r"] = s["nav"] / s["prev_nav"] - 1.0
        f = fills[fills.book == b]
        traded = (f["qty"].abs() * f["fill_price"]).groupby(
            f["session"]).sum()
        s["turnover"] = s["as_of"].map(traded).fillna(0.0) / s["prev_nav"]
        c = cycles[(cycles.book == b) & cycles.epoch_id.notna()]
        c = c.sort_values("as_of")
        s = s.dropna(subset=["prev_as_of"])
        ep = []
        for prev in s["prev_as_of"]:
            i = int(np.searchsorted(c["as_of"].to_numpy(), prev,
                                    side="right")) - 1
            ep.append(c["epoch_id"].iloc[i] if i >= 0 else None)
        s["epoch"] = ep
        out.append(s[["as_of", "book", "nav", "r", "turnover", "epoch"]])
    cols = ["as_of", "book", "nav", "r", "turnover", "epoch"]
    return pd.concat(out, ignore_index=True) if out else \
        pd.DataFrame(columns=cols)


def _diff(ret: pd.DataFrame, x: str, y: str) -> pd.Series:
    w = ret.pivot(index="as_of", columns="book", values="r")
    if x not in w or y not in w:
        return pd.Series(dtype=float)
    return (w[x] - w[y]).dropna().sort_index()


def build_report(ledger_path: Path, cfg: Optional[AgentConfig] = None
                 ) -> Dict[str, Any]:
    cfg = cfg or load_config()
    cutoff = str(cfg.protocol.llm_training_cutoff)
    proto = load_protocol()
    data = _load(Path(ledger_path))
    ret = book_returns(data["nav"], data["cycles"], data["fills"])
    epochs = data["epochs"].sort_values("opened_as_of")
    current = protocol_hash()
    rep: Dict[str, Any] = {
        "ledger": str(ledger_path),
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "protocol": {"version": proto["version"], "hash": current,
                     "alpha": ALPHA,
                     "hac_lag": proto["primary_endpoint"]["hac_lag"]},
        "llm_training_cutoff": cutoff, "epochs": [],
        "nav": [{"as_of": r.as_of, "book": r.book, "nav": float(r.nav),
                 "epoch": r.epoch} for r in ret.itertuples()],
    }
    for e in epochs.itertuples():
        params = json.loads(e.params) if e.params else {}
        er = ret[ret.epoch == e.epoch_id]
        post, pre = er[er.as_of > cutoff], er[er.as_of <= cutoff]
        risk = data["risk"]
        span = er["as_of"]
        ev = risk[(risk.as_of >= (span.min() if len(span) else "")) &
                  (risk.as_of <= (span.max() if len(span) else ""))]
        entry = {
            "epoch_id": e.epoch_id,
            "identity": {"model_fingerprint": e.model_fingerprint,
                         "prompt_hash": e.prompt_hash,
                         "compiler_version": e.compiler_version,
                         "config_hash": e.config_hash},
            "opened_as_of": e.opened_as_of,
            "protocol_hash": params.get("protocol_hash"),
            "protocol_hash_ok": params.get("protocol_hash") == current,
            "sessions": [span.min(), span.max()] if len(span) else None,
            "n_post": int(post.as_of.nunique()),
            "n_pre": int(pre.as_of.nunique()),
            "primary": hac_mean_test(_diff(post, "B", "A")),
            "pre_cutoff": {**hac_mean_test(_diff(pre, "B", "A")),
                           "contaminable": True},
            "A_minus_C": {"post": hac_mean_test(_diff(post, "A", "C")),
                          "pre": hac_mean_test(_diff(pre, "A", "C")),
                          "all": hac_mean_test(_diff(er, "A", "C"))},
            "books": {},
            "risk_events": {f"{k[0]}:{k[1]}": int(v) for k, v in
                            ev.groupby(["book", "kind"]).size().items()},
        }
        for b in BOOKS:
            rb = er[er.book == b]
            entry["books"][b] = {
                name: book_stats(part.r, part.turnover)
                for name, part in (("all", rb),
                                   ("pre", rb[rb.as_of <= cutoff]),
                                   ("post", rb[rb.as_of > cutoff]))}
        rep["epochs"].append(entry)
    return rep


def _f(x: Any, fmt: str = "{:.4g}") -> str:
    if x is None:
        return "—"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, (int, np.integer)):
        return str(int(x))
    if isinstance(x, float) and not math.isfinite(x):
        return "—"
    return fmt.format(x)


def _test_row(label: str, t: Dict[str, Any]) -> str:
    return (f"| {label} | {t['T']} | {_f(t['mean'], '{:.3e}')} | "
            f"{_f(t['se'], '{:.3e}')} | {_f(t['lag'])} | {_f(t['t'])} | "
            f"{_f(t['p_one_sided'])} | {_f(t['reject'])} | {t['status']} |")


def render_markdown(rep: Dict[str, Any]) -> str:
    L = ["# Elfo replay — protocol report", "",
         f"- Ledger: `{rep['ledger']}`",
         f"- Generated: {rep['generated_utc']}",
         f"- Protocol v{rep['protocol']['version']}, hash "
         f"`{rep['protocol']['hash']}`; HAC lag "
         f"`{rep['protocol']['hac_lag']}`; one-sided alpha "
         f"{rep['protocol']['alpha']}",
         f"- LLM training cutoff: {rep['llm_training_cutoff']} "
         "(primary endpoint: sessions strictly after it)",
         f"- Epochs: {len(rep['epochs'])} (statistics are never aggregated "
         "across epochs)", ""]
    head = ("| Test | T | mean | HAC SE | lag | t | p (one-sided) | "
            "reject H0 | status |")
    sep = "|---|---|---|---|---|---|---|---|---|"
    for e in rep["epochs"]:
        idn = e["identity"]
        L += [f"## Epoch `{e['epoch_id']}`", "",
              f"- Fingerprint `{idn['model_fingerprint']}`, prompt "
              f"`{str(idn['prompt_hash'])[:12]}`, compiler "
              f"`{idn['compiler_version']}`, config "
              f"`{str(idn['config_hash'])[:12]}`",
              f"- Sessions {e['sessions']}: {e['n_pre']} before and "
              f"{e['n_post']} after the cutoff; protocol hash "
              f"{'matches' if e['protocol_hash_ok'] else 'DIFFERS'}", "",
              head, sep,
              _test_row("**Primary** d = r_B − r_A (after cutoff)",
                        e["primary"]),
              _test_row("d = r_B − r_A before cutoff — CONTAMINABLE",
                        e["pre_cutoff"]),
              _test_row("r_A − r_C after cutoff", e["A_minus_C"]["post"]),
              _test_row("r_A − r_C before cutoff", e["A_minus_C"]["pre"]),
              _test_row("r_A − r_C whole epoch", e["A_minus_C"]["all"]), "",
              "| Book | period | T | total return | Sharpe | max DD | "
              "turnover (ann.) |", "|---|---|---|---|---|---|---|"]
        for b in BOOKS:
            for per in ("all", "pre", "post"):
                s = e["books"][b][per]
                L.append(f"| {b} | {per} | {s['T']} | "
                         f"{_f(s.get('total_return'), '{:+.2%}')} | "
                         f"{_f(s.get('sharpe'), '{:.2f}')} | "
                         f"{_f(s.get('max_drawdown'), '{:.2%}')} | "
                         f"{_f(s.get('turnover_ann'), '{:.2f}')} |")
        if e["risk_events"]:
            L += ["", "Risk events: " + ", ".join(
                f"{k} ×{v}" for k, v in sorted(e["risk_events"].items()))]
        L.append("")
    L += ["NAV series: `nav.csv` (as_of, book, nav, epoch).", ""]
    return "\n".join(L)


def write_outputs(rep: Dict[str, Any], out_dir: Path) -> Dict[str, str]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"markdown": out_dir / "report.md", "json": out_dir /
             "report.json", "nav_csv": out_dir / "nav.csv"}
    paths["markdown"].write_text(render_markdown(rep))
    body = {k: v for k, v in rep.items() if k != "nav"}
    paths["json"].write_text(json.dumps(body, indent=2, default=str) + "\n")
    pd.DataFrame(rep["nav"], columns=["as_of", "book", "nav", "epoch"]
                 ).to_csv(paths["nav_csv"], index=False)
    return {k: str(v) for k, v in paths.items()}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Elfo protocol report")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    ledger = Path(args.ledger)
    out = Path(args.out) if args.out else \
        ledger.with_name(ledger.stem + "_report")
    paths = write_outputs(build_report(ledger), out)
    print(json.dumps(paths, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
