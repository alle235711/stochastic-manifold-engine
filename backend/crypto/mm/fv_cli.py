"""
C2 commands of `python -m crypto.mm` (recorded data only: perpetual from crypto.record + underlying from
crypto.record_equity, on the same host clock; a frozen split is REQUIRED, C2_THEORY §5):

  fv-calibrate --symbols PERP [...] --from D --to D --rec-split FILE [--map FILE] [--out DIR]
  fv-replay    --symbols PERP [...] --from D --to D --rec-split FILE --calibration-dir DIR
               [--policies null P0 P3 P3f] [--latency-ms 50 200 1000] [--fill-mode through]

The perpetual -> underlying map is crypto/tradfi_map.json (compiled by the user; unconfirmed entries are refused
unless --allow-unconfirmed-map). Simulation only: nothing here can place an order.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

import numpy as np

from .. import holdout, paths, tradfi_map
from ..fees import FeeBook
from . import fv_calibrate as fvc
from . import rec_split as rs
from . import report as rep
from . import session_calendar as sc
from .events import Book
from .policies import FairValuePolicy, FilteredFairValuePolicy, FVPolicyConfig, NullPolicy, TouchPolicy
from .simulator import FILL_MODES, Agent, SimConfig, Simulator
from .sources import NS_PER_DAY, day_start_ns, infer_tick, iter_rec_fv

STUDY_CAL = "crypto_mm_c2_calibrate"
STUDY_REPLAY = "crypto_mm_c2_replay"
POLICIES = ("null", "P0", "P3", "P3f")


def _date(s: str) -> date:
    return date.fromisoformat(s)


def add_parsers(sub) -> None:
    for name in ("fv-calibrate", "fv-replay"):
        p = sub.add_parser(name, help="C2: fair value from the external underlying (recorded data)")
        p.add_argument("--symbols", nargs="+", required=True, help="perpetual symbols (keys of the TradFi map)")
        p.add_argument("--from", dest="first", type=_date, required=True)
        p.add_argument("--to", dest="last", type=_date, required=True, help="inclusive (UTC days)")
        p.add_argument("--rec-split", type=Path, required=True, help="frozen split file (C2_THEORY §5)")
        p.add_argument("--rec-dir", type=Path, default=None)
        p.add_argument("--eq-dir", type=Path, default=None, help="equity recorder dir (default data/crypto/rec_equity)")
        p.add_argument("--feed", default="iex")
        p.add_argument("--map", type=Path, default=None)
        p.add_argument("--allow-unconfirmed-map", action="store_true")
        p.add_argument("--no-marks", action="store_true", help="ignore the funding stream (beta_funding = 0)")
        p.add_argument("--exchange", default="binance")
        p.add_argument("--out", type=Path, default=None)
        p.add_argument("--horizons-s", type=float, nargs="+", default=[1.0, 10.0, 60.0])
        p.add_argument("--registry", type=Path, default=None)
        p.add_argument("--no-registry", action="store_true")
        if name == "fv-calibrate":
            p.add_argument("--theta-min-ms", type=float, default=-2000.0)
            p.add_argument("--theta-max-ms", type=float, default=10000.0)
            p.add_argument("--theta-step-ms", type=float, default=100.0)
            p.add_argument("--delta0-bps", type=float, default=2.0, help="depth vs F of the c_as allowance")
            p.add_argument("--ou-lag-s", type=int, default=30)
        else:
            p.add_argument("--calibration-dir", type=Path, required=True)
            p.add_argument("--policies", nargs="+", default=list(POLICIES), choices=list(POLICIES))
            p.add_argument("--latency-ms", type=float, nargs="+", default=[50.0, 200.0, 1000.0])
            p.add_argument("--fill-mode", default="through", choices=list(FILL_MODES))
            p.add_argument("--order-notional", type=float, default=20.0)
            p.add_argument("--capital", type=float, default=1000.0)
            p.add_argument("--participation", type=float, default=0.05)
            p.add_argument("--max-inventory", type=int, default=5, help="orders")
            p.add_argument("--requote-ms", type=float, default=250.0)
            p.add_argument("--tick", type=float, default=None)
            p.add_argument("--p3-delta0-bps", type=float, default=2.0)
            p.add_argument("--p3-z", type=float, default=2.0)
            p.add_argument("--skew-bps", type=float, default=1.0)
            p.add_argument("--min-edge-bps", type=float, default=0.0)
            p.add_argument("--max-age-s", type=float, default=5.0)
            p.add_argument("--max-sd-x-bps", type=float, default=10.0)
            p.add_argument("--no-session-filter", action="store_true")


def _window(args) -> Dict[str, Any]:
    return {
        "source": "rec",
        "first_day": args.first.isoformat(),
        "last_day": args.last.isoformat(),
        "start_ns": day_start_ns(args.first),
        "end_ns": day_start_ns(args.last) + NS_PER_DAY,
    }


def _split(args, registry_path):
    split = rs.load(args.rec_split)
    rs.check_not_peeked(split, registry_path)
    return split


def _stream_factory(args, perp: str, under: str, split, stats: Dict[str, int]):
    w = _window(args)

    def make() -> Iterable:
        return iter_rec_fv(
            args.rec_dir or paths.record_dir(), args.eq_dir or paths.record_equity_dir(), perp, under,
            w["start_ns"], w["end_ns"], split=split, feed=args.feed, with_marks=not args.no_marks,
            exchange=args.exchange, stats=stats,
        )

    return make


def _registry(args, registry_path, study, *, metrics, config, window):
    if args.no_registry:
        return
    from research import registry

    registry.append_trial(study, label="exploratory", metrics=metrics, config=config, dataset_window=window,
                          path=registry_path)


class _Tap:
    """Pass-through that keeps a bounded sample of perpetual book prices (tick inference, reference mid)."""

    def __init__(self, n: int = 50_000):
        self.prices: List[float] = []
        self.mids: List[float] = []
        self.n = n

    def __call__(self, events: Iterable) -> Iterable:
        for e in events:
            if isinstance(e, Book) and len(self.mids) < self.n and e.bid > 0 and e.ask > e.bid:
                self.prices += [e.bid, e.ask]
                self.mids.append(0.5 * (e.bid + e.ask))
            yield e


def cmd_fv_calibrate(args, *, fees: FeeBook, registry_path, today) -> int:
    out_root = args.out or paths.data_root() / "mm" / "fv_calibration"
    split = _split(args, registry_path)
    w = _window(args)
    regime = sc.regime(w["start_ns"], w["end_ns"])
    cfg = fvc.FVCalConfig(
        theta_min_ns=int(args.theta_min_ms * 1e6), theta_max_ns=int(args.theta_max_ms * 1e6),
        theta_step_ns=int(args.theta_step_ms * 1e6), horizons_ns=tuple(int(h * 1e9) for h in args.horizons_s),
        as_horizon_ns=int(sorted(args.horizons_s)[len(args.horizons_s) // 2] * 1e9), delta0_bps=args.delta0_bps,
        ou_lag=args.ou_lag_s,
    )
    for perp in [s.upper() for s in args.symbols]:
        und = tradfi_map.resolve(perp, args.map, allow_unconfirmed=args.allow_unconfirmed_map)
        stats: Dict[str, int] = {}
        tap = _Tap()
        make = _stream_factory(args, perp, und.symbol, split, stats)
        first = [True]

        def stream():
            if first[0]:
                first[0] = False
                return tap(make())
            return make()

        fee = fees.rate(args.exchange, "usdm", perp, "maker")
        cal = fvc.calibrate(stream, regime, cfg, maker_fee=fee,
                            context=f"{perp}/{und.symbol} rec {args.first}..{args.last}")
        cal.update({
            "symbol": perp,
            "underlying": und.symbol,
            "map_confirmed": und.confirmed,
            "feed": args.feed,
            "window": w,
            "rec_split": split.describe(),
            "holdout": holdout.describe(today),
            "tick": infer_tick(tap.prices) if tap.prices else None,
            "mid_ref": float(np.median(tap.mids)) if tap.mids else None,
            "source_stats": stats,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        cal["sha256"] = fvc.freeze(cal)
        d = Path(out_root) / perp
        d.mkdir(parents=True, exist_ok=True)
        (d / "calibration.json").write_text(json.dumps(fvc._clean(cal), indent=2))
        (d / "calibration.md").write_text(fvc.calibration_md(cal))
        print(f"[fv-calibrate] {perp}/{und.symbol}: theta {cal['theta_ns'] / 1e6:.0f} ms, sigma "
              f"{cal['sigma_session_bps_per_sqrt_s']:.3f} bp/sqrt(s), "
              f"basis half-life {cal['basis']['half_life_s']:.0f} s, "
              f"c_as {cal['adverse_selection']['c_as_bps']} bp -> {d / 'calibration.json'}")
        _registry(
            args, registry_path, STUDY_CAL,
            metrics={"theta_ns": cal["theta_ns"], "peak_ratio": cal["lead_lag"]["peak_ratio"],
                     "sigma2_session": cal["sigma2_session"], "basis": cal["basis"],
                     "c_as_bps": cal["adverse_selection"]["c_as_bps"],
                     "predictability": {k: v["beta"] for k, v in cal["predictability"].items()}},
            config={"source": "rec", "symbol": perp, "underlying": und.symbol, "feed": args.feed,
                    "theta_grid_ms": [args.theta_min_ms, args.theta_max_ms, args.theta_step_ms],
                    "delta0_bps": args.delta0_bps, "sha256": cal["sha256"]},
            window={**w, "rec_split": split.describe(), "holdout_start": holdout.describe(today)["holdout_start"]},
        )
    return 0


def _load_cal(cal_dir: Path, sym: str) -> Dict[str, Any]:
    p = Path(cal_dir) / sym / "calibration.json"
    if not p.exists():
        raise SystemExit(f"no C2 calibration for {sym} at {p}: run `python -m crypto.mm fv-calibrate` on dev first")
    c = json.loads(p.read_text())
    if c.get("version") != fvc.VERSION:
        raise SystemExit(f"{p}: not a C2 calibration ({c.get('version')})")
    if fvc.freeze(c) != c.get("sha256"):
        raise SystemExit(f"{p}: sha256 mismatch — the frozen calibration was modified")
    return c


def policy_config(cal: Dict[str, Any], args, fee: float | None) -> FVPolicyConfig:
    return FVPolicyConfig(
        fv=fvc.build_fv_params(cal),
        r_perp=cal["r_perp"],
        r_under=cal["r_under"],
        under_hs2_ref=cal.get("under_hs2_ref") or 0.0,
        delta0_bps=args.p3_delta0_bps,
        z=args.p3_z,
        skew_bps=args.skew_bps,
        fee_bps=(fee or 0.0) * 1e4,
        c_as_bps=float(cal["adverse_selection"].get("c_as_bps") or 0.0),
        min_edge_bps=args.min_edge_bps,
        max_age_s=args.max_age_s,
        max_sd_x_bps=args.max_sd_x_bps,
        require_session=not args.no_session_filter,
    )


def cmd_fv_replay(args, *, fees: FeeBook, registry_path, today) -> int:
    out_root = args.out or paths.data_root() / "mm" / "fv_replay" / datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ")
    split = _split(args, registry_path)
    w = _window(args)
    regime = sc.regime(w["start_ns"], w["end_ns"])
    horizons = tuple(int(h * 1e9) for h in args.horizons_s)
    for perp in [s.upper() for s in args.symbols]:
        und = tradfi_map.resolve(perp, args.map, allow_unconfirmed=args.allow_unconfirmed_map)
        cal = _load_cal(args.calibration_dir, perp)
        cw = cal["window"]
        if w["start_ns"] < cw["end_ns"] and cw["start_ns"] < w["end_ns"]:
            raise SystemExit(f"{perp}: replay window overlaps the calibration (dev) window "
                             f"{cw['first_day']}..{cw['last_day']}: P3 would be in-sample")
        if cal.get("underlying") != und.symbol:
            raise SystemExit(f"{perp}: calibration underlying {cal.get('underlying')} != map {und.symbol}")
        tick, mid_ref = args.tick or cal.get("tick"), cal.get("mid_ref")
        if not tick or not mid_ref:
            raise SystemExit(f"{perp}: calibration has no tick/mid_ref (pass --tick)")
        fee = fees.rate(args.exchange, "usdm", perp, "maker")
        cfg = SimConfig(
            tick=tick, order_qty=args.order_notional / mid_ref, max_units=args.max_inventory, capital=args.capital,
            maker_fee=fee, fill_mode=args.fill_mode, participation_cap=args.participation,
            min_requote_ns=int(args.requote_ms * 1e6), horizons_ns=horizons, decomp_horizon_ns=max(horizons),
        )
        pcfg = policy_config(cal, args, fee)
        agents = []
        for lat in args.latency_ms:
            for pol in args.policies:
                p = {"null": NullPolicy, "P0": TouchPolicy}.get(pol)
                if p is not None:
                    p = p()
                elif pol == "P3":
                    p = FairValuePolicy(pcfg, regime)
                else:
                    p = FilteredFairValuePolicy(pcfg, regime)
                agents.append(Agent(f"{pol}@{lat:g}ms", p, int(lat * 1e6), cfg))
        stats: Dict[str, int] = {}
        sim = Simulator(agents, cfg)
        sim.run(_stream_factory(args, perp, und.symbol, split, stats)())
        rx = sim.stats.rx_minus_ex_ms
        sim_stats = {
            "events": sim.stats.events, "trades": sim.stats.trades, "books": sim.stats.books,
            "gaps": sim.stats.gaps, "under": sim.stats.under, "marks": sim.stats.marks, "regressions": stats,
            "rx_minus_ex_median_ms": float(np.median(rx)) if rx else None,
        }
        meta = {
            "study_title": "C2 fair-value market-making replay",
            "symbol": f"{perp}/{und.symbol}", "source": "rec", "window": f"{args.first}..{args.last}",
            "holdout_start": holdout.describe(today)["holdout_start"], "maker_fee": fee,
            "funding_note": "not included (recorded data: not implemented)",
            "calibration_sha256": cal["sha256"], "rec_split": split.describe(), "capital": args.capital,
            "order_notional": args.order_notional, "max_units": args.max_inventory,
            "participation_cap": args.participation, "gamma": None, "fill_mode": args.fill_mode,
            "latency_ms": args.latency_ms, "policies": args.policies, "horizons_ns": list(horizons),
            "tick": tick, "order_qty": cfg.order_qty, "theta_ns": cal["theta_used_ns"],
            "p3": {k: getattr(pcfg, k) for k in ("delta0_bps", "z", "skew_bps", "fee_bps", "c_as_bps", "min_edge_bps",
                                                 "max_age_s", "max_sd_x_bps", "require_session")},
        }
        d = Path(out_root) / perp
        summary = rep.write(d, agents, meta, sim_stats)
        print(f"[fv-replay] {perp}/{und.symbol}: {sim.stats.events} events, {summary['days']} day(s) -> "
              f"{d / 'report.md'}")
        _registry(
            args, registry_path, STUDY_REPLAY,
            metrics={k: {"days": v["days"], "fills": v["fills"], "mean_R": v["ret"]["mean"], "se_R": v["ret"]["se"],
                         "fair_edge_bps": (v.get("fair_edge_bps") or {}).get("mean")}
                     for k, v in summary["per_agent"].items()},
            config={"source": "rec", "symbol": perp, "underlying": und.symbol, "policies": args.policies,
                    "latency_ms": args.latency_ms, "fill_mode": args.fill_mode, "calibration_sha256": cal["sha256"],
                    "p3": meta["p3"], "order_notional": args.order_notional, "capital": args.capital},
            window={**w, "rec_split": split.describe(), "holdout_start": meta["holdout_start"]},
        )
    return 0
