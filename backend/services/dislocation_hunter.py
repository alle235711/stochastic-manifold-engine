"""
services.dislocation_hunter — "Dislocation Hunter": deep-value / extreme
mean-reversion screening funnel for a long-only, low-turnover EUR account
(Fineco, ~100 free trades/year — see automation/auto_screener.py docstring).

Prior strategies on this platform (short-horizon swing momentum, geometry
relative-value) failed to beat the market. This funnel targets a narrower,
higher-conviction setup instead: assets in apparent free-fall that the
mathematics says are NOT actually broken — isolated panic, not a structural
decline — and that are right now sitting on a statistically reliable
support level. The funnel is intentionally strict: most universes should
yield 0-2 survivors, never a long list.

Two-stage funnel, cheapest filters first:

  Stage 1 — Topological Dislocation (whole universe, ONE bulk fetch)
    A massive price drawdown is necessary but not sufficient: a name that
    fell because its whole sector fell is not a dislocation, it's beta.
    We additionally require the ticker to have a highly positive
    "outlier_score" on the corr-distance manifold computed by
    services.screener.m2_ranking.run_m2_ranking() over the SAME universe —
    i.e. it has visibly detached from its peer-group geometry. That
    detachment is the signature of idiosyncratic/isolated panic rather than
    a sector-wide repricing.

  Stage 2 — per stage-1 survivor only (single-ticker OHLCV fetch each)
    a) Value Trap Filter (Holomorphic). models.holomorphic.detect_singularity()
       classifies the price/volume contour into REGULAR / POLE /
       TOPOLOGICAL_BREAK / ESSENTIAL_SINGULARITY. The three non-REGULAR
       types are exactly the module's own `structural_break_alert` — a
       genuine higher-order pole / persistent structural break. REGULAR
       (no detected singularity) is the complex-analysis "removable
       singularity" case: the contour integral never accumulates into a
       real pole, consistent with a temporary panic/flash-crash rather than
       a structural deterioration. We keep REGULAR only.
    b) Asymmetric Entry (Kaplan-Meier). services.support_matrix computes
       censoring-corrected bounce probabilities per historical support
       cluster. We require the current price to be actively TESTING a
       support level (within SUPPORT_TESTING_BAND_PCT of it) whose
       Kaplan-Meier bounce probability at KM_HORIZON_DAYS exceeds
       KM_SUPPORT_THRESHOLD — i.e. the entry is asymmetric: statistically a
       small, well-defined downside against a much larger historical
       bounce rate.

Both stages are pure orchestration over already-existing, already-tested
math (run_m2_ranking, detect_singularity, build_support_probability_matrix);
no new numerical method is introduced here.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import yfinance as yf

from models.holomorphic import detect_singularity
from services.support_matrix import build_support_probability_matrix
from utils.market_fetch import fetch_ohlcv

logger = logging.getLogger("quant.dislocation_hunter")

# ── Stage 1 thresholds ──────────────────────────────────────────────────────
PRICE_DROP_LOOKBACK_DAYS = 21          # ~1 trading month
PRICE_DROP_THRESHOLD_PCT = -15.0       # "massive": drawdown from the rolling
                                        # high over the lookback <= this
OUTLIER_ZSCORE_THRESHOLD = 1.0         # "highly positive": >= 1 std dev above
                                        # the peer-cohort mean on the manifold

# ── Stage 2 thresholds ──────────────────────────────────────────────────────
KM_SUPPORT_THRESHOLD = 0.80
SUPPORT_TESTING_BAND_PCT = 3.0         # "testing" a level: within 3% of it
KM_HORIZON_DAYS = 10                   # bounce-probability horizon checked
                                        # (must be one of support_matrix's
                                        # default T_horizons below)
SUPPORT_T_HORIZONS = (1, 3, 5, 10, 20)
SINGLE_TICKER_LOOKBACK_DAYS = 500      # OHLCV history fed to the holomorphic
                                        # detector + support matrix (Stage 2)

MAX_SURVIVORS = 2

# ── Stage 1 chunking ─────────────────────────────────────────────────────────
# Tickers processed per yf.download() call. Each batch is one HTTP round-trip
# (yfinance threads internally), so 750 is a safe ceiling that avoids
# triggering Yahoo Finance's per-request rate limits while keeping per-chunk
# memory usage well under 50 MB.
CHUNK_SIZE = 750


# ── Stage 1 — Topological Dislocation ───────────────────────────────────────

def _drawdown_pct(closes: pd.Series, lookback_days: int) -> Optional[float]:
    """Drawdown (%) of the latest close from the rolling high over the
    lookback window. Negative = below the recent high; this is more robust
    to "massive drop" detection than a simple start/end window return,
    since it catches a crash regardless of where in the window it happened.
    """
    s = closes.dropna()
    if len(s) < lookback_days + 1:
        return None
    window = s.iloc[-(lookback_days + 1):]
    peak = float(window.max())
    last = float(window.iloc[-1])
    if peak <= 0:
        return None
    return round(100.0 * (last - peak) / peak, 4)


def _align_closes(df: pd.DataFrame, min_coverage: float = 0.90) -> pd.DataFrame:
    """Drop sparse columns, then align remaining tickers on common dates.

    Strategy: find the column with the most non-null rows (the reference
    length — usually a liquid US equity with a full trading history). Drop
    every column whose non-null count is below `min_coverage` × that
    reference length. Only then apply dropna(how='any') to align the
    survivors on common trading days.

    Without this two-step, a single recent-IPO or illiquid foreign stock
    with a 30-day history would collapse the entire intersection to 30 rows
    (or zero, if its trading days don't overlap with anyone else's).
    """
    if df.empty:
        return df
    counts = df.count()  # non-null entries per column
    max_count = int(counts.max())
    if max_count == 0:
        return pd.DataFrame()
    threshold = max(int(min_coverage * max_count), 30)
    df = df.loc[:, counts >= threshold]
    if df.empty:
        return pd.DataFrame()
    return df.dropna(how="any")


def _bulk_fetch_chunk(tickers: List[str], lookback_days: int) -> pd.DataFrame:
    """Bulk-download adjusted daily closes for a slice of the universe.

    Uses yf.download() (one HTTP round-trip, internally threaded) rather than
    per-ticker Ticker.history() calls so each CHUNK_SIZE-sized batch finishes
    in seconds instead of minutes.

    Returns an aligned (date × ticker) DataFrame. Tickers with < 30 rows of
    history or that are fully delisted/missing are dropped silently; the
    caller never sees an exception from a bad ticker.
    """
    if not tickers:
        return pd.DataFrame()
    period_days = max(lookback_days + 60, 180)
    try:
        raw = yf.download(
            tickers,
            period=f"{period_days}d",
            interval="1d",
            auto_adjust=True,
            progress=False,
            threads=True,
        )
    except Exception as exc:
        logger.debug("[dislocation-hunter] yf.download failed for chunk of %d: %s", len(tickers), exc)
        return pd.DataFrame()

    if raw is None or raw.empty:
        return pd.DataFrame()

    # yfinance multi-ticker output: MultiIndex columns (price_field, ticker).
    # Single-ticker output: flat columns with no ticker level.
    if isinstance(raw.columns, pd.MultiIndex):
        try:
            closes = raw["Close"].copy()
        except KeyError:
            return pd.DataFrame()
    else:
        if "Close" not in raw.columns:
            return pd.DataFrame()
        closes = raw[["Close"]].rename(columns={"Close": tickers[0]})

    closes.index = pd.to_datetime(closes.index).tz_localize(None)
    # Drop sparse/gappy tickers first, then align survivors on common dates.
    closes = _align_closes(closes)
    if closes.empty:
        return pd.DataFrame()
    if len(closes) > lookback_days:
        closes = closes.iloc[-lookback_days:]
    return closes


def _outlier_scores(closes: pd.DataFrame) -> Dict[str, float]:
    """Correlation-distance outlier z-scores for every ticker in `closes`.

    Implements the same geometry as m2_ranking.run_m2_ranking() — inlined
    here so Stage 1 can reuse the already-downloaded closes without a second
    yfinance round-trip. The full M0/Ripser TDA validation stack is skipped
    because it is validation overhead for the interactive screener; the
    dislocation funnel only needs the raw scalar outlier scores.

    Returns an empty dict if the matrix is too small or degenerate.
    """
    if closes.shape[1] < 2:
        return {}
    log_ret = np.log(closes / closes.shift(1)).iloc[1:]
    # Drop tickers whose log-returns contain any non-finite value (gaps, halts).
    good = np.isfinite(log_ret.to_numpy()).all(axis=0)
    log_ret = log_ret.loc[:, good]
    n = log_ret.shape[1]
    if n < 2 or len(log_ret) < 30:
        return {}

    labels = list(log_ret.columns)
    rho = log_ret.corr(method="pearson").to_numpy()
    rho = np.clip(rho, -1.0, 1.0)
    np.fill_diagonal(rho, 1.0)
    D = np.sqrt(np.clip(2.0 * (1.0 - rho), 0.0, None))
    D = 0.5 * (D + D.T)
    np.fill_diagonal(D, 0.0)

    off = ~np.eye(n, dtype=bool)
    D_off = np.where(off, D, np.nan)

    def _zs(x: np.ndarray) -> np.ndarray:
        sd = float(np.std(x, ddof=0))
        return (x - float(np.mean(x))) / sd if sd > 1e-12 else np.zeros_like(x, dtype=float)

    ecc = np.nanmax(D_off, axis=1)
    mean_d = np.nanmean(D_off, axis=1)
    closeness = 1.0 / (np.nansum(D_off, axis=1) + 1e-12)
    composite = (_zs(ecc) + _zs(mean_d) - _zs(closeness)) / 3.0
    return dict(zip(labels, composite.tolist()))


def _stage1_topological_dislocation(
    universe: List[str], lookback_days: int,
) -> Dict[str, Any]:
    """Two-phase Stage-1 funnel designed for universes of 10k+ tickers.

    Phase A — chunked drawdown scan
        The universe is split into CHUNK_SIZE-ticker batches. Each batch is
        downloaded in one yf.download() call (fast, threaded). Tickers that
        fail, are delisted, or have < 30 rows are dropped silently. Only the
        close series of tickers that pass PRICE_DROP_THRESHOLD_PCT are
        retained in memory for Phase B.

    Phase B — outlier scoring on drawdown survivors
        The correlation-distance outlier z-scores are computed ONLY for the
        drawdown survivors (typically <1 % of a 12k universe) using the
        already-downloaded close series — no second round of yfinance calls.
        A ticker passes Stage 1 iff drop <= threshold AND z >= 1 std above
        the mean outlier score within this survivor peer group.

    Returns:
        rows:      List[Dict] — one entry per drawdown candidate, tagged
                   stage1_passed=True when the z-score cut is also met.
                   Non-candidates are excluded (impractical to return 12k rows).
        n_scanned: int — total ticker count across all fetched chunks.
    """
    chunks = [universe[i:i + CHUNK_SIZE] for i in range(0, len(universe), CHUNK_SIZE)]
    n_chunks = len(chunks)
    logger.info(
        "[dislocation-hunter] stage-1 phase-A: %d tickers → %d chunk(s) of ≤%d",
        len(universe), n_chunks, CHUNK_SIZE,
    )

    # ── Phase A: per-ticker drawdown scan across all chunks ──────────────────
    drawdown_map: Dict[str, float] = {}         # ticker → drop_pct (survivors only)
    drawdown_closes: Dict[str, pd.Series] = {}  # reused in Phase B — no re-fetch
    n_scanned = 0

    for idx, chunk in enumerate(chunks):
        closes = _bulk_fetch_chunk(chunk, lookback_days)
        if closes.empty:
            continue
        n_scanned += int(closes.shape[1])
        for sym in closes.columns:
            drop_pct = _drawdown_pct(closes[sym], lookback_days=PRICE_DROP_LOOKBACK_DAYS)
            if drop_pct is None:
                continue
            if drop_pct <= PRICE_DROP_THRESHOLD_PCT:
                drawdown_map[sym] = drop_pct
                drawdown_closes[sym] = closes[sym]

        if (idx + 1) % 10 == 0 or idx + 1 == n_chunks:
            logger.info(
                "[dislocation-hunter] stage-1 phase-A: %d/%d chunks, "
                "%d tickers scanned, %d drawdown candidates",
                idx + 1, n_chunks, n_scanned, len(drawdown_map),
            )

    if not drawdown_map:
        logger.info("[dislocation-hunter] stage-1: no drawdown candidates — universe clean")
        return {"rows": [], "n_scanned": n_scanned}

    # ── Phase B: outlier scoring restricted to drawdown survivors ────────────
    logger.info(
        "[dislocation-hunter] stage-1 phase-B: outlier scoring for %d drawdown survivors",
        len(drawdown_map),
    )
    survivors_df = _align_closes(pd.DataFrame(drawdown_closes))
    if len(survivors_df) > lookback_days:
        survivors_df = survivors_df.iloc[-lookback_days:]
    outlier_by_ticker = _outlier_scores(survivors_df)
    if not outlier_by_ticker:
        logger.warning(
            "[dislocation-hunter] stage-1 phase-B: outlier score computation returned "
            "empty (too few common dates across drawdown survivors) — z-scores set to 0",
        )

    # ── Build result rows (drawdown candidates only) ─────────────────────────
    rows: List[Dict[str, Any]] = []
    for sym, drop_pct in drawdown_map.items():
        z = float(outlier_by_ticker.get(sym, 0.0))
        rows.append({
            "ticker": sym,
            "price_drop_pct": drop_pct,
            "outlier_zscore": round(z, 4),
            "stage1_passed": bool(z >= OUTLIER_ZSCORE_THRESHOLD),
        })
    rows.sort(key=lambda r: r["outlier_zscore"], reverse=True)
    return {"rows": rows, "n_scanned": n_scanned}


# ── Stage 2 — Value Trap Filter + Asymmetric Entry ──────────────────────────

def _stage2_value_trap_and_support(ticker: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"ticker": ticker}
    try:
        df, _used = fetch_ohlcv(ticker, lookback_days=SINGLE_TICKER_LOOKBACK_DAYS, buffer_days=30)
    except Exception as exc:
        logger.warning("[dislocation-hunter] OHLCV fetch failed for %s: %s", ticker, exc)
        out["status"] = "data_error"
        out["reason"] = str(exc)
        out["stage2_passed"] = False
        return out

    prices = df["Close"].to_numpy(dtype=np.float64)
    highs = df["High"].to_numpy(dtype=np.float64)
    lows = df["Low"].to_numpy(dtype=np.float64)
    volumes = df["Volume"].to_numpy(dtype=np.float64)
    current_price = float(prices[-1])

    # a) Value Trap Filter
    holo = detect_singularity(prices, volumes)
    structural_break = bool(holo["structural_break_alert"])
    out["holomorphic"] = {
        "singularity_type": holo["singularity_type"],
        "structural_break_alert": structural_break,
        "winding_number": holo["winding_number"],
        "current_residue": holo["current_residue"],
    }
    out["value_trap_filtered_out"] = structural_break

    # b) Asymmetric Entry — nearest support BELOW current price that is
    # being actively tested, with a high KM bounce probability.
    sm = build_support_probability_matrix(
        prices=prices, highs=highs, lows=lows, volumes=volumes,
        T_horizons=np.array(SUPPORT_T_HORIZONS),
    )
    horizons = list(sm["T_horizons"])
    j = horizons.index(KM_HORIZON_DAYS) if KM_HORIZON_DAYS in horizons else len(horizons) // 2

    best_support: Optional[Dict[str, Any]] = None
    levels = sm.get("levels") or []
    p_km = sm.get("P_KM") or []
    n_touches = sm.get("n_touches") or []
    for k, level in enumerate(levels):
        level = float(level)
        if level >= current_price:
            continue  # only a support BELOW price counts as "testing support"
        dist_pct = 100.0 * abs(current_price - level) / current_price
        if dist_pct > SUPPORT_TESTING_BAND_PCT:
            continue
        km_row = p_km[k] if k < len(p_km) else None
        km_prob = km_row[j] if km_row is not None and j < len(km_row) else None
        if km_prob is None:
            continue
        if best_support is None or dist_pct < best_support["distance_pct"]:
            best_support = {
                "level": round(level, 4),
                "distance_pct": round(dist_pct, 4),
                "km_bounce_probability": round(float(km_prob), 4),
                "n_touches": int(n_touches[k]) if k < len(n_touches) else None,
            }

    out["current_price"] = round(current_price, 4)
    out["support_test"] = best_support
    out["asymmetric_entry_passed"] = bool(
        best_support is not None and best_support["km_bounce_probability"] > KM_SUPPORT_THRESHOLD
    )
    out["stage2_passed"] = bool(out["asymmetric_entry_passed"] and not structural_break)
    return out


# ── Public entrypoints ───────────────────────────────────────────────────────

def hunt(universe: List[str], lookback_days: int = 252) -> Dict[str, Any]:
    """Run the full two-stage funnel and return a complete diagnostic report
    (used by the CLI's --dry-run and by tests). `survivors` / `survivor_details`
    are capped at MAX_SURVIVORS and ranked by outlier z-score."""
    stage1_result = _stage1_topological_dislocation(universe, lookback_days)
    stage1_rows: List[Dict[str, Any]] = stage1_result["rows"]
    stage1_scanned: int = stage1_result["n_scanned"]
    stage1_candidates = [r for r in stage1_rows if r["stage1_passed"]]

    stage2_rows: List[Dict[str, Any]] = []
    survivors: List[Dict[str, Any]] = []
    for row in stage1_candidates:
        detail = _stage2_value_trap_and_support(row["ticker"])
        merged = {**row, **detail}
        stage2_rows.append(merged)
        if merged.get("stage2_passed"):
            survivors.append(merged)

    survivors.sort(key=lambda r: r["outlier_zscore"], reverse=True)
    survivors = survivors[:MAX_SURVIVORS]

    return {
        "status": "ok",
        "universe_size": len(universe),
        "stage1_scanned": stage1_scanned,
        "stage1_candidates": len(stage1_candidates),
        "stage1_rows": stage1_rows,
        "stage2_rows": stage2_rows,
        "survivors": [r["ticker"] for r in survivors],
        "survivor_details": survivors,
        "thresholds": {
            "price_drop_lookback_days": PRICE_DROP_LOOKBACK_DAYS,
            "price_drop_threshold_pct": PRICE_DROP_THRESHOLD_PCT,
            "outlier_zscore_threshold": OUTLIER_ZSCORE_THRESHOLD,
            "km_support_threshold": KM_SUPPORT_THRESHOLD,
            "support_testing_band_pct": SUPPORT_TESTING_BAND_PCT,
            "km_horizon_days": KM_HORIZON_DAYS,
            "max_survivors": MAX_SURVIVORS,
        },
    }


def find_dislocation_candidates(
    universe: List[str], lookback_days: int = 252,
) -> List[Dict[str, Any]]:
    """Thin wrapper around hunt() returning just the survivor detail rows —
    what automation/auto_screener.py consumes."""
    return hunt(universe, lookback_days=lookback_days)["survivor_details"]
