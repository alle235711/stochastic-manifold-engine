/**
 * agentGlossary — the single source of the Agent Monitor glossary (ADR-08).
 *
 * The entries live in agentGlossary.json so that the backend's context
 * provider (services/elfo_context.py) reads the same text the interface
 * shows. Every entry: label, what (1–2 sentences), howToRead, unit,
 * thresholdsKey (read from /api/agent/meta, never hard-coded here), source
 * (model of origin), limits. A coverage test checks that every rendered
 * metric, stance, event, constraint and waterfall step has an entry.
 */

import data from "./agentGlossary.json";

export const GLOSSARY = data.entries;
export const DISCLAIMER = data.disclaimer;

/** Entry for a key (null when missing: the coverage test forbids it). */
export function glossaryEntry(key) {
    if (key == null) return null;
    return GLOSSARY[key] || null;
}

export function hasEntry(key) {
    const e = glossaryEntry(key);
    return Boolean(e && e.label && e.what);
}

const it = (v, d = 2) => (v == null || !Number.isFinite(Number(v))
    ? "—"
    : Number(v).toLocaleString("it-IT", { maximumFractionDigits: d }));
const pct = (v, d = 1) => (v == null ? "—" : `${it(Number(v) * 100, d)}%`);

/**
 * Threshold text of an entry, from the backend configuration (meta).
 * Returns null when the entry has no thresholdsKey or meta is not loaded.
 */
export function thresholdText(entry, meta) {
    const t = meta?.thresholds;
    if (!entry?.thresholdsKey || !t) return null;
    switch (entry.thresholdsKey) {
        case "directional":
            return `none < ${it(t.directional.none)} ≤ weak < ${it(t.directional.weak)} `
                + `≤ moderate < ${it(t.directional.moderate)} ≤ strong (valore assoluto)`;
        case "mode_stress":
            return `low < ${it(t.mode_stress.elevated)} ≤ elevated < ${it(t.mode_stress.high)} ≤ high`;
        case "gap_z_high":
            return `high se > ${it(t.gap_z_high)}`;
        case "lz_exp_high":
            return `high se > ${it(t.lz_exp_high)}`;
        case "illiq_bps":
            return `low < ${it(t.illiq_bps.mid)} ≤ mid ≤ ${it(t.illiq_bps.high)} < high (bps)`;
        case "haircuts":
            return `RV_ALARM ×${it(t.haircuts.rv_alarm)} · NU_TOP ×${it(t.haircuts.nu_top_decile)} · `
                + `LZ_EXP ×${it(t.haircuts.lz_exp_high)} · HF_Z ×${it(t.haircuts.hf_energy)}`;
        case "dd_warn":
            return `warning oltre ${pct(t.dd_warn)} · kill switch al ${pct(t.dd_kill)}`;
        case "exits":
            return `protettiva k_s = ${it(t.exits.k_s)}, τ_s = ${t.exits.tau_s} sedute, `
                + `cooldown ${t.exits.cooldown_sessions} · obiettivo k_t = ${it(t.exits.k_t)}, `
                + `τ_t = ${t.exits.tau_t}, f_t = ${it(t.exits.f_t)}, al più una ogni `
                + `${t.exits.target_min_gap_sessions} sedute`;
        case "pulse": {
            const p = t.pulse;
            const cal = p.z_star == null ? "calibrazione non disponibile"
                : `z* = ${it(p.z_star)}, B* = ${pct(p.b_star)} (calibrazione ${p.calibration_date})`;
            return `${cal} · α_td = ${it(p.alpha_td, 3)} · α_sys = ${it(p.alpha_sys, 3)}`;
        }
        case "review":
            return `β = ${it(t.review.divergence_beta, 4)} · pesi 4/3/2/1 · detenuto ×3 · `
                + `magnitudine fino a ${it(t.review.magnitude_cap)} · scadenza per H alle `
                + `${t.review.h_deadline_local} di New York`;
        case "limits":
            return `w_max ${pct(t.limits.w_max, 0)} · cluster ${pct(t.limits.cluster_budget, 0)} · `
                + `lordo ${pct(t.limits.gross_max, 0)} · σ* ${pct(t.limits.sigma_star, 0)} · `
                + `turnover ${pct(t.limits.turnover_max, 0)} · trade minimo: commissione `
                + `≤ ${it(t.min_trade_bps, 0)} bps del controvalore`;
        case "books":
            return `NAV iniziale ${it(meta.initial_nav_usd, 0)} USD per book`;
        default:
            return null;
    }
}
