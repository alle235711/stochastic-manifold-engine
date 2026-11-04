"""
agent/measure_v4.py — scientific measurement layer of the Elfo protocol v4.
================================================================================
Everything is a NUMBER with its uncertainty (estimate, standard error,
confidence interval, T, minimum detectable effect); nothing is a pass/fail of
the project. "edge = 0 +- X" is a valid result and there is no success
threshold anywhere in this module. Research purpose only.

Pre-registered in agent/protocol/elfo_protocol_v4.json (the endpoint ids,
labels and analysis rules below are checked against it by the tests):

  a) EDGE. Per session mean of d_t = r_B - r_A (primary, unchanged from v3:
     net of costs, sessions with as_of > llm_training_cutoff) and of the other
     contrasts, with
       * the Newey-West HAC standard error (Bartlett kernel, no small-sample
         correction, lag floor(4 (T/100)^(2/9)) as in v3; implemented here
         and cross-checked with statsmodels in the tests);
       * t = mean / SE against N(0,1) (v3 convention), one- and two-sided p;
       * the studentized circular block bootstrap CI of the mean (block
         ceil(T^(1/3)), B = 2000, seed 20261116, 95 %) and, for reference,
         the HAC-normal interval mean +- 1.96 SE;
       * T and MDE = (z_{1-alpha/2} + z_power) * SE_HAC (alpha 0.05,
         power 0.80; SE_HAC = sigma_hat_HAC / sqrt(T)).
     Gross of costs: r_gross_t = r_net_t + (commission + slippage of the
     fills of session t) / NAV_{t-1}. Decomposition by book and by step of
     the PERSISTED waterfall (never recomputed): contribution of step k on
     session t = sum_i delta_{k,i}(t) * r_i(t -> t+1) (target-weight
     attribution at close-to-close asset returns, before execution frictions:
     it does not reconcile with the NAV return).
  b) PREDICTIVE QUALITY. Cross-sectional Spearman IC between the persisted
     scores (elfo_tilt = waterfall stance - g of book B, a_tilt = g - w_core
     of book A, S_H and S_C of the compiled features) and the forward
     close-to-close return at the horizons 1 and 21 sessions; the mean IC has
     the HAC test with lag max(hac_lag, h - 1) (overlapping returns). Brier
     score and interval coverage are generic functions; Elfo v2 persists no
     probabilistic forecast, so they are applied to nothing in the report.
     The pulse alarm rates are reported against the configured alpha with a
     Wilson interval (descriptive).
  c) OPERATIONAL RELIABILITY. Expected / completed sessions, noop_stale,
     noop_data_gate, retries and recoveries, discarded partial bars, stale
     reference runs, LookAheadError and job failures (incident log), LLM
     calls / invalid / timeouts / fallbacks, identity of the hashes and of the
     model fingerprint along the epoch, reproducibility (deterministic
     ledger digest of two runs on the same inputs).
  d) MULTIPLICITY. Every secondary endpoint with a p-value goes through one
     Benjamini-Hochberg family (q = 0.10, two-sided p); each endpoint has a
     confirmatory / exploratory label fixed in the protocol; exactly one
     primary endpoint. Rule: with T < 60 the report is descriptive (no
     discovery flag), always prints T and the MDE, and no decision to stop or
     change the epoch is taken from intermediate results.

CLI (from backend/):
    python -m agent.measure_v4 report --ledger PATH [--intraday PATH]
        [--market-cache PATH] [--incidents PATH] [--repro-ledger PATH]
        [--through DATE] [--out DIR]
    python -m agent.measure_v4 reproduce --a LEDGER --b LEDGER
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd
from scipy import stats as sps

# ── pre-registered constants (protocol v4 `analysis`) ────────────────────
ALPHA = 0.05
POWER = 0.80
CI_LEVEL = 0.95
BH_Q = 0.10
T_INFERENTIAL = 60
BOOT_B = 2000
BOOT_SEED = 20261116
MIN_CROSS_SECTION = 10
IC_HORIZONS = (1, 21)
IC_SCORES = ("elfo_tilt", "a_tilt", "S_H", "S_C")
BOOKS_V2 = ("C", "A", "B", "A0", "X", "H")
WF_STEPS = ("core", "tilt", "haircut", "g", "stance", "kill_switch", "clip",
            "cluster", "gross", "vol", "turnover", "exits", "min_trade",
            "participation", "rounding")

# (id, kind, label, definition) — mirrored by protocol v4 `endpoints`.
CONTRASTS = (("B", "A"), ("A", "C"), ("A", "A0"), ("X", "B"), ("H", "B"))
ENDPOINTS: Dict[str, Dict[str, str]] = {
    "P1": {"kind": "primary", "label": "confirmatory",
           "what": "mean(r_B - r_A), net, as_of > llm_training_cutoff"},
    "S1": {"kind": "secondary", "label": "confirmatory",
           "what": "mean(r_A - r_C), net (deterministic signals)"},
    "S2": {"kind": "secondary", "label": "confirmatory",
           "what": "mean(r_A - r_A0), net (exit rules)"},
    "S3": {"kind": "secondary", "label": "confirmatory",
           "what": "mean(r_X - r_B), net (intraday execution, shadow)"},
    "S4": {"kind": "secondary", "label": "confirmatory",
           "what": "mean(r_H - r_B), net (analyst contribution)"},
    "E1": {"kind": "secondary", "label": "exploratory",
           "what": "mean(r_B - r_A), gross of costs"},
    "E2": {"kind": "secondary", "label": "exploratory",
           "what": "mean(r_B - r_A), net, as_of <= cutoff (CONTAMINABLE)"},
    "E3": {"kind": "secondary", "label": "exploratory",
           "what": "waterfall: contribution of the stance step, B - A"},
}
for _s in IC_SCORES:
    for _h in IC_HORIZONS:
        ENDPOINTS[f"IC:{_s}:h{_h}"] = {
            "kind": "secondary", "label": "exploratory",
            "what": f"mean cross-sectional Spearman IC of {_s} with the "
                    f"{_h}-session forward return"}
CONTRAST_ENDPOINT = {("B", "A"): "P1", ("A", "C"): "S1", ("A", "A0"): "S2",
                     ("X", "B"): "S3", ("H", "B"): "S4"}


# ═════════════════════════════ statistics ════════════════════════════════
def hac_lag(n: int) -> int:
    """Protocol lag floor(4 (T/100)^(2/9)) (same as the v3 report)."""
    return int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0)))


def newey_west_se(x: Sequence[float], lag: Optional[int] = None) -> float:
    """HAC standard error of the mean: Bartlett kernel, no small-sample
    correction (statsmodels OLS-on-a-constant, cov_type HAC,
    use_correction=False). Lag defaults to the protocol one, capped T - 1."""
    a = np.asarray(x, dtype=float)
    n = a.size
    if n < 2:
        return float("nan")
    L = hac_lag(n) if lag is None else int(lag)
    L = max(0, min(L, n - 1))
    e = a - a.mean()
    s = float(e @ e) / n
    for j in range(1, L + 1):
        s += 2.0 * (1.0 - j / (L + 1.0)) * float(e[j:] @ e[:-j]) / n
    return math.sqrt(max(s, 0.0) / n)


def block_length(n: int) -> int:
    return max(1, int(math.ceil(n ** (1.0 / 3.0))))


def block_bootstrap(x: Sequence[float], stat, *, block: Optional[int] = None,
                    B: int = BOOT_B, seed: int = BOOT_SEED) -> np.ndarray:
    """B circular-block-bootstrap replicates of stat(sample); the sample is
    a (B, T) matrix of resampled series and stat maps it to (B,)."""
    a = np.asarray(x, dtype=float)
    n = a.size
    blk = block or block_length(n)
    rng = np.random.default_rng(seed)
    nb = int(math.ceil(n / blk))
    starts = rng.integers(0, n, size=(B, nb))
    idx = (starts[:, :, None] + np.arange(blk)).reshape(B, -1)[:, :n] % n
    return np.asarray(stat(a[idx]), dtype=float)


def _newey_west_rows(m: np.ndarray, lag: int) -> np.ndarray:
    """Newey-West SE of the mean of every row of m (same formula as
    newey_west_se, vectorised over the bootstrap replicates)."""
    n = m.shape[1]
    e = m - m.mean(axis=1, keepdims=True)
    s = (e * e).sum(axis=1) / n
    for j in range(1, lag + 1):
        s += 2.0 * (1.0 - j / (lag + 1.0)) * (e[:, j:] * e[:, :-j]
                                              ).sum(axis=1) / n
    return np.sqrt(np.maximum(s, 1e-300) / n)


def studentized_block_ci(a: np.ndarray, lag: int, *, level: float = CI_LEVEL,
                         B: int = BOOT_B, seed: int = BOOT_SEED
                         ) -> Optional[List[float]]:
    """Studentized circular-block-bootstrap interval of the mean:
    t* = (mean* - mean) / SE_HAC*, CI = [mean - q_hi(t*) SE, mean - q_lo(t*)
    SE]. Chosen over the plain percentile interval because the latter
    under-covers (about 0.90-0.91 against 0.95 in the Monte Carlo of
    tests/test_measure_v4.py); this one gives about 0.93 for T >= 60."""
    n = a.size
    blk = block_length(n)
    rng = np.random.default_rng(seed)
    nb = int(math.ceil(n / blk))
    starts = rng.integers(0, n, size=(B, nb))
    idx = (starts[:, :, None] + np.arange(blk)).reshape(B, -1)[:, :n] % n
    sample = a[idx]
    t = (sample.mean(axis=1) - a.mean()) / _newey_west_rows(sample, lag)
    t = t[np.isfinite(t)]
    if t.size < 10:
        return None
    se = newey_west_se(a, lag)
    q_lo, q_hi = np.quantile(t, [(1 - level) / 2.0, 1 - (1 - level) / 2.0])
    return [float(a.mean() - q_hi * se), float(a.mean() - q_lo * se)]


def mde(se: float, alpha: float = ALPHA, power: float = POWER) -> float:
    """(z_{1-alpha/2} + z_power) * SE, SE = sigma_hat_HAC / sqrt(T)."""
    return float((sps.norm.ppf(1.0 - alpha / 2.0) + sps.norm.ppf(power))
                 * se)


def _insufficient(out: Dict[str, Any], reason: str) -> Dict[str, Any]:
    out.update(status="insufficient", reason=reason)
    return out


def mean_test(x: Iterable[float], *, lag: Optional[int] = None,
              alpha: float = ALPHA, power: float = POWER,
              level: float = CI_LEVEL, B: int = BOOT_B,
              seed: int = BOOT_SEED) -> Dict[str, Any]:
    """The measurement of a per-session series: mean, HAC SE and t, p-values,
    bootstrap CI, T and MDE. Never raises: T < 3, zero variance or only
    non-finite values give status "insufficient" with a reason."""
    raw = np.asarray(list(x), dtype=float)
    a = raw[np.isfinite(raw)]
    n = int(a.size)
    out: Dict[str, Any] = {
        "T": n, "n_dropped_nonfinite": int(raw.size - n),
        "mean": float(a.mean()) if n else None, "lag": None,
        "se_hac": None, "t": None, "p_one_sided": None,
        "p_two_sided": None, "ci_boot": None, "mde": None,
        "alpha": alpha, "power": power, "ci_level": level,
        "ci_hac_normal": None,
        "boot": {"B": B, "seed": seed, "block": block_length(n) if n else
                 None, "kind": "circular_block",
                 "interval": "studentized_percentile"},
        "regime": "inferential" if n >= T_INFERENTIAL else "descriptive",
        "status": "ok", "reason": None}
    if n < 3:
        return _insufficient(out, "T < 3")
    if float(np.ptp(a)) == 0.0:
        return _insufficient(out, "zero variance")
    L = hac_lag(n) if lag is None else int(lag)
    L = max(0, min(L, n - 1))
    se = newey_west_se(a, L)
    out["lag"] = L
    if not math.isfinite(se) or se <= 0.0:
        return _insufficient(out, "non-positive HAC variance")
    t = out["mean"] / se
    z = float(sps.norm.ppf(1 - (1 - level) / 2.0))
    ci = studentized_block_ci(a, L, level=level, B=B, seed=seed)
    out.update(se_hac=se, t=t, p_one_sided=float(sps.norm.sf(t)),
               p_two_sided=float(2.0 * sps.norm.sf(abs(t))),
               ci_boot=ci, ci_hac_normal=[out["mean"] - z * se,
                                          out["mean"] + z * se],
               mde=mde(se, alpha, power))
    return out


def benjamini_hochberg(pvals: Mapping[str, Optional[float]],
                       q: float = BH_Q) -> Dict[str, Dict[str, Any]]:
    """BH step-up: adjusted q-values (monotone) and the discovery flag at
    level q, over the endpoints with a finite p-value; others are omitted."""
    keys = [k for k, p in pvals.items()
            if p is not None and math.isfinite(p)]
    m = len(keys)
    if m == 0:
        return {}
    order = sorted(keys, key=lambda k: pvals[k])
    adj = [0.0] * m
    prev = 1.0
    for i in range(m - 1, -1, -1):
        prev = min(prev, pvals[order[i]] * m / (i + 1))
        adj[i] = prev
    return {k: {"p": float(pvals[k]), "q_bh": float(adj[i]),
                "discovery": bool(adj[i] <= q), "m": m}
            for i, k in enumerate(order)}


def wilson_interval(k: int, n: int, level: float = CI_LEVEL):
    if n <= 0:
        return None
    z = sps.norm.ppf(1 - (1 - level) / 2)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [max(0.0, c - h), min(1.0, c + h)]


def brier_score(p: Sequence[float], y: Sequence[int]) -> Dict[str, Any]:
    """Mean squared error of probability forecasts p against outcomes y in
    {0, 1}, with the bootstrap-free reference of the base rate."""
    pa, ya = np.asarray(p, float), np.asarray(y, float)
    ok = np.isfinite(pa) & np.isfinite(ya)
    pa, ya = pa[ok], ya[ok]
    n = int(pa.size)
    if n < 3:
        return {"n": n, "brier": None, "status": "insufficient",
                "reason": "n < 3"}
    base = float(ya.mean())
    return {"n": n, "brier": float(np.mean((pa - ya) ** 2)),
            "brier_climatology": base * (1 - base), "base_rate": base,
            "status": "ok", "reason": None}


def interval_coverage(lo: Sequence[float], hi: Sequence[float],
                      y: Sequence[float], nominal: float = CI_LEVEL
                      ) -> Dict[str, Any]:
    """Share of outcomes inside [lo, hi] against the nominal level, with the
    Wilson interval of the share."""
    l, h, v = (np.asarray(a, float) for a in (lo, hi, y))
    ok = np.isfinite(l) & np.isfinite(h) & np.isfinite(v)
    n = int(ok.sum())
    if n < 3:
        return {"n": n, "coverage": None, "nominal": nominal,
                "status": "insufficient", "reason": "n < 3"}
    k = int(((v[ok] >= l[ok]) & (v[ok] <= h[ok])).sum())
    return {"n": n, "covered": k, "coverage": k / n, "nominal": nominal,
            "ci_wilson": wilson_interval(k, n), "status": "ok",
            "reason": None}


def spearman_ic(score: pd.Series, fwd: pd.Series,
                min_n: int = MIN_CROSS_SECTION) -> Optional[float]:
    """Cross-sectional rank correlation (average ranks); None if the common
    support has fewer than min_n assets or a side is constant."""
    d = pd.concat([score, fwd], axis=1, keys=["s", "f"]).replace(
        [np.inf, -np.inf], np.nan).dropna()
    if len(d) < min_n:
        return None
    r = d.rank(method="average")
    if r["s"].nunique() < 2 or r["f"].nunique() < 2:
        return None
    return float(np.corrcoef(r["s"], r["f"])[0, 1])


def forward_returns(closes: pd.DataFrame, h: int) -> pd.DataFrame:
    """close[t+h] / close[t] - 1 at row t (NaN where t+h is not observed)."""
    return closes.shift(-h) / closes - 1.0


def ic_endpoint(scores: Mapping[str, pd.Series], fwd: pd.DataFrame, h: int
                ) -> Dict[str, Any]:
    """Mean IC over the sessions of `scores` (session -> asset series) with
    the HAC mean test, lag max(protocol lag, h - 1)."""
    ics = {}
    for d, s in scores.items():
        if d not in fwd.index:
            continue
        v = spearman_ic(s, fwd.loc[d])
        if v is not None:
            ics[d] = v
    series = pd.Series(ics, dtype=float).sort_index()
    n = len(series)
    lag = max(hac_lag(n), h - 1) if n else None
    out = mean_test(series.to_numpy(), lag=lag)
    out.update(horizon=h, n_sessions_scored=n,
               n_sessions_available=len(scores),
               mean_cross_section=None)
    return out


# ═════════════════════════════ ledger access ═════════════════════════════
def _connect_ro(path: Path) -> Optional[sqlite3.Connection]:
    path = Path(path)
    if not path.exists():
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _table(conn: sqlite3.Connection, sql: str) -> pd.DataFrame:
    try:
        return pd.read_sql_query(sql, conn)
    except Exception:                                  # noqa: BLE001
        return pd.DataFrame()


def read_ledger_tables(path: Path) -> Dict[str, pd.DataFrame]:
    conn = _connect_ro(path)
    if conn is None:
        raise FileNotFoundError(path)
    try:
        q = {
            "nav": "SELECT book, as_of, nav FROM nav_snapshots",
            "cycles": "SELECT as_of, book, epoch_id, status, config_hash, "
                      "prompt_hash, compiler_version, model_fingerprint, "
                      "detail FROM cycles",
            "epochs": "SELECT * FROM epochs",
            "fills": "SELECT book, session, qty, fill_price, "
                     "commission_usd, slippage_usd FROM fills",
            "risk": "SELECT as_of, book, kind, subject FROM risk_events",
            "waterfall": "SELECT as_of, book, ticker, w_core, steps "
                         "FROM waterfall",
            "features": "SELECT as_of, epoch_id, payload FROM features",
            "llm": "SELECT as_of, book, attempt, epoch_id, prompt_hash, "
                   "valid, violations, telemetry FROM llm_calls"}
        return {k: _table(conn, sql) for k, sql in q.items()}
    finally:
        conn.close()


def read_pulse_tables(path: Optional[Path]) -> Dict[str, pd.DataFrame]:
    conn = _connect_ro(Path(path)) if path else None
    if conn is None:
        return {}
    try:
        return {"runs": _table(conn, "SELECT session, bar_end, status, "
                               "n_scored, n_events, reference_as_of, detail "
                               "FROM pulse_runs"),
                "events": _table(conn, "SELECT session, bar_end, ticker, "
                                 "type FROM pulse_events")}
    finally:
        conn.close()


def closes_from_cache(path: Path, symbols: Sequence[str]) -> pd.DataFrame:
    """Daily closes of the symbols from the market cache (read-only)."""
    from agent.data.market_cache import read_daily
    cols = {}
    for s in symbols:
        df = read_daily(path, s)
        if not df.empty:
            cols[s] = df["Close"]
    out = pd.DataFrame(cols).sort_index()
    out.index = [str(i.date()) for i in out.index]
    return out


# ═════════════════════════════ returns ═══════════════════════════════════
def book_returns(tab: Dict[str, pd.DataFrame], books=BOOKS_V2
                 ) -> pd.DataFrame:
    """as_of, book, r_net, r_gross, cost, turnover, epoch (the epoch that
    decided the holdings, as in agent.report.book_returns)."""
    from agent.report import book_returns as _br
    net = _br(tab["nav"], tab["cycles"], tab["fills"], books)
    f = tab["fills"]
    if len(f):
        cost = (f["commission_usd"].astype(float)
                + f["slippage_usd"].astype(float))
        cost_by = cost.groupby([f["book"], f["session"]]).sum()
    else:
        cost_by = pd.Series(dtype=float)
    nav = tab["nav"].sort_values(["book", "as_of"]).copy()
    nav["prev_nav"] = nav.groupby("book")["nav"].shift(1)
    prev = nav.set_index(["book", "as_of"])["prev_nav"]
    rows = []
    for r in net.itertuples():
        c = float(cost_by.get((r.book, r.as_of), 0.0))
        pn = float(prev.get((r.book, r.as_of), np.nan))
        rows.append({"as_of": r.as_of, "book": r.book, "r": float(r.r),
                     "r_gross": float(r.r) + (c / pn if pn else np.nan),
                     "cost_usd": c, "turnover": float(r.turnover),
                     "epoch": r.epoch})
    return pd.DataFrame(rows, columns=["as_of", "book", "r", "r_gross",
                                       "cost_usd", "turnover", "epoch"])


def _diff(ret: pd.DataFrame, x: str, y: str, col: str = "r") -> pd.Series:
    if ret.empty:
        return pd.Series(dtype=float)
    w = ret.pivot(index="as_of", columns="book", values=col)
    if x not in w or y not in w:
        return pd.Series(dtype=float)
    return (w[x] - w[y]).dropna().sort_index()


def book_summary(r: pd.Series, turnover: pd.Series) -> Dict[str, Any]:
    """Sharpe / drawdown / turnover of one book, Sharpe with its block
    bootstrap CI (descriptive)."""
    from agent.report import book_stats
    r = r.astype(float)
    out = book_stats(r, turnover)
    out["sharpe_ci_boot"] = None
    if r.size >= 5 and float(np.ptp(r.to_numpy())) > 0:
        def sh(m):
            sd = m.std(axis=1, ddof=1)
            with np.errstate(divide="ignore", invalid="ignore"):
                return math.sqrt(252) * m.mean(axis=1) / sd
        v = block_bootstrap(r.to_numpy(), sh)
        v = v[np.isfinite(v)]
        if v.size:
            out["sharpe_ci_boot"] = [float(np.quantile(v, 0.025)),
                                     float(np.quantile(v, 0.975))]
    return out


# ═════════════════════════════ waterfall ═════════════════════════════════
def waterfall_contributions(wf: pd.DataFrame, next_ret: pd.DataFrame
                            ) -> Dict[str, pd.DataFrame]:
    """book -> DataFrame(index as_of, columns WF_STEPS + target_return):
    sum_i delta_{k,i} * r_i(t -> t+1) from the persisted waterfall rows
    (as_of, book, ticker, w_core, steps JSON). Sessions where a held asset
    lacks the next return are dropped (strict)."""
    out: Dict[str, pd.DataFrame] = {}
    if wf.empty:
        return out
    rows = []
    for r in wf.itertuples():
        steps = json.loads(r.steps) if isinstance(r.steps, str) else r.steps
        rec = {"as_of": r.as_of, "book": r.book, "ticker": r.ticker,
               "core": float(r.w_core)}
        for s in steps:
            rec[s["step"]] = float(s["delta"])
        rows.append(rec)
    long = pd.DataFrame(rows)
    for c in WF_STEPS:
        if c not in long:
            long[c] = 0.0
    long[list(WF_STEPS)] = long[list(WF_STEPS)].fillna(0.0)
    try:
        ret = next_ret.stack(future_stack=True)
    except TypeError:                                  # pandas < 2.1
        ret = next_ret.stack()
    key = list(zip(long["as_of"], long["ticker"]))
    long["ret"] = [ret.get(k, np.nan) for k in key]
    for b, g in long.groupby("book"):
        ok_dates = g.groupby("as_of")["ret"].apply(
            lambda s: bool(s.notna().all()))
        g = g[g["as_of"].isin(ok_dates[ok_dates].index)]
        if g.empty:
            continue
        contrib = g[list(WF_STEPS)].mul(g["ret"], axis=0)
        contrib["as_of"] = g["as_of"].to_numpy()
        daily = contrib.groupby("as_of").sum().sort_index()
        daily["target_return"] = daily[list(WF_STEPS)].sum(axis=1)
        out[str(b)] = daily
    return out


# ═════════════════════════════ scores ════════════════════════════════════
def score_series(tab: Dict[str, pd.DataFrame], epoch_id: str
                 ) -> Dict[str, Dict[str, pd.Series]]:
    """score name -> session -> asset series, read from the persisted
    waterfall and features (never recomputed)."""
    out: Dict[str, Dict[str, pd.Series]] = {s: {} for s in IC_SCORES}
    wf = tab["waterfall"]
    cyc = tab["cycles"]
    sessions = set(cyc[(cyc.epoch_id == epoch_id)]["as_of"])
    if not wf.empty:
        for (d, b), g in wf[wf.as_of.isin(sessions)].groupby(
                ["as_of", "book"]):
            if b not in ("A", "B"):
                continue
            vals = {}
            for r in g.itertuples():
                steps = {s["step"]: s for s in json.loads(r.steps)}
                if b == "A":
                    vals[r.ticker] = steps["g"]["value"] - float(r.w_core)
                else:
                    vals[r.ticker] = (steps["stance"]["value"]
                                      - steps["g"]["value"])
            out["a_tilt" if b == "A" else "elfo_tilt"][d] = pd.Series(vals)
    ft = tab["features"]
    if not ft.empty:
        for r in ft[ft.epoch_id == epoch_id].itertuples():
            doc = json.loads(r.payload)["features"]
            for name in ("S_H", "S_C"):
                out[name][r.as_of] = pd.Series({
                    t: (f.get(name) or {}).get("value")
                    for t, f in doc.items()}, dtype=float)
    return out


# ═════════════════════════════ reliability ═══════════════════════════════
def expected_sessions(first: str, last: str) -> List[str]:
    from agent.nyse import is_session
    days = pd.bdate_range(first, last)
    return [str(d.date()) for d in days if is_session(d.date())]


def _detail(s: Any) -> Dict[str, Any]:
    try:
        return json.loads(s) if isinstance(s, str) and s else {}
    except ValueError:
        return {}


def reliability(tab: Dict[str, pd.DataFrame], epoch: Mapping[str, Any],
                through: Optional[str], pulse: Dict[str, pd.DataFrame],
                incidents: Optional[Sequence[Mapping[str, Any]]],
                n_universe: Optional[int] = None) -> Dict[str, Any]:
    cyc = tab["cycles"]
    first = str(epoch["opened_as_of"])
    last = through or (str(cyc["as_of"].max()) if len(cyc) else first)
    exp = expected_sessions(first, last) if last >= first else []
    sub = cyc[(cyc.as_of >= first) & (cyc.as_of <= last)]
    by_day = {d: g for d, g in sub.groupby("as_of")}
    cls = {"complete": 0, "partial": 0, "noop_stale": 0,
           "noop_data_gate": 0, "halted": 0, "missing": 0}
    retries = recovered = 0
    for d in exp:
        g = by_day.get(d)
        if g is None:
            cls["missing"] += 1
            continue
        st = set(g["status"])
        if st == {"done"}:
            cls["complete"] += 1
        elif st == {"noop_stale"}:
            cls["noop_stale"] += 1
        elif st == {"noop_data_gate"}:
            cls["noop_data_gate"] += 1
        elif st == {"halted"}:
            cls["halted"] += 1
        else:
            cls["partial"] += 1
        for dt in g["detail"]:
            det = _detail(dt)
            retries = max(retries, int(det.get("attempt", 0)))
            recovered += int(bool(det.get("recovered_after_stale_attempts")))
    rep: Dict[str, Any] = {
        "window": [first, last], "expected_sessions": len(exp),
        "completed_sessions": cls["complete"], "sessions_by_outcome": cls,
        "noop_stale_max_attempt": retries,
        "book_cycles_recovered_after_noop_stale": recovered}
    # the LLM (book B)
    llm = tab["llm"]
    llm = llm[(llm.as_of >= first) & (llm.as_of <= last)] if len(llm) \
        else llm
    viol = [str(v) for v in llm["violations"]] if len(llm) else []
    fallbacks = tab["risk"]
    fallbacks = fallbacks[(fallbacks.kind == "llm_fallback")
                          & (fallbacks.as_of >= first)
                          & (fallbacks.as_of <= last)] if len(fallbacks) \
        else fallbacks
    subj = [str(s) for s in fallbacks["subject"]] if len(fallbacks) else []
    rep["llm"] = {
        "calls": int(len(llm)),
        "invalid_responses": int((llm["valid"] == 0).sum()) if len(llm)
        else 0,
        "timeouts": sum("Timeout" in v for v in viol),
        "unavailable": sum("Unavailable" in v for v in viol),
        "fallback_events": len(subj),
        "fallback_fingerprint_mismatch": sum(
            "fingerprint_mismatch" in s for s in subj),
        "fallback_timeouts": sum("Timeout" in s for s in subj),
        "fallback_invalid_output": sum("invalid_output" in s for s in subj)}
    # identity along the epoch
    ec = sub[sub.epoch_id == epoch["epoch_id"]] if len(sub) else sub
    fps = set()
    if len(llm):
        for t in llm["telemetry"]:
            fp = _detail(t).get("fingerprint")
            if fp:
                fps.add(fp)
    ident = {
        "config_hash": sorted(set(ec["config_hash"].dropna())),
        "prompt_hash": sorted(set(ec["prompt_hash"].dropna())),
        "compiler_version": sorted(set(ec["compiler_version"].dropna())),
        "cycle_model_fingerprint": sorted(set(
            ec["model_fingerprint"].dropna())),
        "observed_llm_fingerprints": sorted(fps),
        "epoch_row": {k: epoch.get(k) for k in (
            "config_hash", "prompt_hash", "model_fingerprint",
            "compiler_version")}}
    ident["stable"] = (len(ident["config_hash"]) <= 1
                       and len(ident["prompt_hash"]) <= 1
                       and len(ident["compiler_version"]) <= 1
                       and len(ident["observed_llm_fingerprints"]) <= 1)
    ident["model_pinned"] = bool(epoch.get("model_fingerprint"))
    rep["identity"] = ident
    # pulse
    runs = pulse.get("runs", pd.DataFrame())
    if len(runs):
        runs = runs[(runs.session >= first) & (runs.session <= last)]
        by = runs["status"].value_counts().to_dict()
        rep["pulse"] = {"bars_recorded": int(len(runs)),
                        "by_status": {k: int(v) for k, v in by.items()},
                        "partial_bars_discarded": int(
                            by.get("partial_discarded", 0)),
                        "stale_reference_bars": int(
                            by.get("stale_reference", 0))}
    else:
        rep["pulse"] = None
    # incidents
    if incidents is None:
        rep["incidents"] = None
    else:
        inc = [i for i in incidents
               if first <= str(i.get("ts", ""))[:10] <= last]
        rep["incidents"] = {
            "look_ahead_error": sum(i.get("kind") == "look_ahead_error"
                                    for i in inc),
            "job_exception": sum(i.get("kind") == "job_exception"
                                 for i in inc),
            "by_job": _count(i.get("job") for i in inc)}
    return rep


def _count(it: Iterable[Any]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for x in it:
        out[str(x)] = out.get(str(x), 0) + 1
    return out


def pulse_rates(pulse: Dict[str, pd.DataFrame], epoch: Mapping[str, Any],
                alpha_td: float, through: Optional[str]) -> Optional[Dict]:
    """Descriptive: events per scored ticker-bar with a Wilson interval,
    next to the configured alpha_td (not a test)."""
    runs, ev = pulse.get("runs"), pulse.get("events")
    if runs is None or not len(runs):
        return None
    first = str(epoch["opened_as_of"])
    last = through or str(runs["session"].max())
    r = runs[(runs.session >= first) & (runs.session <= last)
             & runs.status.isin(["done", "no_calibration"])]
    n = int(r["n_scored"].fillna(0).sum())
    out: Dict[str, Any] = {"ticker_bars_scored": n, "alpha_td": alpha_td,
                           "note": "descriptive; nominal-level definition "
                                   "in models/pulse/calibration.py",
                           "by_type": {}}
    if ev is not None and len(ev):
        e = ev[(ev.session >= first) & (ev.session <= last)
               & ev.ticker.notna()]
        for typ, g in e.groupby("type"):
            k = int(len(g))
            out["by_type"][typ] = {
                "events": k, "rate_per_ticker_bar": k / n if n else None,
                "ci_wilson": wilson_interval(k, n)}
    return out


# ═════════════════════════════ reproducibility ═══════════════════════════
VOLATILE = {"llm_calls": {"telemetry"}, "heartbeat": None,
            "epochs": {"params"}}


def ledger_digest(path: Path) -> Dict[str, Any]:
    """Deterministic digest of a ledger: every table, rows ordered by all
    columns, without the wall-clock columns (llm_calls.telemetry latency,
    epochs.params opened_utc, the heartbeat table)."""
    conn = _connect_ro(Path(path))
    if conn is None:
        raise FileNotFoundError(path)
    tables: Dict[str, str] = {}
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "ORDER BY name")]
        for t in names:
            drop = VOLATILE.get(t, set())
            if drop is None:
                continue
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info('{t}')")
                    if r[1] not in drop]
            order = ", ".join(f'"{c}"' for c in cols)
            sel = ", ".join(f'"{c}"' for c in cols)
            h = hashlib.sha256()
            for row in conn.execute(
                    f'SELECT {sel} FROM "{t}" ORDER BY {order}'):
                h.update(repr(tuple(row)).encode())
            tables[t] = h.hexdigest()
    finally:
        conn.close()
    total = hashlib.sha256(json.dumps(tables, sort_keys=True).encode())
    return {"sha256": total.hexdigest(), "tables": tables}


def compare_ledgers(a: Path, b: Path) -> Dict[str, Any]:
    da, db = ledger_digest(a), ledger_digest(b)
    names = sorted(set(da["tables"]) | set(db["tables"]))
    diff = [t for t in names if da["tables"].get(t) != db["tables"].get(t)]
    return {"identical": da["sha256"] == db["sha256"],
            "sha256_a": da["sha256"], "sha256_b": db["sha256"],
            "differing_tables": diff}


# ═════════════════════════════ epoch assembly ════════════════════════════
def config_consistency(epoch: Mapping[str, Any], cfg, proto: Mapping[str, Any]
                       ) -> Dict[str, Any]:
    """Does the epoch row agree with the current configuration and with the
    hashes registered in the protocol? The protocol registers the config hash
    with `pinned_fingerprint: null` (`hashes.config_pre_pin`): the pin is an
    operational step before the first cycle, the effective hash is the
    epoch's own."""
    from agent.config import epoch_config_hash

    def with_pin(fp):
        return cfg.model_copy(update={"llm": cfg.llm.model_copy(
            update={"pinned_fingerprint": fp})})
    pre = epoch_config_hash(with_pin(None))
    eff = epoch_config_hash(with_pin(epoch.get("model_fingerprint")))
    reg = (proto.get("hashes") or {}).get("config_pre_pin")
    return {"protocol_version": proto.get("version"),
            "config_pre_pin_matches_protocol": pre == reg,
            "epoch_config_hash_matches_current_config":
            eff == epoch.get("config_hash")}


def _row(eid: str, series: pd.Series, **extra) -> Dict[str, Any]:
    out = mean_test(series.to_numpy())
    out.update(id=eid, **ENDPOINTS.get(eid, {}), **extra)
    return out


def measure_epoch(tab: Dict[str, pd.DataFrame], epoch: Mapping[str, Any],
                  ret: pd.DataFrame, cutoff: str,
                  closes: Optional[pd.DataFrame] = None,
                  pulse: Optional[Dict[str, pd.DataFrame]] = None,
                  incidents: Optional[Sequence[Mapping[str, Any]]] = None,
                  through: Optional[str] = None,
                  alpha_td: float = 0.005, cfg=None,
                  proto: Optional[Mapping[str, Any]] = None
                  ) -> Dict[str, Any]:
    eid = epoch["epoch_id"]
    er = ret[ret.epoch == eid] if len(ret) else ret
    post = er[er.as_of > cutoff] if len(er) else er
    pre = er[er.as_of <= cutoff] if len(er) else er
    pulse = pulse or {}
    out: Dict[str, Any] = {
        "epoch_id": eid, "opened_as_of": epoch["opened_as_of"],
        "n_sessions_post_cutoff": int(post.as_of.nunique()) if len(post)
        else 0, "n_sessions_pre_cutoff": int(pre.as_of.nunique())
        if len(pre) else 0}
    endpoints: List[Dict[str, Any]] = []
    for (x, y) in CONTRASTS:
        endpoints.append(_row(CONTRAST_ENDPOINT[(x, y)],
                              _diff(post, x, y), contrast=f"{x}-{y}"))
    endpoints.append(_row("E1", _diff(post, "B", "A", "r_gross"),
                          contrast="B-A gross"))
    endpoints.append(_row("E2", _diff(pre, "B", "A"), contrast="B-A pre"))
    # waterfall decomposition (descriptive rows + the E3 endpoint)
    decomposition: Dict[str, Any] = {"status": "no_asset_returns",
                                     "books": {}, "contrast_B_minus_A": {}}
    if closes is not None and not closes.empty and not tab["waterfall"].empty:
        nxt = (closes.shift(-1) / closes - 1.0)
        wf = tab["waterfall"]
        cyc = tab["cycles"]
        sess = set(cyc[cyc.epoch_id == eid]["as_of"])
        wf = wf[wf.as_of.isin(sess) & (wf.as_of > cutoff)]
        contrib = waterfall_contributions(wf, nxt)
        decomposition["status"] = "ok"
        for b, df in contrib.items():
            decomposition["books"][b] = {
                s: mean_test(df[s].to_numpy())
                for s in (*WF_STEPS, "target_return")}
        if "A" in contrib and "B" in contrib:
            common = contrib["A"].index.intersection(contrib["B"].index)
            for s in (*WF_STEPS, "target_return"):
                d = (contrib["B"].loc[common, s]
                     - contrib["A"].loc[common, s])
                decomposition["contrast_B_minus_A"][s] = mean_test(
                    d.to_numpy())
            d = (contrib["B"].loc[common, "stance"]
                 - contrib["A"].loc[common, "stance"])
            endpoints.append(_row("E3", d, contrast="stance B-A"))
    # predictive quality
    quality: Dict[str, Any] = {"status": "no_asset_returns"}
    if closes is not None and not closes.empty:
        quality = {"status": "ok", "ic": {}}
        scores = score_series(tab, eid)
        for name in IC_SCORES:
            sc = {d: s for d, s in scores[name].items() if d > cutoff}
            for h in IC_HORIZONS:
                row = ic_endpoint(sc, forward_returns(closes, h), h)
                row.update(id=f"IC:{name}:h{h}",
                           **ENDPOINTS[f"IC:{name}:h{h}"], score=name)
                quality["ic"][f"{name}:h{h}"] = row
                endpoints.append(row)
    quality["brier"] = {"status": "not_applicable",
                        "reason": "Elfo v2 persists no probabilistic "
                                  "forecast (functions brier_score and "
                                  "interval_coverage are available)"}
    quality["pulse_alarm_rates"] = pulse_rates(pulse, epoch, alpha_td,
                                               through)
    # multiplicity: one BH family over the secondary endpoints
    fam = {e["id"]: e["p_two_sided"] for e in endpoints
           if e["kind"] == "secondary"}
    bh = benjamini_hochberg(fam)
    for e in endpoints:
        e["bh"] = bh.get(e["id"])
        descriptive = e["regime"] == "descriptive"
        e["decision"] = "descriptive" if descriptive else (
            "bh_discovery" if (e["bh"] and e["bh"]["discovery"]
                               and e["kind"] == "secondary") else
            "no_discovery" if e["kind"] == "secondary" else "estimate")
        if descriptive and e["bh"]:
            e["bh"] = {**e["bh"], "discovery": None}
    out["endpoints"] = endpoints
    out["bh_family"] = {"q": BH_Q, "m": len(bh), "p": "two-sided",
                        "members": sorted(bh)}
    out["decomposition"] = decomposition
    out["predictive_quality"] = quality
    out["books"] = {
        b: {name: book_summary(part.r, part.turnover)
            for name, part in (("all", er[er.book == b]),
                               ("post", post[post.book == b]))}
        for b in BOOKS_V2 if len(er) and (er.book == b).any()}
    out["reliability"] = reliability(tab, epoch, through, pulse, incidents)
    if cfg is not None and proto is not None:
        out["reliability"]["identity"]["consistency"] = config_consistency(
            epoch, cfg, proto)
    return out


def build_measure(ledger_path: Path, *, cfg=None, protocol=None,
                  cache_path: Optional[Path] = None,
                  intraday_path: Optional[Path] = None,
                  incidents_path: Optional[Path] = None,
                  repro_ledger: Optional[Path] = None,
                  through: Optional[str] = None,
                  closes: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
    from agent.config import load_config_v2
    from agent.protocol import load_protocol_v2
    cfg = cfg or load_config_v2()
    proto = protocol or load_protocol_v2(cfg)
    cutoff = str(cfg.protocol.llm_training_cutoff)
    tab = read_ledger_tables(Path(ledger_path))
    ret = book_returns(tab)
    if closes is None and cache_path is not None and Path(cache_path).exists():
        closes = closes_from_cache(Path(cache_path), list(cfg.symbols))
    pulse = read_pulse_tables(intraday_path)
    incidents = None
    if incidents_path and Path(incidents_path).exists():
        incidents = [json.loads(line) for line in
                     Path(incidents_path).read_text().splitlines()
                     if line.strip()]
    rep: Dict[str, Any] = {
        "ledger": str(ledger_path),
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "protocol": {"version": proto.get("version"),
                     "hash": _protocol_hash(cfg)},
        "rules": ANALYSIS_RULES,
        "constants": {"alpha": ALPHA, "power": POWER, "ci_level": CI_LEVEL,
                      "bh_q": BH_Q, "t_inferential": T_INFERENTIAL,
                      "boot_B": BOOT_B, "boot_seed": BOOT_SEED,
                      "ic_horizons": list(IC_HORIZONS),
                      "ic_scores": list(IC_SCORES)},
        "inputs": {"market_cache": bool(closes is not None
                                        and not closes.empty),
                   "intraday": bool(pulse), "incidents":
                   incidents is not None},
        "epochs": []}
    for e in tab["epochs"].sort_values("opened_as_of").to_dict("records"):
        rep["epochs"].append(measure_epoch(
            tab, e, ret, cutoff, closes, pulse, incidents, through,
            cfg.pulse.alpha_td, cfg, proto))
    rep["reproducibility"] = (
        {**compare_ledgers(Path(ledger_path), Path(repro_ledger)),
         "status": "compared"} if repro_ledger else
        {"status": "not_tested",
         "digest": ledger_digest(Path(ledger_path))["sha256"],
         "how": "re-run on the same frozen inputs and compare: "
                "python -m agent.measure_v4 reproduce --a L1 --b L2"})
    return rep


def _protocol_hash(cfg) -> Optional[str]:
    from agent.config import file_sha256
    from agent.protocol import protocol_v2_path
    path = protocol_v2_path(cfg)
    return file_sha256(path) if path.exists() else None


ANALYSIS_RULES = [
    "One primary endpoint (P1). Every secondary endpoint carries a "
    "confirmatory/exploratory label fixed in the protocol and goes through "
    "one Benjamini-Hochberg family (q = 0.10, two-sided p).",
    "With T < 60 the report is descriptive: it always prints T and the MDE, "
    "and no discovery flag is produced.",
    "No decision to stop or modify the epoch is taken from intermediate "
    "results; the epoch ends on the calendar fixed in the protocol.",
    "There is no success threshold of the project: edge = 0 +- X is a valid "
    "result. The measure is the estimate, its interval, T and the MDE.",
]


# ═════════════════════════════ rendering ═════════════════════════════════
def _bps(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 1e4:+.2f}"


def _num(x: Optional[float], f: str = "{:.3f}") -> str:
    return "—" if x is None or (isinstance(x, float) and not math.isfinite(
        x)) else f.format(x)


def _endpoint_row(ep: Dict[str, Any]) -> str:
    ic = ep["id"].startswith("IC:")

    def sc(v):
        return _num(v, "{:+.4f}") if ic else _bps(v)
    ci = ep["ci_boot"]
    ci_s = "—" if ci is None else "[" + sc(ci[0]) + ", " + sc(ci[1]) + "]"
    state = ep["regime"]
    if ep["status"] != "ok":
        state += " / " + ep["status"] + " (" + str(ep["reason"]) + ")"
    lag = ep["lag"] if ep["lag"] is not None else "—"
    q = _num(ep["bh"]["q_bh"]) if ep["bh"] else "—"
    cells = [ep["id"], ep["kind"], ep["label"], str(ep["T"]), sc(ep["mean"]),
             sc(ep["se_hac"]), str(lag), _num(ep["t"], "{:+.2f}"),
             _num(ep["p_two_sided"]), ci_s, sc(ep["mde"]), q, state]
    return "| " + " | ".join(cells) + " |"


def render_markdown(m: Dict[str, Any]) -> str:
    L = ["## Livello di misura (protocollo v4)", "",
         "Misura, non verdetto. Edge = 0 ± X è un risultato valido; non "
         "esiste alcuna soglia di successo.", ""]
    L += [f"- {r}" for r in m["rules"]]
    L.append("")
    for e in m["epochs"]:
        L += [f"### Epoca `{e['epoch_id']}` — sessioni dopo il cutoff: "
              f"{e['n_sessions_post_cutoff']}", "",
              "Unità: bps per sessione (rendimenti) o IC puro (correlazione).",
              "", "| id | tipo | etichetta | T | media | SE HAC | lag | t | "
              "p (2 code) | IC boot 95% | MDE | q BH | regime |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for ep in e["endpoints"]:
            L.append(_endpoint_row(ep))
        L.append("")
        if e["predictive_quality"]["status"] != "ok":
            L += ["Qualità predittiva (IC) e scomposizione della cascata "
                  "**non calcolate**: servono i rendimenti degli asset "
                  "(`--market-cache`).", ""]
        rel = e["reliability"]
        L += ["**Affidabilità operativa**", "",
              f"- Sessioni attese {rel['expected_sessions']}, complete "
              f"{rel['completed_sessions']}; esiti: "
              f"{rel['sessions_by_outcome']}",
              f"- noop_stale: tentativo massimo "
              f"{rel['noop_stale_max_attempt']}; cicli recuperati "
              f"{rel['book_cycles_recovered_after_noop_stale']}",
              f"- LLM: {rel['llm']}",
              f"- Identità: stabile={rel['identity']['stable']}, modello "
              f"pinnato={rel['identity']['model_pinned']}, fingerprint "
              f"osservati {rel['identity']['observed_llm_fingerprints']}",
              f"- Pulse: {rel['pulse']}",
              f"- Incidenti: {rel['incidents']}", ""]
    r = m["reproducibility"]
    L.append(f"**Riproducibilità**: {r['status']}"
             + (f", identici={r['identical']}" if "identical" in r else ""))
    return "\n".join(L) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Elfo protocol v4 measurement")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("report")
    rp.add_argument("--ledger", required=True)
    rp.add_argument("--intraday", default=None)
    rp.add_argument("--market-cache", default=None)
    rp.add_argument("--incidents", default=None)
    rp.add_argument("--repro-ledger", default=None)
    rp.add_argument("--through", default=None)
    rp.add_argument("--out", default=None)
    rc = sub.add_parser("reproduce")
    rc.add_argument("--a", required=True)
    rc.add_argument("--b", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "reproduce":
        out = compare_ledgers(Path(args.a), Path(args.b))
        print(json.dumps(out, indent=2))
        return 0 if out["identical"] else 1
    m = build_measure(
        Path(args.ledger), cache_path=args.market_cache and Path(
            args.market_cache), intraday_path=args.intraday and Path(
            args.intraday), incidents_path=args.incidents and Path(
            args.incidents), repro_ledger=args.repro_ledger and Path(
            args.repro_ledger), through=args.through)
    out_dir = Path(args.out) if args.out else Path(args.ledger).with_name(
        Path(args.ledger).stem + "_measure")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "measure_v4.json").write_text(
        json.dumps(m, indent=2, default=str) + "\n")
    (out_dir / "measure_v4.md").write_text(render_markdown(m))
    print(str(out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
