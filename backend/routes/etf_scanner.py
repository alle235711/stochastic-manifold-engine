"""
routes.etf_scanner — read-only views of the multi-venue ETF scanner (simulated signals, no orders).
================================================================================
Thin HTTP layer over etf_scanner.query (SQLite mode=ro on ETF_SCANNER_DB).
Every JSON response — errors included — carries the fixed `disclaimer` and no
NaN. Parameters are validated here so that a 422 carries the disclaimer too.

    GET /api/etf-scanner/status                              counts, defaults, active universe, state of the two stages
    GET /api/etf-scanner/signals    ?limit&ticker&venue&sector   active PRE_CLOSE_TRIGGERED signals (levels)
    GET /api/etf-scanner/candidates ?limit&venue&sector      Stage-1 candidates of the latest run per venue
    GET /api/etf-scanner/outcomes   ?state&limit&ticker&venue&sector   TP_FILLED / SL_HIT / EXPIRED / CENSORED + summary
    GET /api/etf-scanner/monthly    ?format=json|csv&tickers&complete_only
    GET /api/etf-scanner/universe   ?venue&sector            active catalogue after the leveraged filter and ISIN de-dup

`signals`, `candidates` and `outcomes` also take the sizing parameters `capital` (> 0, default 700, EUR),
`commission_per_order` (>= 0, default 0, per order, charged twice), `spread_bps` (>= 0, default 10, round trip) and
`affordable_only` (default false): every row gains the fields of etf_scanner.sizing.SIZING_FIELDS (additive: nothing
is renamed or removed) and the response a `sizing` block (parameters + counts before the filter). The FX rate comes
from the cache layer (etf_scanner.fx): an API request never waits on Yahoo when a rate is cached.

Nothing here writes: the scanner itself runs as `python -m etf_scanner.runner`.
"""

from __future__ import annotations

import asyncio
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response

from etf_scanner import fx as FXM
from etf_scanner import params as PRM
from etf_scanner import query as q
from etf_scanner import sizing as SZ
from etf_scanner import sizing_service as SS
from etf_scanner import venues as V
from routes._common import normalize_symbol

router = APIRouter(prefix="/etf-scanner", tags=["etf-scanner"])


def _err(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content=q.envelope(detail=detail))


def _limit(raw: Optional[str], default: int = 200) -> int:
    n = default if raw in (None, "") else int(raw)          # ValueError -> 422
    if not 1 <= n <= q.MAX_LIMIT:
        raise ValueError(f"limit must lie in [1, {q.MAX_LIMIT}]")
    return n


def _ticker(raw: Optional[str]) -> Optional[str]:
    if raw is None or not raw.strip():
        return None
    return normalize_symbol(raw)                              # HTTPException 422


def _venue(raw: Optional[str]) -> Optional[str]:
    if raw is None or not raw.strip():
        return None
    v = raw.strip().upper()
    if v not in V.VENUES:
        raise ValueError(f"venue must be among {list(V.VENUES)}")
    return v


def _sector(raw: Optional[str]) -> Optional[str]:
    if raw is None or not raw.strip():
        return None
    s = raw.strip().lower()
    if not s.replace("_", "").isalnum() or len(s) > 40:
        raise ValueError("sector must be a short lower-case word")
    return s


def _tickers(raw: Optional[str]) -> Optional[List[str]]:
    if raw is None or not raw.strip():
        return None
    out = [normalize_symbol(t) for t in raw.split(",") if t.strip()]
    if len(out) > 200:
        raise ValueError("at most 200 tickers")
    return out or None


# ── sizing (additive fields) ──────────────────────────────────────────────
_FX: Optional[FXM.FxRates] = None                           # process-wide caches; tests replace them
_RESOLVER: Optional[FXM.CurrencyResolver] = None


def _deps():
    global _FX, _RESOLVER
    if _FX is None:
        _FX = FXM.FxRates()
    if _RESOLVER is None:
        _RESOLVER = FXM.CurrencyResolver(max_fetch=3)
    return _FX, _RESOLVER


def _float(raw: Optional[str], name: str, default: float) -> float:
    if raw is None or str(raw).strip() == "":
        return default
    try:
        v = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be a finite number")
    return v


def _bool(raw: Optional[str], name: str) -> bool:
    if raw is None or str(raw).strip() == "":
        return False
    t = str(raw).strip().lower()
    if t in ("1", "true", "yes", "on"):
        return True
    if t in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be true or false")


def _sizing(capital, commission_per_order, spread_bps, affordable_only):
    """((service, affordable_only), None) or (None, 422 response)."""
    try:
        params = SZ.SizingParams(capital=_float(capital, "capital", PRM.CAPITAL),
                                 commission_per_order=_float(commission_per_order, "commission_per_order",
                                                             PRM.COMMISSION_PER_ORDER),
                                 spread_bps=_float(spread_bps, "spread_bps", PRM.SPREAD_BPS))
        only = _bool(affordable_only, "affordable_only")
    except ValueError as exc:
        return None, _err(422, str(exc))
    fx, resolver = _deps()
    return (SS.SizingService(params, fx=fx, resolver=resolver, allow_fx_fetch=False), only), None


def _size_rows(svc: SS.SizingService, only: bool, rows: list):
    """(rows with sizing fields [filtered], sizing block). The counts are taken before the filter."""
    sized = svc.enrich(rows)
    block = {**svc.describe(), "affordable_only": only, "summary": SS.SizingService.summarize(sized)}
    if only:
        sized = [r for r in sized if r["is_affordable"] is True]
    return sized, block


@router.get("/status")
async def etf_status():
    return q.envelope(**await asyncio.to_thread(q.status))


def _filters(limit, ticker, venue, sector):
    """(limit, ticker, venue, sector) or a 422 response."""
    try:
        return (_limit(limit), _ticker(ticker), _venue(venue), _sector(sector)), None
    except ValueError as exc:
        msg = str(exc)
        return None, _err(422, msg if ("limit" in msg and "integer" not in msg and "invalid literal" not in msg)
                          or "venue" in msg or "sector" in msg else "limit must be an integer")
    except HTTPException as exc:
        return None, _err(422, str(exc.detail))


@router.get("/signals")
async def etf_signals(limit: Optional[str] = None, ticker: Optional[str] = None, venue: Optional[str] = None,
                      sector: Optional[str] = None, capital: Optional[str] = None,
                      commission_per_order: Optional[str] = None, spread_bps: Optional[str] = None,
                      affordable_only: Optional[str] = None):
    f, err = _filters(limit, ticker, venue, sector)
    if err is not None:
        return err
    sz, err = _sizing(capital, commission_per_order, spread_bps, affordable_only)
    if err is not None:
        return err
    n, tk, vn, sc = f
    out = await asyncio.to_thread(q.active_signals, n, tk, None, vn, sc)
    out["signals"], block = await asyncio.to_thread(_size_rows, sz[0], sz[1], out["signals"])
    out["n"], out["sizing"] = len(out["signals"]), block
    return q.envelope(**out)


@router.get("/candidates")
async def etf_candidates(limit: Optional[str] = None, venue: Optional[str] = None, sector: Optional[str] = None,
                         capital: Optional[str] = None, commission_per_order: Optional[str] = None,
                         spread_bps: Optional[str] = None, affordable_only: Optional[str] = None):
    f, err = _filters(limit, None, venue, sector)
    if err is not None:
        return err
    sz, err = _sizing(capital, commission_per_order, spread_bps, affordable_only)
    if err is not None:
        return err
    n, _, vn, sc = f
    out = await asyncio.to_thread(q.candidates, vn, sc, n)
    for r in out["candidates"]:                                 # rows stored before the live bar have no such columns
        r["live_bar_status"] = r.get("live_bar_status") or "disabled"
        r["live_volume_missing"] = bool(r.get("live_volume_missing"))
    out["candidates"], block = await asyncio.to_thread(_size_rows, sz[0], sz[1], out["candidates"])
    out["n"], out["sizing"] = len(out["candidates"]), block
    return q.envelope(**out)


@router.get("/outcomes")
async def etf_outcomes(state: Optional[str] = None, limit: Optional[str] = None, ticker: Optional[str] = None,
                       venue: Optional[str] = None, sector: Optional[str] = None, capital: Optional[str] = None,
                       commission_per_order: Optional[str] = None, spread_bps: Optional[str] = None,
                       affordable_only: Optional[str] = None):
    states = None
    if state not in (None, ""):
        states = [s.strip() for s in state.split(",") if s.strip()]
        bad = [s for s in states if s not in q.OUTCOME_STATES]
        if bad:
            return _err(422, f"state must be among {list(q.OUTCOME_STATES)}")
    f, err = _filters(limit, ticker, venue, sector)
    if err is not None:
        return err
    sz, err = _sizing(capital, commission_per_order, spread_bps, affordable_only)
    if err is not None:
        return err
    n, tk, vn, sc = f
    out = await asyncio.to_thread(q.outcomes, states, n, tk, None, vn, sc)
    out["outcomes"], block = await asyncio.to_thread(_size_rows, sz[0], sz[1], out["outcomes"])
    out["n"], out["sizing"] = len(out["outcomes"]), block
    return q.envelope(**out)


@router.get("/monthly")
async def etf_monthly(format: str = "json", tickers: Optional[str] = None, complete_only: bool = False):
    if format not in ("json", "csv"):
        return _err(422, "format must be json or csv")
    try:
        tks = _tickers(tickers)
    except ValueError as exc:
        return _err(422, str(exc))
    except HTTPException as exc:
        return _err(422, str(exc.detail))
    if format == "csv":
        text, info = await asyncio.to_thread(q.monthly, tks, complete_only, "csv")
        if text is None:
            return _err(404, f"no monthly history: database {info['state']}")
        return Response(content=text, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="etf_monthly_history.csv"'})
    return q.envelope(**await asyncio.to_thread(q.monthly, tks, complete_only, "json"))


@router.get("/universe")
async def etf_universe(venue: Optional[str] = None, sector: Optional[str] = None):
    try:
        vn, sc = _venue(venue), _sector(sector)
    except ValueError as exc:
        return _err(422, str(exc))
    try:
        return q.envelope(**await asyncio.to_thread(q.universe, vn, sc))
    except ValueError as exc:                                  # invalid catalogue
        return _err(500, f"catalogue: {exc}")
