/**
 * neuralOperators.js
 * ────────────────────────────────────────────────────────────────────────────
 * Pure view-model helpers for the Neural Operators room
 * (GET /api/neural-operator-gp/analysis, payload nogp.v1 built by
 * services/neural_operator_gp_service.analyze_checkpoint). They only
 * reformat, sort and sub-sample the payload: no statistic is computed here.
 * Every non-finite value becomes null so that NaN never reaches the DOM.
 *
 * Fields actually present in the payload (result):
 *   status, reason (degraded), warnings, caveats, symbols (degraded, no
 *   checkpoint), meta{version, checkpoint, params_hash, trained_as_of,
 *   trained_data_sha256, n_seeds, n_assets, first_date, last_date,
 *   params_per_observation, calibration_status, evaluated, in_sample},
 *   tickers, spectrum{lambda, spectral_gap, band_shares{low, mid, high},
 *   history{dates, spectral_gap, low_freq_share}}, covariance{effective_rank,
 *   effective_rank_ratio, mean_implied_corr}, assets[{ticker, idio_share,
 *   mode1_contrib, centrality, granger_out_share, sigma}], features{schema,
 *   family, global, statuses, units, asset_schema, granger_status, assets,
 *   content_hash}, directions{edges[{source, target, lag, max_lag, q_value,
 *   effect_size, attribution, kind}], label, note} | null, focus_asset.
 * Not present (shown as "non presente nel payload"): the hybrid adjacency
 * matrix, the kernel fields σ(z) and Σ(z) (log det, anisotropy), the band
 * shares of the mid / high bands over time and the out-of-sample
 * eval_report (only meta.evaluated says whether one exists).
 */

import { num, sampledIndices } from "./nonStationary";

const arr = (v) => (Array.isArray(v) ? v : []);

/** Training command quoted in a degraded reason (`python -m …`), or null. */
export const CLI_RE = /`([^`]*python -m services\.neural_operator_gp_service[^`]*)`/;

export function cliCommand(reason) {
    const m = typeof reason === "string" ? reason.match(CLI_RE) : null;
    return m ? m[1].trim() : null;
}

/** Overall state of the payload: ok | degraded | empty (no result). */
export function nogpView(payload) {
    const res = payload?.result || null;
    if (!res) return { status: "empty", reason: null, cli: null, warnings: [], caveats: [], symbols: [] };
    const status = res.status === "ok" ? "ok" : "degraded";
    return {
        status,
        reason: status === "degraded" ? (res.reason ?? null) : null,
        cli: status === "degraded" ? cliCommand(res.reason) : null,
        warnings: arr(res.warnings).map(String),
        caveats: arr(res.caveats).map(String),
        symbols: arr(res.symbols).map(String),
    };
}

/** Header numbers of the checkpoint (meta + covariance + spectral gap). */
export function metaView(res) {
    const m = res?.meta || {};
    const c = res?.covariance || {};
    const sp = res?.spectrum || {};
    return {
        version: m.version ?? null,
        checkpoint: m.checkpoint ?? null,
        paramsHash: m.params_hash ?? null,
        trainedAsOf: m.trained_as_of ?? null,
        nSeeds: num(m.n_seeds),
        nAssets: num(m.n_assets),
        firstDate: m.first_date ?? null,
        lastDate: m.last_date ?? null,
        paramsPerObservation: num(m.params_per_observation),
        calibrationStatus: m.calibration_status ?? null,
        evaluated: typeof m.evaluated === "boolean" ? m.evaluated : null,
        inSample: typeof m.in_sample === "boolean" ? m.in_sample : null,
        spectralGap: num(sp.spectral_gap),
        effectiveRank: num(c.effective_rank),
        effectiveRankRatio: num(c.effective_rank_ratio),
        meanImpliedCorr: num(c.mean_implied_corr),
    };
}

/** Eigenvalues λ_k of the hybrid Laplacian at the last date, k = 1 … N. */
export function spectrumRows(res) {
    return arr(res?.spectrum?.lambda).map((v, i) => ({ k: i + 1, lambda: num(v) }));
}

/**
 * λ₂(t) and the low-band energy share over the reported history, with the
 * complement of the low share (mid + high bands together: the three bands
 * partition [0, 2], so the shares sum to 1). Sub-sampled, last date kept.
 */
export function historyRows(res, maxPoints = 600) {
    const h = res?.spectrum?.history || {};
    const dates = arr(h.dates);
    return sampledIndices(dates.length, maxPoints).map((i) => {
        const low = num(h.low_freq_share?.[i]);
        return {
            i,
            date: dates[i] ?? `#${i}`,
            gap: num(h.spectral_gap?.[i]),
            low,
            rest: low == null ? null : Math.min(1, Math.max(0, 1 - low)),
        };
    });
}

/** Band energy shares (low / mid / high) of the last date, or null. */
export function bandShareRow(res) {
    const b = res?.spectrum?.band_shares;
    if (!b) return null;
    const row = { label: "ultima data", low: num(b.low), mid: num(b.mid), high: num(b.high) };
    return row.low == null && row.mid == null && row.high == null ? null : row;
}

/** Per-asset columns of the payload (ASSET_COLUMNS order). */
export const ASSET_COLUMNS = [
    { key: "sigma", label: "σ̂ (scala EWMA)", title: "volatilità EWMA dell'asset alla data (scala S del modello), non il campo σ(z) del kernel", digits: 4 },
    { key: "idio_share", label: "quota idiosincratica", title: "ψ_i / (K_ii + ψ_i)", digits: 3 },
    { key: "mode1_contrib", label: "contributo al modo 1", title: "u²₁,i del primo autovettore della correlazione implicita", digits: 4 },
    { key: "centrality", label: "centralità", title: "grado d_i / Σ d_j della matrice di adiacenza media", digits: 4 },
    { key: "granger_out_share", label: "quota archi Granger uscenti", title: "quota degli archi BH di cui l'asset è sorgente", digits: 3 },
];

/** Kernel-field columns requested but not exported by the backend. */
export const MISSING_ASSET_COLUMNS = ["σ(z)", "log det Σ(z)", "anisotropia λ_max/λ_min di Σ(z)"];

/** Assets with the columns actually present (payload order). */
export function assetRows(res) {
    return arr(res?.assets).map((a, i) => {
        const r = { ticker: String(a?.ticker ?? `#${i}`) };
        ASSET_COLUMNS.forEach((c) => { r[c.key] = num(a?.[c.key]); });
        return r;
    });
}

/** Rows sorted by `key` descending, nulls last, stable; unknown key = as is. */
export function sortAssets(rows, key) {
    if (!key || !ASSET_COLUMNS.some((c) => c.key === key)) return rows;
    return rows
        .map((r, order) => ({ r, order }))
        .sort((x, y) => {
            const a = x.r[key];
            const b = y.r[key];
            if (a == null && b == null) return x.order - y.order;
            if (a == null) return 1;
            if (b == null) return -1;
            return b - a || x.order - y.order;
        })
        .map(({ r }) => r);
}

/** Which ASSET_COLUMNS have at least one finite value. */
export function presentAssetColumns(rows) {
    return ASSET_COLUMNS.filter((c) => rows.some((r) => r[c.key] != null));
}

/** Granger predictive edges after BH (payload order: by q). */
export function edgeRows(res) {
    return arr(res?.directions?.edges).map((e, i) => ({
        id: `${e?.source ?? "?"}→${e?.target ?? "?"}#${i}`,
        source: e?.source ?? null,
        target: e?.target ?? null,
        q: num(e?.q_value),
        effect: num(e?.effect_size),
        attribution: num(e?.attribution),
        lag: num(e?.lag),
        maxLag: num(e?.max_lag),
    }));
}

/** Global nogp.v1 entries with value, unit and status. */
export function featureRows(res) {
    const f = res?.features;
    if (!f) return [];
    const g = f.global || {};
    const st = f.statuses || {};
    const units = f.units || {};
    const names = [...new Set([...Object.keys(g), ...Object.keys(st)])];
    return names.map((name) => ({
        name,
        value: num(g[name]),
        unit: units[name] ?? null,
        status: st[name] ?? null,
    }));
}

/** Whether the payload carries a field used by a requested visualization. */
export function present(res) {
    return {
        spectrum: arr(res?.spectrum?.lambda).length > 0,
        history: arr(res?.spectrum?.history?.dates).length > 0,
        bands: bandShareRow(res) != null,
        assets: arr(res?.assets).length > 0,
        directions: res?.directions != null && Array.isArray(res.directions.edges),
        // never exported by analyze_checkpoint: see the module docstring
        adjacency: false,
        kernelField: false,
        evalReport: false,
    };
}
