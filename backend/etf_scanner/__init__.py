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
  study_rules.py  pre-registration of the daily rebound calibration (hashed)
  study_daily.py  prereg / freeze / run of that study (cutoff 2026-08-01)

Extra dependency: backend/requirements-etf.txt (exchange_calendars).
Docs: docs/etf_scanner/PROGRESS.md, docs/research/ETF_REBOUND_CALIBRATION.md.
"""
