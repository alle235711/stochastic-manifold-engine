#!/usr/bin/env python3
"""
scripts/smoke_rooms.py — smoke test of the app rooms against a RUNNING backend.
==============================================================================
Standard library only. Read-only: it calls, one by one, the endpoints that the
frontend calls (frontend/src/lib/api.js, rooms of config/navigation.js) and
writes a report with, per endpoint: HTTP status, time, `status`/`degraded`/
`not_implemented` markers in the payload, NaN/Infinity (invalid JSON), main
keys and size.

Excluded on purpose (never called):
  * every mutation: /execute, /paper/*, /agent/halt, /agent/review-queue/*/action,
    /sniper/activate, /sniper/deactivate, /journal (POST/PATCH/DELETE), /alerts
    (POST/PUT/PATCH/DELETE), /user/*;
  * LLM / SSE streams (/quant-agent/stream, /advisor, /elfo-ask): the advisor
    stream writes journal/entries.json;
  * /api/convergence, because the GET has a side effect: when an extreme is
    detected it appends an entry to journal/entries.json (alerts/alert_engine.py,
    check_auto_thresholds). Opt in with --with-journal-writes;
  * GET /api/spectral/*, /predict/* ... are pure computations: included.
  POSTs included only because they are pure computations: /sandbox/backtest,
  /sandbox/regimes (read the route: Yahoo download + math, no I/O on disk).
  With --with-gemini: POST /quant-agent/systemic-analysis (include_backtest=false;
  not logged to the journal) and GET /quant-agent/status.

Classes: OK · DEGRADED (reason) · ERRORE · LENTO (> 30 s, otherwise OK) ·
SOLO-LOCALE (network / missing data: Yahoo, TWS, Ollama, Gemini, torch...).

Usage (backend already running):
    cd backend && ../venv/bin/python scripts/smoke_rooms.py
    ../venv/bin/python scripts/smoke_rooms.py --ticker AAPL --timeout 240 --with-gemini
    ../venv/bin/python scripts/smoke_rooms.py --only wavelet,mssa --heavy

Report: backend/data/smoke_report_<date>.md (git-ignored).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

OK, DEGRADED, ERRORE, LENTO, SOLO_LOCALE = "OK", "DEGRADED", "ERRORE", "LENTO", "SOLO-LOCALE"
SLOW_SECONDS = 30.0
ORDER = [OK, DEGRADED, LENTO, SOLO_LOCALE, ERRORE]

# Error text that means "this environment cannot reach / does not have X".
LOCAL_ONLY_PATTERNS = [
    r"yfinance", r"yahoo", r"too many requests", r"rate limit", r"no data found", r"possibly delisted",
    r"no price data", r"empty (dataframe|data|series)", r"no (market )?data", r"insufficient data",
    r"max retries", r"connection(error| refused| reset| aborted)", r"name or service not known",
    r"temporary failure in name resolution", r"failed to resolve", r"getaddrinfo", r"httpsconnectionpool",
    r"proxyerror", r"ssl", r"\btimed? ?out\b", r"unreachable", r"\b(403|429|502|503|504)\b",
    r"ib_insync", r"ibkr", r"\btws\b", r"ollama", r"local[_ ]llm", r"gemini", r"api[_ ]key",
    r"not configured", r"torch", r"gpytorch", r"checkpoint", r"mongo", r"motor",
    r"could not download", r"download(ing)? (failed|error)", r"fetch(ing)? (failed|error)",
    r"not enough (rows|history|data)", r"too few", r"market data", r"no ohlcv", r"no data for",
    r"no price history", r"storici insufficienti", r"dati insufficienti", r"fetch failed", r"could not fetch",
    r"peer fetch", r"valid history",
]
_LOCAL_RE = re.compile("|".join(LOCAL_ONLY_PATTERNS), re.I)

SIDE_EFFECT_EXCLUDED = [
    "/execute", "/paper/*", "/agent/halt", "/agent/review-queue/*/action", "/sniper/activate",
    "/sniper/deactivate", "/journal (write)", "/alerts (write)", "/user/*", "/quant-agent/{stream,advisor,elfo-ask,analyze}",
]


# ───────────────────────────── pure classification ─────────────────────────────
class _Flags:
    def __init__(self) -> None:
        self.nonfinite = False


def parse_json_strict(text: str) -> Tuple[Any, bool]:
    """(payload, has_nonfinite). Python's json accepts NaN/Infinity; strict JSON
    (and the browser's JSON.parse) does not: such a payload is a BUG, flagged."""
    flags = _Flags()

    def _hook(_c: str) -> float:
        flags.nonfinite = True
        return float("nan")

    return json.loads(text, parse_constant=_hook), flags.nonfinite


def scan_markers(payload: Any, max_depth: int = 6) -> Dict[str, Any]:
    """Collects `status` (top level and under `result`), every truthy `degraded`
    (with path and reason) and every `not_implemented` marker."""
    out: Dict[str, Any] = {"status": None, "degraded": [], "not_implemented": [], "fallback": []}
    if isinstance(payload, dict):
        for src in (payload, payload.get("result") if isinstance(payload.get("result"), dict) else {}):
            if out["status"] is None and isinstance(src.get("status"), str):
                out["status"] = src["status"]

    def walk(node: Any, path: str, depth: int) -> None:
        if depth > max_depth:
            return
        if isinstance(node, dict):
            # Silent fallbacks: HTTP 200 but the data are not the real ones.
            if isinstance(node.get("candles"), list) and not node["candles"]:
                out["fallback"].append((path or "(root)", "nessuna candela (serie di prezzi vuota)"))
            if node.get("valid") is False and isinstance(node.get("error"), str):
                out["fallback"].append((path or "(root)", node["error"]))
            for k, v in node.items():
                p = f"{path}.{k}" if path else k
                if k in ("data_source", "live_source") and isinstance(v, str) \
                        and re.search(r"synthetic|static[-_ ]?fallback", v, re.I):
                    out["fallback"].append((p, f"{k}={v}: dati di ripiego, non di mercato"))
                elif k == "status" and isinstance(v, str) and re.match(r"(skipped|no_data|insufficient)", v, re.I):
                    out["fallback"].append((p, f"status={v}" + (f": {node.get('reason')}" if node.get("reason") else "")))
                if k == "degraded" and v:
                    warns = node.get("warnings")
                    reason = node.get("reason") or node.get("degraded_reason") or node.get("message") \
                        or node.get("detail") or node.get("error") \
                        or (" / ".join(map(str, warns[:2])) if isinstance(warns, list) and warns else None) \
                        or (v if isinstance(v, str) else None)
                    out["degraded"].append((p, _short(reason)))
                elif k == "not_implemented" and v:
                    out["not_implemented"].append(p)
                elif isinstance(v, str) and v == "not_implemented":
                    out["not_implemented"].append(p)
                elif k == "status" and isinstance(v, str) and v.lower() in ("degraded", "not_implemented"):
                    reason = node.get("reason") or node.get("message") or node.get("detail")
                    tag = "degraded" if v.lower() != "not_implemented" else "not_implemented"
                    out[tag].append((p, _short(reason or v)) if tag == "degraded" else p)
                walk(v, p, depth + 1)
        elif isinstance(node, list):
            for i, v in enumerate(node[:50]):
                walk(v, f"{path}[{i}]", depth + 1)

    walk(payload, "", 0)
    return out


def _short(x: Any, n: int = 160) -> Optional[str]:
    if x is None:
        return None
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def looks_local_only(text: Optional[str]) -> bool:
    return bool(text and _LOCAL_RE.search(text))


def classify(http: Optional[int], elapsed: float, body: Optional[str], error: Optional[str] = None,
             timed_out: bool = False, slow_after: float = SLOW_SECONDS) -> Dict[str, Any]:
    """Pure function: raw response -> {cls, reason, markers, keys, size, ...}.

    `error` is a client-side failure (network, timeout) with `http is None`."""
    size = len(body.encode("utf-8")) if body else 0
    res: Dict[str, Any] = {"http": http, "elapsed": elapsed, "size": size, "keys": [], "status": None,
                           "degraded": [], "not_implemented": [], "nonfinite": False, "cls": OK, "reason": ""}
    if timed_out:
        res.update(cls=ERRORE, reason=f"timeout dopo {elapsed:.0f} s")
        return res
    if http is None:
        res.update(cls=SOLO_LOCALE if looks_local_only(error) else ERRORE, reason=_short(error) or "errore di rete")
        return res

    payload: Any = None
    if body:
        try:
            payload, nonfinite = parse_json_strict(body)
            res["nonfinite"] = nonfinite
        except ValueError:
            if 200 <= http < 300:
                res.update(cls=ERRORE, reason="risposta non è JSON")
                return res

    if isinstance(payload, dict):
        res["keys"] = list(payload.keys())[:8]
        if isinstance(payload.get("result"), dict):
            res["keys"] += [f"result.{k}" for k in list(payload["result"].keys())[:6]]
    elif isinstance(payload, list):
        res["keys"] = [f"[{len(payload)} elementi]"]

    if res["nonfinite"]:
        res.update(cls=ERRORE, reason="JSON non valido: NaN/Infinity nel payload")
        return res

    if not 200 <= http < 300:
        detail = payload.get("detail") if isinstance(payload, dict) else None
        text = _short(detail if isinstance(detail, str) else (json.dumps(detail, default=str) if detail else body), 220) or ""
        local = looks_local_only(text) or (http in (502, 503, 504) and not text)
        res.update(cls=SOLO_LOCALE if local else ERRORE, reason=f"HTTP {http}: {text}")
        return res

    m = scan_markers(payload)
    res.update(status=m["status"], degraded=m["degraded"], not_implemented=m["not_implemented"])
    if m["fallback"] and not (m["degraded"] or m["not_implemented"]):
        text = "; ".join(sorted({r for _, r in m["fallback"]}))[:200]
        res.update(cls=SOLO_LOCALE, reason="dati di ripiego: " + text)
        return res
    if m["degraded"] or m["not_implemented"]:
        reasons = [r for _, r in m["degraded"] if r]
        text = "; ".join(reasons) or (("not_implemented: " + ", ".join(m["not_implemented"][:3]))
                                      if m["not_implemented"] else "degraded senza motivo nel payload")
        # A degraded payload whose reason is a missing network/data/dependency is a local-only matter.
        if reasons and all(looks_local_only(r) for r in reasons):
            res.update(cls=SOLO_LOCALE, reason="degraded: " + _short(text, 200))
        else:
            res.update(cls=DEGRADED, reason=_short(text, 200) or "degraded")
        return res
    if isinstance(m["status"], str) and m["status"].lower() in ("error", "failed", "fail"):
        res.update(cls=ERRORE, reason=f"status={m['status']}")
        return res
    if elapsed > slow_after:
        res.update(cls=LENTO, reason=f"{elapsed:.0f} s > {slow_after:.0f} s")
    return res


# ───────────────────────────── endpoint catalogue ─────────────────────────────
def build_catalogue(ticker: str, today: Optional[date] = None, with_gemini: bool = False,
                    with_journal_writes: bool = False) -> List[Dict[str, Any]]:
    """Endpoints as the frontend calls them (defaults of lib/api.js). `room` = id in NAV_ITEMS."""
    t = ticker
    d = today or date.today()
    start, end = (d - timedelta(days=730)).isoformat(), d.isoformat()
    bt_start = (d - timedelta(days=500)).isoformat()
    E: List[Dict[str, Any]] = []

    def add(room: str, path: str, params: Optional[dict] = None, method: str = "GET", body: Optional[dict] = None,
            heavy: bool = False, tag: str = "") -> None:
        E.append(dict(room=room, path=path, params=params or {}, method=method, body=body, heavy=heavy, tag=tag))

    add("(app)", "/api/health")
    add("swda", "/api/market/ohlc", {"ticker": t, "period": "2y"})
    add("matrix", "/api/market/support-matrix", {"ticker": t, "period": "2y"})
    add("sde", "/api/forecast/ensemble-sde", {"ticker": t, "period": "2y", "rolling_window": 60, "n_particles": 300,
                                              "n_paths": 2000, "forecast_horizon": 20, "var_alpha": 0.05,
                                              "include_support": "true"})
    add("backtest", "/api/backtest/progress")
    add("backtest", "/api/backtest", {"ticker": t, "model": "ensemble_sde", "start": bt_start, "end": end,
                                      "horizon": 5}, heavy=True)
    add("backtest", "/api/backtest/summary", {"ticker": t, "model": "ensemble_sde", "years": 2, "horizon": 5},
        heavy=True)
    if with_journal_writes:
        add("convergence", "/api/convergence", {"ticker": t, "days": 90, "horizon": "medium"},
            tag="può scrivere in journal/entries.json")
    add("predict-unified", "/api/predict/unified", {"ticker": t, "horizon": "medium", "gamma": 2.0, "days": 90,
                                                    "sentiment_index": 0})
    add("predict-fp", "/api/predict/fokker-planck", {"ticker": t, "horizon": "medium", "days": 90,
                                                     "sentiment_index": 0})
    add("predict-hjb", "/api/predict/hjb", {"ticker": t, "horizon": "medium", "gamma": 2.0, "days": 90,
                                            "sentiment_index": 0})
    add("predict-heat", "/api/predict/heat-kernel", {"ticker": t, "horizon": "medium", "days": 90})
    add("predict-holo", "/api/predict/holomorphic", {"ticker": t, "horizon": "medium", "days": 90, "window": 21})
    add("screener", "/api/screener/full", {"lookback_days": 252, "top_k": 5})
    add("screener", "/api/screener/tier-c", {"ticker": t, "lookback_days": 252})
    add("sandbox", "/api/sandbox/backtest", method="POST", heavy=True, tag="POST di puro calcolo",
        body={"ticker": t, "start_date": start, "end_date": end, "initial_capital": 1000, "base_gamma": 2.0,
              "bid_ask_bps": 5.0, "n_regimes": 2, "train_window": 252, "refit_every": 10,
              "wasserstein_window": 63, "risk_free_rate": 0.04})
    add("sandbox", "/api/sandbox/regimes", method="POST", tag="POST di puro calcolo",
        body={"ticker": t, "lookback_days": 504, "n_states": 2})
    add("pde", "/api/pde/surface", {"ticker": t, "horizon": "medium", "days": 90, "n_days": 21, "sentiment_index": 0})
    add("regime", "/api/regime/detect", {"ticker": t})
    add("clique", "/api/tda/clique", {"ticker": t, "days": 90, "horizon": "medium", "n_peers": 10})
    add("sheaf", "/api/sheaf/cohomology", {"ticker": t, "days": 30, "horizon": "medium"})
    add("scheme", "/api/algebra/scheme", {"ticker": t, "days": 120, "horizon": "medium"})
    add("hodge", "/api/hodge/decompose", {"ticker": t, "days": 60, "horizon": "medium", "n_assets": 8})
    add("spectrum", "/api/spectral/quantum-graph", {"ticker": t, "days": 180, "horizon": "medium", "n_assets": 30})
    add("metric-graph", "/api/spectral/metric-graph", {"ticker": t}, heavy=True)
    add("wavelet", "/api/wavelet/cwt", {"ticker": t})
    add("rough-vol", "/api/rough-volatility/analysis", {"ticker": t})
    add("quantum-dynamics", "/api/quantum-dynamics/evolve", {"ticker": t}, heavy=True)
    add("mssa", "/api/mssa/analysis", {"ticker": t, "include_reconstruction": "true"}, heavy=True)
    add("neural-operators", "/api/neural-operator-gp/analysis", {"ticker": t})
    add("(ticker)", "/api/ticker/validate", {"ticker": t})
    add("(ticker)", "/api/ticker/search", {"q": t[:2] or "A"})
    add("journal", "/api/journal/entries", {})
    add("journal", "/api/journal/advisor-stats")
    add("alerts", "/api/alerts/config")
    add("agent-monitor", "/api/agent/meta")
    add("agent-monitor", "/api/agent/v2/overview")
    add("agent-monitor", "/api/agent/v2/universe")
    add("agent-monitor", "/api/agent/v2/nav")
    add("agent-monitor", "/api/agent/review-queue")
    add("agent-monitor", "/api/agent/pulse")
    add("agent-monitor", "/api/agent/exits")
    add("agent-monitor", "/api/agent/assets/%s/explain" % urllib.parse.quote(t), {"book": "B"})
    add("sniper", "/api/sniper/status")
    add("sniper", "/api/sniper/signals", {"ticker": t, "limit": 100})
    add("sniper", "/api/sniper/stats", {"ticker": t})
    add("sniper", "/api/sniper/bars", {"ticker": t, "interval": "5m"})
    add("etf-scanner", "/api/etf-scanner/status")
    add("etf-scanner", "/api/etf-scanner/signals", {"limit": 200})
    add("etf-scanner", "/api/etf-scanner/candidates", {"limit": 200})
    add("etf-scanner", "/api/etf-scanner/outcomes", {"limit": 200})
    add("etf-scanner", "/api/etf-scanner/monthly", {"format": "json"})
    add("etf-scanner", "/api/etf-scanner/universe")
    add("advisor", "/api/quant-agent/status")
    if with_gemini:
        add("advisor", "/api/quant-agent/systemic-analysis", method="POST", tag="Gemini (consuma quota)",
            body={"ticker": t, "query": "Sintesi sistemica descrittiva del ticker.", "horizon": "medium",
                  "days": 90, "lookback_days": 252, "include_backtest": False})
    return E


# ───────────────────────────── HTTP and report ─────────────────────────────
def call(base: str, ep: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    url = base.rstrip("/") + ep["path"]
    if ep["params"]:
        url += "?" + urllib.parse.urlencode(ep["params"])
    data = json.dumps(ep["body"]).encode() if ep["body"] is not None else None
    req = urllib.request.Request(url, data=data, method=ep["method"],
                                 headers={"Accept": "application/json", "Content-Type": "application/json"})
    t0 = time.monotonic()
    http: Optional[int] = None
    body: Optional[str] = None
    err: Optional[str] = None
    timed_out = False
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            http, body = r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        http = e.code
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            body = None
    except TimeoutError:
        timed_out = True
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError) or "timed out" in str(e.reason):
            timed_out = True
        else:
            err = f"{type(e.reason).__name__}: {e.reason}"
    except OSError as e:
        timed_out = "timed out" in str(e)
        err = None if timed_out else f"{type(e).__name__}: {e}"
    elapsed = time.monotonic() - t0
    out = classify(http, elapsed, body, error=err, timed_out=timed_out)
    out["_connection_refused"] = bool(err and ("refused" in err.lower() or "Errno 111" in err))
    return out


def summary_lines(rows: List[Dict[str, Any]]) -> List[str]:
    c = Counter(r["cls"] for r in rows)
    parts = [f"{k}: {c.get(k, 0)}" for k in ORDER]
    return [f"Endpoint provati: {len(rows)} — " + " · ".join(parts)]


def render_report(rows: List[Dict[str, Any]], meta: Dict[str, Any]) -> str:
    L: List[str] = [f"# Smoke test delle stanze — {meta['date']}", ""]
    L += [f"- backend: `{meta['base']}` · ticker: `{meta['ticker']}` · timeout: {meta['timeout']} s", ""]
    L += ["## Sintesi", ""] + [f"- {s}" for s in summary_lines(rows)]
    bad = [r for r in rows if r["cls"] in (ERRORE,)]
    if bad:
        L += ["- **Da guardare (ERRORE):** " + ", ".join(f"`{r['ep']['path']}`" for r in bad)]
    local = [r for r in rows if r["cls"] == SOLO_LOCALE]
    if local:
        L += ["- Solo-locale (rete/dati/dipendenza assenti in questo ambiente): " + str(len(local))]
    L += [f"- Esclusi per sicurezza (scritture / stream LLM): {', '.join(SIDE_EFFECT_EXCLUDED)}", ""]
    L += ["## Per stanza", "", "| Stanza | Esito peggiore | Endpoint |", "|---|---|---|"]
    by_room: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        by_room.setdefault(r["ep"]["room"], []).append(r)
    rank = {OK: 0, LENTO: 1, DEGRADED: 2, SOLO_LOCALE: 3, ERRORE: 4}
    for room, rs in by_room.items():
        worst = max(rs, key=lambda r: rank[r["cls"]])["cls"]
        L.append(f"| {room} | {worst} | {len(rs)} |")
    L += ["", "## Dettaglio", "",
          "| Stanza | Metodo e endpoint | HTTP | s | Esito | status | Motivo | Chiavi | byte |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        ep = r["ep"]
        keys = ", ".join(r["keys"][:6])
        extra = f" ({ep['tag']})" if ep.get("tag") else ""
        L.append("| {room} | {m} `{p}`{x} | {h} | {t:.1f} | **{c}** | {s} | {why} | {k} | {n} |".format(
            room=ep["room"], m=ep["method"], p=ep["path"], x=extra, h=r["http"] if r["http"] is not None else "—",
            t=r["elapsed"], c=r["cls"], s=r["status"] or "", why=(r["reason"] or "").replace("|", "\\|"),
            k=keys.replace("|", "\\|"), n=r["size"]))
    skipped = meta.get("skipped") or []
    if skipped:
        L += ["", "## Saltati", ""] + [f"- `{e['method']} {e['path']}` ({'pesante: usa --heavy' if e['heavy'] else 'filtro --only'})"
                                       for e in skipped]
    return "\n".join(L) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Smoke test (sola lettura) delle stanze di un backend in esecuzione.")
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--ticker", default="SPY")
    ap.add_argument("--timeout", type=float, default=180.0, help="secondi per endpoint (default 180)")
    ap.add_argument("--with-gemini", action="store_true", help="include POST /quant-agent/systemic-analysis")
    ap.add_argument("--with-journal-writes", action="store_true",
                    help="include GET /api/convergence (può aggiungere voci a journal/entries.json)")
    ap.add_argument("--heavy", action="store_true", help="include walk-forward backtest, sandbox backtest, M-SSA...")
    ap.add_argument("--only", default="", help="elenco di stanze separate da virgola (es. wavelet,mssa)")
    ap.add_argument("--out", default="", help="percorso del report (default backend/data/smoke_report_<data>.md)")
    a = ap.parse_args(argv)

    cat = build_catalogue(a.ticker.upper(), with_gemini=a.with_gemini, with_journal_writes=a.with_journal_writes)
    only = {s.strip() for s in a.only.split(",") if s.strip()}
    run, skipped = [], []
    for ep in cat:
        if (only and ep["room"] not in only) or (ep["heavy"] and not a.heavy and not only):
            skipped.append(ep)
        else:
            run.append(ep)

    rows: List[Dict[str, Any]] = []
    print(f"Smoke test su {a.base} (ticker {a.ticker.upper()}, {len(run)} endpoint, timeout {a.timeout:.0f} s)")
    for i, ep in enumerate(run, 1):
        r = call(a.base, ep, a.timeout)
        r["ep"] = ep
        rows.append(r)
        print(f"[{i:2d}/{len(run)}] {r['cls']:<11} {r['elapsed']:6.1f}s  {ep['method']:<4} {ep['path']}  {r['reason'][:90]}")
        if r.pop("_connection_refused", False) and i == 1:
            print("\nBackend non raggiungibile: avvia l'app (./start_app.sh) e riprova.", file=sys.stderr)
            return 2
        r.pop("_connection_refused", None)

    meta = {"date": date.today().isoformat(), "base": a.base, "ticker": a.ticker.upper(), "timeout": a.timeout,
            "skipped": skipped}
    out = Path(a.out) if a.out else Path(__file__).resolve().parent.parent / "data" / f"smoke_report_{meta['date']}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_report(rows, meta), encoding="utf-8")
    print("\n" + "\n".join(summary_lines(rows)))
    print(f"Report: {out}")
    return 1 if any(r["cls"] == ERRORE for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
