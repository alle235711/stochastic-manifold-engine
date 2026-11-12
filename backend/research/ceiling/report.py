"""Outputs of the map: map.csv (one row per symbol × horizon × family) and report.md (Italian, with the legend)."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any, Dict, List, Sequence

from models.ceiling import bounds as B

from .cells import COLUMNS
from .config import FAMILIES

CODE = {B.VERDICT_EXCLUDED: "ESCL", B.VERDICT_NOT_EXCLUDED: "NON-ESCL", B.VERDICT_UNDETERMINED: "n.d."}
HNAME = {1: "1 s", 10: "10 s", 60: "1 min", 600: "10 min", 3600: "1 h", 14400: "4 h", 86400: "1 g"}


def hname(h: int) -> str:
    return HNAME.get(int(h), f"{h} s")


def _fmt(v: Any) -> Any:
    if isinstance(v, float):
        return "" if not math.isfinite(v) else repr(float(v))
    return "" if v is None else v


def write_csv(rows: Sequence[Dict[str, Any]], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        for r in rows:
            w.writerow([_fmt(r.get(c)) for c in COLUMNS])


def _num(v: Any, fmt: str = ".4g", dash: str = "—") -> str:
    return dash if v is None or (isinstance(v, float) and not math.isfinite(v)) else format(v, fmt)


def _matrix(rows: List[Dict[str, Any]], symbol: str, horizons: Sequence[int], families: Sequence[str]) -> List[str]:
    cell = {(r["horizon_s"], r["family"]): r for r in rows if r["symbol"] == symbol}
    out = ["| orizzonte | " + " | ".join(families) + " |", "|---|" + "---|" * len(families)]
    for h in horizons:
        line = [hname(h)]
        for f in families:
            r = cell.get((h, f))
            if r is None:
                line.append("")
                continue
            v = CODE.get(r["verdict"], "?")
            if r["verdict"] == B.VERDICT_UNDETERMINED and "non disponibil" in (r.get("reason") or ""):
                v = "—"
            line.append(v)
        out.append("| " + " | ".join(line) + " |")
    return out


def render(meta: Dict[str, Any], rows: List[Dict[str, Any]]) -> str:
    syms = meta["symbols"]
    horizons = meta["horizons_s"]
    families = [f for f in FAMILIES if f in meta["families"]]
    cnt = {v: sum(1 for r in rows if r["verdict"] == v) for v in CODE}
    L: List[str] = [
        "# Mappa del tetto di crescita (ceiling map)",
        "",
        f"`{meta['version']}` — sorgente **{meta['source']}**, finestra {meta['window']}"
        + (f", orizzonti lenti (≥ 1 h) {meta['slow_window']}" if meta.get("slow_window") else "")
        + f". Obiettivo: **+{100 * meta['target_per_day']:g} %/giorno** "
        + (f"(crescita composta: {meta['target_log']:.5f} nat/giorno)" if meta.get("arith_sd") is None else
           f"(media aritmetica con dev. st. giornaliera ≤ {meta['arith_sd']:g}: crescita log necessaria "
           f"{meta['target_log']:.5f} nat/giorno)") + ".",
        "",
        f"Holdout: {meta['holdout']}. Configurazione: `{meta['config_digest'][:12]}`. Celle: {len(rows)} "
        f"(**ESCLUSO {cnt[B.VERDICT_EXCLUDED]}**, non escluso {cnt[B.VERDICT_NOT_EXCLUDED]}, non determinabile "
        f"{cnt[B.VERDICT_UNDETERMINED]}).",
        "",
        "## Come leggere",
        "",
        "- **ESCL** — l'obiettivo è impossibile per *qualsiasi* strategia che usi quelle osservazioni a "
        "quell'orizzonte. "
        "Due motivi, riportati in `map.csv` (`reason`): *informazione* (Cor. 5.1: la crescita giornaliera è al più "
        "periodi × informazione; non usa alcun modello dei rendimenti) oppure *costi, forma gaussiana* (Cor. 5.4 con "
        "costo di un verso: la crescita è al più $\\frac{\\rho^2}{2(1-\\rho^2)}\\Lambda(c/\\rho\\sigma)$ per periodo; "
        "**assume** che la legge del segnale sia di tipo gaussiano, H-G).",
        "- **NON-ESCL** — una condizione *necessaria* è soddisfatta (test di indipendenza rifiutato dalla copula "
        "gaussiana, limite inferiore dell'informazione sufficiente al costo misurato). **Non è una prova di "
        "fattibilità**: restano latenza, impatto, selezione avversa dell'esecuzione, rischio di modello.",
        "- **n.d.** — dati insufficienti (si riportano l'MDE e l'informazione richiesta), intervallo che attraversa "
        "la soglia, commissione ignota, famiglia non disponibile dalla sorgente (trattino), o segnale solo di scala.",
        "",
        "Costo: commissione *taker* (da `crypto/fees.json`; `null` = ignota, mai un valore di ripiego) + mezzo spread "
        "misurato (book) o stimato da OHLC (klines), **un verso**: è l'esclusione più debole, valida sia per posizioni "
        "aperte e chiuse nel periodo sia per posizioni trascinate con segnali senza memoria (Prop. 5.6). **Portata**: "
        + ("con il costo passivo misurato fornito (`--passive-cost-bps`: " + ", ".join(
            f"{k} {1e4 * v:g} bp" for k, v in sorted(meta.get("passive_cost", {}).items())) + ") si usa il minore "
           "dei due (colonna `cost_mode`): un'esclusione vale anche per l'esecuzione passiva."
           if meta.get("passive_cost") else
           "**senza** un costo passivo misurato le esclusioni per costi riguardano le strategie che pagano il costo "
           "taker; una strategia passiva ha un costo diverso (commissione maker − profondità incassata − markout, "
           "che C1/C2 misurano con la regola di fill rigida) e può non essere esclusa: fornire `--passive-cost-bps`."),
        "",
    ]
    for sym in syms:
        L += [f"## {sym}", ""] + _matrix(rows, sym, horizons, families) + [""]
        srows = [r for r in rows if r["symbol"] == sym and r["verdict"]]
        L += ["| orizzonte | famiglia | verdetto | motivo | Î (nat/periodo) | MDE | σ_h | costo (bp) | periodi/g | "
              "Î richiesta | dati ×(n.d.) |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in srows:
            if r["family"] != "all" and r["verdict"] == B.VERDICT_UNDETERMINED and \
                    "non disponibil" in (r.get("reason") or ""):
                continue
            mi_txt = "—" if r["mi"] is None else (
                f"{r['mi']:.4f} [{_num(r['mi_lo'], '.4f')}, {_num(r['mi_hi'], '.4f')}]")
            L.append(
                f"| {hname(r['horizon_s'])} | {r['family']} | {CODE[r['verdict']]} | {r['reason']}"
                + (f" ({r['flags']})" if r.get("flags") else "")
                + f" | {mi_txt} | {_num(r['mde_info'], '.4f')} | {_num(r['sigma_h'], '.3g')} | "
                f"{_num(None if r['cost_one_way'] is None else 1e4 * r['cost_one_way'], '.2f')} | "
                f"{_num(r['n_per_day'], '.0f')} | {_num(r['required_info'], '.5f')} | {_num(r['n_needed'], '.2g')} |")
        L.append("")
    L += [
        "## Cosa significano le colonne",
        "",
        "`Î` = informazione mutua (KSG, nat per periodo) fra il rendimento standardizzato del periodo successivo e le "
        "osservazioni della famiglia, intervallo a lotti contigui al 95 % (copertura misurata 0,91–0,99, "
        "CEILING_THEORY §6.1). Include informazione di *scala* (volatilità) che non si monetizza (Prop. 4.3): per "
        "escludere si usa il limite superiore, per *non escludere* la copula gaussiana (cieca alla scala). "
        "`Î richiesta` = informazione per periodo che servirebbe, al costo misurato, per +1 %/giorno (forma "
        "gaussiana, primo ordine); `dati ×` = quante volte i dati attuali servirebbero perché l'MDE scenda a quel "
        "valore.",
        "",
        "## Limiti dichiarati",
        "",
        "- Le osservazioni sono quelle elencate in `features` (≤ 5 per famiglia); con più di 3 coordinate si usa una "
        "proiezione lineare: un'esclusione vale per le strategie che usano quelle feature, non per ogni funzione "
        "dei dati grezzi. La copula sulle feature complete ritira l'esclusione se vede più informazione.",
        "- L'esclusione per costi assume la forma gaussiana H-G e un limite sub-gaussiano sul rendimento; con code "
        "pesanti $\\kappa_v>1$ e l'esclusione va letta con cautela (parametro `kappa_v`).",
        "- Latenza, impatto, rifiuti, slippage oltre lo spread, funding pagato, margine e liquidazione non sono nel "
        "tetto; sono solo ulteriori costi: un'esclusione resta un'esclusione, un NON-ESCL no.",
        "- Rendimenti non sovrapposti dell'orizzonte (barre allineate al giorno UTC), mid-to-mid; il campione è "
        "sotto-campionato a passo costante oltre `max_samples` righe per cella (i conteggi per giorno usano tutte "
        "le righe).",
        "- Tutto è **esplorativo**: ogni cella è una prova (una riga del registro per esecuzione, con il numero di "
        "celle); nessuna correzione per molteplicità sulle celle NON-ESCL.",
        "",
        "## Risorse",
        "",
        f"Tempo {meta['seconds']:.0f} s, picco RSS {meta['peak_rss_mb']:.0f} MB "
        f"({'entro' if meta['peak_rss_mb'] < 1500 else 'OLTRE'} il limite di 1500 MB), eventi letti "
        f"{meta['events']}, file di input {meta['inputs']}.",
        "",
    ]
    return "\n".join(L)
