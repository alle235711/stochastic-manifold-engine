"""
risk_gate.py — the deterministic risk gate, identical for books C, A, B
(blueprint §2.7). Pure.
================================================================================
Admissible set
    K = { 0 <= w_i <= min(w_max, l_i);  sum_{i in c} w_i <= budget for every
          cluster c;  sum w_i <= G;  sqrt(252 w' Sigma_1 w) <= sigma* }
with the liquidity cap l_i = w_max min(1, 30 bps / sp_i).

Projection (sequential, every step only scales weights down):
    1. clip to the box;  2. rescale every cluster above its budget;
    3. rescale the gross;  4. rescale by min(1, sigma*/sigma(w)).
Turnover: if w_cur in K, w_fin = w_cur + theta (w_K - w_cur) with
theta = min(1, T_max / ||w_K - w_cur||_1) (a convex combination, so it stays
in K); if w_cur not in K, w_fin = w_K (de-risking beats the turnover cap).

Final steps, in order: minimum-trade rule (target 0 always allowed), the
participation cap |trade| <= 1% ADV, whole shares rounded toward zero, then
a new check of K: if violated (the vol constraint is not monotone in single
weights when correlations are negative) the weights are re-projected and
re-rounded; if rounding leaves the shares unchanged, one share of the
largest weight is removed. The loop is bounded (assert).

Kill switch: drawdown from peak >= D_kill -> target 0 on the whole book
(participation cap waived) and the book halts (re-armed only from the CLI).
Daily loss >= L_day -> no asset above its current weight, gross not above
the current gross.

Every asset gets the list of binding constraints (`binding`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from .costs import trade_allowed

TOL = 1e-10
MAX_ROUNDING_ITER = 1000
PROJECTION_STEPS = ("clip", "cluster", "gross", "vol")


@dataclass(frozen=True)
class GateLimits:
    w_max: float = 0.10
    cluster_budget: float = 0.35
    gross_max: float = 1.0
    sigma_star: float = 0.15
    turnover_max: float = 0.30
    annualization: float = 252.0
    participation_max: float = 0.01
    liquidity_ref_bps: float = 30.0
    min_trade_bps: float = 100.0
    dd_kill: float = 0.15
    loss_day: float = 0.04


def liquidity_caps(spreads, w_max: float, ref_bps: float) -> np.ndarray:
    """l_i = w_max min(1, ref / sp_i) with sp_i the effective spread."""
    sp = np.asarray(spreads, dtype=float) * 1e4
    with np.errstate(divide="ignore"):
        ratio = np.where(sp > 0, ref_bps / sp, 1.0)
    return w_max * np.minimum(1.0, ratio)


def vol(w, sigma, annualization: float = 252.0) -> float:
    w = np.asarray(w, dtype=float)
    return math.sqrt(max(0.0, annualization * float(w @ sigma @ w)))


def _cluster_groups(clusters: Optional[Sequence[Optional[str]]]):
    if clusters is None:
        return []
    groups: Dict[str, List[int]] = {}
    for i, c in enumerate(clusters):
        if c is not None:
            groups.setdefault(c, []).append(i)
    return [np.array(v) for _k, v in sorted(groups.items())]


def project(w, ub, clusters, lim: GateLimits, sigma, gross_max=None,
            w_max=None):
    """Sequential down-scaling onto K -> (w_K, binding sets).

    A non-negative w already in K (within TOL) is returned unchanged, so the
    projection is exactly idempotent and the identity on K.
    """
    w_k, binding, _steps = project_steps(w, ub, clusters, lim, sigma,
                                         gross_max, w_max)
    return w_k, binding


def project_steps(w, ub, clusters, lim: GateLimits, sigma, gross_max=None,
                  w_max=None):
    """project() plus the weights after each step (clip, cluster, gross,
    vol), for the decision waterfall (v2)."""
    w0 = np.asarray(w, dtype=float)
    ub = np.asarray(ub, dtype=float)
    w_max = lim.w_max if w_max is None else w_max
    gross_max = lim.gross_max if gross_max is None else gross_max
    binding = [set() for _ in range(w0.size)]
    if np.all(w0 >= 0) and in_k(w0, ub, clusters, lim, sigma, gross_max):
        return w0.copy(), binding, {k: w0.copy() for k in PROJECTION_STEPS}
    steps = {}
    w = np.clip(w0, 0.0, None)
    over = w > ub
    for i in np.flatnonzero(over):
        binding[i].add("liquidity" if ub[i] < w_max - 1e-15 else "w_max")
    w = np.minimum(w, ub)
    steps["clip"] = w.copy()
    for idx in _cluster_groups(clusters):
        s = w[idx].sum()
        if s > lim.cluster_budget:
            w[idx] *= lim.cluster_budget / s
            for i in idx:
                binding[i].add("cluster")
    steps["cluster"] = w.copy()
    tot = w.sum()
    if tot > gross_max:
        w *= gross_max / tot
        for i in np.flatnonzero(w > 0):
            binding[i].add("gross")
    steps["gross"] = w.copy()
    v = vol(w, sigma, lim.annualization)
    if v > lim.sigma_star:
        w *= lim.sigma_star / v
        for i in np.flatnonzero(w > 0):
            binding[i].add("vol")
    steps["vol"] = w.copy()
    return w, binding, steps


def in_k(w, ub, clusters, lim: GateLimits, sigma, gross_max=None,
         tol: float = TOL) -> bool:
    w = np.asarray(w, dtype=float)
    gross_max = lim.gross_max if gross_max is None else gross_max
    if np.any(w < -tol) or np.any(w > np.asarray(ub) + tol):
        return False
    for idx in _cluster_groups(clusters):
        if w[idx].sum() > lim.cluster_budget + tol:
            return False
    if w.sum() > gross_max + tol:
        return False
    return vol(w, sigma, lim.annualization) <= lim.sigma_star + tol


def apply_turnover(w_cur, w_k, cur_in_k: bool, turnover_max: float):
    """(w_fin, theta): capped convex step, or w_K when de-risking."""
    w_cur = np.asarray(w_cur, dtype=float)
    w_k = np.asarray(w_k, dtype=float)
    if not cur_in_k:
        return w_k.copy(), 1.0
    dist = float(np.abs(w_k - w_cur).sum())
    theta = 1.0 if dist <= turnover_max else turnover_max / dist
    return w_cur + theta * (w_k - w_cur), theta


def finalize(w_fin, w_cur, held, prices, nav: float, adv_usd, ub, clusters,
             lim: GateLimits, sigma, commission_usd: float,
             gross_max=None, waive_participation: bool = False
             ) -> Dict[str, Any]:
    """Whole-share targets in K (min trade, participation, rounding)."""
    return finalize_steps(w_fin, w_cur, held, prices, nav, adv_usd, ub,
                          clusters, lim, sigma, commission_usd, gross_max,
                          waive_participation)


def finalize_steps(w_fin, w_cur, held, prices, nav: float, adv_usd, ub,
                   clusters, lim: GateLimits, sigma, commission_usd: float,
                   gross_max=None, waive_participation: bool = False
                   ) -> Dict[str, Any]:
    """finalize() plus the weights after the minimum-trade rule and the
    participation cap (the rounding step ends at the final weights)."""
    w_fin = np.asarray(w_fin, dtype=float)
    w_cur = np.asarray(w_cur, dtype=float)
    held = np.asarray(held, dtype=float)
    prices = np.asarray(prices, dtype=float)
    adv = np.asarray(adv_usd, dtype=float)
    n = held.copy()
    binding = [set() for _ in range(w_fin.size)]
    after_min = held * prices / nav
    after_part = held * prices / nav
    for i in range(w_fin.size):
        dw = w_fin[i] - w_cur[i]
        if abs(dw) < 1e-15:
            continue
        if not trade_allowed(dw, nav, w_fin[i], commission_usd,
                             lim.min_trade_bps):
            binding[i].add("min_trade")
            continue
        after_min[i] = w_fin[i]
        target = 0.0 if w_fin[i] == 0 else w_fin[i] * nav / prices[i]
        trade = target - held[i]
        if not waive_participation and adv[i] > 0:
            cap = lim.participation_max * adv[i] / prices[i]
            if abs(trade) > cap:
                trade = math.copysign(cap, trade)
                binding[i].add("participation")
        after_part[i] = (held[i] + trade) * prices[i] / nav
        n[i] = max(0.0, math.floor(held[i] + trade + 1e-9))
    it = 0
    while True:
        w = n * prices / nav
        if in_k(w, ub, clusters, lim, sigma, gross_max):
            break
        it += 1
        assert it <= MAX_ROUNDING_ITER, "rounding loop did not terminate"
        w2, b2 = project(w, ub, clusters, lim, sigma, gross_max)
        new = n.copy()
        for i in range(n.size):
            if w2[i] < w[i]:
                new[i] = max(0.0, math.floor(w2[i] * nav / prices[i]
                                             + 1e-9))
                binding[i] |= b2[i]
                binding[i].add("rounding")
        if np.array_equal(new, n):
            live = np.flatnonzero(n > 0)
            j = int(live[np.argmax(w[live])])
            new[j] -= 1.0
            binding[j].add("rounding")
        n = new
    return {"shares": n, "weights": n * prices / nav, "binding": binding,
            "iterations": it, "after_min_trade": after_min,
            "after_participation": after_part}


def run_gate(w_prop, w_cur, held, prices, nav: float, sigma, clusters,
             spreads, adv_usd, commission_usd: float,
             lim: GateLimits = GateLimits(), drawdown: float = 0.0,
             day_return: float = 0.0) -> Dict[str, Any]:
    """Full gate for one book -> projection, turnover, shares, flags."""
    w_prop = np.asarray(w_prop, dtype=float)
    w_cur = np.asarray(w_cur, dtype=float)
    ub = np.minimum(lim.w_max, liquidity_caps(spreads, lim.w_max,
                                              lim.liquidity_ref_bps))
    gross_max = lim.gross_max
    kill = drawdown >= lim.dd_kill
    loss = (not kill) and day_return <= -lim.loss_day
    extra = [set() for _ in range(w_prop.size)]
    if loss:
        ub = np.minimum(ub, w_cur)
        gross_max = min(gross_max, float(w_cur.sum()))
        for s in extra:
            s.add("loss_day")
    if kill:
        w_k = np.zeros_like(w_prop)
        bind_k = [{"kill_switch"} for _ in range(w_prop.size)]
        cur_ok, w_fin, theta = False, w_k.copy(), 1.0
    else:
        w_k, bind_k = project(w_prop, ub, clusters, lim, sigma, gross_max)
        cur_ok = in_k(w_cur, ub, clusters, lim, sigma, gross_max)
        w_fin, theta = apply_turnover(w_cur, w_k, cur_ok,
                                      lim.turnover_max)
    fin = finalize(w_fin, w_cur, held, prices, nav, adv_usd, ub, clusters,
                   lim, sigma, commission_usd, gross_max,
                   waive_participation=kill)
    binding = []
    for i in range(w_prop.size):
        b = set(bind_k[i]) | extra[i] | fin["binding"][i]
        if theta < 1.0 and abs(w_k[i] - w_cur[i]) > 0:
            b.add("turnover")
        if not cur_ok and not kill and abs(w_k[i] - w_cur[i]) > 0:
            b.add("derisk")
        binding.append(sorted(b))
    return {"w_K": w_k, "w_fin": w_fin, "theta": theta,
            "cur_in_K": cur_ok, "shares": fin["shares"],
            "w_final": fin["weights"],
            "orders": fin["shares"] - np.asarray(held, dtype=float),
            "binding": binding, "iterations": fin["iterations"],
            "kill_switch": kill, "loss_day": loss, "upper_bounds": ub,
            "gross_max": gross_max}


# ── v2: exits as priority overrides and the per-step record ──────────────
GATE_V2_STEPS = ("kill_switch", "clip", "cluster", "gross", "vol",
                 "turnover", "exits", "min_trade", "participation",
                 "rounding")


def run_gate_v2(w_prop, w_cur, held, prices, nav: float, sigma, clusters,
                spreads, adv_usd, commission_usd: float,
                lim: GateLimits = GateLimits(), drawdown: float = 0.0,
                day_return: float = 0.0, exit_caps=None,
                exit_kinds=None) -> Dict[str, Any]:
    """run_gate with the v2 exit rules (ADR-04) and the weights after every
    step (`steps`, in GATE_V2_STEPS order, for the decision waterfall).

    exit_caps[i] (None = no exit) caps the weight after the turnover step:
    0 for a protective exit or a cooldown, f_t * w_cur for a target exit;
    exit_kinds[i] names the constraint. Exits only lower weights and every
    constraint of K is an upper bound, so the box, cluster and gross limits
    still hold; the volatility limit (not monotone in single weights under
    negative correlations) is re-checked after rounding like every other
    target. The turnover cap does not limit an exit (de-risking).
    """
    w_prop = np.asarray(w_prop, dtype=float)
    w_cur = np.asarray(w_cur, dtype=float)
    n = w_prop.size
    ub = np.minimum(lim.w_max, liquidity_caps(spreads, lim.w_max,
                                              lim.liquidity_ref_bps))
    gross_max = lim.gross_max
    kill = drawdown >= lim.dd_kill
    loss = (not kill) and day_return <= -lim.loss_day
    extra = [set() for _ in range(n)]
    if loss:
        ub = np.minimum(ub, w_cur)
        gross_max = min(gross_max, float(w_cur.sum()))
        for s in extra:
            s.add("loss_day")
    steps: Dict[str, np.ndarray] = {}
    if kill:
        w_k = np.zeros_like(w_prop)
        bind_k = [{"kill_switch"} for _ in range(n)]
        cur_ok, w_fin, theta = False, w_k.copy(), 1.0
        steps["kill_switch"] = w_k.copy()
        for k in PROJECTION_STEPS:
            steps[k] = w_k.copy()
    else:
        steps["kill_switch"] = w_prop.copy()
        w_k, bind_k, psteps = project_steps(w_prop, ub, clusters, lim,
                                            sigma, gross_max)
        steps.update(psteps)
        cur_ok = in_k(w_cur, ub, clusters, lim, sigma, gross_max)
        w_fin, theta = apply_turnover(w_cur, w_k, cur_ok,
                                      lim.turnover_max)
    steps["turnover"] = w_fin.copy()
    w_ex = w_fin.copy()
    caps = [None] * n if exit_caps is None else list(exit_caps)
    kinds = [None] * n if exit_kinds is None else list(exit_kinds)
    for i, c in enumerate(caps):
        if c is None or kill:
            continue
        cap = 0.0 if c == 0 else float(c)
        if w_ex[i] > cap:
            w_ex[i] = cap
        extra[i].add(kinds[i] or "exit")
    steps["exits"] = w_ex.copy()
    fin = finalize_steps(w_ex, w_cur, held, prices, nav, adv_usd, ub,
                         clusters, lim, sigma, commission_usd, gross_max,
                         waive_participation=kill)
    steps["min_trade"] = fin["after_min_trade"]
    steps["participation"] = fin["after_participation"]
    steps["rounding"] = fin["weights"]
    binding = []
    for i in range(n):
        b = set(bind_k[i]) | extra[i] | fin["binding"][i]
        if theta < 1.0 and abs(w_k[i] - w_cur[i]) > 0:
            b.add("turnover")
        if not cur_ok and not kill and abs(w_k[i] - w_cur[i]) > 0:
            b.add("derisk")
        binding.append(sorted(b))
    return {"w_K": w_k, "w_fin": w_fin, "w_exits": w_ex, "theta": theta,
            "cur_in_K": cur_ok, "shares": fin["shares"],
            "w_final": fin["weights"],
            "orders": fin["shares"] - np.asarray(held, dtype=float),
            "binding": binding, "iterations": fin["iterations"],
            "kill_switch": kill, "loss_day": loss, "upper_bounds": ub,
            "gross_max": gross_max, "steps": steps}
