"""
journal_store.py — Persistent analysis journal (JSON file storage).
Entries link convergence snapshots, model data, alerts, and user notes.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent
ENTRIES_PATH = ROOT / "entries.json"

# Standard prediction horizon for auto-logged advisor_prediction entries (the
# user's current standard short-term horizon). Kept as one named constant —
# advisor_journal.py (writer) and advisor_verification.py (reader) both
# import this instead of hardcoding 6 in two places.
DEFAULT_ADVISOR_HORIZON_DAYS = 6

# Minimum response_text length (chars, after strip) for an unstructured
# verdict to be treated as a genuine-but-malformatted analysis rather than a
# non-genuine probe/connectivity-test response (e.g. "Hello world" entries
# that leaked into the production journal — see the audit that found 8 of
# them). A real advisor analysis is always far longer than this even when it
# fails to produce a parseable VERDETTO line. Lives here (not in
# services/advisor_journal.py) so journal_store.py's own read-side filters
# (compute_advisor_stats, list_pending_advisor_predictions) can use it
# without importing advisor_journal, which would create a circular import
# (advisor_journal already imports journal_store).
JUNK_RESPONSE_MIN_LENGTH = 50

# Must match services.advisor_journal.VERDICT_UNSTRUCTURED's literal value -
# duplicated as a plain string for the same circular-import reason above.
_UNSTRUCTURED_VERDICT = "non_strutturato"


def is_junk_response(verdict: Optional[str], response_text: Optional[str]) -> bool:
    """True for a non-genuine probe/test response that must never be logged
    or counted as a real advisor_prediction. Deliberately conservative: only
    fires when the verdict is ALSO unstructured, so a genuine but unusually
    short real analysis is never at risk of being dropped."""
    if verdict != _UNSTRUCTURED_VERDICT:
        return False
    return len((response_text or "").strip()) < JUNK_RESPONSE_MIN_LENGTH


def _is_junk_entry(entry: Dict[str, Any]) -> bool:
    return is_junk_response(entry.get("verdict"), entry.get("response_text"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _load_entries() -> List[Dict[str, Any]]:
    if ENTRIES_PATH.exists():
        try:
            data = json.loads(ENTRIES_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            pass
    return []


def _save_entries(entries: List[Dict[str, Any]]) -> None:
    ENTRIES_PATH.parent.mkdir(parents=True, exist_ok=True)
    ENTRIES_PATH.write_text(json.dumps(entries, indent=2, default=str), encoding="utf-8")


def create_entry(
    ticker: str,
    horizon: str = "medium",
    trigger: str = "manual",
    note: str = "",
    tags: Optional[List[str]] = None,
    convergence_snapshot: Optional[Dict[str, Any]] = None,
    model_snapshots: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a new journal entry and persist it."""
    conv = convergence_snapshot or {}
    snaps = model_snapshots or conv.get("model_snapshots") or {}

    entry = {
        "id": str(uuid.uuid4()),
        "created_at": _now_iso(),
        "ticker": (ticker or "SPY").strip().upper(),
        "horizon": horizon,
        "trigger": trigger,
        "convergence_snapshot": {
            k: v for k, v in conv.items() if k != "model_snapshots"
        },
        "model_snapshots": snaps,
        "note": note or "",
        "tags": tags or [],
        "outcome": None,
    }

    entries = _load_entries()
    entries.insert(0, entry)
    _save_entries(entries)
    return entry


def create_advisor_prediction_entry(
    *,
    ticker: str,
    query: str,
    price_at_creation: Optional[float],
    response_text: str,
    verdict: str,
    entry_price: Optional[float] = None,
    take_profit: Optional[float] = None,
    invalidation_level: Optional[float] = None,
    horizon_days: int = DEFAULT_ADVISOR_HORIZON_DAYS,
    composite_score: Optional[float] = None,
    signal: Optional[str] = None,
    dispersion_score: Optional[float] = None,
    dispersion_label: Optional[str] = None,
    sandbox_backtest_status: Optional[str] = None,
    sandbox_backtest_best_strategy: Optional[str] = None,
    sandbox_backtest_concentration_flag: Optional[str] = None,
    include_rd_models: bool = False,
    created_at: Optional[str] = None,
    cohort_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Auto-logged Quant Advisor prediction — SAME store as manual journal
    entries (entries.json), discriminated via type="advisor_prediction" so
    the existing list/filter/export functions keep working unchanged.

    `esito` starts null; populated later by advisor_verification.py's
    scheduled job, which only ever touches that one key (see
    set_advisor_verification) and never the prediction fields written here.

    `created_at` is normally left to default (now) — the override exists
    only so tests can create entries that are already "mature" without
    waiting real days.

    `cohort_id` tags entries created by the same automation/auto_screener.py
    run (e.g. its weekly timestamp) so a screening pass can be analyzed as a
    batch. None for interactive /advisor calls (the default, unchanged).
    """
    entry = {
        "id": str(uuid.uuid4()),
        "type": "advisor_prediction",
        "created_at": created_at or _now_iso(),
        "ticker": (ticker or "").strip().upper(),
        "trigger": "advisor_auto",
        "tags": [],
        "note": "",
        "outcome": None,  # manual Confermato/Sbagliato/Neutro field — unused here
        "query": query or "default",
        "price_at_creation": price_at_creation,
        "response_text": response_text,
        "verdict": verdict,
        "entry_price": entry_price,
        "take_profit": take_profit,
        "invalidation_level": invalidation_level,
        "horizon_days": int(horizon_days),
        "composite_score": composite_score,
        "signal": signal,
        "dispersion_score": dispersion_score,
        "dispersion_label": dispersion_label,
        "sandbox_backtest_status": sandbox_backtest_status,
        "sandbox_backtest_best_strategy": sandbox_backtest_best_strategy,
        "sandbox_backtest_concentration_flag": sandbox_backtest_concentration_flag,
        "include_rd_models": bool(include_rd_models),
        "cohort_id": cohort_id,
        "esito": None,
    }
    entries = _load_entries()
    entries.insert(0, entry)
    _save_entries(entries)
    return entry


def set_advisor_verification(entry_id: str, esito: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Write the computed verification result. Touches ONLY the `esito` key —
    never overwrites any prediction field."""
    entries = _load_entries()
    for i, e in enumerate(entries):
        if e.get("id") == entry_id:
            entries[i]["esito"] = esito
            _save_entries(entries)
            return entries[i]
    return None


def list_pending_advisor_predictions(as_of: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """advisor_prediction entries with esito still null whose horizon has
    matured (created_at + horizon_days <= as_of)."""
    as_of = as_of or datetime.now(timezone.utc)
    out: List[Dict[str, Any]] = []
    for e in _load_entries():
        if e.get("type") != "advisor_prediction" or e.get("esito") is not None:
            continue
        if _is_junk_entry(e):
            continue
        created = e.get("created_at")
        horizon_days = e.get("horizon_days", DEFAULT_ADVISOR_HORIZON_DAYS)
        if not created:
            continue
        try:
            created_dt = datetime.strptime(created, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if created_dt + timedelta(days=horizon_days) <= as_of:
            out.append(e)
    return out


def list_entries(
    ticker: Optional[str] = None,
    trigger: Optional[str] = None,
    tag: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    entry_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """List entries newest first, with optional filters."""
    entries = _load_entries()

    if ticker:
        sym = ticker.strip().upper()
        entries = [e for e in entries if e.get("ticker") == sym]
    if trigger:
        entries = [e for e in entries if e.get("trigger") == trigger]
    if tag:
        entries = [e for e in entries if tag in (e.get("tags") or [])]
    if date_from:
        entries = [e for e in entries if (e.get("created_at") or "") >= date_from]
    if date_to:
        entries = [e for e in entries if (e.get("created_at") or "") <= date_to]
    if entry_type:
        entries = [e for e in entries if e.get("type") == entry_type]

    return entries


def get_entry(entry_id: str) -> Optional[Dict[str, Any]]:
    for e in _load_entries():
        if e.get("id") == entry_id:
            return e
    return None


def update_entry(
    entry_id: str,
    note: Optional[str] = None,
    tags: Optional[List[str]] = None,
    outcome: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    entries = _load_entries()
    for i, e in enumerate(entries):
        if e.get("id") == entry_id:
            if note is not None:
                entries[i]["note"] = note
            if tags is not None:
                entries[i]["tags"] = tags
            if outcome is not None:
                entries[i]["outcome"] = outcome
            _save_entries(entries)
            return entries[i]
    return None


def delete_entry(entry_id: str) -> bool:
    entries = _load_entries()
    new_entries = [e for e in entries if e.get("id") != entry_id]
    if len(new_entries) == len(entries):
        return False
    _save_entries(new_entries)
    return True


_MIN_ROBUST_SAMPLE = 30


def _group_stats(
    group: List[Dict[str, Any]], *, with_win_rate: bool, with_sim: bool = False,
) -> Dict[str, Any]:
    n = len(group)
    variazioni = [
        e["esito"]["variazione_pct"] for e in group
        if (e.get("esito") or {}).get("variazione_pct") is not None
    ]
    direzioni = [
        e["esito"]["direzione_corretta"] for e in group
        if (e.get("esito") or {}).get("direzione_corretta") is not None
    ]
    stats: Dict[str, Any] = {
        "n": n,
        "variazione_pct_media": round(sum(variazioni) / len(variazioni), 4) if variazioni else None,
        "pct_direzione_corretta": round(100.0 * sum(direzioni) / len(direzioni), 2) if direzioni else None,
        "sample_size_warning": n < _MIN_ROBUST_SAMPLE,
    }
    if with_win_rate:
        classificati = [
            (e.get("esito") or {}).get("livelli_classificazione") for e in group
            if (e.get("esito") or {}).get("livelli_classificazione")
        ]
        n_class = len(classificati)
        n_win = sum(1 for c in classificati if c == "target_raggiunto")
        stats["win_rate"] = round(100.0 * n_win / n_class, 2) if n_class else None
        stats["n_con_livelli_classificati"] = n_class
    if with_sim:
        # fill_rate/avg_net_return/win_rate_pnl only have content for entries
        # the honest-fill simulator actually ran on (INTERESSANTE + levels) -
        # for a group structurally without levels (e.g. DA SCARTARE) these
        # naturally come back as n=0/None, which is correct, not an error.
        attempted = [e for e in group if (e.get("esito") or {}).get("sim_filled") is not None]
        filled = [e for e in attempted if e["esito"]["sim_filled"] is True]
        net_returns = [
            e["esito"]["sim_net_return"] for e in filled
            if e["esito"].get("sim_net_return") is not None
        ]
        n_wins_pnl = sum(1 for r in net_returns if r > 0)
        stats["fill_rate"] = round(100.0 * len(filled) / len(attempted), 2) if attempted else None
        stats["avg_net_return"] = round(sum(net_returns) / len(net_returns), 6) if net_returns else None
        stats["win_rate_pnl"] = round(100.0 * n_wins_pnl / len(net_returns), 2) if net_returns else None

        benchmark_returns = [
            e["esito"]["benchmark_6d_return"] for e in group
            if (e.get("esito") or {}).get("benchmark_6d_return") is not None
        ]
        stats["avg_benchmark_return"] = (
            round(sum(benchmark_returns) / len(benchmark_returns), 6) if benchmark_returns else None
        )
        stats["edge_vs_benchmark"] = (
            round(stats["avg_net_return"] - stats["avg_benchmark_return"], 6)
            if stats["avg_net_return"] is not None and stats["avg_benchmark_return"] is not None
            else None
        )
    return stats


def compute_advisor_stats() -> Dict[str, Any]:
    """
    Aggregate all VERIFIED advisor_prediction entries (esito.status == "ok"),
    split into the two verdict groups, and compare them. The comparison is
    the key number this whole journal exists to produce: if INTERESSANTE
    doesn't outperform DA SCARTARE, the verdict isn't adding information.

    Each top-level group also reports the honest-fill simulation aggregates
    (fill_rate, avg_net_return, win_rate_pnl, avg_benchmark_return,
    edge_vs_benchmark — see journal/advisor_verification.py's
    _simulate_honest_fill). edge_vs_benchmark > 0 means the advisor's
    proposed entry/TP management beat simply buying at the moment of the
    call, net of realistic costs.
    """
    all_entries = [
        e for e in _load_entries()
        if e.get("type") == "advisor_prediction" and not _is_junk_entry(e)
    ]
    verified = [e for e in all_entries if (e.get("esito") or {}).get("status") == "ok"]

    interessante = [e for e in verified if e.get("verdict") == "INTERESSANTE"]
    da_scartare = [e for e in verified if e.get("verdict") == "DA SCARTARE"]

    interessante_stats = _group_stats(interessante, with_win_rate=True, with_sim=True)
    da_scartare_stats = _group_stats(da_scartare, with_win_rate=False, with_sim=True)

    comparison = None
    i_dir = interessante_stats["pct_direzione_corretta"]
    s_dir = da_scartare_stats["pct_direzione_corretta"]
    if i_dir is not None and s_dir is not None:
        comparison = {
            "direzione_corretta_delta_pp": round(i_dir - s_dir, 2),
            "discrimina": i_dir > s_dir,
            "note": (
                "discrimina=true means INTERESSANTE calls were directionally "
                "right more often than DA SCARTARE calls — evidence the "
                "verdict adds information beyond chance. If false or the "
                "delta is small relative to sample_size_warning, treat the "
                "verdict label as not (yet) discriminating."
            ),
        }

    def _breakdown(group: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        values = sorted({e.get(key) for e in group if e.get(key) is not None})
        for v in values:
            sub = [e for e in group if e.get(key) == v]
            out[str(v)] = _group_stats(sub, with_win_rate=True)
        return out

    return {
        "status": "ok",
        "n_total_verified": len(verified),
        "n_total_logged": len(all_entries),
        "interessante": interessante_stats,
        "da_scartare": da_scartare_stats,
        "comparison": comparison,
        "breakdown_by_dispersion_label": _breakdown(interessante, "dispersion_label"),
        "breakdown_by_concentration_flag": _breakdown(interessante, "sandbox_backtest_concentration_flag"),
    }


def export_csv(entries: Optional[List[Dict[str, Any]]] = None) -> str:
    """Export entries as CSV string."""
    rows = entries if entries is not None else list_entries()
    cols = [
        "date", "ticker", "trigger", "convergence_score",
        "sheaf", "clique", "affine", "hodge", "quantum",
        "note", "outcome", "tags",
    ]
    lines = [",".join(cols)]

    for e in rows:
        conv = e.get("convergence_snapshot") or {}
        sigs = conv.get("signals") or {}
        tags_str = ";".join(e.get("tags") or [])
        note = (e.get("note") or "").replace('"', '""').replace("\n", " ")

        def _raw(model: str) -> str:
            s = sigs.get(model) or {}
            v = s.get("raw")
            return "" if v is None else str(v)

        row = [
            e.get("created_at", ""),
            e.get("ticker", ""),
            e.get("trigger", ""),
            str(conv.get("convergence_score", "")),
            _raw("sheaf"), _raw("clique"), _raw("affine"), _raw("hodge"), _raw("quantum"),
            f'"{note}"',
            e.get("outcome") or "",
            f'"{tags_str}"',
        ]
        lines.append(",".join(row))

    return "\n".join(lines)
