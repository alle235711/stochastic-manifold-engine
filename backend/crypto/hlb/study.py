"""
crypto/hlb/study.py — evaluation of the registered cells of docs/research/TRACK_B_HL_01.md (I/O + orchestration).

    cd backend
    python -m crypto.hlb.study discovery            # every cell of registry line 2, discovery window only
    python -m crypto.hlb.study cells --spec FILE     # extra registered cells (robustness / optimisation rounds)
    python -m crypto.hlb.study validate --token HASH # frozen candidates, validation window, ONE shot

Every evaluation appends its metrics to docs/research/track_b_hl_01/registry.jsonl and writes
docs/research/track_b_hl_01/results/<name>.json. The cells themselves must already be registered (line 2 or a later
pre-registration line): `cells` refuses a spec whose sha256 is not quoted by an earlier registry line.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from crypto.hlb import cutoff, features, grid, stats, trades
from crypto.hlb.book import Costs, run_book

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs" / "research" / "track_b_hl_01"
REGISTRY = DOCS / "registry.jsonl"
RESULTS = DOCS / "results"
STUDY = "track_b_hl_01"
DAY_MS = 86_400_000

DEFAULT_COSTS = dict(maker=0.00015, taker=0.00045, slip={0: 0.0030, 1: 0.0015, 2: 0.0005})
# First 4h bar of BTC under the 5000-candle limit (2024-08-17T08:00Z). Coins whose whole life fits in 5000 bars
# (mostly perps delisted before 2026) reach back to 2022: before this instant the cross-section would contain only
# those, so the panel starts here for every coin (registry line 2: discovery [2024-08-17, 2026-01-01)).
PANEL_START_MS = 1723881600000
PER_TRADE_KEYS = ("gross", "to_fillbar_close", "slip_cost", "fee_in", "fee_out", "funding", "net",
                  "mk0", "mk1", "mk3", "mk6")


_PREMIUM: Dict = {}
_FUND: Dict = {}


def funding_regime_mask(p, t, hours: int = 24) -> np.ndarray:
    """True where the coin's mean hourly funding over the `hours` rows stamped strictly before T_b (the row stamped
    at the next bar open, published a few ms after T_b, is excluded) is > 0 (longs pay: long crowding).
    NaN-only windows -> False."""
    fund, h0 = _FUND[id(p)]
    Hd = (p.t_close[t.dec] + 1 - h0) // grid.HOUR_MS  # hour index of the next bar open (= T_b + 1 ms)
    idx = Hd[:, None] - np.arange(1, hours + 1)[None, :]
    ok = (idx >= 0) & (idx < fund.shape[1])
    vals = np.where(ok, fund[t.coin[:, None], np.clip(idx, 0, fund.shape[1] - 1)], np.nan)
    cnt = np.isfinite(vals).sum(axis=1)
    mean = np.where(cnt > 0, np.nansum(vals, axis=1) / np.maximum(cnt, 1), np.nan)
    return np.isfinite(mean) & (mean > 0)


def load_inputs(period: str = "discovery", token: Optional[str] = None, interval: str = "4h"):
    from crypto.hlb import loader  # I/O only here

    c = loader.load(f"candles_{interval}", period=period, validation_token=token)
    m = loader.load("meta")
    fu = loader.load("funding", period=period, validation_token=token)
    start = PANEL_START_MS if interval == "4h" else None  # 1d candles are not truncated by the 5000 limit
    if start is not None:
        c = c[c["t"] >= start]
    p = grid.build_panel(c[["coin", "t", "o", "h", "l", "c", "v", "n"]], interval, meta=m, t_start=start)
    h0 = int(p.t_open[0])
    h1 = int(p.t_close[-1] // grid.HOUR_MS * grid.HOUR_MS)
    fund = grid.funding_grid(fu, p.coins, h0, h1)
    prem = grid.funding_grid(fu.drop(columns=["rate"]).rename(columns={"premium": "rate"}), p.coins, h0, h1)
    _PREMIUM[id(p)] = prem
    _FUND[id(p)] = (fund, h0)
    return p, fund, h0


def _mdd(cum: np.ndarray) -> float:
    eq = 1.0 + cum
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))
    return float(np.max(1.0 - np.concatenate([[1.0], eq]) / peak))


def cell_trades(p, f, spec: Dict):
    hyp = spec["hyp"]
    if hyp == "H1":
        t = trades.drm_trades(p, f, k=spec["k"], h=spec["h"], side=spec["side"], tiers=spec.get("tiers"),
                              delta=spec.get("delta", 0.0))
        if spec.get("regime") == "funding_pos":
            m = funding_regime_mask(p, t)
            t = trades.Trades(t.coin[m], t.dec[m], t.fill[m], t.exit[m], t.side[m], t.entry[m], t.maker_entry[m],
                              t.tier[m], t.sigma[m], t.fill_bar_mae[m], dict(t.info, regime_kept=int(m.sum())))
    elif hyp == "H1T":
        t = trades.taker_reversal_trades(p, f, k=spec["k"], h=spec["h"], side=spec["side"], tiers=spec.get("tiers"))
    elif hyp == "H2":
        t = trades.leadlag_trades(p, f, z0=spec["z0"], h=spec["h"], tiers=spec["tiers"])
    elif hyp == "H4":
        # H1 fills (both sides); at the fill-bar close hold h more bars only if the fill bar's mean hourly premium
        # (Hyperliquid impact price vs oracle, fundingHistory `premium`, the 4 rows stamped t_f+1h .. t_f+4h) shows a
        # venue-specific dislocation in the fill direction: <= -p0 for a long, >= +p0 for a short; else exit at the
        # fill-bar close (h = 0).
        prem = _PREMIUM[id(p)]
        parts = [trades.drm_trades(p, f, k=spec["k"], h=spec["h"], side=sd, tiers=spec.get("tiers"),
                                   delta=spec.get("delta", 0.0)) for sd in (1, -1)]
        t = trades.Trades.concat(parts)
        h0 = int(p.t_open[0])
        Hf = (p.t_open[t.fill] - h0) // grid.HOUR_MS
        idx = Hf[:, None] + np.arange(1, 5)[None, :]
        ok = idx < prem.shape[1]
        vals = np.where(ok, prem[t.coin[:, None], np.minimum(idx, prem.shape[1] - 1)], np.nan)
        cnt = np.isfinite(vals).sum(axis=1)
        pm = np.where(cnt > 0, np.nansum(vals, axis=1) / np.maximum(cnt, 1), np.nan)
        dislocated = np.where(t.side > 0, pm <= -spec["p0"], pm >= spec["p0"])
        dislocated &= np.isfinite(pm)
        new_exit = np.where(dislocated, t.exit, t.fill)
        t = trades.Trades(t.coin, t.dec, t.fill, new_exit, t.side, t.entry, t.maker_entry, t.tier, t.sigma,
                          t.fill_bar_mae, dict(hyp="H4", fills=len(t), dislocated=int(dislocated.sum()),
                                               orders_posted=sum(x.info["orders_posted"] for x in parts)))
        t.info["_planned_h"] = np.where(dislocated, spec["h"], 0)
    elif hyp == "H3":
        parts = [trades.drm_trades(p, f, k=spec["k"], h=spec["h"], side=sd, tiers=spec.get("tiers"),
                                   delta=spec.get("delta", 0.0)) for sd in (1, -1)]
        t = trades.Trades.concat(parts)
        t.info = dict(hyp="H3", fills=len(t), orders_posted=sum(x.info["orders_posted"] for x in parts))
    else:
        raise ValueError(hyp)
    planned = t.info.pop("_planned_h", spec["h"])
    keep = (t.exit - t.fill) == planned  # drop holdings truncated by the end of the window
    t2 = trades.Trades(t.coin[keep], t.dec[keep], t.fill[keep], t.exit[keep], t.side[keep], t.entry[keep],
                       t.maker_entry[keep], t.tier[keep], t.sigma[keep], t.fill_bar_mae[keep], dict(t.info))
    return t2


def evaluate(p, f, fund, h0, spec: Dict, day_lo: int, day_hi: int, costs: Optional[Dict] = None) -> Dict:
    cs = Costs(**(costs or DEFAULT_COSTS))
    t = cell_trades(p, f, spec)
    res = run_book(p, t, costs=cs, funding=fund, funding_h0=h0, day_lo=day_lo, day_hi=day_hi,
                   exit_mode=spec.get("exit_mode", "taker"), hedge=hedge_for(p, f, spec))
    d = res.daily
    tr = res.trades
    net = d["net"].to_numpy()
    keys = ("orders_posted", "orders_accepted", "fills")
    out = dict(spec=spec, info={**res.info, **{k: v for k, v in t.info.items() if k in keys}})
    out["days"] = int(net.size)
    out["day_lo"] = int(day_lo)
    out["day_hi"] = int(day_hi)
    out["n_trades"] = int(len(tr))
    out["net"] = stats.hac_summary(net)
    out["gross"] = stats.hac_summary(d["gross"].to_numpy())
    comp = {k: float(d[k].mean()) for k in ("gross", "fee", "slip", "funding", "net")}
    if len(tr):
        w = tr["w"].to_numpy()
        comp["to_fillbar_close_per_day"] = float((tr["to_fillbar_close"] * w).sum() / max(net.size, 1))
        out["per_trade"] = {k: float(tr[k].mean()) for k in PER_TRADE_KEYS + ("max_adverse",)}
        out["per_trade_median_net"] = float(tr["net"].median())
        out["hit_rate"] = float((tr["net"] > 0).mean())
        out["maker_share_of_executions"] = float(tr["maker"].sum() / (2 * len(tr)))
        out["turnover_per_day"] = float(2 * w.sum() / max(net.size, 1))
        posted = t.info.get("orders_posted")
        out["fill_rate"] = float(t.info["fills"] / posted) if posted else None
        out["coins_traded"] = int(tr["coin"].nunique())
        best5 = np.sort(net)[::-1][:5].sum()
        out["net_mean_without_best5_days"] = float((net.sum() - best5) / net.size)
        half = net.size // 2
        out["net_mean_halves"] = [float(net[:half].mean()), float(net[half:].mean())]
        out["top10_trades_share_of_net"] = float(np.sort((tr["net"] * w).to_numpy())[::-1][:10].sum()
                                                 / ((tr["net"] * w).sum() or np.nan))
    out["components_daily_mean"] = comp
    out["exposure_mean"] = float(d["exposure_max"].mean())
    out["mdd_unit"] = _mdd(np.cumsum(net))
    out["_daily"] = d
    return out


_BETA_CACHE: Dict = {}


def hedge_for(p, f, spec: Dict):
    """BTC beta hedge (crypto/hlb/book.run_book `hedge`): 180-bar rolling OLS beta of each coin on BTC, read at
    the decision bar (uses bars <= b only), clipped to [0, 3]; BTC taker slip 5 bp."""
    if spec.get("hedge") != "BTC":
        return None
    key = (id(p), id(f))
    if key not in _BETA_CACHE:
        ib = p.coin_index("BTC")
        _BETA_CACHE[key] = features.rolling_beta(f.logret, f.logret[ib], 180)
    return dict(ref=p.coin_index("BTC"), beta=_BETA_CACHE[key], slip=DEFAULT_COSTS["slip"][2], beta_clip=(0.0, 3.0))


def discovery_window(p, f):
    any_elig = np.flatnonzero(f.eligible.any(axis=0))
    day_lo = int(p.t_close[any_elig[0]] // DAY_MS) + 1 if any_elig.size else int(p.t_close[0] // DAY_MS)
    day_hi = cutoff.SPLIT_MS // DAY_MS
    return day_lo, day_hi


def line2_cells() -> List[Dict]:
    cells = []
    for k in (2, 3, 4):
        for h in (0, 1, 3):
            for side in (1, -1):
                for tier in (0, 1, 2):
                    cells.append(dict(hyp="H1", k=k, h=h, side=side, tiers=[tier], delta=0.0))
    for side in (1, -1):
        for tier in (0, 1, 2):
            cells.append(dict(hyp="H1T", k=3, h=1, side=side, tiers=[tier]))
    for z0 in (2, 3):
        for h in (0, 2):
            for tier in (0, 1):
                cells.append(dict(hyp="H2", z0=z0, h=h, tiers=[tier]))
    return cells


def cell_id(spec: Dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:12]


def _strip(o: Dict) -> Dict:
    return {k: v for k, v in o.items() if not k.startswith("_")}


def registered_trials() -> int:
    """N for the deflated Sharpe: the largest cumulative trial count declared by any registry line so far."""
    from research import registry

    n = 0
    for line in registry.read_trials(REGISTRY):
        c = line.get("config", {})
        n = max(n, int(c.get("cumulative_trials") or 0))
    return n


def add_dsr(evals: List[Dict], n_trials: int) -> float:
    srs = [e["net"]["mean"] / e["net"]["sd"] for e in evals if e["net"].get("sd")]
    var_sr = float(np.var(srs, ddof=1)) if len(srs) > 2 else None
    for e in evals:
        x = e["_daily"]["net"].to_numpy()
        e["dsr"] = stats.deflated_sharpe(x, n_trials, var_sr)
        e["dsr_null_var"] = stats.deflated_sharpe(x, n_trials, None)
        g = e["gross"]
        e["flags"] = dict(gross_real=bool(g.get("t_hac", -9) >= 3.0),
                          net_pass=bool(e["net"].get("t_hac", -9) >= 2.0 and e["dsr"]["dsr"] >= 0.95))
    return var_sr


def run_discovery(out_name: str = "discovery_line2") -> Dict:
    from research import registry

    p, fund, h0 = load_inputs("discovery")
    f = features.compute(p)
    day_lo, day_hi = discovery_window(p, f)
    cells = line2_cells()
    evals = [evaluate(p, f, fund, h0, s, day_lo, day_hi) for s in cells]
    n_trials = max(len(cells), registered_trials())
    var_sr = add_dsr(evals, n_trials)
    summary = dict(window=dict(day_lo=day_lo, day_hi=day_hi, days=day_hi - day_lo,
                               first_day=str(pd.to_datetime(day_lo * DAY_MS, unit="ms").date()),
                               last_day=str(pd.to_datetime((day_hi - 1) * DAY_MS, unit="ms").date())),
                   panel=dict(coins=len(p.coins), bars=int(p.shape[1]),
                              eligible_coin_bars=int(f.eligible.sum())),
                   n_trials=n_trials, var_sr_daily=var_sr,
                   cells=[dict(id=cell_id(e["spec"]), **_strip(e)) for e in evals])
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{out_name}.json").write_text(json.dumps(registry._clean(summary), indent=1, sort_keys=True))
    compact = [dict(id=cell_id(e["spec"]), spec=e["spec"], n=e["n_trades"],
                    gross_mean=e["gross"].get("mean"), gross_t=e["gross"].get("t_hac"),
                    net_mean=e["net"].get("mean"), net_t=e["net"].get("t_hac"),
                    sharpe=e["net"].get("sharpe_ann"), dsr=e["dsr"]["dsr"], **e["flags"]) for e in evals]
    registry.append_trial(STUDY, label="exploratory",
                          config=dict(phase=1, evaluates="registry line 2 (68 cells)", cells=cells),
                          dataset_window=summary["window"],
                          metrics=dict(n_trials=n_trials, var_sr_daily=var_sr, cells=compact),
                          note="phase 1 discovery evaluation of line 2", path=REGISTRY)
    return summary


def kelly_for(daily: pd.DataFrame, m_cap_abs: float = 20.0) -> Dict:
    r = daily["net"].to_numpy()
    worst = daily["worst_intraday"].to_numpy()
    mm = daily["mm_max"].to_numpy()
    mm_max = float(np.max(mm)) if mm.size else 0.0
    m_cap = min(m_cap_abs, 1.0 / (2.0 * mm_max)) if mm_max > 0 else m_cap_abs  # initial margin <= equity
    h = stats.hac_summary(r)
    lb_shift = h["mean"] - h["lb95_one_sided"]
    rep = stats.kelly_report(r, worst, mm, m_cap, lb_shift)
    rep["m_cap_initial_margin"] = m_cap
    rep["lb_shift"] = lb_shift
    return rep


def full_metrics(e: Dict) -> Dict:
    d = e["_daily"]
    out = _strip(e)
    out["ci_bootstrap"] = stats.block_ci(d["net"].to_numpy())
    out["kelly"] = kelly_for(d)
    out["annualised"] = dict(net_mean_pct_per_day=100 * e["net"]["mean"],
                             net_simple_ann_pct=100 * 365 * e["net"]["mean"],
                             net_ci95_pct_per_day=[100 * e["net"]["ci95_lo"], 100 * e["net"]["ci95_hi"]])
    return out


def _registered_spec(spec_file: Path) -> Dict:
    """A spec file may be evaluated only if its sha256 is quoted (config.spec_sha256) by a registry line."""
    from research import registry

    raw = spec_file.read_bytes()
    h = hashlib.sha256(raw).hexdigest()
    registry.verify(REGISTRY)
    for line in registry.read_trials(REGISTRY):
        if line.get("config", {}).get("spec_sha256") == h:
            return dict(json.loads(raw), _sha=h, _line=line["entry_hash"], _frozen=bool(line["config"].get("frozen")))
    raise SystemExit(f"{spec_file}: sha256 {h} is not registered; write the pre-registration line first")


def run_cells(spec_file: Path, gross_only: bool = False) -> Dict:
    """Extra registered cells (robustness checks, optimisation rounds) on the DISCOVERY window. gross_only: the
    funding-independent stage (gross mean and t, counts, markouts), as run_discovery_gross."""
    from research import registry

    spec = _registered_spec(spec_file)
    iv = spec.get("interval", "4h")
    if gross_only:
        p, _fund, h0 = load_inputs("discovery", interval=iv)
        f = features.compute(p)
        day_lo, day_hi = discovery_window(p, f)
        zero = dict(maker=0.0, taker=0.0, slip={0: 0.0, 1: 0.0, 2: 0.0})
        rows = []
        for c in spec["cells"]:
            hspec = dict(c)
            e = evaluate(p, f, None, h0, hspec, day_lo, day_hi, costs=zero)
            g = e["gross"]
            pt = e.get("per_trade", {})
            rows.append(dict(id=cell_id(c), spec=c, n=e["n_trades"], gross_mean=g.get("mean"), gross_t=g.get("t_hac"),
                             gross_real=bool(g.get("t_hac", -9) >= 3.0),
                             mk=[pt.get(k) for k in ("mk0", "mk1", "mk3", "mk6")],
                             gross_ex_top5_t=stats.hac_summary(
                                 np.sort(e["_daily"]["gross"].to_numpy())[:-5])["t_hac"]))
        (RESULTS / f"{spec['name']}_gross.json").write_text(json.dumps(registry._clean(dict(cells=rows)), indent=1))
        registry.append_trial(STUDY, label="exploratory",
                              config=dict(evaluates=spec["name"], spec_sha256_evaluated=spec["_sha"], stage="gross"),
                              dataset_window=dict(day_lo=day_lo, day_hi=day_hi),
                              metrics=dict(cells=[{k: r[k] for k in ("id", "spec", "n", "gross_mean", "gross_t",
                                                                     "gross_real")} for r in rows]),
                              note=f"evaluation of registered spec {spec['name']}, stage gross", path=REGISTRY)
        return dict(name=spec["name"], cells=rows, gross_only=True)
    p, fund, h0 = load_inputs("discovery", interval=iv)
    f = features.compute(p)
    day_lo, day_hi = discovery_window(p, f)
    evals = [evaluate(p, f, fund, h0, c, day_lo, day_hi, costs=c.get("costs")) for c in spec["cells"]]
    n_trials = max(int(spec["cumulative_trials"]), registered_trials())
    add_dsr(evals, n_trials)
    # cross-trial variance: reuse the line-2 variance (the extra cells are few)
    v2 = json.loads((RESULTS / "discovery_line2.json").read_text()).get("var_sr_daily")
    for e in evals:
        e["dsr"] = stats.deflated_sharpe(e["_daily"]["net"].to_numpy(), n_trials, v2)
        e["flags"]["net_pass"] = bool(e["net"].get("t_hac", -9) >= 2.0 and e["dsr"]["dsr"] >= 0.95)
    full = [dict(id=cell_id(e["spec"]), **full_metrics(e)) for e in evals]
    name = spec["name"]
    (RESULTS / f"{name}.json").write_text(json.dumps(registry._clean(dict(name=name, n_trials=n_trials,
                                                                          cells=full)), indent=1, sort_keys=True))
    compact = [dict(id=c["id"], spec=c["spec"], n=c["n_trades"], gross_t=c["gross"].get("t_hac"),
                    net_mean=c["net"].get("mean"), net_t=c["net"].get("t_hac"), sharpe=c["net"].get("sharpe_ann"),
                    dsr=c["dsr"]["dsr"], **c["flags"]) for c in full]
    registry.append_trial(STUDY, label="exploratory", config=dict(evaluates=name, spec_sha256_evaluated=spec["_sha"]),
                          dataset_window=dict(day_lo=day_lo, day_hi=day_hi), metrics=dict(cells=compact),
                          note=f"evaluation of registered spec {name}", path=REGISTRY)
    return dict(name=name, cells=full)


def run_validation(spec_file: Path, token: str) -> Dict:
    """ONE shot: frozen candidates on [2026-01-01, 2026-08-01); features warm up on the discovery bars."""
    from research import registry

    spec = _registered_spec(spec_file)
    if not spec["_frozen"] or spec["_line"] != token:
        raise SystemExit("validation needs the token of the frozen registry line that quotes this spec")
    done = [ln for ln in registry.read_trials(REGISTRY) if ln.get("config", {}).get("validation_of") == token]
    if done:
        raise SystemExit("validation already run for this token (one shot)")
    p, fund, h0 = load_inputs("all", token=token)
    f = features.compute(p)
    b_split = int(np.searchsorted(p.t_close, cutoff.SPLIT_MS))
    day_lo, day_hi = cutoff.SPLIT_MS // DAY_MS, cutoff.CUTOFF_MS // DAY_MS
    registry.append_trial(STUDY, label="confirmatory", config=dict(validation_of=token, stage="start"),
                          dataset_window=dict(day_lo=day_lo, day_hi=day_hi), metrics={},
                          note="validation started (one shot)", path=REGISTRY)
    out = []
    for c in spec["cells"]:
        c2 = dict(c)
        t = cell_trades(p, f, c2)
        keep = t.dec >= b_split - 1
        t = trades.Trades(t.coin[keep], t.dec[keep], t.fill[keep], t.exit[keep], t.side[keep], t.entry[keep],
                          t.maker_entry[keep], t.tier[keep], t.sigma[keep], t.fill_bar_mae[keep], dict(t.info))
        cs = Costs(**(c.get("costs") or DEFAULT_COSTS))
        res = run_book(p, t, costs=cs, funding=fund, funding_h0=h0, day_lo=day_lo, day_hi=day_hi,
                       exit_mode=c.get("exit_mode", "taker"), hedge=hedge_for(p, f, c))
        e = dict(spec=c, n_trades=int(len(res.trades)), net=stats.hac_summary(res.daily["net"].to_numpy()),
                 gross=stats.hac_summary(res.daily["gross"].to_numpy()), _daily=res.daily, info=res.info,
                 per_trade={k: float(res.trades[k].mean()) for k in PER_TRADE_KEYS}
                 if len(res.trades) else {},
                 components_daily_mean={k: float(res.daily[k].mean()) for k in ("gross", "fee", "slip", "funding",
                                                                                "net")})
        e["pass"] = bool(e["net"].get("t_hac", -9) >= 1.645)
        out.append(dict(id=cell_id(c), **full_metrics(e)))
    (RESULTS / "validation.json").write_text(json.dumps(registry._clean(dict(token=token, cells=out)), indent=1,
                                                        sort_keys=True))
    registry.append_trial(STUDY, label="confirmatory", config=dict(validation_of=token, stage="result"),
                          dataset_window=dict(day_lo=day_lo, day_hi=day_hi),
                          metrics=dict(cells=[dict(id=o["id"], net_mean=o["net"].get("mean"),
                                                   net_t=o["net"].get("t_hac"), pass_=o["pass"]) for o in out]),
                          note="validation result (one shot)", path=REGISTRY)
    return dict(cells=out)


def run_discovery_gross() -> Dict:
    """Stage 1 of the line-2 evaluation: funding-independent quantities only (gross daily mean and HAC t, trade
    counts, fill rates, markouts, the fill-bar component). Net figures need the complete funding panel and come
    in stage 2 (run_discovery). Nothing net is computed or written here."""
    from research import registry

    p, _fund, h0 = load_inputs("discovery")
    f = features.compute(p)
    day_lo, day_hi = discovery_window(p, f)
    zero = dict(maker=0.0, taker=0.0, slip={0: 0.0, 1: 0.0, 2: 0.0})
    rows = []
    for spec in line2_cells():
        e = evaluate(p, f, None, h0, spec, day_lo, day_hi, costs=zero)
        g = e["gross"]
        pt = e.get("per_trade", {})
        rows.append(dict(id=cell_id(spec), spec=spec, n=e["n_trades"], fill_rate=e.get("fill_rate"),
                         gross_mean=g.get("mean"), gross_t=g.get("t_hac"), gross_real=bool(g.get("t_hac", -9) >= 3.0),
                         mk0=pt.get("mk0"), mk1=pt.get("mk1"), mk3=pt.get("mk3"), mk6=pt.get("mk6"),
                         per_trade_gross=pt.get("gross"), to_fillbar_close=pt.get("to_fillbar_close"),
                         dropped_cap=e["info"].get("dropped_cap"), exposure_mean=e["exposure_mean"]))
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = dict(stage="gross", window=dict(day_lo=day_lo, day_hi=day_hi), cells=rows)
    (RESULTS / "discovery_line2_gross.json").write_text(json.dumps(registry._clean(out), indent=1, sort_keys=True))
    registry.append_trial(STUDY, label="exploratory",
                          config=dict(phase=1, evaluates="registry line 2 (68 cells)", stage="gross",
                                      note="funding-independent stage; net in stage 2 with the full funding panel"),
                          dataset_window=dict(day_lo=day_lo, day_hi=day_hi),
                          metrics=dict(cells=[{k: r[k] for k in ("id", "spec", "n", "gross_mean", "gross_t",
                                                                 "gross_real")} for r in rows]),
                          note="phase 1 discovery evaluation of line 2, stage 1 (gross)", path=REGISTRY)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m crypto.hlb.study")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("discovery")
    sub.add_parser("discovery-gross")
    pc = sub.add_parser("cells")
    pc.add_argument("--spec", type=Path, required=True)
    pc.add_argument("--gross-only", action="store_true")
    pv = sub.add_parser("validate")
    pv.add_argument("--spec", type=Path, required=True)
    pv.add_argument("--token", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "discovery-gross":
        r = run_discovery_gross()
        for c in r["cells"]:
            print(c["id"], json.dumps(c["spec"]), c["n"], c["fill_rate"] and round(c["fill_rate"], 4),
                  round(c["gross_mean"] * 1e4, 2), round(c["gross_t"], 2), c["gross_real"],
                  None if c["mk0"] is None else [round(c[k] * 1e4, 1) for k in ("mk0", "mk1", "mk3", "mk6")])
        return 0
    if a.cmd == "cells":
        r = run_cells(a.spec, gross_only=a.gross_only)
        if a.gross_only:
            for c in r["cells"]:
                print(c["id"], json.dumps(c["spec"]), c["n"], round(c["gross_mean"] * 1e4, 2), round(c["gross_t"], 2),
                      c["gross_real"], [None if x is None else round(x * 1e4, 1) for x in c["mk"]],
                      round(c["gross_ex_top5_t"], 2))
            return 0
        for c in r["cells"]:
            print(c["id"], c["spec"], c["n_trades"], c["net"].get("t_hac"), c["net"].get("sharpe_ann"), c["flags"])
        return 0
    if a.cmd == "validate":
        r = run_validation(a.spec, a.token)
        for c in r["cells"]:
            print(c["id"], c["spec"], c["n_trades"], c["net"].get("mean"), c["net"].get("t_hac"), c["pass"])
        return 0
    if a.cmd == "discovery":
        s = run_discovery()
        for c in s["cells"]:
            sp = c["spec"]
            print(c["id"], sp, c["n_trades"], round(c["gross"].get("t_hac", float("nan")), 2),
                  round(c["net"].get("t_hac", float("nan")), 2), round(c["net"].get("sharpe_ann", float("nan")), 2),
                  round(c["dsr"]["dsr"], 3), c["flags"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
