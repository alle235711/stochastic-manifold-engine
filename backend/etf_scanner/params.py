"""
etf_scanner/params.py — operating parameters of the live ETF scanner (one place, no logic).
================================================================================
These are the DEFAULTS of the operational tool (CLI, API status, tests). They are declared,
not calibrated: the numbers come from the in-sample map of
docs/research/ETF_PEAK_RECOVERY_EXPLORATION.md, which is an exploration, not a validation.
Nothing here is a pass / fail gate: the live scanner extracts and reports EVERY ETF that
satisfies the filter, it never withholds a signal because of a backtest result.

Frozen code is NOT parameterised from here: `hitting.py`, `bars.py`, `signals.py`, `venues.py`
keep their own module constants (`hitting.TP_GAP`, `hitting.SL_PCT = 0.01`, intrabar) because the
closed studies (`etf_hitting_time`, `etf_peak_recovery`) hash those files and pin that grid; the
scanner passes its own values explicitly to `hitting.barrier_levels` / `double_barrier_path`.

Two-stage scan
  Stage 1 (daily prefilter, `prefilter.py`): the last 12 months of adjusted + raw daily bars of the
          whole universe, in vectorised batches; regular trend at session t-k and a current
          drawdown from P_peak (max of the last k raw closes, dividend-corrected) of at least
          STAGE1_MIN_DRAWDOWN (2.5 %), i.e. already close to the 4 % trigger. Candidates only.
  Stage 2 (intraday pre-close, `preclose_scanner.py`): in each venue's T-25 .. T-5 window, 5m / 15m
          bars of the Stage-1 candidates only; live drawdown >= THRESHOLD (4 %) from P_peak,
          price in the low part of the session range, then the signal.
"""

from __future__ import annotations

# ── exits (levels of the signal) ──────────────────────────────────────────
TP_GAP = 0.005                  # P_tp = P_peak * (1 - TP_GAP)
STOP_PCT = 0.03                 # P_sl = P_entry * (1 - STOP_PCT)
STOP_MODE = "close"             # "close": exit when a session CLOSES at or below P_sl; "intrabar": Low <= P_sl
STOP_MODES = ("close", "intrabar")

# ── trigger ───────────────────────────────────────────────────────────────
K = 3                           # sessions of the local maximum P_peak
THRESHOLD = 0.04                # Stage 2: live drawdown from P_peak
STAGE1_MIN_DRAWDOWN = 0.025     # Stage 1: drawdown at the last daily close, from P_peak
RANGE_POS_MAX = 0.25            # price within the lowest quarter of the session's range

# ── Stage 1 regular-trend definition (signals.is_regular_trend defaults, declared not calibrated) ──
TREND_WINDOW = 252              # sessions (12 months)
TREND_MIN_SLOPE = 0.0           # annualised log slope > 0
TREND_MIN_R2 = 0.6
TREND_MIN_POS_MONTHS = 0.6      # share of positive month-end to month-end returns
TREND_MAX_DD = 0.20

# ── batch download ────────────────────────────────────────────────────────
STAGE1_CHUNK = 175              # tickers per yf.download call (150-200)
STAGE1_LOOKBACK_DAYS = 430      # calendar days of daily history (>= 252 sessions + k)

# ── idiosyncratic flag: benchmark per region ──────────────────────────────
BENCHMARK_EU = "SWDA.MI"        # iShares Core MSCI World, Borsa Italiana
BENCHMARK_US = "SPY"
BENCHMARK_DROP = 0.02           # market drawdown over the same k-session window that makes a drop "systemic"
EU_VENUES = ("XETRA", "MIL", "LSE", "EPA", "EAM")

# ── universe ──────────────────────────────────────────────────────────────
UNIVERSE_FILE = "universe_1000.csv"
UNIVERSE_TARGET_MIN = 1000
UNIVERSE_TARGET_MAX = 1200

# ── universe liquidity / history verification (Yahoo batch) ───────────────
MIN_HISTORY_SESSIONS = 252      # at least a year of daily bars
MIN_MEDIAN_TURNOVER_EUR = 50_000.0   # median (close x volume) over the last 60 sessions, in EUR
DEGENERATE_BAR_SHARE = 0.20     # more than 20 % flat O=H=L=C bars: dropped
MAX_STALE_DAYS = 10             # last bar older than this many calendar days: delisted / halted

# approximate FX to EUR for the liquidity floor only (documented as approximate: a floor, not a price)
FX_TO_EUR = {"EUR": 1.0, "USD": 0.86, "GBP": 1.15, "GBX": 0.0115, "CHF": 1.07}
