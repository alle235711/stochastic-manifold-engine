"""
research/fda_calendar — FDA decision calendar from EDGAR (stage D0) and the D1 run-up study.

Pure modules: rules, cutoff, text, extract, calendar, fda, validate.  I/O: edgar, harvest, __main__.
No import from agent/, services/, execution/. No orders, no keys. Nothing dated on/after 2026-08-01 is read:
every parser drops such rows inside its loop (cutoff.py), HoldoutViolation is never caught.
Notes and results: docs/research/FDA_CALENDAR.md; registry: docs/research/fda_calendar/registry.jsonl.
"""
