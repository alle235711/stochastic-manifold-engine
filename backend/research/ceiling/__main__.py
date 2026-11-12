"""
python -m research.ceiling map  --source bulk|rec ...    the map (report.md + map.csv + meta.json + one registry line)
python -m research.ceiling plan --source bulk|rec ...    what would be read, the holdout decision; nothing is downloaded

bulk  : --from/--to  event streams (USDⓈ-M bookTicker + trades; horizons < 1 h), bulk bookTicker ends at 2024-03;
        --slow-from/--slow-to  hourly klines + funding months for the horizons >= 1 h (default: same window).
rec   : --rec-split FILE is REQUIRED (frozen dev split of the recorded data, C1_THEORY §6.3);
        --underlying SYM adds the external underlying (equity recorder) as a family.
Public data only, no key, no order: see tests/test_ceiling_boundaries.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

from crypto import holdout, paths
from crypto.fees import FeeBook

from . import config as K
from . import run as RUN
from . import sources as S


def _date(s: str) -> date:
    return date.fromisoformat(s)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m research.ceiling", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("map", "plan"):
        p = sub.add_parser(name)
        p.add_argument("--source", choices=["bulk", "rec"], required=True)
        p.add_argument("--symbols", nargs="+", required=True)
        p.add_argument("--from", dest="first", type=_date, required=True)
        p.add_argument("--to", dest="last", type=_date, required=True, help="inclusive")
        p.add_argument("--slow-from", type=_date, default=None)
        p.add_argument("--slow-to", type=_date, default=None)
        p.add_argument("--trades-dataset", default="trades", choices=["trades", "aggTrades"])
        p.add_argument("--bulk-cache", type=Path, default=None)
        p.add_argument("--rec-dir", type=Path, default=None)
        p.add_argument("--eq-dir", type=Path, default=None)
        p.add_argument("--rec-split", type=Path, default=None)
        p.add_argument("--underlying", default=None, help="external underlying ticker (rec only)")
        p.add_argument("--feed", default="iex")
        p.add_argument("--registry", type=Path, default=None)
        p.add_argument("--no-registry", action="store_true")
        p.add_argument("--out", type=Path, default=None)
        p.add_argument("--offline", action="store_true", help="bulk: use only the local cache, never the network")
        p.add_argument("--horizons-s", type=int, nargs="+", default=list(K.HORIZONS_S))
        p.add_argument("--families", nargs="+", default=list(K.FAMILIES), choices=list(K.FAMILIES))
        p.add_argument("--target", type=float, default=0.01, help="net return per day (default 0.01)")
        p.add_argument("--arith-sd", type=float, default=None,
                       help="arithmetic reading of the target with this daily standard deviation "
                       "(default: compounding)")
        p.add_argument("--max-loss", type=float, default=0.5)
        p.add_argument("--k", type=int, default=5)
        p.add_argument("--max-samples", type=int, default=40_000)
        p.add_argument("--min-samples", type=int, default=1_000)
        p.add_argument("--n-perm", type=int, default=49)
        p.add_argument("--kappa-v", type=float, default=1.0)
        p.add_argument("--passive-cost-bps", nargs="+", default=[], metavar="SYMBOL=BPS",
                       help="measured NET one-way cost of passive execution per symbol (from a C1/C2 replay: fee − "
                       "captured depth − markout). Without it the verdicts are about strategies that pay the taker "
                       "cost; with it the lower of the two is used (a value <= 0 disables the cost-based exclusion)")
    return ap


def _config(a) -> K.MapConfig:
    return K.MapConfig(horizons_s=tuple(a.horizons_s), families=tuple(a.families), target_per_day=a.target,
                       arith_sd=a.arith_sd, max_loss=a.max_loss, k=a.k, max_samples=a.max_samples,
                       min_samples=a.min_samples, n_perm=a.n_perm, kappa_v=a.kappa_v)


def _passive(items) -> dict:
    out = {}
    for it in items:
        sym, _, val = it.partition("=")
        if not sym or not val:
            raise K.ConfigError(f"--passive-cost-bps expects SYMBOL=BPS, got {it!r}")
        out[sym.upper()] = float(val) * 1e-4
    return out


def _spec(a, today: Optional[date]) -> RUN.RunSpec:
    return RUN.RunSpec(source=a.source, symbols=[s.upper() for s in a.symbols], first=a.first, last=a.last,
                       slow_first=a.slow_from, slow_last=a.slow_to, trades_dataset=a.trades_dataset,
                       bulk_cache=a.bulk_cache, rec_dir=a.rec_dir, eq_dir=a.eq_dir, rec_split=a.rec_split,
                       underlying=a.underlying, feed=a.feed, out_dir=a.out, registry_path=a.registry,
                       no_registry=a.no_registry, today=today, passive_cost=_passive(a.passive_cost_bps))


def cmd_plan(a, cfg: K.MapConfig, spec: RUN.RunSpec) -> int:
    out = {"source": spec.source, "symbols": spec.symbols, "window": [str(spec.first), str(spec.last)],
           "stream_horizons_s": RUN.stream_horizons(spec, cfg), "slow_horizons_s": RUN.slow_horizons(spec, cfg),
           "holdout": holdout.describe(spec.today)}
    try:
        out["guards"] = RUN.check_holdout(spec, cfg)
        out["decision"] = "OK: the window ends before the holdout" if spec.source == "bulk" else "OK: inside the split"
    except (holdout.HoldoutViolation, S.MapSourceError, Exception) as exc:  # noqa: BLE001
        out["decision"] = f"REFUSED: {exc}"
    if spec.source == "bulk":
        slow = spec.slow_window() if RUN.slow_horizons(spec, cfg) else None
        keys = [k for sym in spec.symbols
                for k in S.bulk_files_needed(sym, spec.first, spec.last, spec.trades_dataset, slow)]
        out["files"] = len(keys)
        out["first_keys"] = keys[:6]
        out["cache"] = str(spec.bulk_cache or paths.bulk_cache_dir())
    print(json.dumps(out, indent=2, default=str))
    return 0 if str(out["decision"]).startswith("OK") else 2


def main(argv: Optional[Sequence[str]] = None, *, client=None, fees: Optional[FeeBook] = None,
         today: Optional[date] = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        spec = _spec(a, today)
        cfg = _config(a)
        if a.cmd == "plan":
            return cmd_plan(a, cfg, spec)
        if client is None and spec.source == "bulk" and not a.offline:
            from crypto.bulk import BulkClient

            client = BulkClient(cache_dir=None)
        res = RUN.run_map(spec, cfg, client=client, fees=fees, argv=list(argv) if argv is not None else sys.argv[1:])
    except (holdout.HoldoutViolation, S.MapSourceError, K.ConfigError) as exc:
        print(f"[research.ceiling] {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 — the CLI reports the message, the traceback is for developers
        if exc.__class__.__name__ in ("SourceError", "RecSplitError"):
            print(f"[research.ceiling] {exc}", file=sys.stderr)
            return 2
        raise
    m = res["meta"]
    print(f"[research.ceiling] {m['n_cells']} cells -> {res['out_dir']} (peak RSS {m['peak_rss_mb']:.0f} MB, "
          f"{m['seconds']:.0f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
