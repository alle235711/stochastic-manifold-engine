"""
Alpaca stock market-data stream: protocol and the ONE parser (C2 Phase 1). Market data only, read only.

PROVENANCE (what was and was not checked; docs.alpaca.markets is NOT reachable from the build sandbox):
  * read on the official SDK source (github.com/alpacahq/alpaca-py, master, fetched 2026-11-11):
      - stream base URL  wss://stream.data.alpaca.markets  (alpaca/common/enums.py BaseURL.MARKET_DATA_STREAM),
        stock feeds "v2/iex", "v2/sip", "v2/delayed_sip" (alpaca/data/live/stock.py _FEED_VERSIONS);
      - handshake: server sends [{"T":"success","msg":"connected"}]; client sends
        {"action":"auth","key":...,"secret":...}; server answers [{"T":"success","msg":"authenticated"}] or
        [{"T":"error",...}]; subscribe {"action":"subscribe","trades":[...],"quotes":[...]}
        (alpaca/data/live/websocket.py; the SDK speaks msgpack, the stream also speaks JSON — JSON is used here,
        as the Reader's news archiver does, so no new dependency);
      - message keys (alpaca/data/mappings.py): trade T="t": S, t, p, s, x, i, c, z; quote T="q": S, t, bp, bs, ap,
        as, bx, ax, c, z; cancel/correction/status types exist ("x", "c", "s").
  * NOT verified (from memory of the documentation): the free ("Basic") plan includes the real-time IEX feed with
    a limit of 30 symbols per stream subscription and ONE concurrent connection; error codes 400 invalid syntax,
    401 not authenticated, 402 auth failed, 403 already authenticated, 404 auth timeout, 405 symbol limit exceeded,
    406 connection limit exceeded, 407 slow client, 409 insufficient subscription, 410 invalid subscribe action,
    500 internal error. The recorder refuses more than `max_symbols` (default 30) and treats 401/402/405/409/410
    as fatal (stop and say why), 406 as "another connection uses the key" (long back-off), the rest as reconnect.
  * Timestamps: "t" is RFC 3339 with up to nanosecond precision (parsed exactly to integer ns, no float).

Records written (one dict per NDJSON line; same file layout and receive clock as crypto/record):
  trades : rx (receive ns), exn (exchange ns), s, p, q, x (exchange code), i (trade id), c (conditions), z (tape)
  quotes : rx, exn, s, b, bq, a, aq, bx, ax, c, z
  corr   : rx, exn, s, T, and the raw message (cancel/error "x", correction "c", trading status "s")
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

STREAM_HOST = "stream.data.alpaca.markets"
FEEDS = {"iex": "v2/iex", "sip": "v2/sip", "delayed_sip": "v2/delayed_sip", "test": "v2/test"}
CHANNELS = ("trades", "quotes")  # the only channels this recorder ever subscribes (market data)
FATAL_CODES = {401: "not authenticated", 402: "auth failed (check the key pair)", 405: "symbol limit exceeded",
               409: "insufficient subscription (feed not in your plan)", 410: "invalid subscribe action / feed"}
CONN_LIMIT_CODE = 406


class ParseError(ValueError):
    pass


def stream_url(feed: str, base: Optional[str] = None) -> str:
    if feed not in FEEDS:
        raise ValueError(f"feed must be one of {sorted(FEEDS)}")
    return f"{base or 'wss://' + STREAM_HOST}/{FEEDS[feed]}"


def auth_message(key_id: str, secret: str) -> str:
    """The documented auth frame. The only place the credentials leave the process (to the market-data host)."""
    return json.dumps({"action": "auth", "key": key_id, "secret": secret})


def subscribe_message(symbols: Iterable[str], channels: Iterable[str] = CHANNELS) -> str:
    chans = list(channels)
    bad = [c for c in chans if c not in CHANNELS]
    if bad:
        raise ValueError(f"only market-data channels {CHANNELS} may be subscribed, got {bad}")
    syms = sorted({s.upper() for s in symbols})
    return json.dumps({"action": "subscribe", **{c: syms for c in chans}})


def classify(frame: Any) -> List[Tuple[str, Dict[str, Any]]]:
    """Decoded frame -> [(kind, msg)], kind in connected|authenticated|subscription|error|trade|quote|corr|other."""
    msgs = frame if isinstance(frame, list) else [frame]
    out: List[Tuple[str, Dict[str, Any]]] = []
    for m in msgs:
        if not isinstance(m, dict):
            out.append(("other", {"value": m}))
            continue
        t = m.get("T")
        if t == "t":
            out.append(("trade", m))
        elif t == "q":
            out.append(("quote", m))
        elif t in ("x", "c", "s"):
            out.append(("corr", m))
        elif t == "success" and m.get("msg") == "connected":
            out.append(("connected", m))
        elif t == "success" and m.get("msg") == "authenticated":
            out.append(("authenticated", m))
        elif t == "subscription":
            out.append(("subscription", m))
        elif t == "error":
            out.append(("error", m))
        else:
            out.append(("other", m))
    return out


def rfc3339_ns(s: Any) -> int:
    """'2026-11-11T14:30:00.123456789Z' (or +00:00 / other offset, any fraction length) -> ns since epoch, exact."""
    if not isinstance(s, str) or "T" not in s:
        raise ParseError(f"bad timestamp {s!r}")
    body, off = s, 0
    if body.endswith(("Z", "z")):
        body = body[:-1]
    else:
        for sign in ("+", "-"):
            k = body.rfind(sign)
            if k > body.index("T"):
                hh, _, mm = body[k + 1:].partition(":")
                try:
                    off = (int(hh) * 60 + int(mm or 0)) * 60 * (1 if sign == "+" else -1)
                except ValueError as exc:
                    raise ParseError(f"bad offset in {s!r}") from exc
                body = body[:k]
                break
        else:
            raise ParseError(f"timestamp without zone {s!r}")
    main, _, frac = body.partition(".")
    try:
        d = datetime.strptime(main, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        if frac and not frac.isdigit():
            raise ValueError(frac)
    except ValueError as exc:
        raise ParseError(f"bad timestamp {s!r}") from exc
    sec = int(d.timestamp()) - off
    return sec * 1_000_000_000 + int((frac + "000000000")[:9] or 0)


def _num(m: Dict[str, Any], k: str) -> float:
    v = m.get(k)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ParseError(f"field {k!r} is not a number: {v!r}")
    return float(v)


def to_record(kind: str, m: Dict[str, Any], rx_ns: int) -> Dict[str, Any]:
    """The ONE parser: a classified message -> the record written to disk. Unknown extra fields are ignored."""
    sym = m.get("S")
    if not isinstance(sym, str) or not sym:
        raise ParseError("missing symbol S")
    base = {"rx": int(rx_ns), "exn": rfc3339_ns(m.get("t")), "s": sym}
    if kind == "trade":
        base.update(p=_num(m, "p"), q=_num(m, "s"), x=m.get("x"), i=m.get("i"), c=m.get("c"), z=m.get("z"))
    elif kind == "quote":
        base.update(
            b=_num(m, "bp"), bq=_num(m, "bs"), a=_num(m, "ap"), aq=_num(m, "as"),
            bx=m.get("bx"), ax=m.get("ax"), c=m.get("c"), z=m.get("z"),
        )
    elif kind == "corr":
        base.update(T=m.get("T"), raw=m)
    else:
        raise ParseError(f"not a data message: {kind}")
    return base


def quote_record(rx_ns: int, exn: int, symbol: str, bid: float, bq: float, ask: float, aq: float) -> Dict[str, Any]:
    """Record of the `quotes` schema built directly (synthetic writers)."""
    return {"rx": int(rx_ns), "exn": int(exn), "s": symbol, "b": bid, "bq": bq, "a": ask, "aq": aq,
            "bx": "V", "ax": "V", "c": ["R"], "z": "A"}


def trade_record(rx_ns: int, exn: int, symbol: str, price: float, qty: float, tid: int) -> Dict[str, Any]:
    return {"rx": int(rx_ns), "exn": int(exn), "s": symbol, "p": price, "q": qty, "x": "V", "i": tid,
            "c": ["@"], "z": "A"}
