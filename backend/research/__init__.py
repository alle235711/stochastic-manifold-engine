"""Reusable research harness pieces (design 2.3): no news-specific code in here.

Everything that reads a statistic from returns goes through ``trial_log`` (one line per
evaluation) and ``holdout_guard`` (development data only until the holdout is opened).
``agent.measure_v4`` estimators and ``agent.nyse`` calendar are imported UNCHANGED."""
