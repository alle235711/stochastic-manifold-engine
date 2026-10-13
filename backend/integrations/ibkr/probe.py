"""
integrations/ibkr/probe.py — what can this IBKR account deliver through the
API? Read-only connection, clientId "probe" (59), no order API.
================================================================================
    cd backend && ../venv/bin/python -m integrations.ibkr.probe \
        [--ticker AAPL] [--json] [--out PATH] [--wait 4]

Checks, in order, on one contract (default AAPL):
  1. server version and account type: live ("U...") or paper ("DU..."),
     the account id always masked (U****8370);
  2. real-time quotes: reqMarketDataType(1) + reqMktData. Error 10089 / 354
     (also 10090, 10168) means no real-time API subscription -> "delayed";
  3. delayed quotes: reqMarketDataType(3) + reqMktData -> works or not;
  4. historical data: 1 day bars (5 D) and 5 min bars (2 D), TRADES, RTH;
  5. intraday latency = now - end of the last 1-min bar (useRTH=False).
     Only measured inside the US extended session (04:00-20:00 New York on
     an NYSE session day); otherwise latency "unknown".
     latency <= 120 s -> realtime; 600..1500 s -> delayed; else unknown.

The result goes to backend/data/ibkr_capabilities.json (IBKR_CAPABILITIES_
FILE, git-ignored) with a UTC timestamp, read by services/ibkr_capabilities.
Messages 2104 / 2106 / 2158 (and 2107, 2108, 2119, 10167) are informational
and never count as errors. Exit codes: 0 probed, 2 TWS unreachable (the file
is left untouched).
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from integrations.ibkr.client_ids import client_id  # noqa: E402

log = logging.getLogger("ibkr.probe")

SCHEMA = "ibkr_capabilities.v1"
INFO_CODES = frozenset({2104, 2106, 2107, 2108, 2119, 2158, 10167})
NO_REALTIME_CODES = frozenset({354, 10089, 10090, 10168})
REALTIME_MAX_S = 120.0
DELAYED_MIN_S, DELAYED_MAX_S = 600.0, 1500.0
EXT_OPEN, EXT_CLOSE = dtime(4, 0), dtime(20, 0)


def mask_account(account: Optional[str]) -> Optional[str]:
    """U12348370 -> U****8370, DU1234567 -> DU****4567 (letters + last 4)."""
    if not account:
        return None
    a = str(account).strip()
    prefix = ""
    for ch in a:
        if ch.isalpha():
            prefix += ch
        else:
            break
    rest = a[len(prefix):]
    return prefix + "****" + (rest[-4:] if len(rest) > 4 else "")


def account_type(account: Optional[str]) -> str:
    a = (account or "").strip().upper()
    if a.startswith("DU") or a.startswith("DF"):
        return "paper"
    if a.startswith("U") or a.startswith("F"):
        return "live"
    return "unknown"


def classify_latency(latency_s: Optional[float]) -> str:
    if latency_s is None or not math.isfinite(latency_s):
        return "unknown"
    if latency_s <= REALTIME_MAX_S:
        return "realtime"
    if DELAYED_MIN_S <= latency_s <= DELAYED_MAX_S:
        return "delayed"
    return "unknown"


def in_extended_session(now: datetime) -> bool:
    """US equities extended hours: 04:00-20:00 New York, NYSE session days."""
    from agent.nyse import NY, is_session
    ny = now.astimezone(NY)
    return is_session(ny.date()) and EXT_OPEN <= ny.time() < EXT_CLOSE


def _finite(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def _ticker_price(t) -> Optional[float]:
    for field in ("last", "bid", "ask", "close"):
        v = _finite(getattr(t, field, None))
        if v is not None:
            return v
    return None


def _utc(ts) -> datetime:
    if isinstance(ts, datetime):
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None \
            else ts.astimezone(timezone.utc)
    # a date (daily bar): its 00:00 UTC
    return datetime(ts.year, ts.month, ts.day, tzinfo=timezone.utc)


class _Errors:
    """Collects IBKR error events, splitting informational messages."""

    def __init__(self, ib):
        self.ib = ib
        self.items: List[Dict[str, Any]] = []
        self.info: List[int] = []

    def __enter__(self):
        self.ib.errorEvent += self.on_error
        return self

    def __exit__(self, *exc):
        try:
            self.ib.errorEvent -= self.on_error
        except Exception:
            pass

    def on_error(self, _req_id, code, msg, *_rest):
        code = int(code)
        if code in INFO_CODES:
            if code not in self.info:
                self.info.append(code)
            return
        self.items.append({"code": code, "message": str(msg)[:200]})

    def clear(self):
        self.items.clear()

    def codes(self) -> List[int]:
        return [e["code"] for e in self.items]


def _quote(ib, contract, md_type: int, wait: float, errs: _Errors):
    errs.clear()
    ib.reqMarketDataType(md_type)
    t = ib.reqMktData(contract, "", False, False)
    ib.sleep(wait)
    price = _ticker_price(t)
    try:
        ib.cancelMktData(contract)
    except Exception:
        pass
    return price, list(errs.items)


def _history(ib, contract, duration: str, bar: str, use_rth: bool,
             errs: _Errors, what: str = "TRADES"):
    errs.clear()
    try:
        bars = ib.reqHistoricalData(contract, endDateTime="",
                                    durationStr=duration,
                                    barSizeSetting=bar, whatToShow=what,
                                    useRTH=use_rth, formatDate=2)
    except Exception as exc:
        return [], [{"code": None,
                     "message": f"{type(exc).__name__}: {exc}"[:200]}]
    return list(bars or []), list(errs.items)


def run_probe(ib, ticker: str = "AAPL", now: Optional[datetime] = None,
              wait: float = 4.0, contract: Any = None) -> Dict[str, Any]:
    """Probe a connected, read-only IB. Never raises for a failed check:
    each check reports what it saw."""
    from integrations.ibkr.contracts import contract_for
    out: Dict[str, Any] = {"schema": SCHEMA, "ticker": ticker.upper(),
                           "warnings": []}
    try:
        out["server_version"] = int(ib.client.serverVersion())
    except Exception:
        out["server_version"] = None
    try:
        accounts = list(ib.managedAccounts() or [])
    except Exception:
        accounts = []
    first = accounts[0] if accounts else None
    out["account"] = {"type": account_type(first),
                      "masked": mask_account(first),
                      "n_accounts": len(accounts)}
    if contract is None:
        contract = contract_for(ticker)
        try:
            q = ib.qualifyContracts(contract)
            contract = q[0] if q else contract
        except Exception as exc:
            out["warnings"].append(f"qualify: {type(exc).__name__}")
    with _Errors(ib) as errs:
        # 2. real-time quotes
        price, e = _quote(ib, contract, 1, wait, errs)
        blocked = [x for x in e if x["code"] in NO_REALTIME_CODES]
        if blocked:
            rt = {"realtime_permission": False, "error": blocked[0],
                  "mode": "delayed"}
        elif price is not None:
            rt = {"realtime_permission": True, "error": None,
                  "mode": "realtime"}
        else:
            rt = {"realtime_permission": None,
                  "error": e[0] if e else None, "mode": "unknown"}
        # 3. delayed quotes
        dprice, de = _quote(ib, contract, 3, wait, errs)
        rt["delayed_quotes"] = dprice is not None
        if dprice is None and de:
            rt["delayed_error"] = de[0]
        out["quotes"] = rt
        # 4. historical data
        d_bars, d_err = _history(ib, contract, "5 D", "1 day", True, errs)
        m_bars, m_err = _history(ib, contract, "2 D", "5 mins", True, errs)
        out["history"] = {"daily": bool(d_bars), "bars_daily": len(d_bars),
                          "intraday_5m": bool(m_bars),
                          "bars_5m": len(m_bars),
                          "errors": (d_err + m_err)[:4]}
        # 5. intraday latency
        now = now or datetime.now(timezone.utc)
        intraday: Dict[str, Any] = {"last_bar_end_utc": None,
                                    "latency_s": None,
                                    "latency": "unknown", "mode": "unknown"}
        if in_extended_session(now):
            bars, l_err = _history(ib, contract, "3600 S", "1 min", False,
                                   errs)
            if bars:
                end = _utc(bars[-1].date) + timedelta(minutes=1)
                lat = (now - end).total_seconds()
                intraday.update({"last_bar_end_utc": end.isoformat(),
                                 "latency_s": round(lat, 1),
                                 "latency": round(lat, 1),
                                 "mode": classify_latency(lat)})
            elif l_err:
                intraday["error"] = l_err[0]
        else:
            intraday["note"] = "outside the US extended session"
        out["intraday"] = intraday
        out["info_codes"] = sorted(errs.info)
    out["probed_utc"] = (now or datetime.now(timezone.utc)).astimezone(
        timezone.utc).isoformat()
    return out


def write_capabilities(result: Dict[str, Any], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)
    return path


def summary(result: Dict[str, Any]) -> str:
    q, h, i = result["quotes"], result["history"], result["intraday"]
    acct = result["account"]
    return "\n".join([
        f"server version   {result.get('server_version')}",
        f"account          {acct['type']} {acct['masked'] or '-'}",
        f"real-time quotes {q['mode']}"
        + (f" (error {q['error']['code']})" if q.get("error") else ""),
        f"delayed quotes   {'ok' if q.get('delayed_quotes') else 'no'}",
        f"history daily    {'ok' if h['daily'] else 'no'} "
        f"({h['bars_daily']} bars)",
        f"history 5m       {'ok' if h['intraday_5m'] else 'no'} "
        f"({h['bars_5m']} bars)",
        f"intraday latency {i['latency']} s -> {i['mode']}",
    ])


def main(argv: Optional[Sequence[str]] = None,
         connect: Optional[Callable[..., Any]] = None,
         now: Optional[datetime] = None) -> int:
    ap = argparse.ArgumentParser(description="IBKR capability probe "
                                 "(read only, data only)")
    ap.add_argument("--ticker", default="AAPL")
    ap.add_argument("--json", action="store_true", help="print JSON")
    ap.add_argument("--out", default=None,
                    help="capabilities file (default: IBKR_CAPABILITIES_FILE"
                    " or backend/data/ibkr_capabilities.json)")
    ap.add_argument("--wait", type=float, default=4.0,
                    help="seconds to wait for quote ticks")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    from services.ibkr_capabilities import capabilities_path
    if connect is None:
        from integrations.ibkr.connection import connect_ibkr as connect
    out_path = Path(args.out) if args.out else capabilities_path()
    cid = client_id("probe")
    try:
        cm = connect(cid, timeout=10)
        ib = cm.__enter__()
    except Exception as exc:
        err = {"status": "unreachable",
               "error": f"{type(exc).__name__}: {exc}"[:300],
               "client_id": cid}
        print(json.dumps(err) if args.json else
              f"TWS unreachable ({err['error']}): is TWS running with the "
              "API enabled on IBKR_HOST:IBKR_PORT?", file=sys.stderr)
        return 2
    try:
        result = run_probe(ib, args.ticker, now=now, wait=args.wait)
    finally:
        cm.__exit__(None, None, None)
    result["client_id"] = cid
    write_capabilities(result, out_path)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(summary(result))
        print(f"written to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
