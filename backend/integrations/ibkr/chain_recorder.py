"""
chain_recorder.py — Job B: daily option-chain snapshot recorder.

True point-in-time open-interest / put-call / gamma data does not exist
historically for free, so this starts a clean forward-accumulating history
from the day it's first run. Idempotent: re-running the same day is a no-op
per underlying (skips if a row for (underlying, today) already exists).

Usage (manual):
    python3 chain_recorder.py

Usage (scheduled): see README.md — start_scheduler() is defined here but
NEVER imported or called from server.py; it is opt-in only, default OFF via
ibkr_config.json, mirroring backend/automation/auto_screener.py's pattern.

Contract selection is deliberately BOUNDED (not "the whole chain"): nearest
2 standard monthly expiries, strikes within ~20% of spot, capped at 60
contracts/underlying. This keeps each daily run to a few hundred reqMktData
snapshots total across the 15-name universe, well within a few minutes and
clear of any reasonable pacing concern, while still covering the strike
range that holds the vast majority of OI for these liquid names.
"""
from __future__ import annotations

import csv
import json
import logging
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from ib_insync import IB, Option, Stock, Ticker

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:      # run as a script from any directory
    sys.path.insert(0, str(_BACKEND))
from integrations.ibkr.client_ids import client_id  # noqa: E402
from integrations.ibkr.connection import connect_ibkr, with_retry  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ibkr.chain_recorder")

DATA_DIR = Path(__file__).resolve().parent / "data"
SNAPSHOT_CSV = DATA_DIR / "chain_snapshots.csv"
CONFIG_PATH = Path(__file__).resolve().parent / "ibkr_config.json"

CLIENT_ID_NAME = "chain_recorder"    # clientId from integrations/ibkr/client_ids.py (51)

UNIVERSE = [
    "PLTR", "SOFI", "MARA", "RIOT", "SOXL", "TQQQ", "NVDA", "TSLA", "AMD", "COIN",
    "AAPL", "MSFT", "SPY", "QQQ", "IWM",
]

N_EXPIRIES = 2
MONEYNESS_BAND = 0.20  # +/- 20% of spot
MAX_CONTRACTS_PER_UNDERLYING = 60
SNAPSHOT_BATCH_SIZE = 25
SNAPSHOT_WAIT_SECONDS = 3.0
GENERIC_TICKS = "100,101,104,106"  # option volume, OI, hist vol, implied vol

CSV_FIELDS = [
    "underlying", "date", "spot", "n_contracts_used", "n_expiries_used",
    "total_call_oi", "total_put_oi", "put_call_oi_ratio",
    "total_call_volume", "total_put_volume", "put_call_volume_ratio",
    "atm_iv", "atm_expiry", "risk_reversal_25d", "net_gamma_proxy",
    "warnings",
]


@dataclass
class ContractSnap:
    expiry: str
    strike: float
    right: str
    oi: Optional[float]
    volume: Optional[float]
    iv: Optional[float]
    delta: Optional[float]
    gamma: Optional[float]


def _extract(ticker: Ticker) -> ContractSnap:
    """
    Pull OI/volume/IV/greeks off an ib_insync Ticker for an option contract.

    Field names CONFIRMED empirically against a live probe (see README
    "Known limitations" / Step-0 probe notes): ib_insync's Ticker has no
    generic per-contract `.openInterest` — IB's tick types 27/28 (generic
    ticks 101) land in `.callOpenInterest`/`.putOpenInterest` regardless of
    whether you're querying the underlying (aggregate) or a single option
    contract (that contract's own OI) — for a single contract only the tick
    matching its own `right` populates. Same pattern for `.callVolume`/
    `.putVolume`. modelGreeks (generic tick 106) carries IV/delta/gamma.
    Falls back to None on missing/NaN data rather than raising, since some
    contracts in the moneyness band will legitimately have zero OI.
    """
    c = ticker.contract
    greeks = ticker.modelGreeks
    oi = ticker.callOpenInterest if c.right == "C" else ticker.putOpenInterest
    vol = ticker.callVolume if c.right == "C" else ticker.putVolume
    return ContractSnap(
        expiry=c.lastTradeDateOrContractMonth,
        strike=float(c.strike),
        right=c.right,
        oi=float(oi) if oi == oi and oi >= 0 else None,
        volume=float(vol) if vol == vol and vol >= 0 else None,
        iv=(float(greeks.impliedVol)
            if greeks and greeks.impliedVol and greeks.impliedVol == greeks.impliedVol else None),
        delta=float(greeks.delta) if greeks and greeks.delta == greeks.delta else None,
        gamma=float(greeks.gamma) if greeks and greeks.gamma == greeks.gamma else None,
    )


def build_contract_list(ib: IB, symbol: str) -> tuple[List[Option], float, List[str]]:
    """Resolve the bounded contract list for one underlying. Returns
    (contracts, spot_price, warnings)."""
    warnings: List[str] = []
    stock = Stock(symbol, "SMART", "USD")
    ib.qualifyContracts(stock)

    # NOTE: live/delayed quotes (reqTickers) require a market-data
    # subscription this account does not currently have (Error 10089/354,
    # found during the Step-0 probe) -- fall back to the last historical
    # daily close as a spot proxy, which only needs the historical-data
    # permission already confirmed working.
    bars = ib.reqHistoricalData(
        stock, endDateTime="", durationStr="5 D", barSizeSetting="1 day",
        whatToShow="TRADES", useRTH=True, formatDate=1,
    )
    spot = bars[-1].close if bars else float("nan")
    if spot != spot or spot <= 0:
        warnings.append(f"no valid spot price for {symbol}, skipping")
        return [], 0.0, warnings

    chains = ib.reqSecDefOptParams(stock.symbol, "", stock.secType, stock.conId)
    # IB returns one chain entry per (exchange, tradingClass) pair -- e.g.
    # SPY also has a near-empty "2SPY" tradingClass (1 expiry/1 strike) on
    # the same SMART exchange. Must filter on tradingClass == symbol too,
    # or you can silently pick the wrong, near-empty chain (found in probe).
    chain = next(
        (c for c in chains if c.exchange == "SMART" and c.tradingClass == symbol),
        next((c for c in chains if c.exchange == "SMART"), chains[0] if chains else None),
    )
    if chain is None:
        warnings.append(f"no option chain found for {symbol}")
        return [], spot, warnings

    expiries = sorted(e for e in chain.expirations if e >= date.today().strftime("%Y%m%d"))[:N_EXPIRIES]
    lo, hi = spot * (1 - MONEYNESS_BAND), spot * (1 + MONEYNESS_BAND)
    strikes = sorted(s for s in chain.strikes if lo <= s <= hi)

    contracts = []
    for expiry in expiries:
        for strike in strikes:
            for right in ("C", "P"):
                contracts.append(Option(symbol, expiry, strike, right, "SMART"))

    if len(contracts) > MAX_CONTRACTS_PER_UNDERLYING:
        warnings.append(f"{symbol}: {len(contracts)} contracts in moneyness band, "
                        f"capping to {MAX_CONTRACTS_PER_UNDERLYING}")
        # keep contracts closest to spot first
        contracts.sort(key=lambda o: abs(o.strike - spot))
        contracts = contracts[:MAX_CONTRACTS_PER_UNDERLYING]

    qualified = ib.qualifyContracts(*contracts)
    n_dropped = len(contracts) - len(qualified)
    if n_dropped:
        warnings.append(f"{symbol}: {n_dropped} contracts failed to qualify")

    logger.info("[%s] spot=%.2f expiries=%s contracts=%d", symbol, spot, expiries, len(qualified))
    return qualified, spot, warnings


def snapshot_contracts(ib: IB, contracts: List[Option]) -> List[ContractSnap]:
    """
    Batched reqMktData with pacing-safe pauses between batches.

    NOTE: snapshot=True is INCOMPATIBLE with genericTickList in this
    account/API version (Error 321: "snapshot subscription not applicable
    to generic ticks", found during the Step-0 probe) -- must use streaming
    mode (snapshot=False) and explicitly cancelMktData() after reading each
    batch, both to free the line and to avoid the "one-shot" semantics we
    actually want being silently violated.
    """
    snaps: List[ContractSnap] = []
    for i in range(0, len(contracts), SNAPSHOT_BATCH_SIZE):
        batch = contracts[i:i + SNAPSHOT_BATCH_SIZE]
        tickers = [ib.reqMktData(c, GENERIC_TICKS, snapshot=False) for c in batch]
        ib.sleep(SNAPSHOT_WAIT_SECONDS)
        for t in tickers:
            snaps.append(_extract(t))
            ib.cancelMktData(t.contract)
        if i + SNAPSHOT_BATCH_SIZE < len(contracts):
            time.sleep(1.0)
    return snaps


def aggregate(symbol: str, spot: float, snaps: List[ContractSnap], warnings: List[str]) -> Dict[str, Any]:
    total_call_oi = sum(s.oi or 0 for s in snaps if s.right == "C")
    total_put_oi = sum(s.oi or 0 for s in snaps if s.right == "P")
    total_call_vol = sum(s.volume or 0 for s in snaps if s.right == "C")
    total_put_vol = sum(s.volume or 0 for s in snaps if s.right == "P")

    pc_oi_ratio = (total_put_oi / total_call_oi) if total_call_oi > 0 else None
    pc_vol_ratio = (total_put_vol / total_call_vol) if total_call_vol > 0 else None

    nearest_expiry = min((s.expiry for s in snaps), default=None)
    near_snaps = [s for s in snaps if s.expiry == nearest_expiry]

    atm_iv = None
    if near_snaps:
        atm_strike = min({s.strike for s in near_snaps}, key=lambda k: abs(k - spot))
        atm_ivs = [s.iv for s in near_snaps if s.strike == atm_strike and s.iv is not None]
        if atm_ivs:
            atm_iv = sum(atm_ivs) / len(atm_ivs)
        else:
            warnings.append(f"{symbol}: no IV available at ATM strike {atm_strike}")

    rr_25d = None
    deltas = [(s, s.delta) for s in near_snaps if s.delta is not None]
    calls = [(s, d) for s, d in deltas if s.right == "C" and d > 0]
    puts = [(s, d) for s, d in deltas if s.right == "P" and d < 0]
    if calls and puts:
        call25 = min(calls, key=lambda sd: abs(sd[1] - 0.25))[0]
        put25 = min(puts, key=lambda sd: abs(sd[1] - (-0.25)))[0]
        if call25.iv is not None and put25.iv is not None:
            rr_25d = call25.iv - put25.iv
        else:
            warnings.append(f"{symbol}: 25-delta contracts found but missing IV")
    else:
        warnings.append(f"{symbol}: no usable delta data for 25-delta skew")

    # Net-gamma proxy: simplified "dealer gamma" convention (calls minus puts,
    # NOT a measured dealer-positioning fact -- true positioning isn't
    # observable from public OI). See README.
    net_gamma_proxy = sum(
        (s.gamma or 0) * (s.oi or 0) for s in snaps if s.right == "C"
    ) - sum(
        (s.gamma or 0) * (s.oi or 0) for s in snaps if s.right == "P"
    )
    net_gamma_proxy *= (spot ** 2) * 100 * 0.01

    return {
        "underlying": symbol,
        "date": date.today().isoformat(),
        "spot": round(spot, 4),
        "n_contracts_used": len(snaps),
        "n_expiries_used": len({s.expiry for s in snaps}),
        "total_call_oi": total_call_oi,
        "total_put_oi": total_put_oi,
        "put_call_oi_ratio": round(pc_oi_ratio, 4) if pc_oi_ratio is not None else "",
        "total_call_volume": total_call_vol,
        "total_put_volume": total_put_vol,
        "put_call_volume_ratio": round(pc_vol_ratio, 4) if pc_vol_ratio is not None else "",
        "atm_iv": round(atm_iv, 4) if atm_iv is not None else "",
        "atm_expiry": nearest_expiry or "",
        "risk_reversal_25d": round(rr_25d, 4) if rr_25d is not None else "",
        "net_gamma_proxy": round(net_gamma_proxy, 2),
        "warnings": "; ".join(warnings),
    }


def _already_recorded_today(symbol: str) -> bool:
    if not SNAPSHOT_CSV.exists():
        return False
    today = date.today().isoformat()
    with open(SNAPSHOT_CSV, newline="") as f:
        for row in csv.DictReader(f):
            if row["underlying"] == symbol and row["date"] == today:
                return True
    return False


def _append_row(row: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    write_header = not SNAPSHOT_CSV.exists()
    with open(SNAPSHOT_CSV, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)


def run_once() -> List[Dict[str, Any]]:
    rows = []
    with connect_ibkr(client_id(CLIENT_ID_NAME)) as ib:
        for symbol in UNIVERSE:
            if _already_recorded_today(symbol):
                logger.info("[%s] already recorded today, skipping", symbol)
                continue
            try:
                contracts, spot, warnings = with_retry(build_contract_list, ib, symbol)
                if not contracts:
                    logger.warning("[%s] no contracts resolved: %s", symbol, warnings)
                    continue
                snaps = snapshot_contracts(ib, contracts)
                row = aggregate(symbol, spot, snaps, warnings)
                _append_row(row)
                rows.append(row)
                logger.info("[%s] recorded: %s", symbol, row)
            except Exception as exc:
                logger.error("[%s] FAILED: %s", symbol, exc)
            time.sleep(1.0)
    return rows


# ── default-off scheduler, mirroring automation/auto_screener.py's pattern ──
_scheduler = None


def _load_config() -> dict:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text())
    return {"enabled": False, "schedule_hour": 22, "schedule_minute": 30}


def start_scheduler() -> None:
    """
    Opt-in only — no-ops unless ibkr_config.json has enabled=true. NEVER
    imported or called from server.py; call manually or wire up yourself
    per README.md.
    """
    global _scheduler
    config = _load_config()
    if not config.get("enabled", False):
        logger.info("[chain_recorder] disabled via ibkr_config.json — scheduler not started")
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        logger.warning("[chain_recorder] APScheduler not installed — scheduler disabled")
        return
    if _scheduler is not None:
        return
    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        run_once, CronTrigger(hour=config.get("schedule_hour", 22), minute=config.get("schedule_minute", 30)),
        id="ibkr_chain_snapshot", replace_existing=True,
    )
    _scheduler.start()
    logger.info("[chain_recorder] scheduler started")


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


if __name__ == "__main__":
    results = run_once()
    print(f"\nRecorded {len(results)} new rows.", file=sys.stderr)
    for r in results:
        print(r, file=sys.stderr)
