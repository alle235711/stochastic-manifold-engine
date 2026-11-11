"""
crypto/record_equity — recorder of the EXTERNAL underlying of TradFi perpetuals (C2 Phase 1; market data only).

  alpaca.py       Alpaca stock market-data stream protocol and the one parser (provenance in its docstring)
  credentials.py  the only credential reader of backend/crypto (ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY)
  runner.py       one websocket, handshake, hourly NDJSON.gz writers, gap log, disk guard, heartbeat
  __main__.py     CLI: python -m crypto.record_equity run|status
No order, account or trading endpoint exists here (tests/test_crypto_no_orders.py).
"""
