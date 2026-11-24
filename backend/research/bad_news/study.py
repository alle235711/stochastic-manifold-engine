"""
research/bad_news/study.py — the steps of the study (I/O orchestration). CLI in __main__.py.

Order (enforced by the registry): prereg (line 1) -> etf, events, edgar, texts, classify (no post-event price) ->
freeze (line 2: code + events hash + class counts) -> v0, v1 (lines 3-4) -> quick (returns, line 5) -> report.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from research import registry

from . import classify as clf
from . import cutoff, events, filings, paths, prices, rules, text

QC_D1 = Path("/home/user/bnr_data/qc_d1")


def data_dir() -> Path:
    d = paths.data_root()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _edgar_client(offline: bool = False):
    from research.fda_calendar.edgar import Client

    return Client(cache_dir=data_dir() / "edgar_http", offline=offline)


# ------------------------------------------------------------------------------------------------ inputs
def constituents(qc_dir: Path = QC_D1) -> pd.DataFrame:
    c = pd.read_csv(qc_dir / "constituents.csv", dtype={"CIK": str})
    c["ticker"] = c["Symbol"].str.replace(".", "-", regex=False)
    return c


def load_inputs(qc_dir: Path = QC_D1) -> Dict:
    stock = prices.load_stock_panel(qc_dir / "panel.csv.gz")
    etf = prices.load_etf_panel(data_dir() / "etf" / "etf_panel.csv.gz")
    sessions = etf.adj_close["SPY"].dropna().index  # NYSE sessions = days SPY trades
    re_ = lambda p: prices.Panel(p.adj_open.reindex(sessions), p.adj_close.reindex(sessions),  # noqa: E731
                                 p.raw_close.reindex(sessions), p.volume.reindex(sessions), p.dropped)
    cons = constituents(qc_dir)
    return {"stock": re_(stock), "etf": re_(etf), "sessions": sessions, "cons": cons,
            "dropped": {"stock": stock.dropped, "etf": etf.dropped}}


# ------------------------------------------------------------------------------------------------ step E
def build_events(inp: Dict) -> Dict[str, pd.DataFrame]:
    st, et, cons = inp["stock"], inp["etf"], inp["cons"]
    sector = dict(zip(cons["ticker"], cons["GICS Sector"]))
    cik = {t: str(int(c)) for t, c in zip(cons["ticker"], cons["CIK"])}
    spy = et.adj_close["SPY"]
    ev = events.detect(st.adj_open, st.adj_close, st.raw_close, st.volume, spy, sector, cik,
                       rules.EXPLORATION["signal_first"], rules.EXPLORATION["signal_last"])
    etf_cols = rules.ETF_EVENTS["universe"]
    ee = events.detect(et.adj_open[etf_cols], et.adj_close[etf_cols], et.raw_close[etf_cols], et.volume[etf_cols], spy,
                       {}, {t: t for t in etf_cols}, rules.EXPLORATION["signal_first"],
                       rules.EXPLORATION["signal_last"], etf_mode=True)
    return {"stocks": ev, "etfs": ee}


def frame_sha256(df: pd.DataFrame) -> str:
    return hashlib.sha256(df.to_csv(index=False).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------------ step EDGAR
def fetch_filings(ciks: List[str], offline: bool = False) -> Dict:
    c = _edgar_client(offline)
    lo, hi = "2005-12-01", "2016-03-01"
    cnt: Counter = Counter()
    rows: List[Dict] = []
    errors = []
    for k in ciks:
        try:
            raw = c.submissions(k)
            rows += filings.parse_block(raw, k, lo, hi, cnt)
            for name in filings.needed_files(filings.older_files(raw), lo, hi):
                rows += filings.parse_block(c.submissions_file(name), k, lo, hi, cnt)
        except Exception as exc:  # network error for one issuer: recorded, never a HoldoutViolation
            from crypto.holdout import HoldoutViolation

            if isinstance(exc, HoldoutViolation):
                raise
            errors.append({"cik": k, "error": str(exc)[:200]})
    df = filings.to_frame(rows)
    c.close()
    return {"filings": df, "dropped": dict(cnt), "errors": errors, "http": dict(c.stats)}


def submission_url(cik: str, adsh: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{adsh}.txt"


def fetch_texts(adshs: List[tuple], offline: bool = False) -> Dict[str, str]:
    c = _edgar_client(offline)
    out: Dict[str, str] = {}
    for cik, adsh in adshs:
        try:
            raw = c.get(submission_url(cik, adsh)).decode("utf-8", errors="replace")
        except Exception:
            continue
        out[adsh] = text.submission_text(raw)
    c.close()
    return out


# ------------------------------------------------------------------------------------------------ step C
def classify_events(ev: pd.DataFrame, fl: pd.DataFrame, sessions: pd.DatetimeIndex, texts: Dict[str, str],
                    k_end: int) -> pd.DataFrame:
    by_cik = {k: g for k, g in fl.groupby("cik")} if not fl.empty else {}
    out = []
    for _, row in ev.iterrows():
        start, end = clf.window(sessions, int(row["t_idx"]), k_end)
        win = clf.in_window(by_cik.get(str(row["cik"]), fl.iloc[0:0]), start, end)
        res = clf.classify(win, texts)
        out.append({**row.to_dict(), "cls": res["cls"], "struct_by": res.get("struct_by"),
                    "n_filings": res["n_filings"], "items": ";".join(res["items"]), "forms": ";".join(res["forms"]),
                    "struct_hits": " | ".join(res["struct"]), "nf_hits": " | ".join(res["nf"]),
                    "missing_text": res["missing_text"],
                    "adshs": ";".join(win["adsh"]) if len(win) else ""})
    return pd.DataFrame(out)


def needed_adshs(ev: pd.DataFrame, fl: pd.DataFrame, sessions: pd.DatetimeIndex, k_end: int) -> List[tuple]:
    by_cik = {k: g for k, g in fl.groupby("cik")} if not fl.empty else {}
    need = set()
    for _, row in ev.iterrows():
        start, end = clf.window(sessions, int(row["t_idx"]), k_end)
        win = clf.in_window(by_cik.get(str(row["cik"]), fl.iloc[0:0]), start, end)
        for _, f in win.iterrows():
            if f["form"] in rules.FORMS_8K:
                need.add((f["cik"], f["adsh"]))
    return sorted(need)


# ------------------------------------------------------------------------------------------------ step R (returns)
def trade_returns(ev: pd.DataFrame, panel: prices.Panel, spy: prices.Panel, entry_k: int, exit_k: int) -> pd.DataFrame:
    """R = adjC_{t+exit_k}/adjO_{t+entry_k} - 1 and the same for SPY; X = R - R_SPY. Called only by `quick`."""
    O, C = panel.adj_open, panel.adj_close
    so, sc = spy.adj_open["SPY"], spy.adj_close["SPY"]
    n = len(C.index)
    rows = []
    for _, row in ev.iterrows():
        i, tk = int(row["t_idx"]), row["ticker"]
        ie, ix = i + entry_k, i + exit_k
        if ix >= n:
            rows.append({"R": np.nan, "R_spy": np.nan, "flag": "no_exit_session"})
            continue
        o = O[tk].iloc[ie]
        cx = C[tk].iloc[ix]
        flag = ""
        if not np.isfinite(cx):
            prev = C[tk].iloc[ie:ix + 1].dropna()
            cx = prev.iloc[-1] if len(prev) else np.nan
            flag = "missing_exit"
        R = cx / o - 1 if np.isfinite(o) and np.isfinite(cx) else np.nan
        Rs = sc.iloc[ix] / so.iloc[ie] - 1
        rows.append({"R": R, "R_spy": Rs, "flag": flag})
    r = pd.DataFrame(rows, index=ev.index)
    r["X"] = r["R"] - r["R_spy"]
    return r


def code_hashes() -> Dict[str, str]:
    d = Path(__file__).resolve().parent
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.glob("*.py"))}


def registry_lines() -> List[Dict]:
    return registry.read_trials(paths.REGISTRY) if paths.REGISTRY.exists() else []


def require_line(study_suffix: str) -> Dict:
    for e in registry_lines():
        if e["study"] == f"{rules.STUDY}.{study_suffix}":
            return e
    raise SystemExit(f"registry has no '{rules.STUDY}.{study_suffix}' line: step refused")


def write_json(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(registry._clean(obj), indent=1, sort_keys=True, default=str), encoding="utf-8")
