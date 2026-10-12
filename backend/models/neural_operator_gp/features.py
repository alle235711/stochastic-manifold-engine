r"""
features.py — nogp.v1 vector, EOD reference, intraday snapshot (§3.11).
================================================================================
Opt-in adapter for the portfolio pipeline and Fast-Pulse. It is **not wired**
into the Elfo v2 cycle (frozen epoch, protocol v3): wiring requires protocol
v4 and a new epoch. Pure numpy (no torch).

**EOD reference** (frozen at the close of $t$): $\bar K_t$, $\bar\psi_t$,
$\hat\sigma_t$, $\Sigma^{raw}_t=S(\bar K_t+\bar D_t)S$ and its Cholesky
factor; the spectrum $\lambda(t)$ and eigenvectors $U(t)$ of the Laplacian
of the ensemble-mean adjacency $\bar A(t)$; the gap $\lambda_2(t)$; the
band energy shares of $y_{\cdot,t}$; the effective rank
$\exp\big(-\sum_k p_k\ln p_k\big)$, $p_k=\mu_k/\sum\mu$, of the implied
correlation $R=\mathrm{diag}(C)^{-1/2}C\,\mathrm{diag}(C)^{-1/2}$
($C=\bar K+\bar D$); the mean off-diagonal implied correlation; per asset
the idiosyncratic share $\psi_i/(K_{ii}+\psi_i)$, the contribution to the
first mode $u_{1,i}^2$ (leading eigenvector of $R$), the degree
centrality $d_i/\sum_jd_j$ of $\bar A(t)$ and the share of the Granger
out-edges.

**Intraday snapshot** at the closed bar $k$ (approved model, NOTES §2.2):

.. math:: r_{t,k}=\ln(C_{\text{bar }k}/C_{t-1}),\qquad
          \operatorname{Var}(r_{t,k})=D_k^{1/2}\Sigma^{raw}_tD_k^{1/2},\qquad
          D_k=\mathrm{diag}\big(\hat\omega_i+(1-\hat\omega_i)V^{intra}_k\big),

so $d^2_k=r_{t,k}^\top(D_k^{1/2}\Sigma^{raw}_tD_k^{1/2})^{-1}r_{t,k}
\sim\chi^2_N$ under the model; at $k=K$, $D_K=I$ and $d^2$ is the daily
Mahalanobis distance. $V^{intra}_k$ is the cumulative intraday profile
with the overnight excluded (``models.pulse.profile`` with the bars
anchored at the session open), $\hat\omega_i$ the per-asset overnight
share of the close-to-close variance; both are estimated on past
calibration sessions only. Reported: the $\chi^2_N$ p-value and the
low-frequency share of $S^{-1}r_{t,k}$ in the frozen graph basis. For
$k<K$ the correlation of the partial return is assumed equal to the
close-to-close one (caveat).

**Schema nogp.v1** (dimensionless only: never prices, levels, dates or
tickers). Formats: ``to_array`` (NaN + mask), ``to_features`` (``Feature``
contract, None iff the status is not ``ok``, tag ``nogp_risk_context`` — a
non-directional family that by construction cannot support an ADD under
rule P2), ``to_llm_payload`` (anonymous ids ``A[0-9]{3}`` checked with
``fullmatch``, chunks of 20) and ``content_hash``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import (Any, Dict, Iterable, List, Mapping, Optional, Sequence,
                    Tuple, Union)

import numpy as np
from scipy.stats import chi2

from models.allocation.features import (NOT_IDENTIFIABLE, NOT_SIGNIFICANT,
                                        OK, UNAVAILABLE, Feature)

from .graph import normalized_laplacian_np
from .types import (CALIBRATION_STATUS, NOGP_VERSION, NOGPInputError,
                    NOGPNumericalError, NOGPParamError, canonical_json,
                    json_safe, read_only, sha256_hex)

NOGP_SCHEMA_VERSION = NOGP_VERSION
NOGP_FAMILY = "risk_context"
NOGP_FEATURE_TAG = "nogp_risk_context"
NOGP_GLOBAL_SCHEMA: Tuple[str, ...] = (
    "nogp_spectral_gap", "nogp_low_freq_share", "nogp_effective_rank_ratio",
    "nogp_mean_implied_corr", "nogp_intraday_mahalanobis_p",
    "nogp_intraday_low_freq_share")
NOGP_ASSET_SCHEMA: Tuple[str, ...] = (
    "nogp_idio_share_i", "nogp_mode1_contrib_i", "nogp_centrality_i",
    "nogp_granger_out_share_i")
NOGP_UNITS: Dict[str, str] = {
    "nogp_spectral_gap": "eigenvalue", "nogp_low_freq_share": "fraction",
    "nogp_effective_rank_ratio": "fraction",
    "nogp_mean_implied_corr": "correlation",
    "nogp_intraday_mahalanobis_p": "p_value",
    "nogp_intraday_low_freq_share": "fraction",
    "nogp_idio_share_i": "fraction", "nogp_mode1_contrib_i": "fraction",
    "nogp_centrality_i": "fraction", "nogp_granger_out_share_i": "fraction"}
NOGP_DECIMALS: Dict[str, int] = {
    "nogp_spectral_gap": 4, "nogp_low_freq_share": 3,
    "nogp_effective_rank_ratio": 3, "nogp_mean_implied_corr": 3,
    "nogp_intraday_mahalanobis_p": 4, "nogp_intraday_low_freq_share": 3,
    "nogp_idio_share_i": 3, "nogp_mode1_contrib_i": 4,
    "nogp_centrality_i": 4, "nogp_granger_out_share_i": 3}
ANON_ID_RE = re.compile(r"A[0-9]{3}")        # used with fullmatch (ASCII)
_INTRADAY = ("nogp_intraday_mahalanobis_p", "nogp_intraday_low_freq_share")


def _opt(x: Any) -> Optional[float]:
    if x is None:
        return None
    v = float(x)
    return v if math.isfinite(v) else None


# --------------------------------------------------------------- spectra --

def band_shares_np(lam: np.ndarray, U: np.ndarray, x: np.ndarray,
                   low: float = 2.0 / 3.0, high: float = 4.0 / 3.0
                   ) -> np.ndarray:
    """Energy shares of x in [0,low), [low,high), [high,2] (numpy)."""
    e = (np.asarray(x) @ np.asarray(U)) ** 2
    lo = lam < low
    hi = lam >= high
    mid = ~(lo | hi)
    tot = e.sum()
    if not tot > 0:
        return np.full(3, np.nan)
    return np.array([e[lo].sum(), e[mid].sum(), e[hi].sum()]) / tot


def implied_correlation(C: np.ndarray) -> np.ndarray:
    d = np.sqrt(np.diagonal(C))
    R = C / np.outer(d, d)
    return 0.5 * (R + R.T)


def effective_rank(R: np.ndarray) -> float:
    r"""$\exp(-\sum p_k\ln p_k)$ of the normalised eigenvalues of $R$."""
    mu = np.clip(np.linalg.eigvalsh(R), 0.0, None)
    p = mu / mu.sum()
    nz = p[p > 0]
    return float(np.exp(-(nz * np.log(nz)).sum()))


# ------------------------------------------------------------- reference --

@dataclass(frozen=True, slots=True)
class NOGPEODReference:
    """Frozen end-of-day reference read by the intraday snapshot."""

    tickers: Tuple[str, ...]
    K: np.ndarray
    psi: np.ndarray
    sigma: np.ndarray
    Sigma_raw: np.ndarray
    chol_raw: np.ndarray
    lam: np.ndarray
    U: np.ndarray
    spectral_gap: float
    band_shares: np.ndarray
    effective_rank: float
    mean_implied_corr: float
    asset_values: np.ndarray            # (N, 4) in NOGP_ASSET_SCHEMA order
    band_low: float
    band_high: float
    params_hash: str
    model_hash: str
    calibration_status: str = CALIBRATION_STATUS
    granger_status: str = UNAVAILABLE
    as_of: str = ""                     # the close the reference is frozen at

    def __post_init__(self) -> None:
        for n in ("K", "psi", "sigma", "Sigma_raw", "chol_raw", "lam", "U",
                  "band_shares", "asset_values"):
            object.__setattr__(self, n, read_only(getattr(self, n)))

    @property
    def n_assets(self) -> int:
        return len(self.tickers)

    def reference_hash(self) -> str:
        body = {"tickers": list(self.tickers), "Sigma_raw": self.Sigma_raw,
                "lam": self.lam, "U": self.U,
                "asset_values": json_safe(self.asset_values),
                "params_hash": self.params_hash,
                "model_hash": self.model_hash}
        return sha256_hex(canonical_json(json_safe(body)))


def eod_reference(K: np.ndarray, psi: np.ndarray, sigma: np.ndarray,
                  A_mean: np.ndarray, y_t: np.ndarray,
                  tickers: Sequence[str],
                  granger_reject: Optional[np.ndarray] = None,
                  band_low: float = 2.0 / 3.0, band_high: float = 4.0 / 3.0,
                  params_hash: str = "", model_hash: str = "",
                  as_of: str = "") -> NOGPEODReference:
    r"""Build the frozen reference of date $t$ from the ensemble outputs."""
    K = np.asarray(K, dtype=np.float64)
    psi = np.asarray(psi, dtype=np.float64)
    s = np.asarray(sigma, dtype=np.float64)
    N = K.shape[0]
    if K.shape != (N, N) or psi.shape != (N,) or s.shape != (N,):
        raise NOGPInputError("K, psi, sigma shapes do not match")
    C = K + np.diag(psi)
    C = 0.5 * (C + C.T)
    Sig = C * np.outer(s, s)
    try:
        chol = np.linalg.cholesky(Sig)
    except np.linalg.LinAlgError as exc:
        raise NOGPNumericalError("Sigma_raw not positive definite") from exc
    L = normalized_laplacian_np(np.asarray(A_mean, dtype=np.float64))
    lam, U = np.linalg.eigh(L)
    bands = band_shares_np(lam, U, np.asarray(y_t, dtype=np.float64),
                           band_low, band_high)
    R = implied_correlation(C)
    er = effective_rank(R)
    off = ~np.eye(N, dtype=bool)
    mu, V = np.linalg.eigh(R)
    mode1 = V[:, -1] ** 2
    deg = np.asarray(A_mean).sum(1)
    cent = deg / deg.sum()
    idio = psi / (np.diagonal(K) + psi)
    if granger_reject is None:                  # no evaluation report
        gout, g_status = np.full(N, np.nan), UNAVAILABLE
    else:
        rej = np.asarray(granger_reject, dtype=bool)   # [target, source]
        tot = rej.sum()
        if tot > 0:
            gout, g_status = rej.sum(0) / tot, OK
        else:                                   # no BH discovery: 0/0
            gout, g_status = np.full(N, np.nan), NOT_SIGNIFICANT
    assets = np.column_stack([idio, mode1, cent, gout])
    return NOGPEODReference(
        tickers=tuple(str(t) for t in tickers), K=K, psi=psi, sigma=s,
        Sigma_raw=Sig, chol_raw=chol, lam=lam, U=U,
        spectral_gap=float(lam[1]), band_shares=bands,
        effective_rank=er, mean_implied_corr=float(R[off].mean()),
        asset_values=assets, band_low=float(band_low),
        band_high=float(band_high), params_hash=params_hash,
        model_hash=model_hash, granger_status=g_status, as_of=str(as_of))


# ---------------------------------------------------------- feature vector --

@dataclass(frozen=True, slots=True)
class NOGPFeatureVector:
    """Ordered global values (+ statuses) and the per-asset matrix."""

    values: Tuple[Optional[float], ...]
    statuses: Tuple[str, ...]
    asset_values: np.ndarray
    channels: Tuple[str, ...]
    params_hash: str
    reference_hash: str
    schema_version: str = NOGP_SCHEMA_VERSION
    granger_status: str = UNAVAILABLE

    def __post_init__(self) -> None:
        if len(self.values) != len(NOGP_GLOBAL_SCHEMA) or \
                len(self.statuses) != len(NOGP_GLOBAL_SCHEMA):
            raise NOGPParamError("values / statuses do not match the schema")
        for v, st in zip(self.values, self.statuses):
            if (v is None) == (st == OK):
                raise NOGPParamError("None needs a status and a value needs "
                                     "status 'ok'")
            if v is not None and not math.isfinite(v):
                raise NOGPParamError("non-finite value; use None")
        av = np.asarray(self.asset_values, dtype=np.float64)
        if av.shape != (len(self.channels), len(NOGP_ASSET_SCHEMA)):
            raise NOGPParamError("asset_values must be (N, 4)")
        object.__setattr__(self, "asset_values", read_only(av))

    def get(self, name: str) -> Optional[float]:
        return self.values[NOGP_GLOBAL_SCHEMA.index(name)]

    def status(self, name: str) -> str:
        return self.statuses[NOGP_GLOBAL_SCHEMA.index(name)]

    def to_array(self) -> Tuple[np.ndarray, np.ndarray]:
        arr = np.array([np.nan if v is None else v for v in self.values])
        return arr, np.isfinite(arr)

    def asset_matrix(self, tickers: Optional[Sequence[str]] = None
                     ) -> np.ndarray:
        if tickers is None:
            return np.array(self.asset_values)
        pos = {c: i for i, c in enumerate(self.channels)}
        missing = [t for t in tickers if t not in pos]
        if missing:
            raise NOGPParamError(f"unknown channel(s): {missing}")
        return np.array(self.asset_values[[pos[t] for t in tickers]])

    def to_features(self) -> List[Feature]:
        return [Feature(name=n, value=v, unit=NOGP_UNITS[n], status=s,
                        tag=NOGP_FEATURE_TAG)
                for n, v, s in zip(NOGP_GLOBAL_SCHEMA, self.values,
                                   self.statuses)]

    def asset_features(self, channel: str) -> List[Feature]:
        row = self.asset_matrix([channel])[0]
        out = []
        for name, v in zip(NOGP_ASSET_SCHEMA, row):
            val = _opt(v)
            st = OK if val is not None else (
                self.granger_status if name == "nogp_granger_out_share_i"
                else NOT_IDENTIFIABLE)
            out.append(Feature(name=name, value=val, unit=NOGP_UNITS[name],
                               status=st, tag=NOGP_FEATURE_TAG))
        return out

    def to_llm_payload(self, id_by_ticker: Mapping[str, str],
                       asset_ids: Optional[Iterable[str]] = None
                       ) -> Dict[str, Any]:
        """Anonymous, rounded payload: no tickers, dates or prices."""
        ids = _validate_ids(id_by_ticker, self.channels)
        by_id = {ids[c]: i for i, c in enumerate(self.channels)}
        wanted = sorted(by_id) if asset_ids is None else list(asset_ids)
        unknown = [a for a in wanted if a not in by_id]
        if unknown:
            raise NOGPParamError(f"unknown anonymous id(s): {unknown}")
        glob = {n: _round(n, v) for n, v in zip(NOGP_GLOBAL_SCHEMA,
                                                self.values)}
        assets = []
        for aid in wanted:
            row = self.asset_values[by_id[aid]]
            item: Dict[str, Any] = {"id": aid}
            for n, v in zip(NOGP_ASSET_SCHEMA, row):
                item[n] = _round(n, _opt(v))
            assets.append(item)
        return {"schema": self.schema_version, "family": NOGP_FAMILY,
                "global": glob, "assets": assets}

    def llm_payload_chunks(self, id_by_ticker: Mapping[str, str],
                           size: int = 20) -> List[Dict[str, Any]]:
        ids = sorted(_validate_ids(id_by_ticker, self.channels).values())
        return [self.to_llm_payload(id_by_ticker, ids[a:a + size])
                for a in range(0, len(ids), size)]

    def to_dict(self) -> Dict[str, Any]:
        return json_safe({
            "schema": self.schema_version, "family": NOGP_FAMILY,
            "global": dict(zip(NOGP_GLOBAL_SCHEMA, self.values)),
            "statuses": dict(zip(NOGP_GLOBAL_SCHEMA, self.statuses)),
            "units": {n: NOGP_UNITS[n] for n in NOGP_GLOBAL_SCHEMA},
            "asset_schema": list(NOGP_ASSET_SCHEMA),
            "granger_status": self.granger_status,
            "assets": {c: dict(zip(NOGP_ASSET_SCHEMA, row))
                       for c, row in zip(self.channels, self.asset_values)},
            "content_hash": self.content_hash()})

    def content_hash(self) -> str:
        body = {"schema": self.schema_version, "values": list(self.values),
                "statuses": list(self.statuses),
                "assets": json_safe(self.asset_values),
                "channels": list(self.channels),
                "granger_status": self.granger_status,
                "params_hash": self.params_hash,
                "reference_hash": self.reference_hash}
        return sha256_hex(canonical_json(body))


def _round(name: str, v: Optional[float]) -> Union[float, None]:
    return None if v is None else round(float(v), NOGP_DECIMALS[name])


def _validate_ids(id_by_ticker: Mapping[str, str],
                  channels: Sequence[str]) -> Dict[str, str]:
    out = {}
    for c in channels:
        if c not in id_by_ticker:
            raise NOGPParamError(f"no anonymous id for channel {c!r}")
        aid = str(id_by_ticker[c])
        if not ANON_ID_RE.fullmatch(aid):
            raise NOGPParamError(f"id {aid!r} is not anonymous (A[0-9]{{3}})")
        out[c] = aid
    if len(set(out.values())) != len(out):
        raise NOGPParamError("anonymous ids must be unique")
    return out


def _vector(ref: NOGPEODReference, intraday: Optional[Tuple[float, float]]
            ) -> NOGPFeatureVector:
    vals = {"nogp_spectral_gap": _opt(ref.spectral_gap),
            "nogp_low_freq_share": _opt(ref.band_shares[0]),
            "nogp_effective_rank_ratio": _opt(ref.effective_rank
                                              / ref.n_assets),
            "nogp_mean_implied_corr": _opt(ref.mean_implied_corr),
            "nogp_intraday_mahalanobis_p": None,
            "nogp_intraday_low_freq_share": None}
    st = {k: OK if v is not None else NOT_IDENTIFIABLE
          for k, v in vals.items()}
    for k in _INTRADAY:
        st[k] = UNAVAILABLE
    if intraday is not None:
        for k, v in zip(_INTRADAY, intraday):
            vals[k] = _opt(v)
            st[k] = OK if vals[k] is not None else NOT_IDENTIFIABLE
    return NOGPFeatureVector(
        values=tuple(vals[n] for n in NOGP_GLOBAL_SCHEMA),
        statuses=tuple(st[n] for n in NOGP_GLOBAL_SCHEMA),
        asset_values=ref.asset_values, channels=ref.tickers,
        params_hash=ref.params_hash, reference_hash=ref.reference_hash(),
        granger_status=ref.granger_status)


def eod_feature_vector(ref: NOGPEODReference) -> NOGPFeatureVector:
    """The EOD vector: intraday fields unavailable until a snapshot."""
    return _vector(ref, None)


# -------------------------------------------------------------- intraday --

def intraday_profile(bar_closes: np.ndarray, session_open: np.ndarray,
                     sigma1: np.ndarray, winsor_q: float = 0.995
                     ) -> np.ndarray:
    r"""$V^{intra}_k$: cumulative intraday profile, overnight excluded.

    Bars anchored at the session open, $r_1=\ln(P_1/O)$,
    $r_k=\ln(P_k/P_{k-1})$, through ``models.pulse.profile``. $V_K=1$ by
    construction; the last entry is set to exactly 1.0 so that the
    rounding of the cumulative sum cannot break $D_K=I$.
    """
    from models.pulse.profile import (bar_returns, cumulative_profile,
                                      estimate_profile)
    r = bar_returns(bar_closes, session_open)
    V = np.array(cumulative_profile(estimate_profile(r, sigma1, winsor_q)))
    V[-1] = 1.0
    return V


def overnight_share(prev_close: np.ndarray, session_open: np.ndarray,
                    bar_closes: np.ndarray, sigma1: np.ndarray,
                    winsor_q: float = 0.995) -> np.ndarray:
    r"""Per-asset $\hat\omega_i$: overnight share of close-to-close variance.

    With $x=r/\hat\sigma_1$ for the overnight gap $\ln(O_d/C_{d-1})$
    (component 0) and the open-anchored bars (components $1..K$), over the
    complete (session, asset) rows,

    .. math:: \hat\omega_i=\frac{\sum_d\tilde x^2_{d,i,0}}
              {\sum_{c=0}^{K}\sum_d\tilde x^2_{d,i,c}},

    where $\tilde x^2_{\cdot,i,c}$ is $x^2$ winsorised at the q-quantile of
    **its own** (asset, component) sample. Under a Gaussian model every
    component is a scaled $\chi^2_1$, so winsorising each at its own
    quantile shrinks every expectation by the same factor
    $\kappa(q)=E[\min(\chi^2_1,c_q)]$, which cancels in the ratio; a
    single pooled cap would instead truncate the larger-variance
    components more and bias $\hat\omega_i$ downward for assets with a
    large overnight share.
    """
    from models.pulse.profile import bar_returns
    s = np.asarray(sigma1, dtype=float)
    ov = np.log(np.asarray(session_open, dtype=float)
                / np.asarray(prev_close, dtype=float))
    bars = bar_returns(bar_closes, session_open)
    x = np.concatenate([ov[..., None], bars], axis=-1) / s[..., None]
    x2 = x ** 2                                         # (D, N, K + 1)
    ok = np.all(np.isfinite(x2), axis=-1) & (s > 0)
    if not ok.any():
        raise NOGPInputError("no complete (session, asset) row")
    masked = np.where(ok[..., None], x2, np.nan)
    with np.errstate(all="ignore"):
        cap = np.nanquantile(masked, winsor_q, axis=0)   # (N, K + 1)
    x2 = np.where(ok[..., None], np.minimum(x2, cap[None]), 0.0)
    num = x2[..., 0].sum(0)
    den = x2.sum(axis=(0, 2))
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den > 0, num / den, np.nan)


def _session_day(x: Any) -> Any:
    """Calendar day of a date, a timestamp or an ISO string (any type)."""
    import pandas as pd
    return pd.Timestamp(x).normalize()


def check_calibration_window(session_dates: Sequence[Any],
                             snapshot_date: Any) -> None:
    """Calibration sessions must be on days strictly before the snapshot.

    Both sides are reduced to calendar days, so a bar timestamp such as
    ``2026-10-08 10:33`` excludes the whole 2026-10-08 session.
    """
    day = _session_day(snapshot_date)
    if any(_session_day(d) >= day for d in session_dates):
        raise NOGPInputError("calibration sessions must precede the "
                             "snapshot date (anti look-ahead)")


@dataclass(frozen=True, slots=True)
class NOGPIntradaySnapshot:
    """Mahalanobis test of the partial return at a closed bar."""

    bar: int
    d2: float
    p_value: float
    low_freq_share: float
    D: np.ndarray
    feature_vector: NOGPFeatureVector

    def __post_init__(self) -> None:
        object.__setattr__(self, "D", read_only(self.D))


def intraday_snapshot(ref: NOGPEODReference, bar_close: np.ndarray,
                      prev_close: np.ndarray, V_k: float,
                      omega: np.ndarray, bar: int = -1,
                      snapshot_time: Any = None) -> NOGPIntradaySnapshot:
    r"""$d^2_k$, its $\chi^2_N$ p-value and the low-frequency share.

    With ``snapshot_time`` the reference must be frozen at a close of an
    earlier day (``ref.as_of`` < the snapshot's calendar day).
    """
    if snapshot_time is not None:
        if not ref.as_of:
            raise NOGPInputError("the reference has no as_of date")
        if _session_day(ref.as_of) >= _session_day(snapshot_time):
            raise NOGPInputError("the EOD reference must be frozen before "
                                 "the snapshot's session")
    c = np.asarray(bar_close, dtype=np.float64)
    c0 = np.asarray(prev_close, dtype=np.float64)
    w = np.asarray(omega, dtype=np.float64)
    if not (0.0 < V_k <= 1.0):
        raise NOGPInputError("V_k must lie in (0, 1]")
    if np.any(~np.isfinite(w)) or np.any((w < 0) | (w > 1)):
        raise NOGPInputError("omega must lie in [0, 1]")
    r = np.log(c / c0)
    if not np.all(np.isfinite(r)):
        raise NOGPInputError("non-finite partial returns")
    # D = w + (1 - w) V_k, written so that V_k = 1 gives D = 1 exactly
    D = 1.0 - (1.0 - float(V_k)) * (1.0 - w)
    u = r / np.sqrt(D)
    from scipy.linalg import solve_triangular
    v = solve_triangular(ref.chol_raw, u, lower=True)
    d2 = float(v @ v)
    p = float(chi2.sf(d2, ref.n_assets))
    lf = band_shares_np(ref.lam, ref.U, r / ref.sigma, ref.band_low,
                        ref.band_high)[0]
    fv = _vector(ref, (p, float(lf)))
    return NOGPIntradaySnapshot(bar=int(bar), d2=d2, p_value=p,
                                low_freq_share=float(lf), D=D,
                                feature_vector=fv)
