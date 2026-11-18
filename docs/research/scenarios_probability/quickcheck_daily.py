"""
Quick check QC-D1 (exploratory, ranking only): four daily "clocks" of contrarian trades on large US stocks.

Scenarios of docs/research/SCENARIOS_PROBABILITY.md measured here, each with ONE primary cell:
  RL  liquidity reversal after an extreme idiosyncratic daily shock      (signal close t, trade O_{t+1} -> C_{t+5})
  AO  attention overshoot: intraday give-back the day after a high-attention up move (short O_{t+1} -> C_{t+1})
  CA  closing-auction pressure reverting overnight (long C_t -> O_{t+1}); CONTAMINATED: the signal uses the
      entry price itself, so it is an UPPER BOUND (closing-print noise / bid-ask bounce bias it upward)
  DH  deep 21-day drawdown (<= -15 %) then 10-day rebound (long O_{t+1} -> C_{t+10}); the drawdown leg of the
      project's Dislocation Hunter, WITHOUT its correlation, holomorphic and Kaplan-Meier filters

Everything that decides is in RULES below; the registry line `scenarios_probability.qc_d1.prereg` stores it (with
its sha256) and was committed and pushed BEFORE any price was downloaded. Data window requested:
2005-06-01 <= t < 2016-03-01 only. The window 2016-01-01 -> 2026-07-31 is NOT requested nor read: it is kept for a
future confirmation. Nothing dated on/after 2026-08-01 is requested in any form.

Usage (from backend/, PYTHONPATH=.):
  python ../docs/research/scenarios_probability/quickcheck_daily.py prereg
  python ../docs/research/scenarios_probability/quickcheck_daily.py fetch  --cache DIR
  python ../docs/research/scenarios_probability/quickcheck_daily.py run    --cache DIR
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "registry.jsonl"
RESULTS = HERE / "results"
CUTOFF = pd.Timestamp("2026-08-01")  # project holdout: never requested, never read

RULES = {
    "study": "scenarios_probability.qc_d1",
    "label": "exploratory",
    "purpose": "rank scenarios RL, AO, CA, DH of SCENARIOS_PROBABILITY.md before choosing what to pre-register; "
    "never confirmatory; results decide nothing beyond the ranking",
    "data": {
        "prices": "Yahoo Finance daily bars via yfinance (auto_adjust=False); adjusted O,H,L,C = raw * (Adj Close / "
        "Close) of the same row (splits and dividends); Volume raw",
        "request_window": {"start": "2005-06-01", "end_exclusive": "2016-03-01"},
        "signal_window": {"first": "2006-01-03", "last": "2015-12-31"},
        "universe": "current S&P 500 constituents, github datasets/s-and-p-500-companies data/constituents.csv "
        "fetched once (sha256 recorded); '.' -> '-' for Yahoo. SURVIVORSHIP-BIASED (today's members applied to "
        "2006-2015): favours long-loser legs (RL, CA, DH); declared, not corrected",
        "vix": "FRED VIXCLS daily close (regime label only)",
        "reserved_window": "2016-01-01 -> 2026-07-31 not requested, not read (future confirmation); nothing >= "
        "2026-08-01 requested",
    },
    "definitions": {
        "log_ret": "r = log of adjusted prices",
        "excess": "outcome of a trade = simple return of the stock over the holding interval minus the equal-weight "
        "mean simple return of all universe members with valid prices on the same interval (overlay vs "
        "buy-and-hold of the same universe); sign flipped for short trades",
        "residual": "e_{i,t} = cc log return of i on day t minus the cross-sectional mean over valid members",
        "z": "z_{i,t} = e_{i,t} / sd(e_{i,t-60..t-1}), at least 40 valid values, else no signal",
        "intraday_residual": "u_{i,t} = log(C_t/O_t) minus the cross-sectional mean; zu = u / sd(u_{t-60..t-1}) "
        "(>= 40 values)",
        "abnormal_volume": "AV_{i,t} = V_{i,t} / median(V_{i,t-60..t-1}) (>= 40 values)",
        "eligible": "adjusted close_t >= 5 USD and median 60-day dollar volume (raw close * volume) >= 5e6 USD; "
        "valid prices at every price used by the trade; otherwise the event is excluded and counted",
        "drawdown": "dd_{i,t} = C_t / max(C_{t-20..t}) - 1 (adjusted closes, 21 sessions incl. t)",
    },
    "primary_cells": {
        "RL": "z_{i,t} <= -3; long at O_{t+1}, exit at C_{t+5}",
        "AO": "z_{i,t} >= +3 and AV_{i,t} >= 3; short at O_{t+1}, cover at C_{t+1}",
        "CA": "zu_{i,t} <= -3; long at C_t, exit at O_{t+1} (CONTAMINATED upper bound)",
        "DH": "dd_{i,t} <= -0.15 and dd_{i,t-1} > -0.15 (first crossing); after an event no new DH event for that "
        "stock for 21 sessions; long at O_{t+1}, exit at C_{t+10}",
    },
    "secondary_cells_reported_never_decide": [
        "each primary by VIX regime at t: VIX < 15, 15 <= VIX < 25, VIX >= 25",
        "each primary by year of t",
        "RL and DH split by AV_{i,t} below / at-or-above the median AV of the cell's events",
        "RL horizons: exit at C_{t+1}, C_{t+2} (entry O_{t+1})",
        "mirror sides: RL_up (z >= 3, short O_{t+1} -> C_{t+5}); AO_down (z <= -3 and AV >= 3, long O_{t+1} -> "
        "C_{t+1}); CA_up (zu >= 3, short C_t -> O_{t+1})",
        "raw (unhedged) simple return of each primary, to show the buy-and-hold part",
    ],
    "statistics": {
        "estimate": "pooled mean of the per-event outcome (equal weight per event)",
        "uncertainty": "bootstrap over calendar weeks of the signal date (all events of a week resampled together; "
        "B = 2000, seed 20261118): 90 % percentile interval and bootstrap SE; also the mean of the "
        "daily equal-weight event portfolio with Newey-West SE (lag floor(4 (T/100)^(2/9)))",
        "counts": "events, signal days, events excluded by reason",
    },
    "costs_round_trip": {
        "assumption": "IBKR Pro tiered, about 1000 USD per position: commission about 3.5 bp per side (0.35 USD "
        "minimum) plus about 1.5 bp half spread per side in continuous trading; auctions have no spread. NOT a "
        "measurement: see sources/",
        "continuous_base_bp": 10,
        "continuous_stress_bp": 20,
        "auction_base_bp": 8,
        "auction_stress_bp": 12,
        "short_borrow": "ignored (one session, large caps)",
    },
    "verdicts_ranking_only": {
        "promising": "gross excess mean >= 2 x base cost AND lower 90 % bound > base cost",
        "closed": "upper 90 % bound < base cost",
        "indeterminate": "otherwise",
        "CA": "contaminated: only 'closed' (upper 90 % bound < auction base cost) or 'not closed (upper bound)'",
    },
    "multiplicity": "4 primary cells (K = 4) plus the secondary cells above, all exploratory; the scenario "
    "ranking may use them, a future confirmation must pre-register ONE rule on the reserved window",
    "known_biases_declared_before_data": [
        "survivorship (current constituents), in favour of long-loser legs",
        "Yahoo daily Open is not guaranteed to be the opening-auction print; Close is usually the official close",
        "CA uses the entry price in the signal (upper bound)",
        "my training data covers this period: the aggregate path of US stocks 2006-2015 is known to me",
        "no intraday timing: O_{t+1} fills assume an opening-auction order (MOO) at the printed Open",
    ],
}

PCTL_LO, PCTL_HI = 5.0, 95.0


def rules_sha256() -> str:
    return hashlib.sha256(json.dumps(RULES, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _registry():
    sys.path.insert(0, str(HERE.parents[2] / "backend"))
    from research import registry  # noqa: E402

    return registry


# --------------------------------------------------------------------------------------------- prereg
def cmd_prereg(_args) -> None:
    reg = _registry()
    existing = [e for e in reg.read_trials(REGISTRY) if e["study"] == RULES["study"] + ".prereg"]
    if existing:
        raise SystemExit("prereg already registered; amendments need a new line with a reason")
    line = reg.append_trial(
        RULES["study"] + ".prereg",
        label="exploratory",
        config=RULES,
        dataset_window={"request": RULES["data"]["request_window"], "signals": RULES["data"]["signal_window"],
                        "reserved_untouched": "2016-01-01..2026-07-31", "cutoff_never_read": "2026-08-01"},
        metrics={"rules_sha256": rules_sha256()},
        note="pre-registration written before any price of this study was requested",
        path=REGISTRY,
    )
    print(json.dumps({"entry_hash": line["entry_hash"], "rules_sha256": rules_sha256()}, indent=1))


# --------------------------------------------------------------------------------------------- fetch
def _http_get(url: str) -> bytes:
    import urllib.request

    with urllib.request.urlopen(url, timeout=60) as fh:
        return fh.read()


def cmd_fetch(args) -> None:
    import yfinance as yf

    reg = _registry()
    if not [e for e in reg.read_trials(REGISTRY) if e["study"] == RULES["study"] + ".prereg"]:
        raise SystemExit("no prereg line: refusing to download")
    cache = Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)
    start = RULES["data"]["request_window"]["start"]
    end = RULES["data"]["request_window"]["end_exclusive"]
    assert pd.Timestamp(end) < CUTOFF

    raw = _http_get("https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv")
    (cache / "constituents.csv").write_bytes(raw)
    tickers = sorted({s.strip().replace(".", "-") for s in pd.read_csv(io.BytesIO(raw))["Symbol"].astype(str)})

    vix = _http_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS&cosd={start}&coed=2016-02-29")
    (cache / "vix.csv").write_bytes(vix)

    frames = []
    for k in range(0, len(tickers), 50):
        chunk = tickers[k : k + 50]
        for attempt in range(4):
            try:
                df = yf.download(chunk, start=start, end=end, interval="1d", auto_adjust=False, actions=False,
                                 progress=False, group_by="ticker", threads=True)
                break
            except Exception as exc:  # network / rate limit: retry with back-off
                print("retry", k, attempt, exc, file=sys.stderr)
                time.sleep(10 * (attempt + 1))
        else:
            raise SystemExit(f"download failed at chunk {k}")
        for t in chunk:
            if t not in df.columns.get_level_values(0):
                continue
            sub = df[t].dropna(how="all")
            if sub.empty:
                continue
            sub = sub.reset_index().rename(columns={"Date": "date"})
            sub["ticker"] = t
            frames.append(sub[["date", "ticker", "Open", "High", "Low", "Close", "Adj Close", "Volume"]])
        time.sleep(2)
    panel = pd.concat(frames, ignore_index=True)
    panel["date"] = pd.to_datetime(panel["date"]).dt.tz_localize(None)
    if (panel["date"] >= CUTOFF).any() or (panel["date"] >= pd.Timestamp(end)).any():
        raise SystemExit("rows outside the requested window: refusing")
    out = cache / "panel.csv.gz"
    panel.to_csv(out, index=False, compression={"method": "gzip", "mtime": 0})
    manifest = {
        "rows": int(len(panel)), "tickers_requested": len(tickers), "tickers_with_data": int(panel.ticker.nunique()),
        "first_date": str(panel.date.min().date()), "last_date": str(panel.date.max().date()),
        "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in
                   [cache / "constituents.csv", cache / "vix.csv", out]},
        "yfinance": yf.__version__, "fetched_utc": pd.Timestamp.utcnow().isoformat(),
    }
    (cache / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps(manifest, indent=1))


# --------------------------------------------------------------------------------------------- run
def _wide(panel: pd.DataFrame):
    p = panel.copy()
    p = p[(p["Close"] > 0) & (p["Adj Close"] > 0) & (p["Open"] > 0)]
    f = p["Adj Close"] / p["Close"]
    p["O"] = p["Open"] * f
    p["C"] = p["Adj Close"]
    p["DV"] = p["Close"] * p["Volume"]
    w = {k: p.pivot(index="date", columns="ticker", values=k).sort_index() for k in ["O", "C", "Volume", "DV"]}
    return w["O"], w["C"], w["Volume"], w["DV"]


def _nw_se(x: np.ndarray) -> float:
    x = np.asarray(x, float)
    T = len(x)
    if T < 3:
        return float("nan")
    lag = int(np.floor(4 * (T / 100) ** (2 / 9)))
    d = x - x.mean()
    s = d @ d / T
    for l in range(1, lag + 1):
        s += 2 * (1 - l / (lag + 1)) * (d[l:] @ d[:-l]) / T
    return float(np.sqrt(s / T))


def _summary(ev: pd.DataFrame, base_bp: float, auction: bool = False, contaminated: bool = False) -> dict:
    if ev.empty:
        return {"n_events": 0}
    rng = np.random.default_rng(20261118)
    wk = ev["t"].dt.to_period("W").astype(str).to_numpy()
    uw, inv = np.unique(wk, return_inverse=True)
    sums = np.bincount(inv, weights=ev["y"].to_numpy())
    cnts = np.bincount(inv)
    boots = np.empty(2000)
    for b in range(2000):
        idx = rng.integers(0, len(uw), len(uw))
        boots[b] = sums[idx].sum() / cnts[idx].sum()
    mean = float(ev["y"].mean())
    lo, hi = np.percentile(boots, [PCTL_LO, PCTL_HI])
    daily = ev.groupby("t")["y"].mean()
    base = base_bp / 1e4
    if contaminated:
        verdict = "closed" if hi < base else "not closed (upper bound)"
    elif hi < base:
        verdict = "closed"
    elif mean >= 2 * base and lo > base:
        verdict = "promising"
    else:
        verdict = "indeterminate"
    return {
        "n_events": int(len(ev)), "n_signal_days": int(daily.size), "n_weeks": int(len(uw)),
        "mean_excess_bp": 1e4 * mean, "median_excess_bp": 1e4 * float(ev["y"].median()),
        "boot_se_bp": 1e4 * float(boots.std(ddof=1)), "ci90_bp": [1e4 * float(lo), 1e4 * float(hi)],
        "hit_rate": float((ev["y"] > 0).mean()), "sd_event_bp": 1e4 * float(ev["y"].std(ddof=1)),
        "daily_portfolio_mean_bp": 1e4 * float(daily.mean()), "daily_portfolio_nw_t": float(daily.mean() / _nw_se(daily.to_numpy())),
        "mean_raw_bp": 1e4 * float(ev["raw"].mean()),
        "base_cost_bp": base_bp, "net_at_base_bp": 1e4 * mean - base_bp,
        "top5_weeks_share_of_total": float(np.sort(sums)[::-1][:5].sum() / sums.sum()) if sums.sum() != 0 else None,
        "verdict": verdict,
    }


def _events(O, C, V, DV, vix):
    dates = C.index
    lc = np.log(C)
    r = lc.diff()
    e = r.sub(r.mean(axis=1), axis=0)
    sd_e = e.shift(1).rolling(60, min_periods=40).std()
    z = e / sd_e
    u = np.log(C / O)
    u = u.sub(u.mean(axis=1), axis=0)
    zu = u / u.shift(1).rolling(60, min_periods=40).std()
    av = V / V.shift(1).rolling(60, min_periods=40).median()
    mdv = DV.shift(1).rolling(60, min_periods=40).median()
    # eligibility on raw close: DV uses raw close; adjusted close >= 5 approximates the price filter
    elig = (C >= 5) & (mdv >= 5e6)
    dd = C / C.rolling(21, min_periods=21).max() - 1.0
    sig_lo, sig_hi = pd.Timestamp(RULES["data"]["signal_window"]["first"]), pd.Timestamp(RULES["data"]["signal_window"]["last"])
    pos = {d: k for k, d in enumerate(dates)}
    Ov, Cv = O.to_numpy(), C.to_numpy()

    def ew_simple(p0, p1):
        x = p1 / p0 - 1.0
        return np.nanmean(x)

    def trade(mask, side, entry, exit_, extra=None):
        rows, excl = [], {"no_future_prices": 0, "not_eligible": 0}
        ii, jj = np.nonzero(mask.to_numpy())
        for i, j in zip(ii, jj):
            t = dates[i]
            if t < sig_lo or t > sig_hi:
                continue
            if not bool(elig.iat[i, j]):
                excl["not_eligible"] += 1
                continue
            ei, ef = entry
            xi, xf = exit_
            a, b = i + ei, i + xi
            if b >= len(dates):
                excl["no_future_prices"] += 1
                continue
            p0 = (Ov if ef == "O" else Cv)[a, j]
            p1 = (Ov if xf == "O" else Cv)[b, j]
            if not (np.isfinite(p0) and np.isfinite(p1)):
                excl["no_future_prices"] += 1
                continue
            P0 = (Ov if ef == "O" else Cv)[a]
            P1 = (Ov if xf == "O" else Cv)[b]
            ew = ew_simple(P0, P1)
            raw = p1 / p0 - 1.0
            y = side * (raw - ew)
            row = {"t": t, "ticker": C.columns[j], "y": y, "raw": side * raw, "vix": vix.get(t, np.nan),
                   "av": float(av.iat[i, j]) if np.isfinite(av.iat[i, j]) else np.nan}
            rows.append(row)
        return pd.DataFrame(rows), excl

    out = {}
    out["RL"] = trade(z <= -3, +1, (1, "O"), (5, "C"))
    out["AO"] = trade((z >= 3) & (av >= 3), -1, (1, "O"), (1, "C"))
    out["CA"] = trade(zu <= -3, +1, (0, "C"), (1, "O"))
    # DH: first crossing, then 21-session refractory period per stock
    cross = (dd <= -0.15) & (dd.shift(1) > -0.15)
    m = cross.to_numpy().copy()
    for j in range(m.shape[1]):
        last = -10**9
        for i in np.nonzero(m[:, j])[0]:
            if i - last < 21:
                m[i, j] = False
            else:
                last = i
    out["DH"] = trade(pd.DataFrame(m, index=dates, columns=C.columns), +1, (1, "O"), (10, "C"))
    # secondary horizons and mirrors
    out["RL_h1"] = trade(z <= -3, +1, (1, "O"), (1, "C"))
    out["RL_h2"] = trade(z <= -3, +1, (1, "O"), (2, "C"))
    out["RL_up"] = trade(z >= 3, -1, (1, "O"), (5, "C"))
    out["AO_down"] = trade((z <= -3) & (av >= 3), +1, (1, "O"), (1, "C"))
    out["CA_up"] = trade(zu >= 3, -1, (0, "C"), (1, "O"))
    return out


def cmd_run(args) -> None:
    reg = _registry()
    pre = [e for e in reg.read_trials(REGISTRY) if e["study"] == RULES["study"] + ".prereg"]
    if not pre or pre[0]["metrics"]["rules_sha256"] != rules_sha256():
        raise SystemExit("RULES differ from the registered pre-registration: refusing")
    if [e for e in reg.read_trials(REGISTRY) if e["study"] == RULES["study"] + ".result"]:
        raise SystemExit("results already registered (one run per registry)")
    cache = Path(args.cache)
    panel = pd.read_csv(cache / "panel.csv.gz", parse_dates=["date"])
    if (panel["date"] >= CUTOFF).any():
        raise SystemExit("holdout rows present")
    vixdf = pd.read_csv(cache / "vix.csv")
    vixdf.columns = ["date", "vix"]
    vixdf["date"] = pd.to_datetime(vixdf["date"])
    vixdf["vix"] = pd.to_numeric(vixdf["vix"], errors="coerce")
    vix = dict(zip(vixdf["date"], vixdf["vix"]))
    O, C, V, DV = _wide(panel)
    ev = _events(O, C, V, DV, vix)
    costs = RULES["costs_round_trip"]
    res = {"rules_sha256": rules_sha256(), "manifest": json.loads((cache / "MANIFEST.json").read_text())}
    prim = {"RL": costs["continuous_base_bp"], "AO": costs["continuous_base_bp"], "CA": costs["auction_base_bp"],
            "DH": costs["continuous_base_bp"]}
    for name, (df, excl) in ev.items():
        base = prim.get(name.split("_")[0], costs["continuous_base_bp"])
        if name.startswith("CA"):
            base = costs["auction_base_bp"]
        s = _summary(df, base, contaminated=name.startswith("CA"))
        s["excluded"] = excl
        if not df.empty and name in prim:
            s["by_vix"] = {lab: _summary(df[msk], base, contaminated=name == "CA") for lab, msk in [
                ("vix<15", df["vix"] < 15), ("15<=vix<25", (df["vix"] >= 15) & (df["vix"] < 25)),
                ("vix>=25", df["vix"] >= 25)]}
            s["by_year"] = {str(y): {"n": int(len(g)), "mean_excess_bp": 1e4 * float(g["y"].mean())}
                            for y, g in df.groupby(df["t"].dt.year)}
            if name in ("RL", "DH"):
                med = df["av"].median()
                s["by_av"] = {"av_below_median": _summary(df[df["av"] < med], base),
                              "av_at_or_above_median": _summary(df[df["av"] >= med], base), "median_av": float(med)}
        res[name] = s
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "qc_d1.json").write_text(json.dumps(res, indent=1, default=float))
    metrics = {k: {kk: res[k].get(kk) for kk in ["n_events", "mean_excess_bp", "ci90_bp", "verdict", "net_at_base_bp"]}
               for k in ["RL", "AO", "CA", "DH"]}
    metrics["secondary"] = {k: {kk: res[k].get(kk) for kk in ["n_events", "mean_excess_bp", "ci90_bp"]}
                            for k in res if k not in ("RL", "AO", "CA", "DH", "rules_sha256", "manifest")}
    reg.append_trial(RULES["study"] + ".result", label="exploratory", config={"rules_sha256": rules_sha256()},
                     dataset_window={"signals": RULES["data"]["signal_window"],
                                     "data_sha256": res["manifest"]["sha256"]},
                     metrics=metrics, note="QC-D1 results; ranking only", path=REGISTRY)
    print(json.dumps(metrics, indent=1, default=float))


def main() -> None:
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("prereg")
    for c in ("fetch", "run"):
        p = sp.add_parser(c)
        p.add_argument("--cache", required=True)
    a = ap.parse_args()
    {"prereg": cmd_prereg, "fetch": cmd_fetch, "run": cmd_run}[a.cmd](a)


if __name__ == "__main__":
    main()
