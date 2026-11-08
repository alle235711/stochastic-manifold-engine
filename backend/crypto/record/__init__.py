"""
crypto.record — live public-websocket recorder (trades, bookTicker, depth snapshots, mark/funding, liquidations).

    python -m crypto.record run     [--spot BTCUSDT ETHUSDT ...] [--usdm BTCUSDT ...] [options]
    python -m crypto.record status  [--dir DIR]

See crypto/record/runner.py for the connection/gap logic and crypto/record/writer.py for the storage format.
"""
