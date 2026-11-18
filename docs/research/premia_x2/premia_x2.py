"""
premia_x2.py — the measurements of docs/research/PREMIA_X2.md, exactly as pre-registered in prereg.py (registry line
1, pushed before any data was read). Exploratory.

    cd backend
    python ../docs/research/premia_x2/premia_x2.py tradfi  --raw /path/quantdesk-data/premia_x2_v1
    DATAKIT_ROOT=/path/quantdesk-data/explore_v1 python ../docs/research/premia_x2/premia_x2.py crypto
    python ../docs/research/premia_x2/premia_x2.py combine
    python ../docs/research/premia_x2/premia_x2.py register     # appends the result lines to the registry (once)

Outputs: docs/research/premia_x2/results/{tradfi,crypto,combine}.json and monthly series (CSV) for the combination.
Pure maths in backend/models/premia/ (growth.py, crypto.py), tests in backend/tests/test_premia_x2.py.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from models.premia import crypto as pc  # noqa: E402
from models.premia import growth as pg  # noqa: E402

RESULTS = HERE / "results"
REGISTRY = HERE / "registry_premia_x2.jsonl"
CUT = pd.Timestamp("2026-08-01")
DAY_MS = 86_400_000
HOUR_MS = 3_600_000
D0 = pd.Timestamp("2020-01-01", tz="UTC")
D_END = pd.Timestamp("2025-01-01", tz="UTC")
STABLE = {"USDC", "BUSD", "TUSD", "FDUSD", "DAI", "USDP"}
SEED = 20261118
LN2 = math.log(2.0)
G_AFTER_TAX = math.log(1.0 + 1.0 / (1.0 - 0.26))


def _dump(name: str, obj) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / name).write_text(json.dumps(obj, indent=1, default=lambda o: None if isinstance(o, float) and not
                                           math.isfinite(o) else str(o)))


# ===============================================================================================================
# TradFi: published factor returns
# ===============================================================================================================


def _kf_daily(path: Path, cols):
    z = zipfile.ZipFile(path)
    lines = z.read(z.namelist()[0]).decode("latin1").splitlines()
    i0 = next(i for i, ln in enumerate(lines) if ln.startswith(","))
    hdr = [c.strip() for c in lines[i0].split(",")]
    rows = []
    for ln in lines[i0 + 1:]:
        parts = [p.strip() for p in ln.split(",")]
        if len(parts) != len(hdr) or not parts[0].isdigit():
            break
        rows.append(parts)
    df = pd.DataFrame(rows, columns=["date"] + hdr[1:])
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    df = df.set_index("date")[cols].astype(float) / 100.0
    dropped = int((df.index >= CUT).sum())
    return df[df.index < CUT], dropped


def _aqr(path: Path, sheet: str, first: str):
    import openpyxl

    ws = openpyxl.load_workbook(path, read_only=True, data_only=True)[sheet]
    hdr, rows = None, []
    for r in ws.iter_rows(values_only=True):
        if hdr is None:
            if r and any(str(v) == first for v in r if v is not None):
                hdr = list(r)
            continue
        if r[0] is None:
            if rows:
                break
            continue
        rows.append(r)
    names = ["date" if (h is None or h == "Date") and j == 0 else str(h) for j, h in enumerate(hdr)]
    df = pd.DataFrame(rows, columns=names)
    df = df.loc[:, [c for c in df.columns if c != "None"]]
    df["date"] = pd.to_datetime(df["date"], format="%m/%d/%Y") if isinstance(df["date"].iloc[0], str) else \
        pd.to_datetime(df["date"])
    df = df.set_index("date").apply(pd.to_numeric, errors="coerce")
    dropped = int((df.index >= CUT).sum())
    return df[df.index < CUT], dropped


def load_tradfi(raw: Path):
    r = raw / "raw"
    f3, d1 = _kf_daily(r / "F-F_Research_Data_Factors_daily_CSV.zip", ["Mkt-RF", "SMB", "HML", "RF"])
    mom, d2 = _kf_daily(r / "F-F_Momentum_Factor_daily_CSV.zip", ["Mom"])
    f5, d3 = _kf_daily(r / "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip", ["RMW", "CMA"])
    ts, d4 = _aqr(r / "Time-Series-Momentum-Factors-Monthly.xlsx", "TSMOM Factors", "TSMOM")
    ce, d5 = _aqr(r / "Century-of-Factor-Premia-Monthly.xlsx", "Century of Factor Premia", "Date")
    dropped = {"kf_factors": d1, "kf_mom": d2, "kf_5f": d3, "aqr_tsmom": d4, "aqr_century": d5}
    return f3, mom, f5, ts, ce, dropped


FUT_CLASSES = ("Equity indices", "Fixed income", "Currencies", "Commodities")


def century_series(ce: pd.DataFrame):
    all_col = "All asset classes Multi-style"
    fut_cols = [c for c in ce.columns if c.startswith(FUT_CLASSES)]
    cf = ce[fut_cols].mean(axis=1, skipna=True)
    cf = cf[ce[fut_cols].notna().sum(axis=1) > 0]
    return ce[all_col].dropna(), cf, fut_cols


def monthly_rf(f3: pd.DataFrame) -> pd.Series:
    return (1 + f3["RF"]).groupby(f3.index.to_period("M")).prod() - 1


def series_report(x: pd.Series, q: float, mean_block: float, cash: float = 0.0, k_cap=None,
                  boot: bool = True) -> dict:
    v = x.dropna().to_numpy(dtype=float)
    st = pg.sharpe_stats(v, q)
    if boot:
        st["boot"] = pg.bootstrap_sharpe_ci(v, q, mean_block, reps=1000)
    c = cash / q
    kk = pg.kelly_leverage(v, np.full(v.size, c), q, k_max=200.0)
    st["kelly_k"] = kk
    st["g_kelly"] = pg.path_log_growth(v, kk, c, q)
    st["g_half_kelly"] = pg.path_log_growth(v, kk / 2, c, q)
    if k_cap is not None:
        kc = min(kk, k_cap)
        st["k_cap"] = k_cap
        st["g_capped"] = pg.path_log_growth(v, kc, c, q)
    st["k_for_ln2_point"] = pg.leverage_for_growth(st["mean_ann"], st["vol_ann"], LN2, cash)
    st["S_star_f1"] = pg.required_sharpe(LN2, 1.0, cash)
    st["S_star_f05"] = pg.required_sharpe(LN2, 0.5, cash)
    st["start"], st["end"] = str(x.dropna().index[0].date()), str(x.dropna().index[-1].date())
    last20 = x[x.index >= x.index[-1] - pd.DateOffset(years=20)].dropna().to_numpy(dtype=float)
    st["last20y_sharpe"] = pg.sharpe_stats(last20, q)["sharpe"] if last20.size > 20 else None
    return st


def cmd_tradfi(args) -> None:
    f3, mom, f5, ts, ce, dropped = load_tradfi(Path(args.raw))
    rf_d = f3["RF"]
    rf_ann = float(rf_d.mean() * 252)
    rfm = monthly_rf(f3)
    rf_ann_m = float(rfm.mean() * 12)
    out = {"dropped_rows_on_or_after_2026_08_01": dropped, "rf_ann_daily_full": rf_ann, "rows": {}}
    q_d, q_m = 252.0, 12.0
    gross_d = {"MKT": f3["Mkt-RF"], "SMB": f3["SMB"], "HML": f3["HML"], "MOM": mom["Mom"], "RMW": f5["RMW"],
               "CMA": f5["CMA"]}
    for k, x in gross_d.items():
        out["rows"][k] = {"kind": "gross" if k == "MKT" else "gross institutional (not accessible)",
                          "counted": True, **series_report(x, q_d, 21, rf_ann, k_cap=None)}
    cen_all, cen_fut, fut_cols = century_series(ce)
    gross_m = {"TSMOM": ts["TSMOM"], "TSMOM_CM": ts["TSMOM^CM"], "TSMOM_EQ": ts["TSMOM^EQ"],
               "TSMOM_FI": ts["TSMOM^FI"], "TSMOM_FX": ts["TSMOM^FX"], "CENTURY_ALL": cen_all,
               "CENTURY_FUT": cen_fut}
    for k, x in gross_m.items():
        out["rows"][k] = {"kind": "gross" + (" institutional (not accessible)" if k == "CENTURY_ALL" else ""),
                          "counted": True, **series_report(x.dropna(), q_m, 6, rf_ann_m)}
    out["century_fut_columns"] = fut_cols
    # net retail scenarios (prereg tradfi.cost_scenarios)
    net = {}
    net["MKT_fut"] = (f3["Mkt-RF"] - 0.005 / q_d, q_d, 21, rf_ann,
                      "futures: -0.5 %/yr per unit notional; collateral rf")
    for sp, tag in ((0.025, ""), (0.015, "_1.5")):
        net["MKT_cfd" + tag] = (f3["Mkt-RF"] - sp / q_d, q_d, 21, 0.0, f"CFD: -{sp:.1%}/yr per unit; collateral 0")
    net["TSMOM_fut"] = (ts["TSMOM"] - 0.01 / q_m, q_m, 6, rf_ann_m, "futures: -1 %/yr per unit of factor")
    net["CENTURY_FUT_fut"] = (cen_fut - 0.01 / q_m, q_m, 6, rf_ann_m, "futures: -1 %/yr per unit of factor")
    for sp, tag in ((0.025, ""), (0.015, "_1.5")):
        net["TSMOM_cfd" + tag] = (ts["TSMOM"] - 4 * sp / q_m, q_m, 6, 0.0, f"CFD: -4x{sp:.1%}/yr; collateral 0")
        net["CENTURY_FUT_cfd" + tag] = (cen_fut - 4 * sp / q_m, q_m, 6, 0.0, f"CFD: -4x{sp:.1%}/yr; collateral 0")
    for k, (x, q, b, cash, note) in net.items():
        cap = 20.0 if k.startswith("MKT_cfd") else None  # ESMA 20:1 major indices
        out["rows"][k] = {"kind": "net retail", "note": note, "counted": True,
                          **series_report(x.dropna(), q, b, cash, k_cap=cap)}
    # ETP on the market: account = rf + k x - TER/yr; k in {1, 2, 3, 5} (UCITS ETP); not a Sharpe row
    x = f3["Mkt-RF"].to_numpy()
    rfa = rf_d.to_numpy()
    out["etp_mkt_growth"] = {f"k{k}": pg.path_log_growth(x, k, rfa - (0.0075 * (k - 1) / q_d), q_d)
                             for k in (1, 2, 3, 5)}
    out["etp_mkt_maxdd"] = {f"k{k}": pg.max_drawdown(pg.wealth_path(x, k, rfa - 0.0075 * (k - 1) / q_d))
                            for k in (1, 2, 3, 5)}
    out["cash_growth_full"] = float(np.log1p(rf_d).mean() * q_d)
    # monthly series for the combination
    mk = (1 + f3["Mkt-RF"] + f3["RF"]).groupby(f3.index.to_period("M")).prod() - (1 + rfm)
    mon = pd.DataFrame({
        "RF": rfm,
        "MKT": mk,
        "MKT_fut": mk - 0.005 / 12, "MKT_cfd": mk - 0.025 / 12,
        "TSMOM": ts["TSMOM"].groupby(ts.index.to_period("M")).last(),
        "CENTURY_FUT": cen_fut.groupby(cen_fut.index.to_period("M")).last(),
        "CENTURY_ALL": cen_all.groupby(cen_all.index.to_period("M")).last(),
    })
    mon["TSMOM_fut"] = mon["TSMOM"] - 0.01 / 12
    mon["TSMOM_cfd"] = mon["TSMOM"] - 0.10 / 12
    mon["CENTURY_FUT_fut"] = mon["CENTURY_FUT"] - 0.01 / 12
    mon["CENTURY_FUT_cfd"] = mon["CENTURY_FUT"] - 0.10 / 12
    mon.index = mon.index.astype(str)
    RESULTS.mkdir(parents=True, exist_ok=True)
    mon.to_csv(RESULTS / "monthly_tradfi.csv")
    _dump("tradfi.json", out)
    for k, v in out["rows"].items():
        print(f"{k:20s} S={v['sharpe']:+.2f} se={v['se']:.2f} [{v['start']}..{v['end']}] last20={v['last20y_sharpe']}"
              f" kelly_k={v['kelly_k']:.2f} gK={v['g_kelly']:+.3f}")


# ===============================================================================================================
# crypto: explore_v1 discovery
# ===============================================================================================================


def _daily_from_hourly(k: pd.DataFrame, D: int) -> dict:
    ot = k["open_time"].to_numpy(dtype=np.int64)
    d0 = int(D0.value // 1_000_000)
    day = (ot - d0) // DAY_MS
    hour = ((ot - d0) % DAY_MS) // HOUR_MS
    o = k["open"].to_numpy(float)
    h = k["high"].to_numpy(float)
    c = k["close"].to_numpy(float)
    qv = k["quote_volume"].to_numpy(float)
    O01 = np.full(D + 1, np.nan)
    C00 = np.full(D + 1, np.nan)
    QV = np.zeros(D + 1)
    LAST = np.full(D + 1, np.nan)
    HIGH = np.full(D + 1, np.nan)
    m = (hour == 1) & (day >= 0) & (day <= D)
    O01[day[m]] = o[m]
    m = (hour == 23) & (day + 1 >= 0) & (day + 1 <= D)
    C00[day[m] + 1] = c[m]
    np.add.at(QV, np.clip(day + 1, 0, D), np.where((day + 1 >= 0) & (day + 1 <= D), qv, 0.0))
    # holding window of day d: [d 01:00, d+1 01:00) -> window index = floor((ot - 1h) / day)
    widx = (ot - d0 - HOUR_MS) // DAY_MS
    ok = (widx >= 0) & (widx <= D)
    order = np.argsort(ot[ok], kind="stable")
    wi, oo, hh = widx[ok][order], o[ok][order], h[ok][order]
    LAST[wi] = oo  # the last assignment per window wins (sorted by time)
    np.fmax.at(HIGH, wi, hh)
    first_day = int(day.min()) if day.size else None
    return {"O01": O01, "C00": C00, "QV": QV, "LAST": LAST, "HIGH": HIGH, "first_day": first_day}


def _funding_daily(f: pd.DataFrame, D: int) -> np.ndarray:
    F = np.zeros(D + 1)
    if f.empty:
        return F
    t = f["calc_time"].to_numpy(dtype=np.int64) - int(D0.value // 1_000_000)
    w = (t - HOUR_MS - 1) // DAY_MS  # (01:00 d, 01:00 d+1] -> d
    ok = (w >= 0) & (w <= D)
    np.add.at(F, w[ok], f["last_funding_rate"].to_numpy(float)[ok])
    return F


def build_panel(cache: Path) -> dict:
    from research.datakit.loader import load

    if cache.exists():
        z = np.load(cache, allow_pickle=True)
        return {k: z[k] for k in z.files}
    D = int((D_END - D0).days)  # 1827 decision days; index D = 2025-01-01 (never a decision day)
    uni = load("universe")
    syms = sorted(uni.loc[~uni["tradfi"].fillna(False).astype(bool), "symbol"].tolist())
    keys = ["O01", "C00", "QV", "LAST", "HIGH", "F"]
    arr = {k: [] for k in keys}
    kept, first = [], []
    for s in syms:
        k = load("klines_perp", symbols=[s])
        if k.empty:
            continue
        dd = _daily_from_hourly(k, D)
        dd["F"] = _funding_daily(load("funding", symbols=[s]), D)
        for kk in keys:
            arr[kk].append(dd[kk])
        kept.append(s)
        first.append(dd["first_day"])
    out = {k: np.stack(v, axis=1) for k, v in arr.items()}
    out["symbols"] = np.array(kept)
    out["first_day"] = np.array(first)
    for s in ("BTCUSDT", "ETHUSDT"):
        sp = _daily_from_hourly(load("klines_spot", symbols=[s]), D)
        out[f"spot_O01_{s}"] = sp["O01"]
        out[f"spot_LAST_{s}"] = sp["LAST"]
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, **out)
    return out


def holding_returns(P: dict, O01: np.ndarray, LAST: np.ndarray):
    D = O01.shape[0] - 1
    exitp = np.where(np.isfinite(O01[1:]), O01[1:], LAST[:D])
    R = exitp / O01[:D] - 1.0
    tradable = np.isfinite(O01[:D]) & np.isfinite(exitp)
    return R, tradable


def u2_members(P: dict) -> np.ndarray:
    syms = P["symbols"]
    D = P["O01"].shape[0] - 1
    base = np.array([s[:-4] if s.endswith("USDT") else s for s in syms])
    stable = np.isin(base, list(STABLE))
    days = pd.date_range(D0, periods=D, freq="D")
    M = np.zeros((D, syms.size), dtype=bool)
    cum = np.vstack([np.zeros((1, syms.size)), np.cumsum(P["QV"][:D], axis=0)])
    month_starts = [i for i, t in enumerate(days) if t.day == 1]
    log = []
    for j, d in enumerate(month_starts):
        end = month_starts[j + 1] if j + 1 < len(month_starts) else D
        lo = max(0, d - 29)
        score = cum[d + 1] - cum[lo]  # QV[lo..d] = volume of days d-30 .. d-1
        elig = (~stable) & (P["first_day"] <= d - 90) & np.isfinite(P["C00"][d])
        score = np.where(elig, score, -1.0)
        top = np.argsort(-score, kind="stable")[:10]
        top = top[score[top] > 0]
        M[d:end, top] = True
        log.append({"month": str(days[d].date()), "members": syms[top].tolist()})
    return M, log


def crypto_reports(name: str, x: np.ndarray, rf_day: np.ndarray, extra: dict) -> dict:
    v = x - rf_day  # excess over T-bill for the Sharpe (collateral earns 0 on the venue)
    st = pg.sharpe_stats(v, 365.0)
    st["boot"] = pg.bootstrap_sharpe_ci(v, 365.0, 21, reps=1000)
    kk = pg.kelly_leverage(x, None, 365.0, k_max=50.0)
    st.update({"kelly_k_account": kk, "g_kelly": pg.path_log_growth(x, kk, None, 365.0),
               "g_half_kelly": pg.path_log_growth(x, kk / 2, None, 365.0),
               "g_k1": pg.path_log_growth(x, 1.0, None, 365.0),
               "maxdd_k1": pg.max_drawdown(pg.wealth_path(x, 1.0)),
               "S_star_f1": pg.required_sharpe(LN2, 1.0, 0.0), "counted": True, **extra})
    k_used = {"kelly": kk, "half_kelly": kk / 2} if "CARRY" not in name else {"k1_capital_constrained": 1.0}
    st["path"] = {}
    for lab, k in k_used.items():
        st["path"][lab] = {"k": k, "maxdd": pg.max_drawdown(pg.wealth_path(x, k)),
                           **pg.bootstrap_halving(x, k, 365.0, (1, 5), 21, reps=1000)}
    return st


def cmd_crypto(args) -> None:
    P = build_panel(Path(args.cache))
    syms = P["symbols"]
    D = P["O01"].shape[0] - 1
    days = pd.date_range(D0, periods=D, freq="D")
    R, tradable = holding_returns(P, P["O01"], P["LAST"])
    F = P["F"][:D]
    C = P["C00"][:D]
    cost = np.where(np.isin(syms, ["BTCUSDT", "ETHUSDT"]), 0.0005 + 0.0001, 0.0005 + 0.0005)
    # cash: Ken French daily RF -> calendar-day rate per month
    f3, *_ = load_tradfi(Path(args.raw))
    rfm = monthly_rf(f3)
    per = days.to_period("M")
    rf_day = np.array([rfm.get(p, 0.0) / p.days_in_month for p in per])
    iu1 = np.isin(syms, ["BTCUSDT", "ETHUSDT"])
    M1 = np.zeros((D, syms.size), dtype=bool)
    M1[:, iu1] = True
    M2, mlog = u2_members(P)
    out = {"rows": {}, "u2_members": mlog, "n_symbols_panel": int(syms.size)}
    series = {}
    # trend
    for nm, M in (("TREND_U1", M1), ("TREND_U2", M2)):
        w = pc.trend_weights(C, M, tradable)
        parts = pc.unit_returns(w, R, F, cost)
        start = int(np.argmax(np.abs(w).sum(axis=1) > 0))
        x = parts["x"][start:]
        caps = {}
        for cap in (2.0, 3.0, 5.0, 10.0):
            xs = pc.cap_leverage({k: v[start:] for k, v in parts.items()}, 1.0, cap)
            kk = pg.kelly_leverage(x, None, 365.0, k_max=cap / max(1e-9, parts["gross_notional"][start:].mean()))
            xk = pc.cap_leverage({k: v[start:] for k, v in parts.items()}, kk, cap)
            caps[f"cap{cap:g}"] = {"k_unit_kelly_within_cap": kk, "g": float(np.mean(np.log1p(xk)) * 365),
                                   "maxdd": pg.max_drawdown(np.cumsum(np.log1p(xk))),
                                   "share_days_capped_at_k": float(np.mean(kk * parts["gross_notional"][start:] > cap))}
            del xs
        out["rows"][nm] = crypto_reports(nm, x, rf_day[start:], {
            "start": str(days[start].date()), "mean_gross_notional_unit": float(parts["gross_notional"][start:].mean()),
            "turnover_per_day_unit": float(parts["turnover"][start:].mean()),
            "cost_per_yr_unit": float(parts["cost"][start:].mean() * 365),
            "funding_paid_per_yr_unit": float(parts["funding_paid"][start:].mean() * 365),
            "gross_before_costs_funding_per_yr_unit": float(parts["gross"][start:].mean() * 365),
            "leverage_caps": caps})
        series[nm] = pd.Series(x, index=days[start:])
    # benchmarks
    w = pc.equal_weights(M2, tradable)
    parts = pc.unit_returns(w, R, F, cost)
    start = int(np.argmax(w.sum(axis=1) > 0))
    out["rows"]["BH_U2_PERP"] = crypto_reports("BH_U2_PERP", parts["x"][start:], rf_day[start:],
                                              {"start": str(days[start].date())})
    series["BH_U2_PERP"] = pd.Series(parts["x"][start:], index=days[start:])
    so, sl = P["spot_O01_BTCUSDT"], P["spot_LAST_BTCUSDT"]
    rs, ts_ = holding_returns(P, so, sl)
    ok = np.where(ts_)[0]
    xb = np.where(ts_, rs, 0.0)[ok[0]:]
    out["rows"]["BH_BTC_SPOT"] = crypto_reports("BH_BTC_SPOT", xb, rf_day[ok[0]:], {"start": str(days[ok[0]].date())})
    series["BH_BTC_SPOT"] = pd.Series(xb, index=days[ok[0]:])
    # carry
    iu = [int(np.where(syms == s)[0][0]) for s in ("BTCUSDT", "ETHUSDT")]
    Ps = np.stack([np.where(np.isfinite(P[f"spot_O01_{s}"]), P[f"spot_O01_{s}"], np.nan) for s in
                   ("BTCUSDT", "ETHUSDT")], axis=1)
    Pp = P["O01"][:, iu]
    Hp = P["HIGH"][:D, iu]
    Fc = F[:, iu]
    good = np.all(np.isfinite(Ps[:D]) & np.isfinite(Pp[:D]) & np.isfinite(Ps[1:]) & np.isfinite(Pp[1:]), axis=1)
    if not good.all():
        out["carry_days_with_missing_prices_filled_forward"] = int((~good).sum())
    Ps = pd.DataFrame(Ps).ffill().to_numpy()
    Pp = pd.DataFrame(Pp).ffill().to_numpy()
    Hp = np.where(np.isfinite(Hp), Hp, Pp[:D])
    for L in (2.0, 3.0, 5.0):
        for cs in (0.004, 0.0007):
            r = pc.carry_account(Ps, Pp, Hp, Fc, L, cs, 0.0006)
            nm = f"CARRY_U1_L{L:g}_spot{cs * 100:.2f}"
            out["rows"][nm] = crypto_reports(nm, r["r"], rf_day, {
                "start": str(days[0].date()), "rebalances": r["rebalances"], "closeouts": r["closeouts"],
                "mean_funding_received_per_yr_per_notional": float(np.nanmean(Fc.mean(axis=1)) * 365)})
            if L == 2.0 and cs == 0.004:
                series["CARRY_U1"] = pd.Series(r["r"], index=days)
    # monthly series (unit leverage), compounded within month
    mon = pd.DataFrame({k: (1 + v).groupby(v.index.to_period("M")).prod() - 1 for k, v in series.items()})
    mon.index = mon.index.astype(str)
    mon.to_csv(RESULTS / "monthly_crypto.csv")
    _dump("crypto.json", out)
    for k, v in out["rows"].items():
        print(f"{k:28s} S={v['sharpe']:+.2f} se={v['se']:.2f} start={v['start']} kellyk={v['kelly_k_account']:.2f} "
              f"gK={v['g_kelly']:+.3f} g1={v['g_k1']:+.3f} dd1={v['maxdd_k1']:.2f}")


# ===============================================================================================================
# combination
# ===============================================================================================================


def _equal_risk(df: pd.DataFrame) -> pd.Series:
    vol = df.rolling(12, min_periods=12).std().shift(1)  # trailing 12 months, known at the start of the month
    w = 1.0 / vol
    w = w.div(w.sum(axis=1), axis=0)
    return (w * df).sum(axis=1, min_count=df.shape[1])[w.notna().all(axis=1)]


def _combo_report(name: str, X: pd.DataFrame, cash_m: pd.Series, cash_ann: float, rng_seed: int = SEED) -> dict:
    """Equal-risk book of the columns of X (monthly returns of self-financing positions); Sharpe on the excess over
    the T-bill (crypto members are raw returns with collateral 0, TradFi members already excess returns)."""
    X = X.dropna()
    er = _equal_risk(X).dropna()
    crypto_cols = [c for c in X.columns if c in ("TREND_U1", "TREND_U2", "BH_U2_PERP", "CARRY_U1")]
    vol = X.rolling(12, min_periods=12).std().shift(1)
    w = (1.0 / vol).div((1.0 / vol).sum(axis=1), axis=0).loc[er.index]
    rf_part = (w[crypto_cols].sum(axis=1) * cash_m.loc[er.index]) if crypto_cols else 0.0
    st = pg.sharpe_stats((er - rf_part).to_numpy(), 12.0)
    v = er.to_numpy()
    kk = pg.kelly_leverage(v, np.full(v.size, cash_ann / 12), 12.0, k_max=200.0)
    st.update({"members": list(X.columns), "start": er.index[0], "end": er.index[-1],
               "kelly_k": kk, "g_kelly": pg.path_log_growth(v, kk, cash_ann / 12, 12.0),
               "g_half_kelly": pg.path_log_growth(v, kk / 2, cash_ann / 12, 12.0),
               "maxdd_kelly": pg.max_drawdown(pg.wealth_path(v, kk, cash_ann / 12)),
               "maxdd_half_kelly": pg.max_drawdown(pg.wealth_path(v, kk / 2, cash_ann / 12)),
               "S_star_f1": pg.required_sharpe(LN2, 1.0, cash_ann),
               "S_star_f05": pg.required_sharpe(LN2, 0.5, cash_ann),
               "counted": True})
    st["halving_kelly"] = pg.bootstrap_halving(v, kk, 12.0, (1, 5), 6, reps=2000, cash_per_period=cash_ann / 12)
    st["halving_half_kelly"] = pg.bootstrap_halving(v, kk / 2, 12.0, (1, 5), 6, reps=2000,
                                                    cash_per_period=cash_ann / 12)
    # after-tax growth at half Kelly (calendar years of the realised path)
    yrs = pd.Series(np.log1p(cash_ann / 12 + kk / 2 * v), index=pd.PeriodIndex(er.index, freq="M"))
    yearly = np.expm1(yrs.groupby(yrs.index.year).sum())
    st["after_tax_g_half_kelly"] = pg.after_tax_growth(yearly.to_numpy(), 0.26)
    st["pretax_g_half_kelly_calendar"] = float(yrs.groupby(yrs.index.year).sum().mean())
    tan = pg.tangency_sharpe(X.to_numpy(), 12.0)
    corr = X.corr().to_numpy()
    s_ind = (X.mean() / X.std() * math.sqrt(12)).to_numpy()
    rng = np.random.default_rng(rng_seed)
    tb = []
    A = X.to_numpy()
    for _ in range(1000):
        idx = pg.stationary_bootstrap_indices(A.shape[0], 6, rng)
        try:
            tb.append(pg.tangency_sharpe(A[idx], 12.0)["sharpe"])
        except np.linalg.LinAlgError:
            pass
    st["tangency"] = {"weights": dict(zip(X.columns, tan["weights"])), "sharpe_in_sample": tan["sharpe"],
                      "formula_sqrt_sRs": pg.combined_sharpe(s_ind, corr),
                      "boot_p95": float(np.quantile(tb, 0.95)), "boot_p50": float(np.quantile(tb, 0.5)),
                      "individual_sharpes": dict(zip(X.columns, s_ind.tolist())),
                      "corr": X.corr().round(3).to_dict()}
    return st


G_UNIT = {"TREND_U1": 0.40, "TREND_U2": 0.26, "BH_U2_PERP": 1.0, "MKT_cfd": 1.0, "MKT_fut": 1.0,
          "TSMOM_cfd": 4.0, "TSMOM_fut": 4.0, "CENTURY_FUT_cfd": 4.0, "CENTURY_FUT_fut": 4.0}
# TREND_* / BH measured (crypto.json mean_gross_notional_unit, rounded); TradFi 1 (market) and 4 (assumed, prereg)


def _feasible_growth(book: pd.Series, G_book: pd.Series, carry: pd.Series, cap: float, f: float = 1.0) -> dict:
    """Account: k x book (collateral 0) + carry on the capital not used as margin, a = 1 - k G / cap (>= 0).
    The carry is capital-constrained (spot fully paid): it is never levered. Grid search of k (realised path)."""
    v, gb, c = book.to_numpy(), G_book.to_numpy(), carry.reindex(book.index).fillna(0.0).to_numpy()
    kr = pg.ruin_leverage(v)
    best = (-np.inf, 0.0)
    for k in np.linspace(0, min(50.0, 0.999 * kr), 2001):
        a = np.clip(1.0 - k * gb / cap, 0.0, 1.0)
        acc = 1.0 + k * v + a * c
        if np.any(acc <= 0):
            continue
        g = float(np.mean(np.log(acc)) * 12)
        if g > best[0]:
            best = (g, k)
    gK, kK = best
    k = f * kK
    a = np.clip(1.0 - k * gb / cap, 0.0, 1.0)
    acc = k * v + a * c
    lw = np.cumsum(np.log1p(acc))
    return {"k_book": k, "g": float(np.mean(np.log1p(acc)) * 12), "carry_share_mean": float(a.mean()),
            "maxdd": pg.max_drawdown(lw), "g_carry_only_part": float(np.mean(a * c) * 12),
            "halving": pg.bootstrap_halving(acc, 1.0, 12.0, (1, 5), 6, reps=2000)}


def cmd_combine(args) -> None:
    tr = pd.read_csv(RESULTS / "monthly_tradfi.csv", index_col=0)
    cr = pd.read_csv(RESULTS / "monthly_crypto.csv", index_col=0)
    allm = tr.join(cr, how="outer")
    rf = allm["RF"]
    out = {}
    crypto_lev = ["TREND_U1", "TREND_U2", "BH_U2_PERP"]
    combos = {  # (levered members, collateral yield) ; CARRY_U1 enters on idle capital only (never levered)
        "ER_1000": (crypto_lev + ["MKT_cfd", "TSMOM_cfd", "CENTURY_FUT_cfd"], 0.0, True),
        "ER_10000": (crypto_lev + ["MKT_fut", "TSMOM_fut", "CENTURY_FUT_fut"], 0.0, True),
        "ER_CRYPTO_ONLY": (crypto_lev, 0.0, True),
        "ER_TRADFI_FUT_LONG (not pre-registered)": (["MKT_fut", "TSMOM_fut", "CENTURY_FUT_fut"], None, False),
        "ER_TRADFI_GROSS_LONG (not pre-registered)": (["MKT", "TSMOM", "CENTURY_ALL"], None, False),
    }
    for nm, (cols, cash, with_carry) in combos.items():
        X = allm[cols + (["CARRY_U1"] if with_carry else [])].dropna()
        cash_ann = float(rf.loc[X.index].mean() * 12) if cash is None else cash
        o = _combo_report(nm, X[cols], rf, cash_ann)
        if with_carry:
            Xl = X[cols]
            vol = Xl.rolling(12, min_periods=12).std().shift(1)
            w = (1.0 / vol).div((1.0 / vol).sum(axis=1), axis=0).dropna()
            book = (w * Xl.loc[w.index]).sum(axis=1)
            Gb = (w * pd.Series(G_UNIT)[cols]).sum(axis=1)
            carry = X["CARRY_U1"]
            o["feasible_with_carry"] = {f"cap{cap:g}_f{f:g}": _feasible_growth(book, Gb, carry, cap, f)
                                        for cap in (2.0, 10.0) for f in (1.0, 0.5)}
            o["carry_alone_g"] = float(np.mean(np.log1p(carry.loc[w.index])) * 12)
        if not with_carry:  # descriptive slice, last 20 years (prereg: sub-periods descriptive, never selected)
            er = _equal_risk(X[cols]).dropna()
            er20 = er[er.index >= "2006-03"]
            v20 = er20.to_numpy()
            c20 = float(rf.loc[er20.index].mean() * 12)
            k20 = pg.kelly_leverage(v20, np.full(v20.size, c20 / 12), 12.0, k_max=200.0)
            o["last20y"] = {"start": er20.index[0], "end": er20.index[-1], **pg.sharpe_stats(v20, 12.0),
                            "kelly_k": k20, "g_kelly": pg.path_log_growth(v20, k20, c20 / 12, 12.0),
                            "g_half_kelly": pg.path_log_growth(v20, k20 / 2, c20 / 12, 12.0)}
        out[nm] = o
        print(f"{nm:42s} {o['start']}..{o['end']} n={o['n']} S={o['sharpe']:+.2f} se={o['se']:.2f} "
              f"kelly={o['kelly_k']:.1f} gK={o['g_kelly']:+.3f} gH={o['g_half_kelly']:+.3f} ddK={o['maxdd_kelly']:.2f} "
              f"tanS={o['tangency']['sharpe_in_sample']:.2f} tanP95={o['tangency']['boot_p95']:.2f}")
        for kk, vv in o.get("feasible_with_carry", {}).items():
            print(f"     {kk}: k={vv['k_book']:.2f} g={vv['g']:+.3f} carry_share={vv['carry_share_mean']:.2f} "
                  f"dd={vv['maxdd']:.2f} {vv['halving']}")
    _dump("combine.json", out)


def cmd_register(args) -> None:
    from research import registry

    if len(registry.read_trials(REGISTRY)) != 1:
        raise SystemExit("register runs once, after line 1 only")
    t = json.loads((RESULTS / "tradfi.json").read_text())
    c = json.loads((RESULTS / "crypto.json").read_text())
    m = json.loads((RESULTS / "combine.json").read_text())
    keep = ("sharpe", "se", "lb95", "ub95", "lb95_bonf", "n", "start", "kelly_k", "kelly_k_account", "g_kelly",
            "g_half_kelly")
    rows = {**{f"tradfi.{k}": v for k, v in t["rows"].items()}, **{f"crypto.{k}": v for k, v in c["rows"].items()},
            **{f"combo.{k}": v for k, v in m.items()}}
    K = sum(1 for v in rows.values() if v.get("counted"))
    for name, v in rows.items():
        registry.append_trial(f"premia_x2.{name}", label="exploratory",
                              config={"row": name, "prereg_line1": registry.read_trials(REGISTRY)[0]["entry_hash"]},
                              metrics={**{k: v.get(k) for k in keep if k in v}, "K_total": K},
                              note="result row; see results/*.json", path=REGISTRY)
    print(K, "rows registered")


def cmd_summary(args) -> None:
    """K, Bonferroni bounds, verdicts (prereg verdict_rule) and the closed-form tables of PREMIA_X2.md."""
    from scipy.stats import norm

    t = json.loads((RESULTS / "tradfi.json").read_text())
    c = json.loads((RESULTS / "crypto.json").read_text())
    m = json.loads((RESULTS / "combine.json").read_text())
    rows = {**{f"tradfi.{k}": v for k, v in t["rows"].items()}, **{f"crypto.{k}": v for k, v in c["rows"].items()},
            **{f"combo.{k}": v for k, v in m.items()}}
    K = sum(1 for v in rows.values() if v.get("counted"))
    zK = float(norm.ppf(1 - 0.05 / K))
    rc_tradfi = t["rf_ann_daily_full"]
    out = {"K": K, "z_bonferroni_one_sided": zK, "rows": {}}
    for name, v in rows.items():
        cash = 0.0 if (name.startswith("crypto.") or "cfd" in name or name.startswith("combo.ER_1")
                       or name.startswith("combo.ER_C")) else rc_tradfi
        s_star = pg.required_sharpe(LN2, 1.0, cash)
        lbK = v["sharpe"] - zK * v["se"]
        if "CARRY" in name:
            # capital-constrained: spot fully paid, the account cannot be levered (k = 1): growth <= mean + 1.645 se
            ub_g = v["g_k1"] + 1.645 * v["vol_ann"] / math.sqrt(v["years"])
            verdict = "ESCLUSO (vincolo di capitale: k = 1, crescita <= %.3f)" % ub_g
        else:
            verdict = None
        if verdict is None:
            if lbK >= s_star:
                verdict = "DIMOSTRATO"
            elif v["sharpe"] >= s_star:
                verdict = "COMPATIBILE_NON_DIMOSTRATO"
            elif v["ub95"] < s_star:
                verdict = "ESCLUSO"
            else:
                verdict = "SOTTO S* (stima), NON ESCLUSO al 95 %"
        out["rows"][name] = {"sharpe": v["sharpe"], "se": v["se"], "lb95": v["lb95"], "ub95": v["ub95"],
                             "lb95_bonf_K": lbK, "S_star_f1": s_star, "verdict_sharpe": verdict,
                             "start": v.get("start"), "end": v.get("end"), "years": v.get("years")}
    tab = {}
    for cash in (0.0, 0.03):
        for f in (1.0, 0.75, 0.5, 0.25):
            tab[f"rc{cash:g}_f{f:g}"] = {"S_star_pre_tax": pg.required_sharpe(LN2, f, cash),
                                        "S_star_after_tax": pg.required_sharpe(G_AFTER_TAX, f, cash),
                                        "p_ever_halve_rc0_only": pg.p_halving_kelly_fraction(f) if cash == 0 else None,
                                        "vol_of_wealth_pre_tax": f * pg.required_sharpe(LN2, f, cash)}
    out["required_sharpe"] = tab
    # finite-horizon halving at the target growth, f of Kelly (r_c = 0)
    hz = {}
    for f in (1.0, 0.5):
        S = pg.required_sharpe(LN2, f, 0.0)
        hz[f"f{f:g}"] = {f"{h}y": pg.p_below_within(0.5, LN2, f * S, h) for h in (1, 5, 10)}
    out["halving_at_target"] = hz
    out["years_to_show"] = {f"true{S:g}": {f"thr{thr:g}": pg.years_to_show(S, thr) for thr in (0.0, 1.15)}
                            for S in (0.5, 1.0, 1.15, 1.5, 2.0, 3.0)}
    _dump("summary.json", out)
    print("K =", K, "z =", round(zK, 3))
    for k, v in out["rows"].items():
        print(f"{k:50s} S={v['sharpe']:+.2f} se={v['se']:.2f} lbK={v['lb95_bonf_K']:+.2f} ub={v['ub95']:+.2f} "
              f"S*={v['S_star_f1']:.2f} {v['verdict_sharpe']}")
    print(json.dumps(tab, indent=0)[:1500])
    print(hz)
    print(out["years_to_show"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["tradfi", "crypto", "combine", "summary", "register"])
    ap.add_argument("--raw", default=str(HERE.parents[3] / "quantdesk-data" / "premia_x2_v1"))
    ap.add_argument("--cache", default="/tmp/premia_x2_panel.npz")
    args = ap.parse_args()
    {"tradfi": cmd_tradfi, "crypto": cmd_crypto, "combine": cmd_combine, "summary": cmd_summary,
     "register": cmd_register}[args.cmd](args)


if __name__ == "__main__":
    main()
