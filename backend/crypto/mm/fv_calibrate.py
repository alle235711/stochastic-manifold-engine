"""
C2 dev-only calibration (C2_THEORY §1–§3, §5). Three streaming passes over the merged dev stream (perpetual +
external underlying + mark), constant memory except one regular session held at a time:

  pass 1  per session: underlying log mids and perpetual log mids at their change times ->
          Hayashi–Yoshida shifted contrast on a theta grid (previous-tick thinned), summed over sessions -> theta_hat;
          noise/variance regressions (underlying in session, perpetual in and out of session) -> sigma^2 (session,
          closed), r_under, r_perp.
  pass 2  per session, 1-s grid: b_k = y(t_k) − z(t_k − theta_hat) -> funding slope (OLS on the mark stream's
          funding rate) and OU (kappa, eta^2, mu) from the residual autocovariances (§3.2; immune to white noise).
          The basis is not identified outside the session: the session OU is used for both regimes (§1.2).
  pass 3  the filter (P3's own ingestion, latency 0) over the stream: for every perpetual taker print in session the
          depth of the passive side vs F and its markout vs F at tau -> adverse-selection allowance c_as (§3.3),
          depth table; on a 1-s grid in session the mispricing s and the future mid change -> predictability beta(tau)
          (§3.2, Prop. 3.2: −1 under the lag model, 0 in the negative control).
Everything frozen for the replay goes into calibration.json with its sha256. Exploratory analysis of dev only.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

import numpy as np

from models.market_making import fairvalue as fvm
from models.market_making.fairvalue import FVParams, OUParams, PiecewiseConstant

from .calibrate import _clean
from .events import Book, Mark, Trade, UQuote
from .policies import FairValuePolicy, FVPolicyConfig

VERSION = "c2.calibration.v1"
NS = 1_000_000_000


class FVCalibrationError(RuntimeError):
    pass


@dataclass
class FVCalConfig:
    theta_min_ns: int = -2 * NS
    theta_max_ns: int = 10 * NS
    theta_step_ns: int = 100_000_000
    thin_ns: int = 100_000_000
    grid_ns: int = NS
    ou_lag: int = 30  # grid steps (C2_THEORY §3.2)
    max_under_spread_bps: float = 100.0
    horizons_ns: Sequence[int] = (NS, 10 * NS, 60 * NS)
    as_horizon_ns: int = 10 * NS
    delta0_bps: float = 2.0
    depth_grid_bps: Sequence[float] = (0.0, 1.0, 2.0, 5.0, 10.0, 20.0)
    perp_obs_min_dt_ns: int = 250_000_000
    r_floor: float = 1e-12

    def grid(self) -> np.ndarray:
        return np.arange(self.theta_min_ns, self.theta_max_ns + 1, self.theta_step_ns, dtype=np.int64)


def _log_mid(b: float, a: float) -> float:
    return 0.5 * (math.log(b) + math.log(a))


@dataclass
class _Session:
    tz: List[int] = field(default_factory=list)
    z: List[float] = field(default_factory=list)
    hs2: List[float] = field(default_factory=list)
    ty: List[int] = field(default_factory=list)
    y: List[float] = field(default_factory=list)
    tf: List[int] = field(default_factory=list)
    fr: List[float] = field(default_factory=list)


def _sessions(events: Iterable, regime: PiecewiseConstant, cfg: FVCalConfig, off: Optional[Dict[str, list]] = None):
    """Yield one _Session per regular session (events of regime 1, grouped by regime piece)."""
    cur, cur_i = None, None
    last_uq = None
    last_off = None
    for e in events:
        i = regime.index(e.ts)
        in_s = regime.values[i] >= 0.5
        if cur is not None and (not in_s or i != cur_i):
            yield cur
            cur, cur_i = None, None
        if isinstance(e, Book):
            if not (e.bid > 0 and e.ask > e.bid):
                continue
            y = _log_mid(e.bid, e.ask)
            if not in_s:
                if off is not None:
                    if last_off is not None and y != last_off[1] and e.ts > last_off[0]:
                        off["dt"].append((e.ts - last_off[0]) / NS)
                        off["dy"].append(y - last_off[1])
                    if last_off is None or y != last_off[1]:
                        last_off = (e.ts, y)
                continue
            last_off = None
            if cur is None:
                cur, cur_i = _Session(), i
            if not cur.y or (y != cur.y[-1] and e.ts > cur.ty[-1]):
                cur.ty.append(e.ts)
                cur.y.append(y)
        elif isinstance(e, UQuote) and in_s:
            if not (e.bid > 0 and e.ask > e.bid) or (e.bid, e.ask) == last_uq:
                continue
            last_uq = (e.bid, e.ask)
            hs = 0.5 * (math.log(e.ask) - math.log(e.bid))
            if hs * 1e4 > cfg.max_under_spread_bps:
                continue
            if cur is None:
                cur, cur_i = _Session(), i
            z = _log_mid(e.bid, e.ask)
            if not cur.z or e.ts > cur.tz[-1]:
                cur.tz.append(e.ts)
                cur.z.append(z)
                cur.hs2.append(hs * hs)
        elif isinstance(e, Mark) and in_s and e.fr == e.fr:
            if cur is None:
                cur, cur_i = _Session(), i
            cur.tf.append(e.ts)
            cur.fr.append(e.fr)
    if cur is not None:
        yield cur


def pass1(events: Iterable, regime: PiecewiseConstant, cfg: FVCalConfig) -> Dict[str, Any]:
    grid = cfg.grid()
    U = np.zeros(grid.size)
    rvx = rvy = 0.0
    dz_dt, dz = [], []
    dy_dt, dy = [], []
    off: Dict[str, list] = {"dt": [], "dy": []}
    n_s = n_z = n_y = 0
    sess_s = 0.0
    hs2 = []
    for s in _sessions(events, regime, cfg, off):
        if len(s.z) < 3 or len(s.y) < 3:
            continue
        n_s += 1
        n_z += len(s.z)
        n_y += len(s.y)
        sess_s += (max(s.tz[-1], s.ty[-1]) - min(s.tz[0], s.ty[0])) / NS
        tz, z = np.asarray(s.tz), np.asarray(s.z)
        ty, y = np.asarray(s.ty), np.asarray(s.y)
        dz_dt.append(np.diff(tz) / NS)
        dz.append(np.diff(z))
        dy_dt.append(np.diff(ty) / NS)
        dy.append(np.diff(y))
        hs2.append(np.asarray(s.hs2))
        a_t, a_v = fvm.previous_tick(tz, z, cfg.thin_ns)
        b_t, b_v = fvm.previous_tick(ty, y, cfg.thin_ns)
        if a_t.size > 2 and b_t.size > 2:
            U += fvm.hy_contrast(a_t, a_v, b_t, b_v, grid)
            rvx += float(np.sum(np.diff(a_v) ** 2))
            rvy += float(np.sum(np.diff(b_v) ** 2))
    if n_s == 0:
        raise FVCalibrationError("no regular session with both underlying and perpetual observations in the window")
    ll = fvm.lead_lag_from_contrast(grid, U, rvx, rvy)
    nz = fvm.noise_variance_regression(np.concatenate(dz_dt), np.concatenate(dz))
    ny = fvm.noise_variance_regression(np.concatenate(dy_dt), np.concatenate(dy))
    no = fvm.noise_variance_regression(off["dt"], off["dy"])
    return {
        "sessions": n_s,
        "session_seconds": sess_s,
        "n_under_obs": n_z,
        "n_perp_obs": n_y,
        "lead_lag": ll,
        "under_reg": nz,
        "perp_reg_session": ny,
        "perp_reg_closed": no,
        "mean_under_hs2": float(np.mean(np.concatenate(hs2))) if hs2 else math.nan,
    }


def _prev_value(t: np.ndarray, v: np.ndarray, at: np.ndarray) -> np.ndarray:
    i = np.searchsorted(t, at, side="right") - 1
    out = np.where(i >= 0, v[np.clip(i, 0, None)], np.nan)
    return out


def pass2(events: Iterable, regime: PiecewiseConstant, cfg: FVCalConfig, theta_ns: int) -> Dict[str, Any]:
    segs_b, segs_f = [], []
    for s in _sessions(events, regime, cfg):
        if len(s.z) < 3 or len(s.y) < 3:
            continue
        tz, z = np.asarray(s.tz), np.asarray(s.z)
        ty, y = np.asarray(s.ty), np.asarray(s.y)
        lo = max(tz[0] + theta_ns, ty[0])
        hi = min(tz[-1] + theta_ns, ty[-1])
        if hi - lo < 10 * cfg.grid_ns:
            continue
        g = np.arange(lo - lo % cfg.grid_ns + cfg.grid_ns, hi, cfg.grid_ns, dtype=np.int64)
        b = _prev_value(ty, y, g) - _prev_value(tz, z, g - theta_ns)
        f = _prev_value(np.asarray(s.tf, dtype=np.int64), np.asarray(s.fr), g) if s.fr else np.zeros(g.size)
        segs_b.append(b)
        segs_f.append(np.nan_to_num(f, nan=0.0))
    if not segs_b:
        raise FVCalibrationError("no session long enough to estimate the basis")
    allb, allf = np.concatenate(segs_b), np.concatenate(segs_f)
    a0, beta = fvm.ols_slope(allf, allb)
    resid = [sb - beta * sf for sb, sf in zip(segs_b, segs_f)]
    ou = fvm.ou_from_autocov(resid, cfg.grid_ns / NS, lag=cfg.ou_lag)
    return {"ou": ou, "beta_funding": beta, "intercept": a0, "n_grid": int(allb.size),
            "funding_mean": float(np.mean(allf)), "funding_sd": float(np.std(allf))}


def build_fv_params(cal: Dict[str, Any]) -> FVParams:
    ou = OUParams(cal["basis"]["kappa"], cal["basis"]["eta2"], cal["basis"]["mu"])
    return FVParams(
        theta_ns=max(0, int(cal["theta_ns"])),
        sigma2=(cal["sigma2_closed"], cal["sigma2_session"]),
        ou=(ou, ou),
        beta_funding=cal["beta_funding"],
    )


def pass3(events: Iterable, regime: PiecewiseConstant, cfg: FVCalConfig, pcfg: FVPolicyConfig) -> Dict[str, Any]:
    """Filter over the stream (latency 0); taker prints and 1-s grid points in session with their future mids."""
    pol = FairValuePolicy(pcfg, regime)
    filt = pol.filter
    H = list(cfg.horizons_ns)
    targets: List = []
    seq = 0
    mid = math.nan
    tr_depth: List[float] = []
    tr_mk: List[List[float]] = []  # passive side x (m(t+tau) − F_t)/F_t
    tr_mk_mid: List[List[float]] = []  # passive side x (m(t+tau) − m_t)/m_t (the C1 sweep markout)
    gs: List[float] = []
    gdm: List[List[float]] = []
    next_grid: Optional[int] = None

    def resolve(before: int) -> None:
        while targets and targets[0][0] < before:
            _, _, kind, idx, h, ref = heapq.heappop(targets)
            if kind == 0:
                side, Fp, mp = ref
                tr_mk[idx][h] = side * (mid - Fp) / Fp
                tr_mk_mid[idx][h] = side * (mid - mp) / mp
            else:
                gdm[idx][h] = (mid - ref) / ref

    def usable(t: int):
        if not math.isfinite(mid) or regime.at(t) < 0.5 or filt.main is None:
            return None
        est = filt.estimate(t, 0)
        return est if est is not None and est.age_under_s <= pcfg.max_age_s else None

    for e in events:
        ts = e.ts
        if next_grid is None:
            next_grid = ts - ts % cfg.grid_ns + cfg.grid_ns
        while next_grid <= ts:  # grid point g: information strictly before g
            g = next_grid
            next_grid += cfg.grid_ns
            est = usable(g)
            if est is None:
                continue
            Fp = math.exp(est.F)
            gs.append((mid - Fp) / Fp)
            gdm.append([math.nan] * len(H))
            for h, tau in enumerate(H):
                seq += 1
                heapq.heappush(targets, (g + tau, seq, 1, len(gdm) - 1, h, mid))
        if isinstance(e, Book):
            resolve(ts)
            if e.bid > 0 and e.ask > e.bid:
                mid = 0.5 * (e.bid + e.ask)
            pol.observe_book(e)
        elif isinstance(e, Trade):
            est = usable(ts)
            if est is None:
                continue
            Fp = math.exp(est.F)
            side = 1 if e.aggr == -1 else -1  # passive side: a taker sell fills bids
            tr_depth.append(side * (Fp - e.price) / Fp * 1e4)
            tr_mk.append([math.nan] * len(H))
            tr_mk_mid.append([math.nan] * len(H))
            for h, tau in enumerate(H):
                seq += 1
                heapq.heappush(targets, (ts + tau, seq, 0, len(tr_mk) - 1, h, (side, Fp, mid)))
        elif isinstance(e, UQuote):
            pol.observe_underlying(e)
        elif isinstance(e, Mark):
            pol.observe_mark(e)
    return {
        "tr_depth": np.asarray(tr_depth),
        "tr_mk": np.asarray(tr_mk, dtype=float).reshape(-1, len(H)),
        "tr_mk_mid": np.asarray(tr_mk_mid, dtype=float).reshape(-1, len(H)),
        "gs": np.asarray(gs),
        "gdm": np.asarray(gdm, dtype=float).reshape(-1, len(H)),
        "n_under_skipped_wide": pol.skipped_wide,
    }


def freeze(cal: Dict[str, Any]) -> str:
    body = {k: v for k, v in cal.items() if k != "sha256"}
    return hashlib.sha256(json.dumps(_clean(body), sort_keys=True).encode()).hexdigest()


def _finite(x: float, what: str) -> float:
    if x is None or not math.isfinite(x):
        raise FVCalibrationError(f"{what} is not identifiable on this dev window ({x})")
    return float(x)


def calibrate(
    stream: Callable[[], Iterable],
    regime: PiecewiseConstant,
    cfg: FVCalConfig,
    *,
    maker_fee: Optional[float],
    context: str = "",
) -> Dict[str, Any]:
    """`stream()` returns a fresh merged event iterator of the dev window (called three times)."""
    p1 = pass1(stream(), regime, cfg)
    ll = p1["lead_lag"]
    theta = int(ll.theta_ns)
    notes = []
    if theta < 0:
        notes.append(f"theta_hat = {theta / 1e6:.0f} ms < 0: the perpetual LEADS its underlying; no external edge "
                     "(§2.3). The filter uses theta = 0.")
    if ll.peak_ratio < 3.0:
        notes.append(f"HY peak/median ratio {ll.peak_ratio:.2f} < 3: the lag is weakly identified (§2.2)")
    p2 = pass2(stream(), regime, cfg, max(theta, 0))
    ou = p2["ou"]
    nz, ny, no = p1["under_reg"], p1["perp_reg_session"], p1["perp_reg_closed"]
    sig_s = _finite(nz["sigma2"], "sigma^2 of the underlying in session")
    sig_c = no["sigma2"]
    if not (sig_c is not None and math.isfinite(sig_c) and sig_c > 0):
        notes.append("sigma^2 closed not identifiable (no off-session perpetual data): set to sigma^2 session")
        sig_c = sig_s
    kappa, eta2 = ou["kappa"], ou["eta2"]
    if not (math.isfinite(kappa) and kappa > 0 and math.isfinite(eta2) and eta2 > 0):
        raise FVCalibrationError(f"basis OU not identifiable (phi = {ou['phi']}): the basis is not mean-reverting "
                                 "on this window, or too short")
    r_under = max(_finite(nz["r"], "underlying noise"), cfg.r_floor)
    r_perp = max(ny["r"] if math.isfinite(ny["r"]) else cfg.r_floor, cfg.r_floor)
    cal: Dict[str, Any] = {
        "version": VERSION,
        "context": context,
        "theta_ns": theta,
        "theta_used_ns": max(theta, 0),
        "lead_lag": {
            "grid_ns": ll.grid.tolist(),
            "U": ll.U.tolist(),
            "rho": ll.rho.tolist(),
            "peak_ratio": ll.peak_ratio,
            "rho_at_theta": float(ll.rho[int(np.argmax(ll.grid == theta))]) if ll.rho.size else None,
            "thin_ns": cfg.thin_ns,
        },
        "sigma2_session": sig_s,
        "sigma2_closed": float(sig_c),
        "sigma_session_bps_per_sqrt_s": math.sqrt(max(sig_s, 0)) * 1e4,
        "r_under": r_under,
        "under_hs2_ref": p1["mean_under_hs2"],
        "r_perp": r_perp,
        "regressions": {"under_session": nz, "perp_session": ny, "perp_closed": no},
        "basis": {"kappa": kappa, "eta2": eta2, "mu": p2["intercept"], "phi": ou["phi"], "V": ou["V"],
                  "noise_var": ou["noise_var"], "half_life_s": math.log(2) / kappa, "n": ou["n"]},
        "beta_funding": p2["beta_funding"],
        "funding": {"mean": p2["funding_mean"], "sd": p2["funding_sd"]},
        "sessions": p1["sessions"],
        "session_seconds": p1["session_seconds"],
        "n_under_obs": p1["n_under_obs"],
        "n_perp_obs": p1["n_perp_obs"],
        "mean_under_half_spread_bps": math.sqrt(p1["mean_under_hs2"]) * 1e4,
        "maker_fee": maker_fee,
        "notes": notes,
    }
    pcfg = FVPolicyConfig(fv=build_fv_params(cal), r_perp=r_perp, r_under=r_under,
                          under_hs2_ref=p1["mean_under_hs2"], max_under_spread_bps=cfg.max_under_spread_bps,
                          perp_obs_min_dt_ns=cfg.perp_obs_min_dt_ns)
    p3 = pass3(stream(), regime, cfg, pcfg)
    H = list(cfg.horizons_ns)
    ia = H.index(cfg.as_horizon_ns) if cfg.as_horizon_ns in H else len(H) - 1
    depth, mkF, mkM = p3["tr_depth"], p3["tr_mk"], p3["tr_mk_mid"]
    rows = []
    for d0 in cfg.depth_grid_bps:
        sel = depth >= d0
        col = mkF[sel, ia] * 1e4 if sel.any() else np.array([])
        colm = mkM[sel, ia] * 1e4 if sel.any() else np.array([])
        rows.append({
            "depth_vs_F_bps": d0,
            "n_prints": int(sel.sum()),
            "markout_vs_F_bps": float(np.nanmean(col)) if col.size else None,
            "markout_vs_mid_bps": float(np.nanmean(colm)) if colm.size else None,
        })
    sel0 = depth >= cfg.delta0_bps
    mk0 = float(np.nanmean(mkF[sel0, ia]) * 1e4) if sel0.any() else math.nan
    cal["adverse_selection"] = {
        "delta0_bps": cfg.delta0_bps,
        "horizon_s": H[ia] / NS,
        "markout_vs_F_bps": mk0,
        "c_as_bps": max(0.0, -mk0) if math.isfinite(mk0) else None,
        "rule": "c_as = max(0, −mean markout vs F at the horizon of the taker prints at depth >= delta0 vs F)",
        "depth_table": rows,
    }
    cal["predictability"] = {
        f"{tau / NS:g}s": fvm.predictability(p3["gs"], p3["gdm"][:, h]) for h, tau in enumerate(H)
    }
    cal["horizons_ns"] = H
    cal["sha256"] = freeze(cal)
    return cal


def calibration_md(c: Dict[str, Any]) -> str:
    ll, b, a = c["lead_lag"], c["basis"], c["adverse_selection"]
    L = [
        f"# C2 calibration {c.get('symbol')} / {c.get('underlying')} — EXPLORATORY, dev only",
        "",
        f"{c.get('context')} · sessions {c['sessions']} ({c['session_seconds'] / 3600:.1f} h) · underlying obs "
        f"{c['n_under_obs']} · perpetual mid changes {c['n_perp_obs']} · sha256 {c.get('sha256')}",
        "",
        f"- lead-lag (HY contrast, HRY 2013): theta_hat = **{c['theta_ns'] / 1e6:.0f} ms** (used "
        f"{c['theta_used_ns'] / 1e6:.0f} ms), HY correlation at theta_hat {ll['rho_at_theta']}, peak/median "
        f"{ll['peak_ratio']:.2f}",
        f"- sigma underlying in session: {c['sigma_session_bps_per_sqrt_s']:.3f} bp/sqrt(s); closed (perpetual): "
        f"{math.sqrt(max(c['sigma2_closed'], 0)) * 1e4:.3f} bp/sqrt(s)",
        f"- noise: underlying r = {c['r_under']:.3e} (scaled per quote by half-spread^2 / its dev mean), "
        f"perpetual r = {c['r_perp']:.3e}; mean underlying half spread {c['mean_under_half_spread_bps']:.2f} bp",
        f"- basis OU: kappa {b['kappa']:.3e}/s (half-life {b['half_life_s']:.0f} s), "
        f"eta {math.sqrt(b['eta2']) * 1e4:.3f} "
        f"bp/sqrt(s), mu {b['mu'] * 1e4:.2f} bp, funding slope {c['beta_funding']:.4g}",
        f"- adverse selection vs F (prints at depth >= {a['delta0_bps']} bp, {a['horizon_s']:g} s): markout "
        f"{a['markout_vs_F_bps']} bp -> c_as = {a['c_as_bps']} bp",
        "",
        "## Predictability of the perpetual mid from the mispricing s = (m − F)/F (Prop. 3.2: beta -> −1 under the "
        "lag model, 0 if no external edge)",
        "",
        "| tau | n | beta | se (iid) | R^2 |",
        "|---|---|---|---|---|",
    ]
    for k, v in c["predictability"].items():
        L.append(f"| {k} | {v['n']} | {v['beta']:.3f} | {v['se_iid']:.3f} | {v['r2']:.3f} |")
    L += ["", "## Taker prints by depth of the passive side vs F", "",
          "| depth >= (bp) | prints | markout vs F (bp) | markout vs mid (bp) |", "|---|---|---|---|"]
    for r in a["depth_table"]:
        L.append(f"| {r['depth_vs_F_bps']} | {r['n_prints']} | {r['markout_vs_F_bps']} | {r['markout_vs_mid_bps']} |")
    L += ["", "Notes: " + ("; ".join(c["notes"]) or "none"), ""]
    return "\n".join(L)
