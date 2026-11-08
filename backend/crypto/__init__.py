"""
crypto — research foundation C0 (simulation / measurement only).

Invariants (see docs/crypto/CRYPTO_PLAN.md): public market data only, no API
keys, no order endpoints anywhere (tests/test_crypto_no_orders.py scans this
package), the Elfo v4 epoch is untouched, the most recent 3 calendar months of
every historical dataset are a hard-guarded holdout (crypto.holdout).
"""
