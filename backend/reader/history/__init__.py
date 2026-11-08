"""Historical data for the Reader study (slice R2): news, universe, prices, coverage.

Everything here is a one-shot loader run by hand (``python -m reader.history ...``);
nothing is scheduled and nothing places an order. Network facts: the development
environment cannot reach Alpaca / Wikipedia / Yahoo, so every network path is
isolated behind an injectable client and tested with fixtures."""
