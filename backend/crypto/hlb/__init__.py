"""
crypto/hlb — Track B, Hyperliquid exploration 01 (docs/research/TRACK_B_HL_01.md).

Research only: public data, no keys, no orders, no account endpoint. Same boundaries as the other crypto packages
(tests/test_crypto_no_orders.py). The only HTTP POST used is crypto.thinbook.net.hyperliquid_info (read-only
whitelist). Nothing dated on or after 2026-08-01T00:00:00Z is requested, parsed or loaded (crypto/hlb/cutoff.py).
"""
