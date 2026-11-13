# explore_v1 — frozen exploratory dataset (research/datakit)

Mechanical export of public data (data.binance.vision, USDⓈ-M perpetuals) into parquet, plus the single reader.
No return, statistic or strategy is computed here. Code: `backend/research/datakit/` (`layout.py`, `export.py`,
`loader.py`), tests `backend/tests/test_datakit.py`, optional dependency `backend/requirements-datakit.txt` (pyarrow).

## Regeneration

```bash
cd backend
../venv/bin/pip install -r requirements-datakit.txt
../venv/bin/python -m research.datakit.export --phase all     # A, then B only if A is closed; resumable
```

Output `backend/data/datakit/out/explore_v1/` (git-ignored; delivered to the `quantdesk-data` repo as `explore_v1/`,
never overwritten: a future version is a new folder). Resume sidecars in `explore_v1.state/`, zip cache in
`backend/data/datakit/cache/`. A run is idempotent: finished symbols are skipped while `export.py` is unchanged
(its sha256 is stored in each sidecar); a download failure is reported and retried on the next run, never recorded as
a discard.

## Content

| kind | per symbol / year | notes |
|---|---|---|
| `klines_perp` | all 12 archive columns (taker buy volumes included), int64 ms times, float64 | 1h |
| `klines_spot` | same | only when a spot twin exists (`SYMBOL`, else `SYMBOL` without the `1000` prefix; identity NOT validated) |
| `funding` | `calc_time`, `funding_interval_hours`, `last_funding_rate` | interval as published; ms jitter of `calc_time` kept |
| `metrics` (phase B) | `open_time`, `n_obs`, 6 value columns | top 60 by median daily quote volume on **discovery only** |

`universe.csv`: `symbol, first_ts, last_ts, delisted, tradfi` (+ `tradfi_underlying`, `tradfi_confirmed`, metadata from
`crypto/tradfi_map.json`, whose entries are mostly unconfirmed guesses).
`MANIFEST.json`: per file sha256 / bytes / rows / first and last timestamp (ms) / source keys (relative to
`https://data.binance.vision`); per symbol and kind the declared hourly gaps, duplicates dropped, off-grid rows,
listed-but-missing zips; discarded symbols/kinds with reason; export script hash, versions, cut-off, phase state.

## Rules enforced in code

* Period 2020-01-01 ≤ t < 2026-08-01. Monthly files are limited to ≤ 2026-07 and daily files to < 2026-08-01 *before*
  any request (`crypto/holdout.py`, frozen at 2026-08-01); every parsed timestamp is re-checked. `HoldoutViolation` is
  never caught (a test forbids an `except` naming it).
* Timestamps (ms / µs / ns) only through `crypto.bulk.normalize_epoch_ms`; metrics' textual `create_time` is converted to
  ms and then passed through the same normaliser.
* `loader.load(kind, symbols, period)` is the only reader (a test greps the backend for other parquet readers).
  `discovery` = 2020-01-01 ≤ t < 2025-01-01 (2025+ year files are not opened). `validation` = 2025-01-01 ≤ t <
  2026-08-01 and needs `trial_id=` the `entry_hash` of a registry entry whose `config` has `"frozen": true`, in an
  intact hash chain; the access (trial_id, instant, symbols) is appended to the registry **before** rows are returned,
  and nothing is returned if that append fails. Every file read is checked against the manifest sha256.
* No file above 90 MB (split by symbol and year); parquet bytes are independent of the pandas version.

## Decisions worth knowing (taken without asking; change them with a new version, not in place)

1. **"Frozen" trial** = registry entry with `config.frozen is True`. The registry has no freeze concept of its own
   (it is append-only for every entry); this makes the pre-registration an explicit, checkable act.
2. **≥ 6 months of data** = ≥ 4320 hourly perp klines in the period (6 × 30 × 24). A prefilter on ≥ 6 monthly files is
   implied (5 months can hold at most 3720 bars).
3. **`delisted`** = last perp bar opens before 2026-07-31, computed on period data only. A symbol delisted on/after the
   cut-off is *not* flagged: the archive after the cut-off is not consulted. Note that `universe.csv` first/last
   timestamps and `delisted` are computed on the whole period (including the validation years): a universe chosen with
   them carries survivorship knowledge from 2025–2026.
4. **Phase B selection**: median over UTC days of the daily sum of 1h `quote_volume`, full days (24 bars) only, ≥ 180
   such days in discovery, ties by symbol name. Metrics: 5-minute snapshots → last snapshot of each UTC hour, exact
   duplicates of `create_time` dropped (first kept); whether a snapshot stamped *t* describes *t* or the window ending at
   *t* is not verified, so a strictly causal use shifts by one bar.
5. Spot twin for a `1000X` perpetual is `X`; no correlation check (see `crypto/f1/data.py::load_spot` for one).

## Not verified

The column semantics of `metrics` (see above), the identity of spot twins, and the archive's completeness beyond what the
declared gaps show. Binance USDⓈ-M `ignore` column is kept as published (always 0 in the files seen).
