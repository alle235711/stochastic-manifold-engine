"""
agent/measure_timing_v4.py — "timing vs buy-and-hold" endpoint family (S-TIMING)
================================================================================
Pre-registered secondary family of the Elfo protocol v4 (amendment of
2026-11-05, before any v4 cycle). MEASUREMENT ONLY: nothing here is read by the
decision path, and there is no pass/fail anywhere ("timing = 0 +- X" is a valid
result).

Each book b is measured against an equal-weight buy-and-hold (EW-BH) of the
same frozen universe, started with 1/N in every asset at the close preceding
the first session of the epoch and never rebalanced (weights drift).

Definitions (arithmetic, not compounded). Session t = 1..T, asset i = 1..N:
  r_it     simple close-to-close return, from the adjusted daily closes of the
           market cache (the NAV's own price source: measure_v4.closes_from_cache)
  w_bit    signed weight held during session t = q_it * P_i,t-1 / NAV_b,t-1,
           with q_it the quantity AFTER the fills of the open of t (cumulated
           fills of the ledger). This is the position decided at the close of
           t-1 and earning the close-to-close return of t. Shorts (w < 0) are
           supported.
  wBH_it   EW-BH weight (normalised wealth shares of the drifting portfolio)
  a_it     = w_bit - wBH_it ; abar_i = mean_t a_it ; rbar_i = mean_t r_it ;
  Abar = mean_i abar_i ; Rbar = mean_i rbar_i.

Exact identity (algebra, no estimation):
  G = sum_t sum_i a_it r_it = EXPOSURE + SELECTION + TIMING
  EXPOSURE  = T N Abar Rbar
  SELECTION = T sum_i (abar_i - Abar)(rbar_i - Rbar)
  TIMING    = sum_t tau_t,  tau_t = sum_i (a_it - abar_i) r_it
because sum_t (a_it - abar_i) = 0.

Reconciliation with the ledger. The ledger fills at the OPEN of t, so the NAV
return is not sum_i w_it r_it. Exactly (cash and positions of the ledger):
  NAV_t - NAV_t-1 = sum_i q_it (P_it - P_i,t-1)            -> sum_i w_it r_it
                  + sum_i dq_it (P_i,t-1 - open_it)        -> EXECUTION
                  - sum_i (commission_it + slippage_it)    -> COSTS
with dq_it the signed fill quantity and open_it the recorded fill reference
price (the intraday price for the protective exits of book X). So
  sum_t (R_bt - RBH_t) = EXPOSURE + SELECTION + TIMING + EXECUTION + COSTS
(five terms, residual of the check reported as `reconciliation_residual`).
EXECUTION and COSTS are descriptive and NOT in the inferential family.

Inference: only the session series tau_t, with the EXISTING estimators of
agent.measure_v4.mean_test (Newey-West HAC, studentized block bootstrap CI,
MDE; T < 60 is descriptive). Family S-TIMING = books B, A, A0, C, X, H, its
own Benjamini-Hochberg family (q = 0.10, two-sided p), separate from the
secondary family of measure_v4. Caveat: abar_i is a FULL-SAMPLE mean, so tau
is demeaned with an estimate (bias O(1/T)): with few sessions TIMING is
slightly biased towards 0 under persistent weights.

Pure computation: numpy core (`decompose`, `ew_bh_weights`); `build_timing`
only reshapes already-loaded ledger tables (no file or database access).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

TIMING_BOOKS = ("B", "A", "A0", "C", "X", "H")
FAMILY_ID = "S-TIMING"
FILL_COLUMNS = ("book", "ticker", "session", "qty", "open_price",
                "commission_usd", "slippage_usd")
TERMS = ("exposure", "selection", "timing", "execution", "costs")
DISCLAIMER = ("Misura descrittiva su portafogli simulati: nessuna soglia di "
              "successo; timing = 0 ± X è un risultato valido.")
CAVEATS = [
    "abar_i is a full-sample mean (bias O(1/T) in TIMING).",
    "EXPOSURE and SELECTION use the same sample means: with T < 60 they are "
    "descriptive only.",
    "EXECUTION (open-vs-previous-close gap on the traded quantity) and COSTS "
    "are descriptive, outside the inferential family.",
    "Returns come from the adjusted daily closes of the market cache: a "
    "re-adjustment during the epoch changes r_it retroactively.",
]


# ═════════════════════════ pure numpy core ═══════════════════════════════
def ew_bh_weights(R: np.ndarray) -> np.ndarray:
    """Weights of the never-rebalanced 1/N portfolio held DURING each session.

    R: (T, N) simple returns. Row t is the weight vector at the start of
    session t (row 0 = 1/N); it drifts with the cumulated returns."""
    R = np.asarray(R, float)
    T, N = R.shape
    growth = np.vstack([np.ones((1, N)), np.cumprod(1.0 + R, axis=0)[:-1]])
    return growth / growth.sum(axis=1, keepdims=True)


def decompose(W: np.ndarray, R: np.ndarray,
              WBH: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """EXPOSURE / SELECTION / TIMING of G = sum a_it r_it. W, R: (T, N).

    Returns the three terms, G, the per-session series tau_t and the
    per-asset table; `identity_residual` = G - (E + S + Tm)."""
    W = np.asarray(W, float)
    R = np.asarray(R, float)
    if W.shape != R.shape or W.ndim != 2:
        raise ValueError("W and R must be (T, N) of the same shape")
    T, N = R.shape
    BH = ew_bh_weights(R) if WBH is None else np.asarray(WBH, float)
    a = W - BH
    abar, rbar = a.mean(axis=0), R.mean(axis=0)
    Abar, Rbar = abar.mean(), rbar.mean()
    G = float((a * R).sum())
    exposure = float(T * N * Abar * Rbar)
    selection = float(T * np.sum((abar - Abar) * (rbar - Rbar)))
    tau = ((a - abar) * R).sum(axis=1)
    timing = float(tau.sum())
    return {"T": T, "N": N, "G": G, "exposure": exposure,
            "selection": selection, "timing": timing, "tau": tau,
            "identity_residual": G - (exposure + selection + timing),
            "abar": abar, "rbar": rbar,
            "static_term": T * abar * rbar,
            "timing_term": ((a - abar) * R).sum(axis=0),
            "bh_return": (BH * R).sum(axis=1)}


# ═════════════════════ ledger tables -> panels ═══════════════════════════
def _book_panel(nav_b, fills_b, closes, symbols: Sequence[str],
                sessions: Sequence[str]) -> Optional[Dict[str, Any]]:
    """Weights, returns and the ledger terms of one book on `sessions`
    (as_of strings with a return: each needs the previous NAV snapshot)."""
    import pandas as pd
    nav = nav_b.sort_values("as_of").reset_index(drop=True)
    dates = list(nav["as_of"])
    navv = dict(zip(nav["as_of"], nav["nav"].astype(float)))
    prev = {d: dates[i - 1] for i, d in enumerate(dates) if i > 0}
    ix = {s: k for k, s in enumerate(symbols)}
    f = fills_b.sort_values("session") if len(fills_b) else fills_b
    T, N = len(sessions), len(symbols)
    W, R = np.zeros((T, N)), np.zeros((T, N))
    execu, cost, rnet = np.zeros(T), np.zeros(T), np.zeros(T)
    q = np.zeros(N)
    fi = 0
    rows = list(f.itertuples()) if len(f) else []
    # quantity held before the first selected session
    for k, s in enumerate(sessions):
        p = prev.get(s)
        if p is None or p not in closes.index or s not in closes.index:
            return None
        while fi < len(rows) and rows[fi].session <= s:
            r = rows[fi]
            if r.ticker in ix:
                dq = float(r.qty)
                q[ix[r.ticker]] += dq
                if r.session == s:
                    P0 = float(closes.at[p, r.ticker])
                    execu[k] += dq * (P0 - float(r.open_price)) / navv[p]
                    cost[k] -= (float(r.commission_usd)
                                + float(r.slippage_usd)) / navv[p]
            fi += 1
        P0 = closes.loc[p, list(symbols)].to_numpy(float)
        P1 = closes.loc[s, list(symbols)].to_numpy(float)
        if not (np.isfinite(P0).all() and np.isfinite(P1).all()):
            return None
        R[k] = P1 / P0 - 1.0
        W[k] = q * P0 / navv[p]
        rnet[k] = navv[s] / navv[p] - 1.0
    return {"W": W, "R": R, "execution": execu, "costs": cost,
            "r_net": rnet}


def book_timing(panel: Mapping[str, Any], symbols: Sequence[str]
                ) -> Dict[str, Any]:
    from agent.measure_v4 import mean_test
    d = decompose(panel["W"], panel["R"])
    ex, co = float(panel["execution"].sum()), float(panel["costs"].sum())
    r_net = panel["r_net"]
    r_bh = d["bh_return"]
    net_active = float((r_net - r_bh).sum())
    five = d["exposure"] + d["selection"] + d["timing"] + ex + co
    test = mean_test(d["tau"])
    return {
        "T": d["T"], "N": d["N"], "gross_active": d["G"],
        "exposure": d["exposure"], "selection": d["selection"],
        "timing": d["timing"], "execution": ex, "costs": co,
        "net_active": net_active,
        "identity_residual": d["identity_residual"],
        "reconciliation_residual": net_active - five,
        "mean_tau": float(d["tau"].mean()), "timing_test": test,
        "net_compounded": float(np.prod(1 + r_net) - 1),
        "bh_compounded": float(np.prod(1 + r_bh) - 1),
        "x_compounded": float((np.prod(1 + r_net) - 1)
                              - (np.prod(1 + r_bh) - 1)),
        "mean_gross_exposure": float(np.abs(panel["W"]).sum(axis=1).mean()),
        "per_asset": [{"ticker": t, "abar": float(d["abar"][i]),
                       "rbar": float(d["rbar"][i]),
                       "static_term": float(d["static_term"][i]),
                       "timing_term": float(d["timing_term"][i])}
                      for i, t in enumerate(symbols)],
    }


def build_timing(tab: Mapping[str, Any], ret, closes, symbols: Sequence[str],
                 epoch_id: str, cutoff: str, fills=None) -> Dict[str, Any]:
    """S-TIMING of one epoch. `tab`: measure_v4.read_ledger_tables output,
    `ret`: measure_v4.book_returns, `closes`: daily closes (index as_of
    strings, columns tickers), `fills`: the ledger `fills` rows WITH ticker
    and open_price (see FILL_COLUMNS; `tab["fills"]` has neither)."""
    from agent.measure_v4 import BH_Q, benjamini_hochberg
    out: Dict[str, Any] = {
        "family": FAMILY_ID, "books": {}, "caveats": CAVEATS,
        "disclaimer": DISCLAIMER, "status": "ok", "reason": None,
        "bh_family": {"q": BH_Q, "p": "two-sided", "members": [], "m": 0}}
    if closes is None or getattr(closes, "empty", True):
        return {**out, "status": "no_asset_returns",
                "reason": "daily closes (--market-cache) not provided"}
    if fills is None:
        return {**out, "status": "no_fills",
                "reason": "ledger fills with ticker/open_price not provided"}
    miss = [s for s in symbols if s not in closes.columns]
    if miss:
        return {**out, "status": "missing_prices",
                "reason": f"no closes for {len(miss)} symbols of the "
                          f"universe (first: {miss[:3]})"}
    er = ret[(ret.epoch == epoch_id) & (ret.as_of > cutoff)] if len(ret) \
        else ret
    for b in TIMING_BOOKS:
        rb = er[er.book == b] if len(er) else er
        if rb.empty:
            continue
        sessions = sorted(rb["as_of"])
        panel = _book_panel(tab["nav"][tab["nav"].book == b],
                            fills[fills.book == b],
                            closes, list(symbols), sessions)
        if panel is None:
            out["books"][b] = {"status": "missing_prices",
                               "reason": "a close of the universe is "
                                         "missing on a session"}
            continue
        out["books"][b] = {"status": "ok", **book_timing(panel, symbols)}
    pv = {f"TM:{b}": v["timing_test"]["p_two_sided"]
          for b, v in out["books"].items() if v.get("status") == "ok"}
    bh = benjamini_hochberg(pv)
    for b, v in out["books"].items():
        if v.get("status") != "ok":
            continue
        e = bh.get(f"TM:{b}")
        desc = v["timing_test"]["regime"] == "descriptive"
        v["bh"] = {**e, "discovery": None} if (e and desc) else e
        v["decision"] = "descriptive" if desc else (
            "bh_discovery" if e and e["discovery"] else "no_discovery")
    out["bh_family"] = {"q": BH_Q, "p": "two-sided", "m": len(bh),
                        "members": sorted(bh)}
    return out


def per_asset_rows(timing: Mapping[str, Any], epoch_id: str
                   ) -> List[Dict[str, Any]]:
    return [{"epoch": epoch_id, "book": b, **row}
            for b, v in timing.get("books", {}).items()
            if v.get("status") == "ok" for row in v["per_asset"]]


# ═════════════════════════════ rendering ═════════════════════════════════
def _bp(x: Optional[float]) -> str:
    return "—" if x is None or not np.isfinite(x) else f"{x * 1e4:+.1f}"


def render_markdown(timing: Mapping[str, Any]) -> str:
    L = ["#### Timing vs buy-and-hold equal-weight (famiglia S-TIMING)", "",
         timing["disclaimer"], ""]
    if timing["status"] != "ok":
        return "\n".join(L + [f"Non calcolata: {timing['reason']}", ""])
    L += ["Unità: punti base di NAV, somma sulle sedute (aritmetica). "
          "G = ESPOSIZIONE + SELEZIONE + TIMING; netto = G + ESECUZIONE + "
          "COSTI.", "",
          "| book | T | G | esposizione | selezione | timing | esecuzione | "
          "costi | netto | residuo ricon. | x composto (bps) |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for b, v in timing["books"].items():
        if v.get("status") != "ok":
            L.append(f"| {b} | — | {v['reason']} |" + " |" * 8)
            continue
        L.append(f"| {b} | {v['T']} | {_bp(v['gross_active'])} | "
                 f"{_bp(v['exposure'])} | {_bp(v['selection'])} | "
                 f"{_bp(v['timing'])} | {_bp(v['execution'])} | "
                 f"{_bp(v['costs'])} | {_bp(v['net_active'])} | "
                 f"{v['reconciliation_residual']:.1e} | "
                 f"{_bp(v['x_compounded'])} |")
    L += ["", "Endpoint inferenziale: media di τ_t (bps/seduta), SE HAC, "
          "IC bootstrap, MDE.", "",
          "| id | T | media τ | SE HAC | t | p (2 code) | IC boot 95% | "
          "MDE | q BH | regime |", "|---|---|---|---|---|---|---|---|---|---|"]
    for b, v in timing["books"].items():
        if v.get("status") != "ok":
            continue
        t = v["timing_test"]
        ci = t["ci_boot"]
        ci_s = "—" if ci is None else f"[{_bp(ci[0])}, {_bp(ci[1])}]"
        q = "—" if not v.get("bh") else f"{v['bh']['q_bh']:.3f}"
        state = t["regime"] + ("" if t["status"] == "ok" else
                               f" / {t['status']} ({t['reason']})")
        tt = "—" if t["t"] is None else f"{t['t']:+.2f}"
        pp = "—" if t["p_two_sided"] is None else f"{t['p_two_sided']:.3f}"
        L.append(f"| TM:{b} | {t['T']} | {_bp(t['mean'])} | "
                 f"{_bp(t['se_hac'])} | {tt} | {pp} | {ci_s} | "
                 f"{_bp(t['mde'])} | {q} | {state} |")
    L += ["", f"Famiglia BH propria (q = {timing['bh_family']['q']}, "
          f"m = {timing['bh_family']['m']}), separata da quella di "
          "measure_v4. Cautele: " + " ".join(timing["caveats"]), ""]
    return "\n".join(L)
