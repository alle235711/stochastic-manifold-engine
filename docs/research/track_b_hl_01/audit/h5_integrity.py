"""
audit/h5_integrity.py — point 1 of the audit: causality, bars without trades, survivorship, reproduction (uses h5_engine.py).

    python h5_integrity.py --raw DIR(daily candles from 2021 + meta.json) --derived DIR(track_b_hl_01_v1) --out results/h5_integrity.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import h5_engine as E  # noqa: E402
from dsr_audit import nw_lag, nw_lrv  # noqa: E402

CELLS = {"C1": dict(id="7c4c23cf9923", k=2.5, tiers=[2], h=0), "C2": dict(id="cc60bef4e2c2", k=2.5, tiers=[2], h=2),
         "C3": dict(id="5edeb4c12ef4", k=2.5, tiers=[1, 2], h=0)}
SEED = 20261202


def hac_t(x: np.ndarray) -> float:
    return float(x.mean() / math.sqrt(nw_lrv(x, nw_lag(x.size)) / x.size))


def truncate(p: E.Panel, b: int) -> E.Panel:
    q = object.__new__(E.Panel)
    q.coins = p.coins
    q.t_open = p.t_open[:b + 1]
    for a in ("o", "h", "l", "c", "v", "n"):
        setattr(q, a, getattr(p, a)[:, :b + 1])
    q.szd, q.maxlev, q.delisted = p.szd, p.maxlev, p.delisted
    return q


def main(raw: Path, derived: Path, out: Path, funding: Path | None = None) -> dict:
    res: dict = {}
    p = E.load_inputs(raw)
    f = E.features(p)
    nc, nb = p.shape

    # ---- reproduction of the three cells --------------------------------------------------------------------
    repro = {}
    dd = pd.read_parquet(derived / "daily_discovery.parquet").drop_duplicates(["cell_id", "day"])
    for name, c in CELLS.items():
        tr, daily, info = E.run_cell(p, f, k=c["k"], tiers=c["tiers"], h=c["h"])
        ref = pd.read_parquet(derived / f"trades_discovery_{c['id']}.parquet")
        m = tr.merge(ref, on=["coin", "fill_open_ms"], how="outer", indicator=True, suffixes=("_a", "_s"))
        both = m[m["_merge"] == "both"]
        d = dd[dd.cell_id == c["id"]].set_index("day")
        mine = daily.set_index("day").reindex(d.index).fillna(0.0)
        repro[name] = dict(
            n_mine=int(len(tr)), n_study=int(len(ref)), n_both=int(len(both)),
            only_mine=int((m["_merge"] == "left_only").sum()), only_study=int((m["_merge"] == "right_only").sum()),
            max_abs_entry=float(np.abs(both.entry_a - both.entry_s).max()), max_abs_gross=float(np.abs(both.gross_a - both.gross_s).max()),
            max_abs_sigma=float(np.abs(both.sigma_a - both.sigma_s).max()),
            max_abs_daily_gross=float(np.abs(mine.gross - d.gross).max()), max_abs_daily_fee=float(np.abs(mine.fee - d.fee).max()),
            max_abs_daily_slip=float(np.abs(mine.slip - d.slip).max()), orders_posted=info["n_orders"],
            fills_before_admission=info["n_candidates"], fill_rate=info["n_candidates"] / info["n_orders"])
    res["reproduction_gross"] = repro

    # ---- T1 truncation invariance -----------------------------------------------------------------------------
    rng = np.random.default_rng(SEED)
    cand_bars = np.flatnonzero((f["eligible"] & (f["tier"] == 2)).any(axis=0))
    cand_bars = cand_bars[cand_bars < nb - 1]
    picks = rng.choice(cand_bars, size=40, replace=False)
    worst = dict(sigma=0.0, limit=0.0, eligible=0, tier=0, n=0)
    for b in picks:
        q = truncate(p, int(b))
        fq = E.features(q)
        for key in ("sigma",):
            a, c_ = f[key][:, b], fq[key][:, b]
            ok = np.isfinite(a) | np.isfinite(c_)
            worst[key] = max(worst[key], float(np.nanmax(np.abs(np.where(ok, a - c_, 0)))))
        worst["eligible"] += int((f["eligible"][:, b] != fq["eligible"][:, b]).sum())
        worst["tier"] += int((f["tier"][:, b] != fq["tier"][:, b]).sum())
        el = f["eligible"][:, b] & (f["tier"][:, b] == 2)
        L_full = p.c[el, b] * np.exp(-2.5 * f["sigma"][el, b])
        L_trunc = q.c[el, b] * np.exp(-2.5 * fq["sigma"][el, b])
        worst["limit"] = max(worst["limit"], float(np.abs(L_full - L_trunc).max()) if el.any() else 0.0)
        worst["n"] += 1
    res["T1_truncation_invariance"] = dict(decision_bars_tested=int(len(picks)), seed=SEED, max_abs_diff_sigma=worst["sigma"],
                                           max_abs_diff_limit=worst["limit"], eligible_mismatches=worst["eligible"], tier_mismatches=worst["tier"])

    # ---- T2 strictness of the fill rule on C1 ---------------------------------------------------------------
    mask = f["eligible"] & (f["tier"] == 2)
    mask[:, nb - 1] = False
    ci, b = np.nonzero(mask)
    fb = b + 1
    raw_px = p.c[ci, b] * np.exp(-2.5 * f["sigma"][ci, b])
    tk = E.tick_size(raw_px, p.szd[ci])
    lim = np.floor(raw_px / tk + 1e-9) * tk
    o1, l1, n1 = p.o[ci, fb], p.l[ci, fb], p.n[ci, fb]
    live = np.isfinite(o1) & (n1 > 0)
    rejected_alo = live & (o1 <= lim)
    touch_only = live & (o1 > lim) & (l1 <= lim) & (l1 > lim - tk)
    filled = live & (o1 > lim) & (l1 <= lim - tk)
    zero_trade_bar = np.isfinite(o1) & (n1 == 0)
    would_fill_on_synthetic = zero_trade_bar & (o1 > lim) & (l1 <= lim - tk)
    res["T2_fill_rule_C1"] = dict(
        orders=int(ci.size), filled=int(filled.sum()), rejected_alo_open_through=int(rejected_alo.sum()),
        touch_only_not_filled=int(touch_only.sum()), min_ticks_through_over_fills=float(((lim - l1)[filled] / tk[filled]).min()),
        zero_trade_bars_with_orders=int(zero_trade_bar.sum()), zero_trade_bars_that_would_have_filled_on_synthetic_range=int(would_fill_on_synthetic.sum()))

    # ---- T3 bars without trades (n = 0) ----------------------------------------------------------------------
    n0 = (p.n == 0) & np.isfinite(p.c)
    synthetic_in_window = {}
    for name, c in CELLS.items():
        tr, _, _ = E.run_cell(p, f, k=c["k"], tiers=c["tiers"], h=c["h"])
        # for every trade: n=0 bars among the 31 closes behind sigma (decision bar b and 30 before), exit-bar candle with n=0
        cand = E.candidates(p, f, k=c["k"], tiers=c["tiers"])
        key = set(zip(tr.coin, tr.fill_open_ms))
        cnt_sig, exit_n0, trades = 0, 0, 0
        for _, r in cand.iterrows():
            coin = p.coins[int(r["ci"])]
            if (coin, int(p.t_open[int(r["fill"])])) not in key:
                continue
            trades += 1
            b = int(r["dec"])
            if n0[int(r["ci"]), max(b - 30, 0):b + 1].any():
                cnt_sig += 1
            if p.n[int(r["ci"]), int(r["fill"]) + c["h"]] == 0:
                exit_n0 += 1
        synthetic_in_window[name] = dict(trades=trades, trades_with_a_n0_bar_in_the_31_closes_behind_sigma=cnt_sig, exit_bar_n0=exit_n0)
    # eligible coin-days whose sigma depends on a synthetic return anywhere (ewma memory): coins with a n0 bar after the first trade
    first_trade = np.array([np.argmax(p.n[i] > 0) if (p.n[i] > 0).any() else nb for i in range(nc)])
    first_valid = np.array([np.argmax(np.isfinite(p.c[i])) if np.isfinite(p.c[i]).any() else nb for i in range(nc)])
    res["T3_bars_without_trades"] = dict(
        candles_returned_with_n0=int(n0.sum()), candles_total=int(np.isfinite(p.c).sum()),
        share_of_n0_before_first_real_trade=float(sum(int((n0[i, :first_trade[i]]).sum()) for i in range(nc)) / max(n0.sum(), 1)),
        coins_with_synthetic_bars_before_first_trade=int((first_trade > first_valid).sum()),
        median_days_between_first_candle_and_first_trade=float(np.median((first_trade - first_valid)[first_trade < nb])),
        per_cell=synthetic_in_window)

    # A1: all bars with n = 0 removed before any computation
    pm = E.load_inputs(raw, mask_n0=True)
    fm = E.features(pm)
    a1 = {}
    for name, c in CELLS.items():
        tr, daily, info = E.run_cell(pm, fm, k=c["k"], tiers=c["tiers"], h=c["h"])
        tr0, daily0, info0 = E.run_cell(p, f, k=c["k"], tiers=c["tiers"], h=c["h"])
        # compare on the study's discovery window (2023-03-14 .. 2025-12-31)
        lo, hi = 19430, 20454
        g1 = daily[(daily.day >= lo) & (daily.day < hi)].gross.to_numpy()
        g0 = daily0[(daily0.day >= lo) & (daily0.day < hi)].gross.to_numpy()
        a1[name] = dict(trades_masked=int(len(tr)), trades_base=int(len(tr0)), gross_mean_masked=float(g1.mean()), gross_mean_base=float(g0.mean()),
                        gross_t_masked=hac_t(g1), gross_t_base=hac_t(g0),
                        trades_in_common=int(len(set(zip(tr.coin, tr.fill_open_ms)) & set(zip(tr0.coin, tr0.fill_open_ms)))))
    res["A1_mask_n0"] = a1

    # ---- survivorship ---------------------------------------------------------------------------------------
    last_bar = np.array([int(np.where(p.n[i] > 0)[0].max()) if (p.n[i] > 0).any() else -1 for i in range(nc)])
    last_date = pd.to_datetime(p.t_open[last_bar], unit="ms")
    ended_early = last_bar < nb - 30
    surv = dict(coins_with_candles=nc, coins_in_meta=len(json.loads((raw / "meta.json").read_text())["universe"]),
                flagged_delisted=int(p.delisted.sum()), ended_before_last_30_days=int(ended_early.sum()),
                ended_early_not_flagged_delisted=[p.coins[i] for i in np.flatnonzero(ended_early & ~p.delisted)],
                flagged_delisted_still_trading_at_end=[p.coins[i] for i in np.flatnonzero(p.delisted & ~ended_early)])
    tier2_any = {p.coins[i] for i in range(nc) if p.delisted[i] and (f["tier"][i] == 2).any()}
    tier12_any = {p.coins[i] for i in range(nc) if p.delisted[i] and (f["tier"][i] >= 1).any()}
    surv["delisted_coins_ever_in_large_tercile"] = sorted(tier2_any)
    surv["delisted_coins_ever_in_mid_or_large_tercile"] = len(tier12_any)
    per_cell = {}
    for name, c in CELLS.items():
        tr, daily, info = E.run_cell(p, f, k=c["k"], tiers=c["tiers"], h=c["h"])
        dl = set(p.coins[i] for i in range(nc) if p.delisted[i])
        sel = tr.coin.isin(dl)
        # survivor-only universe: delisted coins removed from the panel before any computation
        keep = ~p.delisted
        ps = object.__new__(E.Panel)
        ps.coins = [x for x, k_ in zip(p.coins, keep) if k_]
        ps.t_open = p.t_open
        for a in ("o", "h", "l", "c", "v", "n"):
            setattr(ps, a, getattr(p, a)[keep])
        ps.szd, ps.maxlev, ps.delisted = p.szd[keep], p.maxlev[keep], p.delisted[keep]
        fs = E.features(ps)
        trs, dailys, _ = E.run_cell(ps, fs, k=c["k"], tiers=c["tiers"], h=c["h"])
        lo, hi = 19430, 20454
        gs = dailys[(dailys.day >= lo) & (dailys.day < hi)].gross.to_numpy()
        g0 = daily[(daily.day >= lo) & (daily.day < hi)].gross.to_numpy()
        per_cell[name] = dict(trades=int(len(tr)), trades_on_delisted=int(sel.sum()), share_trades_on_delisted=float(sel.mean()),
                              gross_per_trade_delisted=float(tr[sel].gross.mean()) if sel.any() else None,
                              gross_per_trade_others=float(tr[~sel].gross.mean()),
                              gross_mean_all=float(g0.mean()), gross_t_all=hac_t(g0),
                              survivor_only_trades=int(len(trs)), survivor_only_gross_mean=float(gs.mean()), survivor_only_gross_t=hac_t(gs))
    surv["per_cell"] = per_cell

    # perps that may exist on the venue but are not in meta: probe candleSnapshot with historical names
    probe = ["HPOS", "RLB", "SHIA", "MAV", "MEME", "BLUR", "CYBER", "ZRO", "BLZ", "BNT", "CANTO", "CAKE", "CATI", "CELO", "DYM", "GAS", "GMT", "HMSTR", "ILV", "IMX",
             "LISTA", "LOOM", "MANTA", "MAVIA", "NEIRO", "NTRN", "OGN", "OMNI", "ORBS", "PIXEL", "POLYX", "RDNT", "REQ", "REZ", "RSR", "SAGA", "SCR", "STG", "SUPER",
             "TNSR", "TRB", "UMA", "USTC", "W", "XAI", "YGG", "ZEN", "ZETA", "ZK", "BADGER", "BANANA", "BIO", "BOME", "GOAT", "GRASS", "KAS", "MOVE", "NOT", "PNUT",
             "POPCAT", "S", "TST", "USUAL", "VINE", "ZEREBRO", "AI16Z", "ARK", "AIXBT", "ALT", "AEVO", "BIGTIME", "BSV", "ETC", "EOS", "FIL", "GALA", "MINA", "JTO",
             "PYTH", "RUNE", "SNX", "STRK", "TAO", "TIA", "TURBO", "HYPE", "PEOPLE", "SUSHI", "COMP", "FXS", "MKR"]
    meta_names = {u["name"] for u in json.loads((raw / "meta.json").read_text())["universe"]}
    extra = []
    for c in probe:
        if c in meta_names:
            continue
        try:
            r = requests.post("https://api.hyperliquid.xyz/info", json={"type": "candleSnapshot", "req": {"coin": c, "interval": "1d", "startTime": 1672531200000, "endTime": 1767225599999}}, timeout=30)
            d = r.json() if r.status_code == 200 else []
            n_tr = sum(1 for x in d if int(x.get("n", 0)) > 0) if isinstance(d, list) else 0
            if n_tr:
                extra.append((c, n_tr))
        except Exception:
            pass
    surv["probe_names_not_in_meta"] = len([c for c in probe if c not in meta_names])
    surv["probe_names_not_in_meta_that_return_traded_candles"] = extra
    res["survivorship"] = surv
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--derived", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    r = main(a.raw, a.derived, a.out)
    print(json.dumps(r, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))[:6000])
