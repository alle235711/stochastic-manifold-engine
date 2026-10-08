r"""
services.neural_operator_gp_service — I/O, training CLI and analysis (nogp.v1).
================================================================================
The only I/O around the pure package ``models.neural_operator_gp``:

* price data: one ``utils.market_fetch.fetch_ohlcv`` per symbol (no
  intersection yet), then the coverage rule
  ``utils.align.align_closes(min_coverage=0.90)`` before any ``dropna``;
  or a local closes CSV (dates x tickers) for offline use;
* training (CLI only, never inside an HTTP request): the 5-seed ensemble,
  the two ablations (stationary RBF head on the frozen latent; linear
  latent without HG-GFNO) and a checkpoint in
  ``backend/data/neural_operator_gp/<key>/`` with one ``state_dict`` per
  seed, ``params.json``, ``data_sha256``, the static graph and the training
  report;
* the one-shot out-of-sample evaluation (``eval_report.json``), refused if
  it already exists, run against the pre-registered
  ``docs/neural_operator_gp/EVAL_PROTOCOL.json``;
* inference from a checkpoint (``analyze``), used by the route.

Torch / gpytorch are imported lazily: without the ML extra this module
imports, and every entry point returns a degraded payload whose reason is
``"torch/gpytorch not installed (backend/requirements-ml.txt)"``.

The names ``HybridGraphLaplacian``, ``HGGFNO_Layer`` and
``NonStationaryPaciorekKernel`` are re-exported lazily (PEP 562).

CLI (from ``backend/``)::

    python -m services.neural_operator_gp_service train \
        --symbols-file agent/universe_v2.csv --as-of YYYY-MM-DD
    python -m services.neural_operator_gp_service evaluate \
        --symbols-file agent/universe_v2.csv
    python -m services.neural_operator_gp_service analyze \
        --symbols-file agent/universe_v2.csv [--as-of YYYY-MM-DD]

The checkpoint is keyed by (version, sorted requested symbols, params
hash) and stores the frozen training panel, so ``evaluate`` reads exactly
the data the split was drawn from.

The CLI alone reads ``NOGP_THREADS`` (default: physical cores - 2) and
calls ``torch.set_num_threads``; the library never does.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import hashlib
import importlib
import json
import logging
import os
import sys
import time
from datetime import datetime
from datetime import time as dt_time
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from models.neural_operator_gp.types import (ML_MISSING_REASON, NOGP_VERSION,
                                             NOGPError, NOGPInputError,
                                             NOGPParams, canonical_json,
                                             coerce_params, json_safe,
                                             sha256_hex)
from utils.align import align_closes
from utils.market_fetch import fetch_ohlcv

logger = logging.getLogger("quant.nogp")

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DEFAULT_ROOT = BACKEND / "data" / "neural_operator_gp"
DEFAULT_UNIVERSE = BACKEND / "agent" / "universe_v2.csv"
PROTOCOL_PATH = REPO / "docs" / "neural_operator_gp" / "EVAL_PROTOCOL.json"
MIN_SYMBOLS = 6                     # knn_k + 1 with the spec's k = 5
NY = ZoneInfo("America/New_York")
SESSION_SETTLED = dt_time(16, 15)    # daily bar treated as closed after this
EVAL_REGISTRY = "evaluations.jsonl"
DEFAULT_LOOKBACK = 1260
ANALYSIS_LOOKBACK = 504
# minimum analysis panel: 2 x 252 rows, so that the EWMA seed weighs
# < 1e-4 on every reported date (0.94^(t - burn-in))
MIN_ANALYSIS_LOOKBACK = 504
HISTORY_DAYS = 63
CLI_HINT = ("python -m services.neural_operator_gp_service train "
            "--symbols-file agent/universe_v2.csv --as-of YYYY-MM-DD")


def symbols_sha256(symbols: Sequence[str]) -> str:
    """sha256 of the canonical JSON of the sorted, deduplicated symbols."""
    return sha256_hex(canonical_json(sorted(set(symbols))))


@functools.lru_cache(maxsize=1)
def _default_universe_sha() -> str:
    try:
        return symbols_sha256(read_symbols_file(DEFAULT_UNIVERSE))
    except (OSError, NOGPError, ValueError):            # pragma: no cover
        return ""


def cli_hint(symbols: Sequence[str]) -> str:
    """The training command that creates the checkpoint of ``symbols``."""
    if symbols_sha256(symbols) == _default_universe_sha():
        return CLI_HINT
    return ("python -m services.neural_operator_gp_service train "
            f"--symbols {','.join(sorted(set(symbols)))} --as-of YYYY-MM-DD")


CAVEATS = (
    "Overfitting risk is high: see the reported ratio of parameters to "
    "observations (T x N).",
    "The Gaussian assumption understates heavy tails; Mahalanobis p-values "
    "are therefore optimistic in the tails.",
    "The latent z is not identifiable: its coordinates must not be "
    "interpreted.",
    "Granger directions are predictive, not causal; the Orca structural "
    "causal model is not implemented.",
    "A single (pre-registered) train / validation / test split.",
    "Descriptive analysis under the physical measure P, not a trading "
    "signal: in this repository eleven backtests of signal families were "
    "noise or non-alpha.",
    "Intraday adapter: for bars before the close the correlation of the "
    "partial return is assumed equal to the close-to-close correlation.",
)

_LAZY = {
    "HybridGraphLaplacian": "models.neural_operator_gp.graph",
    "HGGFNO_Layer": "models.neural_operator_gp.layers",
    "NonStationaryPaciorekKernel": "models.neural_operator_gp.kernels",
}


def __getattr__(name: str) -> Any:
    """Lazy re-export of the torch-backed classes (PEP 562)."""
    mod = _LAZY.get(name)
    if mod is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from models.neural_operator_gp.types import NOGPDependencyError
    try:
        return getattr(importlib.import_module(mod), name)
    except ImportError as exc:
        raise NOGPDependencyError(ML_MISSING_REASON) from exc


def ml_available() -> bool:
    try:
        importlib.import_module("torch")
        importlib.import_module("gpytorch")
    except ImportError:
        return False
    return True


def degraded(reason: str, **extra: Any) -> Dict[str, Any]:
    out = {"status": "degraded", "reason": reason, "warnings": [reason],
           "spectrum": None, "covariance": None, "assets": None,
           "features": None, "directions": None,
           "caveats": list(CAVEATS)}
    out.update(extra)
    return out


# -------------------------------------------------------------------- data --

def read_symbols_file(path: Path) -> List[str]:
    """Tickers of a CSV with a ``ticker`` column (read-only)."""
    df = pd.read_csv(path)
    if "ticker" not in df.columns:
        raise NOGPInputError(f"{path} has no 'ticker' column")
    return [str(t).strip().upper() for t in df["ticker"] if str(t).strip()]


def checkpoint_key(symbols: Sequence[str], params: NOGPParams) -> str:
    """sha256 of (version, sorted symbols, params hash)."""
    body = {"version": NOGP_VERSION, "symbols": sorted(set(symbols)),
            "params_hash": params.params_hash()}
    return sha256_hex(canonical_json(body))[:24]


def panel_sha256(df: pd.DataFrame) -> str:
    h = hashlib.sha256()
    h.update(canonical_json([str(c) for c in df.columns]).encode())
    h.update(canonical_json([str(d.date()) for d in df.index]).encode())
    h.update(np.ascontiguousarray(df.to_numpy(np.float64)).tobytes())
    return h.hexdigest()


def physical_cores() -> int:
    """Physical cores from /proc/cpuinfo (Linux), else cpu_count // 2."""
    try:
        pairs = set()
        phys = core = None
        with open("/proc/cpuinfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("physical id"):
                    phys = line.split(":")[1].strip()
                elif line.startswith("core id"):
                    core = line.split(":")[1].strip()
                elif not line.strip():
                    if core is not None:
                        pairs.add((phys, core))
                    phys = core = None
        if core is not None:
            pairs.add((phys, core))
        if pairs:
            return len(pairs)
    except OSError:
        pass
    return max(1, (os.cpu_count() or 2) // 2)


def cli_threads() -> int:
    """NOGP_THREADS, default physical cores - 2 (at least 1)."""
    raw = os.environ.get("NOGP_THREADS")
    if raw:
        return max(1, int(raw))
    return max(1, physical_cores() - 2)


def drop_unclosed_session(df: pd.DataFrame,
                          now: Optional[datetime] = None) -> pd.DataFrame:
    """Drop a last row that is not a closed daily bar (New York clock).

    Yahoo returns the in-progress candle during the session; a row dated
    today counts as closed only after 16:15 New York, and a row dated
    after today never does.
    """
    if df.empty:
        return df
    now_ny = (now or datetime.now(tz=NY)).astimezone(NY)
    last = pd.Timestamp(df.index[-1]).date()
    today = now_ny.date()
    if last > today or (last == today and now_ny.time() < SESSION_SETTLED):
        return df.iloc[:-1]
    return df


def fetch_close(symbol: str, lookback_days: int,
                as_of_date: Optional[str] = None) -> pd.Series:
    """Adjusted daily closes of one symbol (Yahoo, point in time)."""
    df, _used = fetch_ohlcv(symbol, lookback_days=int(lookback_days),
                            buffer_days=30, as_of_date=as_of_date)
    return df["Close"]


class NeuralOperatorGPService:
    """Facade over models.neural_operator_gp with the market-data I/O."""

    def __init__(self, fetcher: Callable[..., pd.Series] = fetch_close,
                 root: Path = DEFAULT_ROOT, params: Any = None,
                 clock: Optional[Callable[[], datetime]] = None) -> None:
        self._fetch = fetcher
        self.root = Path(root)
        self.params = coerce_params(params)
        self._clock = clock

    def _params(self, params: Any) -> NOGPParams:
        return self.params if params is None else coerce_params(params)

    # ------------------------------------------------------------- data --

    def load_closes(self, symbols: Sequence[str], lookback_days: int,
                    as_of_date: Optional[str] = None) -> pd.DataFrame:
        """Closes per symbol, coverage rule, then the last rows aligned."""
        syms = [s.strip().upper() for s in symbols if s and s.strip()]
        frames: Dict[str, pd.Series] = {}
        for sym in syms:
            try:
                frames[sym] = self._fetch(sym, int(lookback_days), as_of_date)
            except Exception as exc:                # bad ticker / no data
                logger.debug("[nogp] fetch failed for %s: %s", sym, exc)
        if len(frames) < MIN_SYMBOLS:
            raise NOGPInputError(f"only {len(frames)} symbols fetched")
        return self.prepare(pd.DataFrame(frames), as_of_date, lookback_days)

    @staticmethod
    def load_closes_csv(path: Path) -> pd.DataFrame:
        """Raw closes (dates x tickers); cleaned later, point in time."""
        df = pd.read_csv(path, index_col=0, parse_dates=True,
                         float_precision="round_trip")
        df.columns = [str(c).strip().upper() for c in df.columns]
        return df

    def prepare(self, df: pd.DataFrame, as_of: Optional[str],
                lookback_days: int) -> pd.DataFrame:
        """Point-in-time panel: cut at ``as_of``, drop an unclosed session,
        keep the last ``lookback_days`` rows, THEN the coverage rule — no
        row after ``as_of`` can decide which symbols or dates are kept."""
        df = df.sort_index()
        df.index = pd.DatetimeIndex(df.index)
        if as_of is not None:
            df = df.loc[:pd.Timestamp(as_of)]
        df = drop_unclosed_session(df, self._clock() if self._clock
                                   else None)
        return self._clean(df.iloc[-int(lookback_days):])

    @staticmethod
    def _clean(df: pd.DataFrame) -> pd.DataFrame:
        al = align_closes(df.astype(float), min_coverage=0.90)
        keep = [c for c in al.columns
                if np.all(np.isfinite(al[c])) and np.all(al[c] > 0)]
        al = al[keep]
        if al.shape[1] < MIN_SYMBOLS:
            raise NOGPInputError(f"only {al.shape[1]} usable symbols "
                                 f"(need {MIN_SYMBOLS} = knn_k + 1)")
        return al

    # -------------------------------------------------------- checkpoint --

    def checkpoint_dir(self, symbols: Sequence[str],
                       params: NOGPParams) -> Path:
        return self.root / checkpoint_key(symbols, params)

    def has_checkpoint(self, symbols: Sequence[str],
                       params: NOGPParams) -> bool:
        return (self.checkpoint_dir(symbols, params) / "params.json").exists()

    def _save(self, ck: Path, fit: Any, extra_fits: Dict[str, Any],
              meta: Dict[str, Any], panel: pd.DataFrame) -> None:
        import torch
        ck.mkdir(parents=True, exist_ok=True)
        for m, h in zip(fit.models, fit.histories):
            torch.save(m.state_dict(), ck / f"seed_{h.seed}.pt")
        for name, ef in extra_fits.items():
            for m, h in zip(ef.models, ef.histories):
                torch.save(m.state_dict(), ck / f"{name}_seed_{h.seed}.pt")
        np.savez(ck / "graph.npz", adjacency=fit.graph.adjacency,
                 edges=fit.graph.edges, tau=fit.graph.tau,
                 corr_clipped=fit.graph.corr_clipped)
        np.savez(ck / "panel.npz", values=panel.to_numpy(np.float64),
                 dates=np.array([str(d.date()) for d in panel.index]),
                 columns=np.array([str(c) for c in panel.columns]))
        (ck / "params.json").write_text(json.dumps(json_safe(meta),
                                                   indent=1))
        (ck / "data_sha256").write_text(meta["data_sha256"] + "\n")

    @staticmethod
    def load_panel(ck: Path) -> pd.DataFrame:
        """The frozen training panel, verified against ``data_sha256``."""
        z = np.load(ck / "panel.npz")
        df = pd.DataFrame(z["values"], columns=[str(c) for c in z["columns"]],
                          index=pd.DatetimeIndex([str(d) for d in z["dates"]]))
        if panel_sha256(df) != (ck / "data_sha256").read_text().strip():
            raise NOGPInputError(f"{ck / 'panel.npz'}: data_sha256 mismatch")
        return df

    def load_models(self, ck: Path, params: NOGPParams, kind: str = "main"
                    ) -> Tuple[List[Any], Any]:
        import torch
        from models.neural_operator_gp.training import NOGPModel
        from models.neural_operator_gp.types import StaticGraph
        meta = json.loads((ck / "params.json").read_text())
        g = np.load(ck / "graph.npz")
        graph = StaticGraph(adjacency=g["adjacency"], edges=g["edges"],
                            tau=float(g["tau"]),
                            corr_clipped=g["corr_clipped"],
                            n_edges=int(np.triu(g["edges"], 1).sum()),
                            n_mst_edges=-1, n_knn_edges=-1,
                            window_start=-1, window_end=-1)
        models = []
        prefix = "" if kind == "main" else f"{kind}_"
        enc = "linear" if kind == "linear" else "hggfno"
        for seed in meta["seeds"]:
            path = ck / f"{prefix}seed_{seed}.pt"
            if kind == "rbf":
                from models.neural_operator_gp.training import RBFHeadModel
                base = NOGPModel(params, "hggfno")
                base.load_state_dict(torch.load(ck / f"seed_{seed}.pt",
                                                weights_only=True))
                m = RBFHeadModel(base)
            else:
                m = NOGPModel(params, enc)
            m.load_state_dict(torch.load(path, weights_only=True))
            models.append(m.eval())
        return models, graph

    # ---------------------------------------------------------- training --

    def train(self, symbols: Sequence[str], as_of: Optional[str],
              params: Any = None, lookback_days: int = DEFAULT_LOOKBACK,
              closes: Optional[pd.DataFrame] = None,
              log: Optional[Callable[[str], None]] = None,
              max_epochs: Optional[int] = None) -> Dict[str, Any]:
        """Train the ensemble and both ablations; write the checkpoint."""
        if not ml_available():
            return degraded(ML_MISSING_REASON)
        from models.neural_operator_gp.preprocessing import build_dataset
        from models.neural_operator_gp.training import (fit_ensemble,
                                                        fit_rbf_ablation)
        p = self._params(params)
        if max_epochs is not None:          # part of the params and hashes
            p = dataclasses.replace(p, max_epochs=int(max_epochs))
        ck = self.checkpoint_dir(symbols, p)
        if (ck / "eval_report.json").exists():
            raise NOGPError(f"{ck} holds an evaluated checkpoint: retraining "
                            "would overwrite the one-shot evaluation")
        df = closes if closes is not None else self.load_closes(
            symbols, lookback_days, as_of)
        df = self.prepare(df, as_of, lookback_days)
        syms = list(df.columns)
        ds = build_dataset(df.to_numpy(np.float64), p, syms,
                           [str(d.date()) for d in df.index])
        t0 = time.perf_counter()
        fit = fit_ensemble(ds, p, "hggfno", log=log)
        t_main = time.perf_counter() - t0
        lin = fit_ensemble(ds, p, "linear", log=log)
        rbf = fit_rbf_ablation(fit, ds, log=log)
        n_train = int(fit.split.train.size)
        n_par = fit.n_params()
        meta = {
            "version": NOGP_VERSION, "symbols": syms,
            "requested_symbols": sorted(set(symbols)), "as_of": as_of,
            "lookback_days": int(lookback_days), "params": p.to_dict(),
            "params_hash": p.params_hash(), "model_hash": p.model_hash(),
            "seeds": list(p.seeds()),
            "data_sha256": panel_sha256(df),
            "first_date": str(df.index[0].date()),
            "last_date": str(df.index[-1].date()),
            "split": fit.split.to_dict(),
            "split_dates": _split_dates(ds, fit.split),
            "graph": {"tau": fit.graph.tau, "n_edges": fit.graph.n_edges,
                      "n_mst_edges": fit.graph.n_mst_edges,
                      "n_knn_edges": fit.graph.n_knn_edges,
                      "window": [ds.dates[fit.graph.window_start],
                                 ds.dates[fit.graph.window_end - 1]]},
            "n_params": n_par, "n_train_dates": n_train,
            "n_assets": ds.n_assets,
            "params_per_observation": n_par / (n_train * ds.n_assets),
            "train_seconds_main": t_main,
            "histories": {"main": [h.to_dict() for h in fit.histories],
                          "linear": [h.to_dict() for h in lin.histories],
                          "rbf": [h.to_dict() for h in rbf.histories]},
        }
        self._save(ck, fit, {"linear": lin, "rbf": rbf}, meta, df)
        return {"status": "ok", "checkpoint": str(ck), **meta}

    # -------------------------------------------------------- evaluation --

    def evaluate(self, symbols: Sequence[str], params: Any = None,
                 protocol_path: Path = PROTOCOL_PATH) -> Dict[str, Any]:
        """One-shot out-of-sample evaluation on the frozen training panel.

        The panel saved with the checkpoint is reused (Yahoo re-adjusts
        past closes after every dividend, so a re-download would not be
        the panel the split was drawn from); it is refused if
        ``eval_report.json`` already exists.
        """
        if not ml_available():
            return degraded(ML_MISSING_REASON)
        p = self._params(params)
        ck = self.checkpoint_dir(symbols, p)
        if not (ck / "params.json").exists():
            return degraded(f"no checkpoint: run `{cli_hint(symbols)}` "
                            "first")
        out_path = ck / "eval_report.json"
        if out_path.exists():
            raise NOGPError(f"{out_path} exists: the out-of-sample "
                            "evaluation is run once only")
        meta = json.loads((ck / "params.json").read_text())
        if not protocol_path.exists():
            raise NOGPError(f"{protocol_path} missing: the evaluation needs "
                            "the pre-registered protocol")
        proto = json.loads(protocol_path.read_text())
        if proto.get("params_hash") != meta["params_hash"]:
            raise NOGPError("protocol params_hash differs from the "
                            "checkpoint's")
        pdata = proto.get("data") or {}
        checks = (("as_of", pdata.get("as_of"), meta.get("as_of")),
                  ("lookback_trading_days", pdata.get("lookback_trading_days"),
                   meta.get("lookback_days")),
                  ("symbols_sha256", pdata.get("symbols_sha256"),
                   symbols_sha256(meta.get("requested_symbols", []))))
        for name, want, got in checks:
            if want is not None and want != got:
                raise NOGPError(f"protocol {name} {want} differs from the "
                                f"checkpoint's {got}")
        key = {"data_sha256": meta["data_sha256"],
               "model_hash": meta.get("model_hash", p.model_hash())}
        reg = self.root / EVAL_REGISTRY
        if reg.exists():
            for line in reg.read_text().splitlines():
                rec = json.loads(line)
                if {k: rec.get(k) for k in key} == key:
                    raise NOGPError(
                        "this test block was already evaluated for the "
                        f"same model ({rec['checkpoint']})")
        proto_sha = hashlib.sha256(protocol_path.read_bytes()).hexdigest()
        if reg.exists() and any(json.loads(line).get("protocol_sha256")
                                == proto_sha
                                for line in reg.read_text().splitlines()):
            raise NOGPError("this protocol was already used for an "
                            "evaluation (one evaluation per protocol)")
        df = self.load_panel(ck)
        report = run_evaluation(self, ck, p, df)
        report["protocol_sha256"] = proto_sha
        out_path.write_text(json.dumps(json_safe(report), indent=1))
        with reg.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({**key, "checkpoint": ck.name,
                                 "protocol_sha256": proto_sha}) + "\n")
        return report

    # ---------------------------------------------------------- analysis --

    def analyze(self, symbols: Sequence[str], params: Any = None,
                as_of: Optional[str] = None,
                lookback_days: int = ANALYSIS_LOOKBACK,
                closes: Optional[pd.DataFrame] = None,
                focus: Optional[str] = None) -> Dict[str, Any]:
        """Inference from the checkpoint of (requested symbols, params).

        The checkpoint is looked up before any download; ``closes`` (if
        given) must contain every symbol the checkpoint was trained on.
        """
        if not ml_available():
            return degraded(ML_MISSING_REASON)
        p = self._params(params)
        ck = self.checkpoint_dir(symbols, p)
        if not (ck / "params.json").exists():
            return degraded(
                "no trained checkpoint for these symbols and parameters "
                f"(key {ck.name}): run `{cli_hint(symbols)}`",
                symbols=sorted(set(symbols)))
        if int(lookback_days) < MIN_ANALYSIS_LOOKBACK:
            return degraded(f"lookback_days must be >= "
                            f"{MIN_ANALYSIS_LOOKBACK} (EWMA seed)")
        trained = self.trained_symbols(ck)
        try:
            df = closes if closes is not None else self.load_closes(
                trained, lookback_days, as_of)
            # only the trained columns enter the alignment: an untrained
            # column must not remove dates from the trained panel
            df = df[[c for c in trained if c in df.columns]]
            df = self.prepare(df, as_of, lookback_days)
            missing = [s for s in trained if s not in df.columns]
            if missing:
                return degraded("checkpoint symbols missing from the data: "
                                + ", ".join(missing[:10]))
            out = analyze_checkpoint(self, ck, p, df[trained])
        except (NOGPError, ValueError) as exc:
            logger.debug("[nogp] degraded: %s", exc)
            return degraded(str(exc))
        f = (focus or "").strip().upper()
        out["focus_asset"] = next((a for a in out["assets"]
                                   if a["ticker"] == f), None)
        return out

    @staticmethod
    def trained_symbols(ck: Path) -> List[str]:
        return list(json.loads((ck / "params.json").read_text())["symbols"])


def _index(rows: Any) -> Any:
    """Row indices as a fresh int64 tensor (the split arrays are read-only)."""
    import torch
    return torch.tensor(np.asarray(rows), dtype=torch.long)


def _split_dates(ds: Any, split: Any) -> Dict[str, List[str]]:
    sd = ds.sample_dates()
    return {k: [sd[int(v[0])], sd[int(v[-1])]]
            for k, v in (("train", split.train), ("val", split.val),
                         ("test", split.test))}


# ---------------------------------------------------------------- analysis --

def _eod(models: Sequence[Any], graph: Any, ds: Any, params: NOGPParams,
         rows: np.ndarray, granger_reject: Optional[np.ndarray],
         model_hash: str) -> Tuple[Any, Dict[str, Any]]:
    import torch
    from models.neural_operator_gp.features import eod_reference
    from models.neural_operator_gp.graph import normalized_laplacian_np
    from models.neural_operator_gp.training import predict
    X = torch.tensor(np.array(ds.X[rows]), dtype=torch.float64)
    A = torch.tensor(np.array(graph.adjacency), dtype=torch.float64)
    out = predict(models, X, A, with_graph=True)
    last = -1
    t_last = int(ds.sample_index[rows[last]])
    ref = eod_reference(out["K"][last], out["psi"][last],
                        ds.scale[rows[last]], out["A"][last],
                        ds.y[t_last], ds.tickers, granger_reject,
                        params.band_low, params.band_high,
                        params.params_hash(), model_hash, ds.dates[t_last])
    # history: batched eigh over the dates (analysis only, no gradient)
    lam, U = np.linalg.eigh(normalized_laplacian_np(out["A"]))
    yt = ds.y[ds.sample_index[rows]]                          # (n, N)
    e = np.einsum("ni,nik->nk", yt, U) ** 2
    tot = e.sum(-1)
    low = np.where(lam < params.band_low, e, 0.0).sum(-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        low_share = np.where(tot > 0, low / tot, np.nan)
    hist = {"dates": [ds.dates[int(t)] for t in ds.sample_index[rows]],
            "spectral_gap": lam[:, 1], "low_freq_share": low_share}
    return ref, hist


def analyze_checkpoint(svc: NeuralOperatorGPService, ck: Path,
                       params: NOGPParams, df: pd.DataFrame
                       ) -> Dict[str, Any]:
    from models.neural_operator_gp.features import eod_feature_vector
    from models.neural_operator_gp.preprocessing import build_dataset
    meta = json.loads((ck / "params.json").read_text())
    ds = build_dataset(df.to_numpy(np.float64), params, list(df.columns),
                       [str(d.date()) for d in df.index])
    models, graph = svc.load_models(ck, params)
    n = ds.n_samples
    rows = np.arange(max(0, n - HISTORY_DAYS), n)
    ev_path = ck / "eval_report.json"
    ev = json.loads(ev_path.read_text()) if ev_path.exists() else None
    rej = None
    edges = None
    # a date inside the training panel is in-sample: the weights were
    # early-stopped on later targets and the Granger edges come from the
    # test block, so the directions are withheld
    in_sample = bool(df.index[-1] <= pd.Timestamp(meta["last_date"]))
    if ev is not None and ev.get("directions") and not in_sample:
        rej = np.array(ev["directions"]["reject"], dtype=bool)
        edges = ev["directions"]["edges"]
    model_hash = sha256_hex((ck / "data_sha256").read_text().strip()
                            + meta["params_hash"])
    ref, hist = _eod(models, graph, ds, params, rows, rej, model_hash)
    fv = eod_feature_vector(ref)
    assets = [{"ticker": t, "idio_share": a[0], "mode1_contrib": a[1],
               "centrality": a[2], "granger_out_share": a[3],
               "sigma": float(s)}
              for t, a, s in zip(ref.tickers, ref.asset_values, ref.sigma)]
    return json_safe({
        "status": "ok",
        "meta": {"version": NOGP_VERSION, "checkpoint": ck.name,
                 "params_hash": params.params_hash(),
                 "trained_as_of": meta.get("as_of"),
                 "trained_data_sha256": meta.get("data_sha256"),
                 "n_seeds": len(models), "n_assets": ds.n_assets,
                 "first_date": str(df.index[0].date()),
                 "last_date": str(df.index[-1].date()),
                 "params_per_observation":
                     meta.get("params_per_observation"),
                 "calibration_status": ref.calibration_status,
                 "evaluated": ev is not None, "in_sample": in_sample},
        "tickers": list(ref.tickers),
        "spectrum": {"lambda": ref.lam, "spectral_gap": ref.spectral_gap,
                     "band_shares": {"low": ref.band_shares[0],
                                     "mid": ref.band_shares[1],
                                     "high": ref.band_shares[2]},
                     "history": hist},
        "covariance": {"effective_rank": ref.effective_rank,
                       "effective_rank_ratio":
                           ref.effective_rank / ref.n_assets,
                       "mean_implied_corr": ref.mean_implied_corr},
        "assets": assets,
        "features": fv.to_dict(),
        "directions": {"edges": edges,
                       "label": "granger_predictive_direction",
                       "note": "predictive (Granger) directions on the test "
                               "block; not interventional causality"}
        if edges is not None else None,
        "warnings": ([] if ev is not None else
                     ["no out-of-sample evaluation in this checkpoint: no "
                      "directions"])
        + (["in-sample date: it lies inside the training panel (weights "
            "early-stopped on later data); Granger directions withheld"]
           if in_sample else []),
        "caveats": list(CAVEATS)})


# -------------------------------------------------------------- evaluation --

def run_evaluation(svc: NeuralOperatorGPService, ck: Path,
                   params: NOGPParams, df: pd.DataFrame) -> Dict[str, Any]:
    """Test-block metrics, baselines, HAC tests, directions (one shot)."""
    import torch
    from models.neural_operator_gp.directions import (benjamini_hochberg,
                                                      export_edges,
                                                      granger_latent,
                                                      operator_attribution)
    from models.neural_operator_gp.evaluation import (baseline_correlations,
                                                      compare, model_metrics,
                                                      select_best_baselines)
    from models.neural_operator_gp.preprocessing import build_dataset
    from models.neural_operator_gp.training import (dataset_tensors, predict,
                                                    temporal_split)
    ds = build_dataset(df.to_numpy(np.float64), params, list(df.columns),
                       [str(d.date()) for d in df.index])
    split = temporal_split(int(ds.has_target().sum()), params)
    X, _ = dataset_tensors(ds)

    def block_metrics(models: Sequence[Any], rows: np.ndarray, A: Any
                      ) -> Dict[str, np.ndarray]:
        out = predict(models, X[_index(rows)], A)
        C = out["K"] + np.einsum("ni,ij->nij", out["psi"],
                                 np.eye(ds.n_assets))
        t = ds.sample_index[rows]
        return model_metrics(ds.target[rows], ds.returns[t + 1],
                             ds.scale[rows], C)

    def baseline_metrics(rows: np.ndarray) -> Dict[str, Dict[str, Any]]:
        t = ds.sample_index[rows]
        b = baseline_correlations(ds.y, t, params.baseline_window,
                                  params.max_bytes)
        return {name: model_metrics(ds.target[rows], ds.returns[t + 1],
                                    ds.scale[rows], b[name])
                for name in ("ledoit_wolf", "marchenko_pastur", "identity")}

    main, graph = svc.load_models(ck, params, "main")
    A = torch.tensor(np.array(graph.adjacency), dtype=torch.float64)
    lin, _ = svc.load_models(ck, params, "linear")
    rbf, _ = svc.load_models(ck, params, "rbf")
    # best baseline per metric: validation block only
    best = select_best_baselines(baseline_metrics(split.val))
    te = split.test
    base_te = baseline_metrics(te)
    res = {"model": block_metrics(main, te, A),
           "ablation_rbf": block_metrics(rbf, te, A),
           "ablation_linear": block_metrics(lin, te, A)}
    report: Dict[str, Any] = {
        "version": NOGP_VERSION, "test_dates": _split_dates(ds, split)
        ["test"], "n_test": int(te.size), "best_baseline_on_validation":
        best, "means": {}, "tests": {}}
    for name, mets in {**res, **base_te}.items():
        report["means"][name] = {"loglik": float(np.mean(mets["loglik"])),
                                 "gmv_sq": float(np.mean(mets["gmv_sq"]))}
    for name, mets in res.items():
        report["tests"][f"{name}_vs_best_baseline"] = compare(
            mets, base_te, best, params.hac_lag)
        for b in base_te:
            report["tests"][f"{name}_vs_{b}"] = compare(
                mets, base_te, {"loglik": b, "gmv_sq": b}, params.hac_lag)
    # directions on the test block (seed 0 latent: not identifiable across
    # seeds), market factor = cross-sectional mean of y_t
    p_lag = params.granger_lags
    rows_z = np.arange(te[0] - p_lag + 1, te[-1] + 1)
    z0 = predict(main[:1], X[_index(rows_z)], A)["z"][0]
    t = ds.sample_index[te]
    g = granger_latent(ds.target[te], z0, ds.y[t].mean(1), p_lag,
                       params.hac_lag, params.granger_q, params.max_bytes,
                       ds.tickers, params.granger_boot, params.base_seed)
    att = operator_attribution(main[0], X[_index(te)], A,
                               params.max_bytes)
    report["directions"] = {
        "label": g["label"], "n_tests": g["n_tests"],
        "n_discoveries": g["n_discoveries"], "q": g["q"],
        "n_boot": g["n_boot"], "null_calibration": g["null_calibration"],
        "n_discoveries_asymptotic_chi2": int(benjamini_hochberg(
            g["p_value_asymptotic"][~np.eye(ds.n_assets, dtype=bool)],
            g["q"])["reject"].sum()),
        "reject": g["reject"].astype(int).tolist(),
        "edges": export_edges(g, att, ds.tickers),
        "attribution_label": "operator_attribution"}
    return report


# --------------------------------------------------------------------- CLI --

def _cli(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="services.neural_operator_gp_service")
    ap.add_argument("command", choices=("train", "evaluate", "analyze"))
    ap.add_argument("--symbols-file", type=Path, default=DEFAULT_UNIVERSE)
    ap.add_argument("--symbols", default=None,
                    help="comma-separated symbols (overrides --symbols-file)")
    ap.add_argument("--as-of", default=None,
                    help="last date of the panel (required for train)")
    ap.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK)
    ap.add_argument("--closes-csv", type=Path, default=None,
                    help="offline closes (dates x tickers) instead of Yahoo")
    ap.add_argument("--max-epochs", type=int, default=None)
    ap.add_argument("--protocol", type=Path, default=PROTOCOL_PATH,
                    help="pre-registered protocol checked by evaluate")
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT,
                    help="checkpoint directory (default "
                         "backend/data/neural_operator_gp)")
    args = ap.parse_args(argv)
    if not ml_available():
        print(ML_MISSING_REASON, file=sys.stderr)
        return 2
    if args.command == "train" and args.as_of is None:
        ap.error("train needs --as-of (pre-registered panel end)")
    import torch
    torch.set_num_threads(cli_threads())
    logging.basicConfig(level=logging.INFO)
    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",")
                   if s.strip()]
    else:
        sym_path = args.symbols_file if args.symbols_file.is_absolute() \
            else BACKEND / args.symbols_file
        symbols = read_symbols_file(sym_path)
    svc = NeuralOperatorGPService(root=args.root)
    params = None if args.max_epochs is None else dataclasses.replace(
        svc.params, max_epochs=int(args.max_epochs))
    closes = None
    if args.closes_csv is not None:
        closes = svc.load_closes_csv(args.closes_csv)
        closes = closes[[c for c in closes.columns if c in set(symbols)]]
    if args.command == "train":
        out = svc.train(symbols, args.as_of, params, args.lookback_days,
                        closes, log=logger.info)
    elif args.command == "evaluate":
        out = svc.evaluate(symbols, params, protocol_path=args.protocol)
    else:
        out = svc.analyze(symbols, params, args.as_of, args.lookback_days,
                          closes)
    print(json.dumps(json_safe(out), indent=1, allow_nan=False))
    return 0 if out.get("status", "ok") != "degraded" else 1


if __name__ == "__main__":                          # pragma: no cover
    raise SystemExit(_cli())
