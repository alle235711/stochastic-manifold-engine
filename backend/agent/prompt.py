"""
agent/prompt.py — builds the Elfo prompt from agent/prompts/elfo_system_v1.md.
================================================================================
The prompt file is used verbatim. Its SHA-256 (prompt_file_hash) is recorded
in every cycle. The file is split at the "[DYNAMIC — appended per call]"
line: the static part (with {{DD_WARN}} and {{COST_BPS}} filled in) is the
system message and stays identical across calls; the dynamic block is the
user message appended after it.

Dynamic block rules: rows ordered by anonymous id; numbers with 2
significant digits (never in exponent notation); S_H as value(label,tag)
with tag persist|revert (a value of exactly 0, i.e. rho_tilde = 0, is printed
"0(none)" since neither tag applies); S_C as value(label); CUR_W and BASE_W
with 3 decimals; "null" for every None. No dates, names or price levels.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional

from models.allocation.features import Feature

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / \
    "elfo_system_v1.md"
PROMPT_V2_PATHS = {
    "global": Path(__file__).resolve().parent / "prompts" /
    "elfo_global_v2.md",
    "assets": Path(__file__).resolve().parent / "prompts" /
    "elfo_assets_v2.md",
}
DYNAMIC_MARK = "[DYNAMIC — appended per call]"
NULL = "null"


def prompt_file_hash(path: Path = PROMPT_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def split_prompt(path: Path = PROMPT_PATH):
    text = path.read_text(encoding="utf-8")
    idx = text.index(DYNAMIC_MARK)
    return text[:idx].rstrip("\n") + "\n", text[idx:]


def fmt_sig(x: float, sig: int = 2, signed: bool = False) -> str:
    """x with `sig` significant digits in fixed notation."""
    if x == 0:
        return "0"
    dec = sig - int(math.floor(math.log10(abs(x)))) - 1
    dec = min(max(dec, 0), 8)
    s = f"{round(x, dec):.{dec}f}"
    if signed and x > 0:
        s = "+" + s
    return s


def _val(f: Optional[Feature]) -> Optional[float]:
    return None if f is None else f.value


@dataclass(frozen=True)
class AssetView:
    """One anonymous row of the prompt."""
    id: str
    cluster: Optional[str]
    cur_w: float
    base_w: float
    features: Mapping[str, Feature]


@dataclass(frozen=True)
class BookView:
    nav_index: float
    cash_w: float
    drawdown: float
    dd_label: str
    sessions_since_rebalance: int


@dataclass(frozen=True)
class GlobalView:
    mode_stress: Feature
    gap_z: Feature
    base_gross: float


def _directional(f: Optional[Feature], with_tag: bool) -> str:
    v = _val(f)
    if v is None:
        return NULL
    if v == 0:
        return "0(none)"
    inner = f.label or "none"
    if with_tag and f.tag in ("persist", "revert"):
        inner = f"{inner},{f.tag}"
    return f"{fmt_sig(v, 2, signed=True)}({inner})"


def asset_row(a: AssetView) -> str:
    f = a.features
    vol = _val(f.get("VOL_H"))
    rv = _val(f.get("RV_ALARM"))
    lz = f.get("LZ_EXP")
    il = f.get("ILLIQ")
    cells = [
        a.id,
        a.cluster or NULL,
        f"{a.cur_w:.3f}",
        f"{a.base_w:.3f}",
        _directional(f.get("S_H"), True),
        _directional(f.get("S_C"), False),
        NULL if vol is None else fmt_sig(vol, 2),
        NULL if rv is None else ("ON" if rv == 1.0 else "OFF"),
        NULL if _val(lz) is None else f"{fmt_sig(lz.value, 2)}({lz.label})",
        NULL if _val(il) is None else str(il.label),
    ]
    return "|".join(cells)


def _labelled(f: Feature) -> str:
    if f.value is None:
        return NULL
    return f"{fmt_sig(f.value, 2)}({f.label})"


def dynamic_block(assets: List[AssetView], book: BookView,
                  glob: GlobalView) -> str:
    _static, template = split_prompt()
    rows = "\n".join(asset_row(a) for a in sorted(assets,
                                                  key=lambda a: a.id))
    subs = {
        "{{NAV_IDX}}": fmt_sig(book.nav_index, 3),
        "{{CASH_W}}": f"{book.cash_w:.3f}",
        "{{DD}}": fmt_sig(book.drawdown, 2),
        "{{DD_LABEL}}": book.dd_label,
        "{{N}}": str(int(book.sessions_since_rebalance)),
        "{{MS}}({{MS_LABEL}})": _labelled(glob.mode_stress),
        "{{GZ}}({{GZ_LABEL}})": _labelled(glob.gap_z),
        "{{G}}": f"{glob.base_gross:.3f}",
        "{{ASSET_TABLE}}": rows,
    }
    out = template
    for k, v in subs.items():
        out = out.replace(k, v)
    return out


def static_block(cost_bps: float, dd_warn: float) -> str:
    static, _template = split_prompt()
    return static.replace("{{DD_WARN}}", f"{dd_warn * 100:.0f}%") \
        .replace("{{COST_BPS}}", f"{cost_bps:.0f}")


def build_messages(assets: List[AssetView], book: BookView,
                   glob: GlobalView, cost_bps: float,
                   dd_warn: float) -> List[Dict[str, str]]:
    return [{"role": "system", "content": static_block(cost_bps, dd_warn)},
            {"role": "user", "content": dynamic_block(assets, book, glob)}]


# ── v2: the global and the per-asset prompts (elfo_*_v2.md) ──────────────
# Same conventions as v1 (split at DYNAMIC_MARK, 2 significant digits,
# "null" for None, rows by anonymous id). The global dynamic block adds the
# cross-sectional summary line; the asset block starts with the global
# decision as a fixed fact and lists only the rows of one chunk.

SH_BINS = ("strong+", "moderate+", "weak+", "none", "weak-", "moderate-",
           "strong-", "null")


@dataclass(frozen=True)
class CrossSection:
    n_assets: int
    n_excluded: int
    s_h_counts: Dict[str, int]
    s_c_nonnull: int
    rv_alarm_frac: float
    lz_exp_high_frac: float


def s_h_bin(f: Optional[Feature]) -> str:
    v = _val(f)
    if v is None:
        return "null"
    lab = f.label or "none"
    if lab == "none":
        return "none"
    return f"{lab}{'+' if v > 0 else '-'}"


def cross_section(assets: List[AssetView], n_excluded: int
                  ) -> CrossSection:
    """Counts over the eligible assets (the global call sees no row)."""
    counts = {k: 0 for k in SH_BINS}
    s_c = rv = lz = 0
    for a in assets:
        counts[s_h_bin(a.features.get("S_H"))] += 1
        s_c += int(_val(a.features.get("S_C")) is not None)
        rv += int(_val(a.features.get("RV_ALARM")) == 1.0)
        f = a.features.get("LZ_EXP")
        lz += int(_val(f) is not None and f.label == "high")
    n = len(assets)
    return CrossSection(n, int(n_excluded), counts, s_c,
                        rv / n if n else 0.0, lz / n if n else 0.0)


def _split_v2(path: Path):
    text = path.read_text(encoding="utf-8")
    idx = text.index(DYNAMIC_MARK)
    return text[:idx].rstrip("\n") + "\n", text[idx:]


def global_messages_v2(book: BookView, glob: GlobalView, cs: CrossSection,
                       dd_warn: float) -> List[Dict[str, str]]:
    static, template = _split_v2(PROMPT_V2_PATHS["global"])
    static = static.replace("{{DD_WARN}}", f"{dd_warn * 100:.0f}%")
    counts = " ".join(f"{k}:{cs.s_h_counts[k]}" for k in SH_BINS)
    subs = {
        "{{NAV_IDX}}": fmt_sig(book.nav_index, 3),
        "{{CASH_W}}": f"{book.cash_w:.3f}",
        "{{DD}}": fmt_sig(book.drawdown, 2),
        "{{DD_LABEL}}": book.dd_label,
        "{{N}}": str(int(book.sessions_since_rebalance)),
        "{{MS}}({{MS_LABEL}})": _labelled(glob.mode_stress),
        "{{GZ}}({{GZ_LABEL}})": _labelled(glob.gap_z),
        "{{G}}": f"{glob.base_gross:.3f}",
        "{{N_ASSETS}}": str(cs.n_assets),
        "{{N_EXCLUDED}}": str(cs.n_excluded),
        "{{S_H_COUNTS}}": counts,
        "{{S_C_NONNULL}}": str(cs.s_c_nonnull),
        "{{RV_FRAC}}": f"{cs.rv_alarm_frac:.2f}",
        "{{LZ_FRAC}}": f"{cs.lz_exp_high_frac:.2f}",
    }
    out = template
    for k, v in subs.items():
        out = out.replace(k, v)
    return [{"role": "system", "content": static},
            {"role": "user", "content": out}]


def gm_text(gm: float) -> str:
    return "1" if gm == 1 else ("0" if gm == 0 else f"{gm:g}")


def asset_messages_v2(rows: List[AssetView], regime: str, gm: float,
                      cost_bps: float) -> List[Dict[str, str]]:
    static, template = _split_v2(PROMPT_V2_PATHS["assets"])
    static = static.replace("{{COST_BPS}}", f"{cost_bps:.0f}")
    table = "\n".join(asset_row(a) for a in sorted(rows, key=lambda a: a.id))
    out = template.replace("{{REGIME}}", regime) \
        .replace("{{GM}}", gm_text(gm)).replace("{{ASSET_TABLE}}", table)
    return [{"role": "system", "content": static},
            {"role": "user", "content": out}]
