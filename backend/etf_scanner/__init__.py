"""
etf_scanner — multi-venue ETF scanner (research / information only; no orders).
================================================================================
Independent of the frozen code: it never modifies services/dislocation_hunter.py,
automation/*, agent/universe_v2.csv, models/holomorphic.py,
services/support_matrix.py, services/intraday_bars.py or agent/sniper/*; it only
imports from them (BarSource interface, fetch_with_retry / yf_fetcher,
levels.ewma_forecast, ticker_lookup.validate_ticker).

  venues.py       exchanges: Yahoo suffix, IANA timezone, exchange_calendars code,
                  currency (GBX pence on LSE), sessions, early closes, minutes to close
  bars.py         MultiVenueYahooSource: daily (adjusted / raw + dividends) and
                  intraday 5m/15m bars on the venue's own session grid
  universe.py     catalogue (data/etf_catalogue.csv), leveraged/inverse filter,
                  quoteType check with a local cache, ISIN de-duplication
  signals.py      trend (slope, R^2, positive months, drawdown) and sharp-drop
                  (dd_k, EWMA-normalised z_k) signals, pure
  study_rules.py  pre-registrations: daily rebound calibration (Step 1) and the
                  first-passage calibration of the +0.5 % take-profit (Step 2, HT_*)
  study_daily.py  prereg / freeze / run of the Step 1 study (cutoff 2026-08-01)
  hitting.py      first passage of a take-profit level on daily bars (gap fill at the
                  open, MAE), pure
  study_hitting_time.py  prereg / amend / run of the Step 2 study (frozen panels only)
  preclose_scanner.py    live pre-close trigger (T-25..T-5 before each venue's close)
  storage.py      SQLite backend/data/etf_scanner.db: monthly_history,
                  intraday_bars_archive, scanner_signals (state machine), signal_events
  runner.py       CLI: python -m backend.etf_scanner.runner scan|loop|track|record|
                  monthly|export-monthly|signals|status (notifications decoupled from
                  automation/auto_screener.py)

Extra dependency: backend/requirements-etf.txt (exchange_calendars).
Docs: docs/etf_scanner/PROGRESS.md, docs/research/ETF_REBOUND_CALIBRATION.md,
docs/research/ETF_HITTING_TIME_CALIBRATION.md.
"""
