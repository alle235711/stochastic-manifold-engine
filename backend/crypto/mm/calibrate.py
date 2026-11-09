"""
Dev-only calibration (C1_THEORY §2.3–2.6, §4.1, §5, §6.2). One streaming pass over the dev window collects
sweeps (one taker order = one sweep), pre-trade mids, mid returns, spreads and volumes; everything frozen for the
replay goes into calibration.json (with its sha256): delta0, bandwidth, P1 parameters (A_bid, A_ask, pooled k,
sigma), xi from the markout of sweeps, tick, reference mid.

This is offline analysis of the dev window (it may look at the whole window); the CAUSAL guarantees apply to the
policies in the replay, which only read the frozen file.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from models.market_making import feasibility as fz
from models.market_making import fill_model as fm
from models.market_making import markout as mk

from .events import Book, Gap, Trade
from .sources import infer_tick

VERSION = "c1.calibration.v1"


def _clean(o: Any) -> Any:
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, (np.floating, np.integer, np.bool_)):
        o = o.item()
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    return o


class Collector:
    """Streaming accumulator over a merged Trade/Book/Gap stream (bounded memory: per-sweep scalars only)."""

    def __init__(self, horizons_ns: Sequence[int], *, spread_samples: int = 200_000, seed: int = 20261109):
        self.h = list(horizons_ns)
        self.mid: Optional[float] = None
        self.first_ts: Optional[int] = None
        self.last_ts: Optional[int] = None
        self.gap_ns = 0
        self.ret2 = 0.0
        self.n_ret = 0
        self._sw: Optional[list] = None
        self.sw_ts: List[int] = []
        self.sw_aggr: List[int] = []
        self.sw_depth: List[float] = []  # bp
        self.sw_vol: List[float] = []
        self.sw_mid: List[float] = []
        self.sw_mk: List[List[float]] = []  # signed markouts in bp, favourable to the PASSIVE side
        self._targets: List = []
        self.spread_bps: List[float] = []
        self._spread_seen = 0
        self._rng = np.random.default_rng(seed)
        self._spread_cap = spread_samples
        self.prices: List[float] = []
        self.volume_by_day: Dict[str, float] = defaultdict(float)
        self.mids: List[float] = []
        self.n_trades = self.n_books = 0

    def _flush(self) -> None:
        sw = self._sw
        if sw is None:
            return
        ts, aggr, ext, m, vol = sw
        depth = ((m - ext) / m if aggr == -1 else (ext - m) / m) * 1e4
        i = len(self.sw_ts)
        self.sw_ts.append(ts)
        self.sw_aggr.append(aggr)
        self.sw_depth.append(depth)
        self.sw_vol.append(vol)
        self.sw_mid.append(m)
        self.sw_mk.append([float("nan")] * len(self.h))
        for j, h in enumerate(self.h):
            heapq.heappush(self._targets, (ts + h, i, j))
        self._sw = None

    def _resolve(self, before: int) -> None:
        while self._targets and self._targets[0][0] < before:
            _, i, j = heapq.heappop(self._targets)
            side = 1 if self.sw_aggr[i] == -1 else -1  # a sell sweep fills a passive BID (we buy)
            self.sw_mk[i][j] = side * (self.mid - self.sw_mid[i]) / self.sw_mid[i] * 1e4

    def feed(self, e) -> None:
        ts = e.ts
        if self.first_ts is None:
            self.first_ts = ts
        self.last_ts = ts
        if isinstance(e, Trade):
            self.n_trades += 1
            self.volume_by_day[datetime.fromtimestamp(ts / 1e9, timezone.utc).strftime("%Y-%m-%d")] += e.price * e.qty
            if self.mid is None:
                return
            sw = self._sw
            if sw is not None and sw[0] == ts and sw[1] == e.aggr:
                sw[2] = min(sw[2], e.price) if e.aggr == -1 else max(sw[2], e.price)
                sw[4] += e.qty
            else:
                self._flush()
                self._sw = [ts, e.aggr, e.price, self.mid, e.qty]
        elif isinstance(e, Book):
            self.n_books += 1
            self._flush()
            self._resolve(ts)
            if not (e.bid > 0 and e.ask > e.bid):
                return
            m = 0.5 * (e.bid + e.ask)
            if self.mid is not None and m != self.mid:
                self.ret2 += math.log(m / self.mid) ** 2
                self.n_ret += 1
            self.mid = m
            if len(self.prices) < 20_000:
                self.prices += [e.bid, e.ask]
            if len(self.mids) < 100_000:
                self.mids.append(m)
            s = (e.ask - e.bid) / m * 1e4 / 2.0
            self._spread_seen += 1
            if len(self.spread_bps) < self._spread_cap:
                self.spread_bps.append(s)
            else:
                j = int(self._rng.integers(0, self._spread_seen))
                if j < self._spread_cap:
                    self.spread_bps[j] = s
        elif isinstance(e, Gap):
            self._flush()
            self.gap_ns += max(0, e.ts - e.start)
            self.mid = None  # no return / no sweep depth across a gap

    def finish(self) -> None:
        self._flush()
        if self.last_ts is not None:
            self._resolve(self.last_ts + 1)  # horizons beyond the data stay NaN

    @property
    def exposure_s(self) -> float:
        if self.first_ts is None:
            return 0.0
        return max(0.0, (self.last_ts - self.first_ts - self.gap_ns) / 1e9)


class CalibrationError(RuntimeError):
    """The data do not identify the model (degenerate exponential fit); the message is meant to be pasted."""


def _fit_dict(f: Optional[fm.ExpFit]) -> Optional[Dict[str, Any]]:
    if f is None:
        return None
    return {
        "A": f.A,
        "k": f.k,
        "Lambda0": f.Lambda0,
        "n": f.n,
        "exposure_s": f.exposure,
        "A_ci": list(f.A_ci),
        "k_ci": list(f.k_ci),
        "Lambda0_ci": list(f.Lambda0_ci),
    }


def calibrate(
    col: Collector,
    *,
    delta0_bps: Optional[float] = None,
    h_grid_s: Sequence[float] = (30.0, 120.0, 600.0, 1800.0),
    depth_grid_bps: Optional[Sequence[float]] = None,
    maker_fee: Optional[float] = None,
    order_notional: float = 20.0,
    capital: float = 1000.0,
    participation_cap: float = 0.05,
    hawkes: bool = True,
    hawkes_max_events: int = 20_000,
    context: str = "",
) -> Dict[str, Any]:
    col.finish()
    T = col.exposure_s
    ts = np.asarray(col.sw_ts, dtype=np.int64)
    aggr = np.asarray(col.sw_aggr, dtype=int)
    depth = np.asarray(col.sw_depth, dtype=float)
    mkm = np.asarray(col.sw_mk, dtype=float).reshape(-1, len(col.h))
    hs = np.asarray(col.spread_bps, dtype=float)
    out: Dict[str, Any] = {
        "version": VERSION,
        "n_trades": col.n_trades,
        "n_books": col.n_books,
        "n_sweeps": int(ts.size),
        "exposure_s": T,
        "gap_s": col.gap_ns / 1e9,
    }
    if T <= 0 or ts.size < 10 or hs.size == 0:
        out["error"] = "not enough data to calibrate"
        return _clean(out)
    out["half_spread_bps"] = {q: float(np.quantile(hs, float(q))) for q in ("0.25", "0.5", "0.75", "0.9")}
    d0 = float(delta0_bps) if delta0_bps is not None else float(np.quantile(hs, 0.75))
    out["delta0_bps"] = d0
    out["delta0_rule"] = "given" if delta0_bps is not None else "75th percentile of the half spread (frozen rule)"
    out["tick"] = infer_tick(col.prices) if col.prices else None
    out["mid_ref"] = float(np.median(col.mids)) if col.mids else None
    out["sigma_bps_per_sqrt_s"] = math.sqrt(col.ret2 / T) * 1e4 if col.ret2 > 0 else None
    sides = {"bid": aggr == -1, "ask": aggr == 1}  # sell sweeps hit the bid side
    fits = {s: fm.fit_exponential(depth[m], T, d0) for s, m in sides.items()}
    for s, f in fits.items():
        if f is not None and f.degenerate:
            raise CalibrationError(
                f"{context or 'calibration'}: exponential fit of the {s} side is degenerate ({f.reason}); "
                f"n={f.n:g} events beyond delta0={d0:.6g} bp, s={f.sums[1]:.6g}, W={f.sums[2]:.6g} s "
                f"(n, s, W); the depths do not spread beyond delta0 enough to identify k — "
                f"try a larger --delta0-bps or another symbol/window"
            )
    out["fit"] = {s: _fit_dict(f) for s, f in fits.items()}
    if fits["bid"] is not None and fits["ask"] is not None:
        fb, fa = fits["bid"], fits["ask"]
        k = (fb.n + fa.n) / (fb.n / fb.k + fa.n / fa.k)
        A_bid, A_ask = fm.safe_A(fb.Lambda0, k, d0), fm.safe_A(fa.Lambda0, k, d0)
        if A_bid is None or A_ask is None:
            raise CalibrationError(
                f"{context or 'calibration'}: pooled k={k:.6g} gives an unrepresentable A at delta0={d0:.6g}"
            )
        out["glft"] = {
            "A_bid": A_bid,
            "A_ask": A_ask,
            "k_per_bp": k,
            "sigma_bps": out["sigma_bps_per_sqrt_s"],
            "delta0_bps": d0,
        }
    # bandwidth (predictive likelihood, both sides on the same blocks)
    t0, t1 = int(col.first_ts), int(col.last_ts)
    burn = min(3 * max(h_grid_s), 0.25 * (t1 - t0) / 1e9)
    scores: Dict[float, float] = defaultdict(float)
    per_side = {}
    for s, m in sides.items():
        r = fm.select_bandwidth(ts[m], depth[m], t0, t1, d0, list(h_grid_s), block_s=60.0, burn_s=burn)
        per_side[s] = r
    skipped_bands = {h for r in per_side.values() for h in r["skipped"]}
    for r in per_side.values():
        for h, v in r["scores"].items():
            if h not in skipped_bands:
                scores[h] += v
    if len(skipped_bands) == len(set(float(h) for h in h_grid_s)):
        detail = "; ".join(
            f"{s} h={h:g}s: {v['blocks']} block(s), first: {v['first_reason']}, (n, s, W)=({v['first_sums'][0]:.6g}, "
            f"{v['first_sums'][1]:.6g}, {v['first_sums'][2]:.6g})"
            for s, r in per_side.items()
            for h, v in sorted(r["skipped"].items())
        )
        raise CalibrationError(
            f"{context or 'calibration'}: every bandwidth {list(h_grid_s)} s is degenerate (k not identifiable in the "
            f"causal fit); {int(ts.size)} sweeps, delta0={d0:.6g} bp, window {t0}..{t1} ns. {detail}"
        )
    best = max(scores, key=scores.get) if scores else None
    out["bandwidth"] = {
        "grid_s": list(h_grid_s),
        "scores": dict(scores),
        "best_h_s": best,
        "per_side": {s: r["scores"] for s, r in per_side.items()},
        "skipped": {s: {str(h): v for h, v in r["skipped"].items()} for s, r in per_side.items()},
    }
    # markout of sweeps by depth (what a passive fill at depth delta would experience, Prop. 4.1)
    grid = np.asarray(
        depth_grid_bps
        if depth_grid_bps is not None
        else sorted({round(x, 4) for x in np.linspace(0.0, max(4 * d0, 1.0), 9)} | {round(d0, 4)})
    )
    rates = {s: fm.through_rates(depth[m], T, grid) for s, m in sides.items()}
    out["through_rates_per_s"] = {s: {"through": r["through"], "touch": r["touch"]} for s, r in rates.items()}
    out["depth_grid_bps"] = grid
    mk_tab = {}
    for j, h in enumerate(col.h):
        dcm = mk.depth_conditional_markout(depth, mkm[:, j], grid, min_n=30)
        mk_tab[str(h / 1e9)] = {
            "mean_bps": dcm["mean"],
            "se_bps": dcm["se"],
            "n": dcm["n"],
            "gross_edge_bps": mk.gross_edge(grid, dcm["mean"]),
            "net_edge_bps": (None if maker_fee is None else mk.net_edge(grid, dcm["mean"], maker_fee * 1e4)),
        }
    out["markout_by_depth"] = mk_tab
    last = mk_tab[str(col.h[-1] / 1e9)]
    i0 = int(np.argmin(np.abs(grid - d0)))
    mu0 = last["mean_bps"][i0]
    out["xi_bps"] = float(max(0.0, -mu0)) if np.isfinite(mu0) else 0.0
    out["xi_rule"] = f"max(0, -markout at delta0, horizon {col.h[-1] / 1e9:g} s)"
    lam_b, lam_a = rates["bid"]["through"], rates["ask"]["through"]
    out["no_quote_gross"] = mk.no_quote_condition(last["gross_edge_bps"], lam_b + lam_a)
    # feasibility (§5) on the depth grid, gross and (if the fee is known) net
    vol_day = float(np.median(list(col.volume_by_day.values()))) if col.volume_by_day else None
    feas = []
    for i, dlt in enumerate(grid):
        ge = last["gross_edge_bps"][i]
        ne = None if maker_fee is None or not np.isfinite(ge) else ge - maker_fee * 1e4
        row = fz.expected_daily_return(
            lam_b[i],
            lam_a[i],
            order_notional,
            capital,
            None if not np.isfinite(ge) else ge * 1e-4,
            participation_cap=participation_cap,
            daily_volume_quote=vol_day,
        )
        row.update(
            {
                "delta_bps": dlt,
                "gross_edge_bps": ge,
                "net_edge_bps": ne,
                "expected_daily_return_net": (None if ne is None else row["turnover_x_capital"] * ne * 1e-4),
            }
        )
        row["expected_daily_return_gross"] = row.pop("expected_daily_return")
        feas.append(row)
    out["feasibility"] = {
        "rows": feas,
        "median_daily_volume_quote": vol_day,
        "order_notional": order_notional,
        "capital": capital,
        "participation_cap": participation_cap,
        "capture_table": fz.capture_table(),
    }
    # diagnostics
    diag: Dict[str, Any] = {}
    for s, m in sides.items():
        f = fits[s]
        sel = m & (depth > d0)
        tt = (ts[sel] - t0) / 1e9
        dd: Dict[str, Any] = {"n_beyond_delta0": int(sel.sum())}
        if f is not None:
            dd["marks_ks"] = fm.exp_marks_ks(depth[m], d0, f.k)
            dd["time_rescaling_poisson"] = fm.time_rescaling_ks(f.Lambda0 * tt)
        dd["fano_60s"] = fm.fano_factor(ts[sel], t0, t1, 60_000_000_000)
        if hawkes and 50 <= tt.size:
            sub = tt[:hawkes_max_events]
            dd["hawkes"] = fm.fit_hawkes_exp(sub, float(sub[-1]) + 1e-9)
            dd["hawkes"]["n_events_used"] = int(sub.size)
        diag[s] = dd
    out["diagnostics"] = diag
    out["markout_all_sweeps_bps"] = {
        str(h / 1e9): {"mean": float(np.nanmean(mkm[:, j])) if mkm.size else None} for j, h in enumerate(col.h)
    }
    out["volume_by_day_quote"] = dict(col.volume_by_day)
    return _clean(out)


def freeze(cal: Dict[str, Any]) -> str:
    """sha256 of the canonical JSON (stored inside the file under 'sha256', computed without that key)."""
    body = {k: v for k, v in cal.items() if k != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
