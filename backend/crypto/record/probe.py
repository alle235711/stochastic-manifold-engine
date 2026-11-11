"""
`python -m crypto.record probe-ws`: look at the live websocket for a few seconds, with the SAME URLs and streams the
recorder opens (`runner.build_plan`), and say, stream by stream, what actually arrives.

Why it exists: on 2026-11-11 the recorder subscribed to usdm aggTrade / markPrice / forceOrder and Binance simply never
delivered them (no error, the streams had moved to another URL category), which nothing in the recorder made visible.
This tool makes that visible in 30 s: per stream the number of messages (0 is printed), the first raw message
(truncated), every subscription reply/error, and how each connection ended.

It tests, concurrently and read only (public data):
  * `--mode message` (default of the recorder): connect to `<base>/<route>/stream`, send SUBSCRIBE;
  * `--mode url`: `<base>/<route>/stream?streams=a/b`;   `--mode both` (default here) runs both;
  * `--legacy`: the old single un-routed `<base>/stream?streams=...` (the control that reproduces the bug);
  * `--spot SYM...`: spot streams too (URL subscription, as the recorder does).
Verdict: a mode is OK when every requested channel (except `liq`, which is quiet when nothing is liquidated)
delivered at least one message; exit code 0 if some mode is OK, 3 otherwise.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..adapters.base import ExchangeAdapter, ParseError
from .runner import QUIET_OK_CHANNELS, build_plan


@dataclass
class Unit:
    label: str
    group: str  # message | url | legacy | spot
    market: str
    route: Optional[str]
    subscribe: str  # url | message
    url: str
    streams: List[str]
    sub_msgs: List[str] = field(default_factory=list)


def build_units(
    adapter: ExchangeAdapter,
    *,
    spot: Sequence[str] = (),
    usdm: Sequence[str] = (),
    spot_channels: Sequence[str] = ("trades", "book", "depth"),
    usdm_channels: Sequence[str] = ("trades", "book", "depth", "mark", "liq"),
    depth_levels: int = 10,
    modes: Sequence[str] = ("message", "url"),
    legacy: bool = False,
    max_streams: int = 200,
) -> List[Unit]:
    units: List[Unit] = []

    def add(plan, group: str, subscribe: str) -> None:
        for cid, market, streams, route in plan:
            url = adapter.ws_url(market, streams, route, subscribe)
            subs = adapter.subscribe_messages(streams) if subscribe == "message" else []
            units.append(Unit(f"{cid} [{group}]", group, market, route, subscribe, url, streams, subs))

    if usdm:
        sy, ch = {"usdm": list(usdm)}, {"usdm": list(usdm_channels)}
        for mode in modes:
            add(build_plan(adapter, sy, ch, depth_levels, max_streams, routed_usdm=True), mode, mode)
        if legacy:
            add(build_plan(adapter, sy, ch, depth_levels, max_streams, routed_usdm=False), "legacy", "url")
    if spot:
        sy, ch = {"spot": list(spot)}, {"spot": list(spot_channels)}
        add(build_plan(adapter, sy, ch, depth_levels, max_streams), "spot", "url")
    return units


def _frame(f: Any) -> Optional[str]:
    return None if f is None else f"{getattr(f, 'code', '?')} {getattr(f, 'reason', '')}".strip()


async def run_unit(
    u: Unit, adapter: ExchangeAdapter, connect: Callable[[str], Any], seconds: float, raw_chars: int = 200
) -> Dict[str, Any]:
    streams: Dict[str, Dict[str, Any]] = {s: {"n": 0, "unrecognised": 0, "first": None} for s in u.streams}
    res: Dict[str, Any] = {
        "label": u.label,
        "group": u.group,
        "market": u.market,
        "url": u.url[:160] + ("..." if len(u.url) > 160 else ""),
        "n_streams": len(u.streams),
        "seconds": seconds,
        "streams": streams,
        "control": [],  # SUBSCRIBE acks / errors / error objects, verbatim (truncated)
        "unattributed": 0,  # messages with no known stream (e.g. an unexpected envelope)
        "ended": None,  # how the connection ended inside the window (None = still open at the end)
        "connected": False,
    }
    t0 = time.monotonic()
    ws = None
    try:
        async with connect(u.url) as ws:
            res["connected"] = True
            for i, m in enumerate(u.sub_msgs):
                if i:
                    await asyncio.sleep(0.25)
                await ws.send(m)
            while True:
                left = seconds - (time.monotonic() - t0)
                if left <= 0:
                    break
                try:
                    raw = await asyncio.wait_for(ws.recv(), left)
                except asyncio.TimeoutError:
                    break
                try:
                    p = adapter.parse_ws(u.market, raw, time.time_ns())
                except ParseError as exc:
                    stream, kind = exc.stream, "unknown"
                    p = None
                else:
                    stream, kind = p.stream, p.kind
                if kind in ("ack", "error") or (p is None and not stream):
                    if len(res["control"]) < 10:
                        res["control"].append({"kind": kind if p else "parse_error", "raw": str(raw)[:300]})
                    continue
                st = streams.get(stream)
                if st is None:
                    if stream:
                        st = streams.setdefault(stream, {"n": 0, "unrecognised": 0, "first": None, "unexpected": True})
                    else:
                        res["unattributed"] += 1
                        continue
                st["n"] += 1
                if kind == "unknown":
                    st["unrecognised"] += 1
                if st["first"] is None:
                    st["first"] = (raw if isinstance(raw, str) else raw.decode("utf-8", "replace"))[:raw_chars]
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — the point of a probe is to report what went wrong
        res["ended"] = {
            "after_s": round(time.monotonic() - t0, 2),
            "exc": f"{type(exc).__name__}: {exc}"[:300],
            "close_rcvd": _frame(getattr(exc, "rcvd", None)),
            "close_sent": _frame(getattr(exc, "sent", None)),
        }
    res["channels"] = _channel_totals(u, adapter, streams)
    return res


def _channel_totals(u: Unit, adapter: ExchangeAdapter, streams: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    out: Dict[str, Dict[str, int]] = {}
    for name, st in streams.items():
        ch = adapter.channel_of_stream(u.market, name) or "?"
        c = out.setdefault(ch, {"streams": 0, "streams_with_data": 0, "messages": 0, "unrecognised": 0})
        c["streams"] += 1
        c["streams_with_data"] += 1 if st["n"] else 0
        c["messages"] += st["n"]
        c["unrecognised"] += st["unrecognised"]
    return out


def verdict(units: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Per mode (message | url): OK when every unit of that mode got data on every non-quiet channel."""
    modes: Dict[str, Dict[str, Any]] = {}
    for u in units:
        g = modes.setdefault(u["group"], {"ok": True, "missing": []})
        for ch, c in u["channels"].items():
            if ch in QUIET_OK_CHANNELS:
                continue
            if c["messages"] == 0:
                g["ok"] = False
                g["missing"].append(f"{u['market']}/{ch}")
        if not u["connected"]:
            g["ok"] = False
            g["missing"].append(f"{u['label']}: not connected")
    return modes


def render(report: Dict[str, Any]) -> str:
    L: List[str] = []
    for u in report["units"]:
        L.append(f"== {u['label']}   {u['url']}")
        L.append(f"   {u['n_streams']} streams, {u['seconds']:.0f} s, connected={u['connected']}")
        for name, st in u["streams"].items():
            tail = f"first: {st['first']}" if st["first"] else "0 messaggi"
            flag = "  !! nessun messaggio" if st["n"] == 0 else ""
            L.append(f"   {name:<34} {st['n']:>6} msg  {tail}{flag}")
        for c in u["control"]:
            L.append(f"   control/{c['kind']}: {c['raw']}")
        if u["unattributed"]:
            L.append(f"   {u['unattributed']} messaggi senza stream riconoscibile")
        if u["ended"]:
            e = u["ended"]
            L.append(
                f"   CONNESSIONE CHIUSA dopo {e['after_s']} s: {e['exc']}  (close ricevuto: {e['close_rcvd']}; "
                f"inviato: {e['close_sent']})"
            )
        parts = []
        for ch, c in sorted(u["channels"].items()):
            quiet = " (può essere normale)" if ch in QUIET_OK_CHANNELS and c["messages"] == 0 else ""
            bad = " !!" if c["messages"] == 0 and not quiet else ""
            parts.append(f"{ch} {c['messages']} msg, {c['streams_with_data']}/{c['streams']} stream{bad}{quiet}")
        L.append("   canali: " + " | ".join(parts))
        L.append("")
    L.append("VERDETTO")
    for g, v in report["verdict"].items():
        L.append(f"   {g:<8} {'OK' if v['ok'] else 'NON OK  (mancano: ' + ', '.join(v['missing']) + ')'}")
    L.append(f"   => {report['conclusion']}")
    return "\n".join(L)


async def probe(
    adapter: ExchangeAdapter,
    units: Sequence[Unit],
    connect: Callable[[str], Any],
    seconds: float,
    raw_chars: int = 200,
) -> Dict[str, Any]:
    results = await asyncio.gather(*(run_unit(u, adapter, connect, seconds, raw_chars) for u in units))
    v = verdict([r for r in results if r["group"] != "legacy"])
    ok_modes = [g for g, x in v.items() if x["ok"] and g in ("message", "url")]
    if ok_modes:
        m = ok_modes[0]
        conclusion = (
            "il registratore può partire con i default (--usdm-subscribe message)"
            if m == "message"
            else "avvia il registratore con --usdm-subscribe url (message non consegna tutti i canali)"
        )
    elif any(g in v for g in ("message", "url")):
        conclusion = "nessuna modalità consegna tutti i canali: incolla questo output (vedi 'control' e 'CONNESSIONE')"
    else:
        conclusion = "probe senza modalità usdm: nessun verdetto sul registratore"
    usdm_groups = [g for g in v if g in ("message", "url")]
    ok = (bool(ok_modes) if usdm_groups else True) and (v["spot"]["ok"] if "spot" in v else True)
    return {"units": list(results), "verdict": v, "conclusion": conclusion, "ok": ok}


def to_json(report: Dict[str, Any]) -> str:
    return json.dumps(report, indent=2, default=str)
