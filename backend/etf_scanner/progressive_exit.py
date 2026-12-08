"""
etf_scanner/progressive_exit.py — bar-by-bar engine for multiday exit policies, net of costs
(pure functions, numpy only; simulation / measurement only, no orders).
================================================================================
Exploratory study of ETF Peak-Recovery exits (docs/research/ETF_PROGRESSIVE_EXIT_EXPLORATION.md). The module holds
the economics (sizing via `etf_scanner.sizing`, never re-implemented), the exit policies, the reachability
indicators, the one-slot portfolio and the descriptive statistics. Data loading, signals and I/O live in
`study_progressive_exit.py`. `bars.py`, `hitting.py`, `signals.py`, `venues.py` are not touched.

Notation (coherent with sizing.py). A listing is entered at the raw close of t0 (`P_raw`, in the unit of the price
currency: the scanner's frames are already in the ISO main unit, so a GBX listing arrives as GBP with
`scale_factor = 1`; native pence with `scale_factor = 0.01` give the same numbers, tested).
    N, I, C   whole shares, invested amount, round-trip cost -- all from `sizing.size_position` at t0
    b         C / I
    r(X_raw)  (N (X_raw - P_raw) scale fx - C) / I          net return of an exit at the native price X_raw
    L(x)      P_raw (1 + x + b)                             native price at which the net return is exactly x
              (identical to sizing's price_net_05pct / price_net_10pct for x = 0.5 % / 1.0 %)

Rules of the simulation (zero look-ahead). The bar of session t0 + d is day d = 1..H.
  R1 decisions of day d use bars <= d; exits from day 1.
  R2 stop on the CLOSE: Close_d <= level  ->  exit at Close_d (even far below the level: no fill at the level).
  R3 intraday stop (where foreseen): Open_d <= level -> exit at Open_d; else Low_d <= level -> exit at the level.
  R4 limit target: High_d >= level -> exit at the level (also on a gap above: conservative).
  R5 same bar: with a stop on the close the target wins; with an intraday stop the stop wins.
  R6 activation, floor and trailing updates use Close_d and bind from day d + 1.
  R7 timeout: exit at the close of day H (the last valid close if that bar is missing: flagged `stale`).
  R10 initial SL: -3 % on the entry price, evaluated on the close, for every policy.
A bar with a non-finite OHLC is skipped (nothing can fill on it); a signal with no valid bar at all is `invalid`.

Policies (every parameter combination is one trial; the grid is `policy_grid`):
  P0       target P_peak (1 - 0.005), SL R10, timeout H
  P_scalp  target L(x), x in {0.5 %, 1.0 %}, SL R10, timeout H
  P1       activation r_close >= a; from the next day a close-stop at L(f), f <= a; target P_peak (1 - 0.005) kept
  P2       stepped ratchet, no target. Variant A floor = max(floor_prev, 0, (floor(r_close/step) - 1) step);
           variant B floor = max(floor_prev, 0, floor(r_close/step) step - 0.25 %); stop max(SL, L(floor)) with
           stop_trigger close | intraday_low; timeout H_max in {15, 20}
  P3       close-based trailing after activation: stop max(SL, C_max (1 - trail)), C_max = highest close since the
           activation day; no target; H_max in {15, 20}
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from etf_scanner import params as PRM
from etf_scanner import sizing as SZ

# ── constants of the study ────────────────────────────────────────────────
SL_PCT = 0.03                       # R10
TP_GAP = 0.005
H_DEFAULT = 20                      # study H of P0 (study_rules.HT_H_MAX, storage.DEFAULT_H_MAX)
CUTOFF = date(2026, 8, 1)           # nothing dated on/after this is read
CAPITAL = 700.0
COST_SCENARIOS: Tuple[Tuple[float, float], ...] = ((0.0, 10.0), (1.0, 10.0), (3.0, 10.0))   # (c per order, s bps)
X_TARGETS = (0.005, 0.010)
REACH_HORIZONS = (1, 2, 3, 5, 10)
RATCHET_BUFFER_B = 0.0025
EPS = 1e-12

REASONS = ("TP", "stop", "floor", "trail", "timeout")
R_TP, R_STOP, R_FLOOR, R_TRAIL, R_TIMEOUT, R_INVALID = 0, 1, 2, 3, 4, -1
STOP_CLOSE, STOP_INTRADAY = "close", "intraday_low"


# ── economics ─────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Positions:
    """Sizing of n signals at one cost scenario (arrays of length n; `ok` False = not tradable)."""
    entry: np.ndarray
    shares: np.ndarray
    invested: np.ndarray
    cost: np.ndarray
    scale: np.ndarray
    fx: np.ndarray
    ok: np.ndarray

    @property
    def b(self) -> np.ndarray:
        with np.errstate(invalid="ignore", divide="ignore"):
            return self.cost / self.invested

    def net_return(self, x_raw) -> np.ndarray:
        """r(X_raw) = (N (X_raw - P_raw) scale fx - C) / I."""
        x = np.asarray(x_raw, dtype=float)
        with np.errstate(invalid="ignore", divide="ignore"):
            return (self.shares * (x - self.entry) * self.scale * self.fx - self.cost) / self.invested

    def level(self, x) -> np.ndarray:
        """L(x) = P_raw (1 + x + C/I): the native price whose net return is exactly x (scalar or array x)."""
        with np.errstate(invalid="ignore"):
            return self.entry * (1.0 + np.asarray(x, dtype=float) + self.b)

    def pnl_eur(self, x_raw, fx_exit: Optional[np.ndarray] = None) -> np.ndarray:
        """Net P&L in the capital currency; `fx_exit` (sensitivity) converts the exit at the exit-date rate."""
        x = np.asarray(x_raw, dtype=float)
        fx1 = self.fx if fx_exit is None else np.asarray(fx_exit, dtype=float)
        return self.shares * (x * self.scale * fx1 - self.entry * self.scale * self.fx) - self.cost


def build_positions(entry: Sequence[float], price_ccy: Sequence[Optional[str]], fx: Sequence[Optional[float]],
                    c: float, s_bps: float, capital: float = CAPITAL) -> Tuple[Positions, List[str]]:
    """Sizes every signal with `sizing.size_position` (no re-implementation). Returns the arrays and one note per
    signal: "ok", or why it is excluded ("price_gt_capital" = N = 0, "invalid_price", "currency_unknown",
    "fx_unavailable")."""
    n = len(entry)
    sp = SZ.SizingParams(capital=capital, commission_per_order=c, spread_bps=s_bps)
    arr = {k: np.full(n, np.nan) for k in ("shares", "invested", "cost", "scale", "fx")}
    ok = np.zeros(n, dtype=bool)
    notes: List[str] = []
    for i in range(n):
        d = SZ.size_position(entry[i], price_ccy[i], fx[i], sp)
        note = d.get("sizing_note") or "ok"
        if d.get("is_affordable") is True and (d.get("affordable_shares") or 0) >= 1:
            ok[i] = True
            arr["shares"][i] = d["affordable_shares"]
            arr["invested"][i] = d["invested_amount"]
            arr["cost"][i] = d["cost_total"]
            arr["scale"][i] = SZ.scale_factor(price_ccy[i])
            arr["fx"][i] = d["fx_rate"]
            note = "ok"
        elif note == SZ.NOTE_OK:
            note = SZ.NOTE_PRICE_GT_CAPITAL
        notes.append(note)
    return Positions(entry=np.asarray(entry, dtype=float), ok=ok, **arr), notes


# ── policies ──────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Policy:
    kind: str                            # P0 | P_scalp | P1 | P2 | P3
    h: int = H_DEFAULT
    x: Optional[float] = None            # P_scalp target (net)
    a: Optional[float] = None            # activation (net, on the close)
    f: Optional[float] = None            # P1 floor
    step: Optional[float] = None         # P2
    variant: Optional[str] = None        # P2: A | B
    trail: Optional[float] = None        # P3
    stop_trigger: str = STOP_CLOSE       # P2: close | intraday_low

    def __post_init__(self):
        if self.kind not in ("P0", "P_scalp", "P1", "P2", "P3"):
            raise ValueError(f"unknown policy {self.kind}")
        if self.kind == "P_scalp" and self.x is None:
            raise ValueError("P_scalp needs x")
        if self.kind in ("P1", "P2", "P3") and self.a is None:
            raise ValueError(f"{self.kind} needs the activation a")
        if self.kind == "P1" and (self.f is None or self.f > self.a + EPS):
            raise ValueError("P1 needs f <= a")
        if self.kind == "P2" and (self.step is None or self.step > self.a + EPS or self.variant not in ("A", "B")):
            raise ValueError("P2 needs step <= a and variant A|B")
        if self.kind == "P3" and self.trail is None:
            raise ValueError("P3 needs trail")
        if self.stop_trigger not in (STOP_CLOSE, STOP_INTRADAY):
            raise ValueError("stop_trigger")
        if self.stop_trigger == STOP_INTRADAY and self.kind not in ("P1", "P2"):
            raise ValueError("an intraday stop is foreseen only for P1 / P2 (after the activation)")
        if self.h < 1:
            raise ValueError("h >= 1")

    @property
    def label(self) -> str:
        p = {"P0": lambda: f"P0|H{self.h}",
             "P_scalp": lambda: f"P_scalp|x{self.x * 100:g}|H{self.h}",
             "P1": lambda: f"P1|a{self.a * 100:g}|f{self.f * 100:g}|H{self.h}",
             "P2": lambda: f"P2|a{self.a * 100:g}|step{self.step * 100:g}|{self.variant}|{self.stop_trigger}|H{self.h}",
             "P3": lambda: f"P3|a{self.a * 100:g}|trail{self.trail * 100:g}|H{self.h}"}
        return p[self.kind]()


def policy_grid(h: int = H_DEFAULT) -> List[Policy]:
    """The full grid of Part 2 (43 policies; every one is a trial)."""
    g: List[Policy] = [Policy("P0", h=h)]
    g += [Policy("P_scalp", h=h, x=x) for x in X_TARGETS]
    for a in (0.005, 0.010):
        for f in (0.0, 0.005):
            if f <= a + EPS:
                g.append(Policy("P1", h=h, a=a, f=f))
    for a, step in ((0.005, 0.005), (0.010, 0.005), (0.010, 0.010)):
        for var in ("A", "B"):
            for trig in (STOP_CLOSE, STOP_INTRADAY):
                for hm in (15, 20):
                    g.append(Policy("P2", h=hm, a=a, step=step, variant=var, stop_trigger=trig))
    for a in (0.005, 0.010):
        for tr in (0.0075, 0.010, 0.015):
            for hm in (15, 20):
                g.append(Policy("P3", h=hm, a=a, trail=tr))
    return g


def ratchet_floor(r_close: np.ndarray, prev: np.ndarray, step: float, variant: str) -> np.ndarray:
    """P2 floor update on the close (net return units). `prev` is NaN before the activation."""
    k = np.floor(np.asarray(r_close, dtype=float) / step + 1e-9)
    new = (k - 1.0) * step if variant == "A" else k * step - RATCHET_BUFFER_B
    p = np.where(np.isnan(prev), -np.inf, prev)
    return np.maximum(np.maximum(p, 0.0), new)


@dataclass(frozen=True)
class SimResult:
    exit_day: np.ndarray        # 1..h (0 for invalid)
    exit_px: np.ndarray         # native price (NaN for invalid)
    reason: np.ndarray          # R_* codes
    stale: np.ndarray           # timeout on a missing bar: last valid close used
    active_day: np.ndarray      # day of the activation (0 = never)
    floor_path: Optional[np.ndarray] = None   # (n, h) P2 floor after the close of each day (trace=True)
    cmax_path: Optional[np.ndarray] = None    # (n, h) P3 C_max after the close of each day (trace=True)

    def reasons_pct(self, mask: Optional[np.ndarray] = None) -> Dict[str, float]:
        r = self.reason if mask is None else self.reason[mask]
        r = r[r != R_INVALID]
        if len(r) == 0:
            return {k: float("nan") for k in REASONS}
        return {name: float((r == code).mean()) for code, name in enumerate(REASONS)}


def simulate(policy: Policy, o: np.ndarray, hi: np.ndarray, lo: np.ndarray, cl: np.ndarray, pos: Positions,
             peak: np.ndarray, trace: bool = False) -> SimResult:
    """Runs `policy` on n signals at once. o/hi/lo/cl are (n, >= h) matrices of the bars t0+1.. (NaN = missing);
    `pos` is the sizing at the chosen cost scenario; `peak` is P_peak (dividend corrected) per signal."""
    o, hi, lo, cl = (np.asarray(a, dtype=float) for a in (o, hi, lo, cl))
    n, width = cl.shape
    h = policy.h
    if width < h:
        raise ValueError(f"bars have {width} days, the policy needs {h}")
    entry = pos.entry
    s0 = entry * (1.0 - SL_PCT)                                   # R10
    peak = np.asarray(peak, dtype=float)
    if policy.kind in ("P0", "P1"):
        tp = peak * (1.0 - TP_GAP)
    elif policy.kind == "P_scalp":
        tp = pos.level(policy.x)
    else:
        tp = None
    alive = np.ones(n, dtype=bool)
    exit_day = np.zeros(n, dtype=int)
    exit_px = np.full(n, np.nan)
    reason = np.full(n, R_INVALID, dtype=np.int8)
    stale = np.zeros(n, dtype=bool)
    active = np.zeros(n, dtype=bool)
    active_day = np.zeros(n, dtype=int)
    floor = np.full(n, np.nan)
    cmax = np.full(n, np.nan)
    last_c = np.full(n, np.nan)
    fixed_floor_level = pos.level(policy.f) if policy.kind == "P1" else None
    intraday = policy.stop_trigger == STOP_INTRADAY
    floor_path = np.full((n, h), np.nan) if trace else None
    cmax_path = np.full((n, h), np.nan) if trace else None

    for d in range(h):
        od, hd, ld, cd = o[:, d], hi[:, d], lo[:, d], cl[:, d]
        valid = alive & np.isfinite(od) & np.isfinite(hd) & np.isfinite(ld) & np.isfinite(cd)
        # stop level fixed by the closes up to d-1 (R6)
        if policy.kind == "P1":
            post = np.maximum(s0, fixed_floor_level)
        elif policy.kind == "P2":
            post = np.maximum(s0, pos.level(np.where(np.isnan(floor), 0.0, floor)))
        elif policy.kind == "P3":
            post = np.maximum(s0, np.where(np.isnan(cmax), -np.inf, cmax) * (1.0 - policy.trail))
        else:
            post = s0
        stop = np.where(active, post, s0)
        post_binding = active & (post > s0)
        post_code = R_TRAIL if policy.kind == "P3" else R_FLOOR

        done = np.zeros(n, dtype=bool)
        if intraday:                                             # R3 on the active floor; R5: the stop wins
            m = valid & active
            g_open = m & (od <= stop)
            g_low = m & ~g_open & (ld <= stop)
            for g, px in ((g_open, od), (g_low, stop)):
                exit_px[g], exit_day[g] = px[g], d + 1
                reason[g] = np.where(post_binding[g], post_code, R_STOP)
                done |= g
        if tp is not None:                                       # R4 / R5: with a close-stop the target wins
            hit = valid & ~done & (hd >= tp)
            exit_px[hit], reason[hit], exit_day[hit] = tp[hit], R_TP, d + 1
            done |= hit
        m = valid & ~done & ~(intraday & active)                 # R2: stop on the close
        s_hit = m & (cd <= stop)
        exit_px[s_hit], exit_day[s_hit] = cd[s_hit], d + 1
        reason[s_hit] = np.where(post_binding[s_hit], post_code, R_STOP)
        done |= s_hit
        alive &= ~done

        # R6: activation and floor / trailing update on the close of day d, binding from d + 1
        live = alive & valid
        last_c = np.where(live, cd, last_c)
        if policy.a is not None:
            with np.errstate(invalid="ignore", divide="ignore"):
                r_close = pos.net_return(cd)
            newly = live & ~active & (r_close >= policy.a - EPS)
            active_day[newly] = d + 1
            active |= newly
            upd = live & active
            if policy.kind == "P2":
                floor = np.where(upd, ratchet_floor(r_close, floor, policy.step, policy.variant), floor)
            elif policy.kind == "P3":
                cmax = np.where(upd, np.where(np.isnan(cmax), cd, np.maximum(cmax, cd)), cmax)
        if trace:
            floor_path[:, d], cmax_path[:, d] = floor, cmax

    # R7: timeout at the close of day h (last valid close if the bar is missing)
    rem = alive
    px = np.where(np.isfinite(cl[:, h - 1]), cl[:, h - 1], last_c)
    ok = rem & np.isfinite(px)
    exit_px[ok], exit_day[ok], reason[ok] = px[ok], h, R_TIMEOUT
    stale[ok] = ~np.isfinite(cl[ok, h - 1])
    return SimResult(exit_day=exit_day, exit_px=exit_px, reason=reason, stale=stale, active_day=active_day,
                     floor_path=floor_path, cmax_path=cmax_path)


def cum_dividends(div: np.ndarray, exit_day: np.ndarray) -> np.ndarray:
    """Dividends per share (native unit) with ex-date in days 1..exit_day: for the dividend sensitivity."""
    d = np.nan_to_num(np.asarray(div, dtype=float), nan=0.0)
    cs = np.cumsum(d, axis=1)
    idx = np.clip(np.asarray(exit_day, dtype=int) - 1, 0, d.shape[1] - 1)
    out = cs[np.arange(len(idx)), idx]
    return np.where(np.asarray(exit_day) > 0, out, np.nan)


# ── Part 1: reachability of the net thresholds (the exit is not changed) ──
def first_true_day(m: np.ndarray) -> np.ndarray:
    """1-based index of the first True per row, width + 1 when none."""
    m = np.asarray(m, dtype=bool)
    first = np.where(m.any(axis=1), m.argmax(axis=1) + 1, m.shape[1] + 1)
    return first.astype(int)


def reachability(hi: np.ndarray, cl: np.ndarray, pos: Positions, x: float, horizons: Sequence[int],
                 basis: str) -> Dict[int, np.ndarray]:
    """For every h: L(x) reached within h sessions BEFORE the -3 % close-stop (SL R10). `basis` "high": High >= L(x)
    (R4); "close": Close >= L(x). On the same bar the target wins over a stop on the close (R5; with the Close
    basis both cannot hold). The stop must come strictly earlier than the first touch to prevent it."""
    if basis not in ("high", "close"):
        raise ValueError("basis")
    hi, cl = np.asarray(hi, dtype=float), np.asarray(cl, dtype=float)
    lv = pos.level(x)[:, None]
    s0 = (pos.entry * (1.0 - SL_PCT))[:, None]
    with np.errstate(invalid="ignore"):
        touch = (hi if basis == "high" else cl) >= lv
        stopped = cl <= s0
    t_first, s_first = first_true_day(touch), first_true_day(stopped)
    out = {}
    for h in horizons:
        out[h] = (t_first <= h) & ~(s_first < t_first)
    return out


# ── statistics ────────────────────────────────────────────────────────────
def wilson(k: int, n: int, z: float = 1.959963984540054) -> Tuple[float, float]:
    """Wilson score interval of a proportion (95 %)."""
    if n <= 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def month_blocks(dates: np.ndarray) -> np.ndarray:
    """Block id per row = calendar month of the signal date (np.datetime64 array)."""
    d = np.asarray(dates).astype("datetime64[M]").astype(int)
    return d


def block_bootstrap_mean(values: np.ndarray, blocks: np.ndarray, B: int = 2000, seed: int = 20261208,
                         ci: float = 0.95) -> Dict[str, float]:
    """Mean of `values` with a percentile interval from a block bootstrap (resampling whole blocks, ratio of sums).
    `values` is e.g. a paired difference of two policies on the same signals."""
    v = np.asarray(values, dtype=float)
    b = np.asarray(blocks)
    ok = np.isfinite(v)
    v, b = v[ok], b[ok]
    if len(v) == 0:
        return {"mean": float("nan"), "lo": float("nan"), "hi": float("nan"), "n": 0, "n_blocks": 0}
    ub, inv = np.unique(b, return_inverse=True)
    s = np.bincount(inv, weights=v)
    c = np.bincount(inv).astype(float)
    nb = len(ub)
    if nb < 2:
        return {"mean": float(v.mean()), "lo": float("nan"), "hi": float("nan"), "n": int(len(v)), "n_blocks": nb}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, nb, size=(B, nb))
    est = s[idx].sum(axis=1) / c[idx].sum(axis=1)
    a = (1.0 - ci) / 2.0
    return {"mean": float(v.mean()), "lo": float(np.quantile(est, a)), "hi": float(np.quantile(est, 1 - a)),
            "n": int(len(v)), "n_blocks": int(nb)}


def _pf(pnl: np.ndarray) -> Optional[float]:
    pos_, neg = pnl[pnl > 0].sum(), -pnl[pnl < 0].sum()
    return float(pos_ / neg) if neg > 0 else None


def trade_metrics(r: np.ndarray, pnl: np.ndarray, days: np.ndarray, reason: np.ndarray, h: int) -> Dict:
    """Descriptive metrics of a set of trades (r net return, pnl in EUR, holding days, exit reason codes)."""
    r, pnl, days = (np.asarray(a, dtype=float) for a in (r, pnl, days))
    reason = np.asarray(reason)
    ok = np.isfinite(r)
    n = int(ok.sum())
    out: Dict = {"n": n}
    if n == 0:
        return out
    r, pnl, days, reason = r[ok], pnl[ok], days[ok], reason[ok]
    q = np.quantile(r, [0.10, 0.25, 0.50, 0.75, 0.90])
    out.update(
        pct_r_ge_0=float((r >= 0).mean()), pct_r_ge_05=float((r >= 0.005 - EPS).mean()),
        pct_r_ge_10=float((r >= 0.010 - EPS).mean()), mean_r=float(r.mean()), median_r=float(np.median(r)),
        p10=float(q[0]), p25=float(q[1]), p50=float(q[2]), p75=float(q[3]), p90=float(q[4]),
        ev_eur=float(pnl.mean()), total_eur=float(pnl.sum()), profit_factor=_pf(pnl),
        hold_mean=float(days.mean()), hold_median=float(np.median(days)),
        hold_dist={int(k): int((days == k).sum()) for k in range(1, h + 1)},
        ev_per_day=float(pnl.mean() / days.mean()) if days.mean() > 0 else None, worst_r=float(r.min()),
        exit_reasons={name: float((reason == code).mean()) for code, name in enumerate(REASONS)})
    return out


def max_drawdown_sequential(pnl: np.ndarray, order: np.ndarray) -> Tuple[float, float]:
    """Max peak-to-trough drop of the cumulative EUR P&L taken in `order` (start at 0): (EUR, % of capital)."""
    p = np.asarray(pnl, dtype=float)[order]
    if len(p) == 0:
        return (0.0, 0.0)
    cum = np.concatenate([[0.0], np.cumsum(p)])
    dd = np.max(np.maximum.accumulate(cum) - cum)
    return (float(dd), float(100.0 * dd / CAPITAL))


# ── selection rules ───────────────────────────────────────────────────────
def one_position_per_ticker(ticker_id: np.ndarray, t0_pos: np.ndarray, exit_day: np.ndarray,
                            valid: np.ndarray) -> np.ndarray:
    """R9: boolean mask of the signals kept. Per ticker, in order of t0, a signal is kept only if its t0 session
    position is strictly after the exit position (t0_pos + exit_day) of the last KEPT signal of that ticker; the
    others (taken while a position was open) are ignored. Signals not `valid` are never kept."""
    n = len(ticker_id)
    keep = np.zeros(n, dtype=bool)
    order = np.lexsort((t0_pos, ticker_id))
    cur, free = None, -1
    for i in order:
        if not valid[i]:
            continue
        if ticker_id[i] != cur:
            cur, free = ticker_id[i], -1
        if t0_pos[i] > free:
            keep[i] = True
            free = t0_pos[i] + int(exit_day[i])
    return keep


def one_slot_portfolio(date_ord: np.ndarray, dd: np.ndarray, ticker: np.ndarray, exit_date_ord: np.ndarray,
                       valid: np.ndarray) -> Tuple[np.ndarray, int]:
    """L2: capital K fixed, one position at a time. Signals are visited by date; on the same date the larger drop
    from P_peak first, ties by ticker (alphabetical): no future information. After an exit on the calendar day
    t_exit a new entry needs t_entry > t_exit. Returns (mask of the signals taken, signals skipped because the slot
    was busy)."""
    idx = np.flatnonzero(valid)
    order = idx[np.lexsort((ticker[idx], -np.asarray(dd)[idx], np.asarray(date_ord)[idx]))]
    taken = np.zeros(len(date_ord), dtype=bool)
    free = -10 ** 18
    busy = 0
    for i in order:
        if date_ord[i] > free:
            taken[i] = True
            free = exit_date_ord[i]
        else:
            busy += 1
    return taken, busy


# ── quartiles (full-sample: descriptive; expanding: only data < t0) ──────
def quartile_full(values: np.ndarray) -> np.ndarray:
    """Quartile label 1..4 over the whole sample (0 when the value is not finite). DESCRIPTIVE: uses future data."""
    v = np.asarray(values, dtype=float)
    out = np.zeros(len(v), dtype=int)
    ok = np.isfinite(v)
    if ok.sum() < 4:
        return out
    q = np.quantile(v[ok], [0.25, 0.5, 0.75])
    out[ok] = np.searchsorted(q, v[ok], side="right") + 1
    return out


def quartile_expanding(values: np.ndarray, date_ord: np.ndarray, min_prior: int = 100) -> np.ndarray:
    """Quartile label 1..4 with thresholds from the signals dated STRICTLY before the signal's own date (0 when
    fewer than `min_prior` finite prior values): causal."""
    v = np.asarray(values, dtype=float)
    d = np.asarray(date_ord)
    out = np.zeros(len(v), dtype=int)
    order = np.argsort(d, kind="stable")
    ds, vs = d[order], v[order]
    start = 0
    n = len(v)
    while start < n:
        end = start
        while end < n and ds[end] == ds[start]:
            end += 1
        prior = vs[:start]
        prior = prior[np.isfinite(prior)]
        if len(prior) >= min_prior:
            q = np.quantile(prior, [0.25, 0.5, 0.75])
            grp = order[start:end]
            ok = np.isfinite(v[grp])
            out[grp[ok]] = np.searchsorted(q, v[grp[ok]], side="right") + 1
        start = end
    return out


# ── holdout guard ─────────────────────────────────────────────────────────
def assert_frames_before_cutoff(frames: Mapping[str, "object"], what: str = "series") -> None:
    """Explicit assertion on every loaded series (OHLC frames, FX): the window must lie inside the development
    window of `research.holdout_guard` (explicit windows of the ETF studies: dev up to 2026-07-31, holdout from
    2026-08-01) and no row may be dated on/after the cutoff (`crypto.holdout.HoldoutViolation`, never caught)."""
    from . import study_daily as SD

    for name, f in frames.items():
        idx = getattr(f, "index", f)
        if len(idx) == 0:
            continue
        SD.assert_rows_clean(idx, f"{what} {name}")
        SD.window_guard(idx.min().date(), idx.max().date())
