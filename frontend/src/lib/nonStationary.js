/**
 * nonStationary.js
 * ────────────────────────────────────────────────────────────────────────────
 * Pure view-model helpers for the non-stationary dynamics rooms (wavelet CWT,
 * rough volatility, quantum dynamics). They only reshape the backend payloads
 * for Recharts / canvas; no statistics are recomputed here.
 */

/** Finite number or null. */
export const num = (v) => (v == null || !Number.isFinite(Number(v)) ? null : Number(v));

/** Stride so that at most `maxPoints` of `n` samples are drawn (≥ 1). */
export function strideFor(n, maxPoints = 600) {
    if (!n || n <= maxPoints) return 1;
    return Math.ceil(n / maxPoints);
}

/** Indices 0, s, 2s, … always including the last sample. */
export function sampledIndices(n, maxPoints = 600) {
    const s = strideFor(n, maxPoints);
    const out = [];
    for (let i = 0; i < n; i += s) out.push(i);
    if (n > 0 && out[out.length - 1] !== n - 1) out.push(n - 1);
    return out;
}

// ─────────────────────────────────────────────────────────────────────────────
// Wavelet CWT
// ─────────────────────────────────────────────────────────────────────────────

/** Global wavelet spectrum vs period with the AR(1) 95 % / 99 % thresholds. */
export function waveletGlobalSeries(res) {
    const periods = res?.periods || [];
    const gs = res?.global_spectrum || {};
    return periods.map((p, i) => ({
        period: num(p),
        power: num(gs.power?.[i]),
        thr95: num(gs.threshold95?.[i]),
        thr99: num(gs.threshold99?.[i]),
    }));
}

/** Band keys in payload order, e.g. ["2-8", "8-32", "32-128"]. */
export const waveletBandKeys = (res) => Object.keys(res?.band_variance || {});

/**
 * Time rows for the band variances, the first ridge and the shock index.
 * `t` is the session index (0 = oldest) because the CWT payload has no dates.
 */
export function waveletTimeRows(res, maxPoints = 600) {
    const n = res?.diagnostics?.N || 0;
    const bands = waveletBandKeys(res);
    const ridge = (res?.ridges || [])[0] || null;
    const shock = res?.shock_index || {};
    return sampledIndices(n, maxPoints).map((t) => {
        const row = { t };
        bands.forEach((b) => { row[`band_${b}`] = num(res.band_variance[b]?.series?.[t]); });
        const per = num(ridge?.period_grid?.[t]);
        const sig = ridge?.sig95?.[t] === true;
        row.ridge = per;
        row.ridgeSig = sig ? per : null;
        row.shock = num(shock.intensity?.[t]);
        row.shockSig = num(shock.significant_fraction?.[t]);
        return row;
    });
}

/**
 * Scalogram as a row-major matrix of power / threshold95 (≥ 1 ⇒ significant
 * at 95 % pointwise), rows = scales (small periods first), with a mask that is
 * true inside the cone of influence (edge-affected cells).
 */
export function scalogramMatrix(res) {
    const power = res?.power || [];
    const thr = res?.threshold95 || [];
    const ranges = res?.valid_range || [];
    const rows = power.length;
    const cols = rows ? power[0].length : 0;
    const ratio = new Float32Array(rows * cols);
    const coi = new Uint8Array(rows * cols);
    let max = 0;
    for (let j = 0; j < rows; j += 1) {
        const t95 = num(thr[j]);
        const [lo, hi] = ranges[j] || [0, cols - 1];
        for (let t = 0; t < cols; t += 1) {
            const p = num(power[j][t]);
            const r = p == null || !t95 ? NaN : p / t95;
            ratio[j * cols + t] = r;
            if (Number.isFinite(r) && r > max) max = r;
            coi[j * cols + t] = t < lo || t > hi ? 1 : 0;
        }
    }
    return { rows, cols, ratio, coi, max };
}

/** Headline numbers for the tiles. */
export function waveletSummary(res) {
    const d = res?.diagnostics || {};
    const ridge = (res?.ridges || [])[0] || null;
    const gs = waveletGlobalSeries(res);
    const peak = gs.reduce((best, r) => (r.power != null && (!best || r.power > best.power) ? r : best), null);
    const significant = gs.filter((r) => r.power != null && r.thr95 != null && r.power > r.thr95);
    return {
        N: d.N ?? null,
        J: d.J ?? null,
        alpha: num(d.alpha),
        varianceCaptured: num(d.variance_captured_window),
        reconstructionError: num(d.reconstruction_error),
        ridgeSignificant: num(ridge?.frac_significant95),
        peakPeriod: peak ? peak.period : null,
        nSignificantPeriods: significant.length,
    };
}

// ─────────────────────────────────────────────────────────────────────────────
// Rough volatility
// ─────────────────────────────────────────────────────────────────────────────

/** Daily rows: trailing H_ret ± 1.96·SE, identifiable H_vol, z-scores, states. */
export function roughRows(res, maxPoints = 700) {
    const dates = res?.meta?.dates || [];
    const n = res?.n_days || dates.length;
    const hr = res?.H_ret?.trailing || {};
    const hv = res?.H_vol?.trailing || {};
    const rr = res?.regimes?.H_ret || {};
    const rvol = res?.regimes?.H_vol || {};
    return sampledIndices(n, maxPoints).map((i) => {
        const h = num(hr.H?.[i]);
        const se = num(hr.se?.[i]);
        const vid = hv.identifiable?.[i] === true;
        const hvv = num(hv.H?.[i]);
        return {
            i,
            date: dates[i] ?? String(i),
            hRet: h,
            hRetBand: h != null && se != null ? [h - 1.96 * se, h + 1.96 * se] : null,
            hVol: vid ? hvv : null,
            hVolUnident: !vid ? hvv : null,
            zRet: num(rr.z?.[i]),
            zVol: num(rvol.z?.[i]),
            stateRet: rr.state?.[i] ?? null,
            stateVol: rvol.state?.[i] ?? null,
        };
    });
}

/** Last non-null value of an array (or null). */
export function lastFinite(arr) {
    if (!Array.isArray(arr)) return null;
    for (let i = arr.length - 1; i >= 0; i -= 1) {
        const v = num(arr[i]);
        if (v != null) return v;
    }
    return null;
}

/** Headline numbers: global estimates, horizon factors, alarms, MDD. */
export function roughSummary(res) {
    const hg = res?.H_ret?.global || {};
    const vg = res?.H_vol?.global?.theoretical || {};
    const hf = res?.metrics?.horizon_factor || {};
    const rr = res?.regimes?.H_ret || {};
    const rv = res?.regimes?.H_vol || {};
    const lastState = (st) => (Array.isArray(st) && st.length ? st[st.length - 1] : null);
    return {
        hRet: num(hg.H),
        hRetSe: num(hg.se),
        hVol: num(vg.H),
        hVolSe: num(vg.se),
        hVolIdentifiable: vg.identifiable === true,
        hVolSnr: num(vg.snr),
        factor5: num(hf["5"]?.factor),
        factor21: num(hf["21"]?.factor),
        factor21Ci: hf["21"]?.ci95 || null,
        volOfVol: num(res?.metrics?.vol_of_vol?.nu),
        mddRet: num(res?.mdd?.H_ret),
        mddVol: num(res?.mdd?.H_vol),
        zIn: num(res?.regimes?.thresholds?.z_in),
        stateRet: lastState(rr.state),
        stateVol: lastState(rv.state),
        hRefVol: num(rv.h_ref),
        hRetLast: lastFinite(res?.H_ret?.trailing?.H),
        segments: [
            ...(rr.segments || []).map((s) => ({ ...s, series: "H_ret" })),
            ...(rv.segments || []).map((s) => ({ ...s, series: "H_vol" })),
        ],
    };
}

// ─────────────────────────────────────────────────────────────────────────────
// Quantum dynamics
// ─────────────────────────────────────────────────────────────────────────────

/** Per-day rows: tracked adiabatic energies E0…E(k−1), gaps, fidelity, work. */
export function quantumRows(res, maxPoints = 600) {
    const ad = res?.adiabatic || {};
    const energies = ad.energies || [];
    const n = energies.length;
    const nTrack = ad.n_track || (energies[0] ? energies[0].length : 0);
    const fk = res?.feynman_kac?.ground_fidelity || [];
    const work = res?.work || {};
    return sampledIndices(n, maxPoints).map((d) => {
        const row = { n: d };
        for (let k = 0; k < nTrack; k += 1) row[`E${k}`] = num(energies[d]?.[k]);
        row.gap = num(ad.instantaneous_gap?.[d]);
        row.A = num(ad.A?.[d]);
        row.fidelity = num(ad.ground_fidelity?.[d]);
        row.fkFidelity = num(fk[d]);
        row.W = num(work.W?.[d]);
        row.Wcum = num(work.cumulative?.[d]);
        row.pr = num(res?.participation_ratio?.[d]);
        return row;
    });
}

/** Top-k vertices by mean population and their per-day populations. */
export function topPopulations(res, k = 5, maxPoints = 600) {
    const pops = res?.populations || [];
    const labels = res?.meta?.labels || [];
    if (!pops.length) return { labels: [], rows: [] };
    const nV = pops[0].length;
    const means = Array.from({ length: nV }, (_, v) =>
        pops.reduce((s, row) => s + (num(row[v]) || 0), 0) / pops.length);
    const order = means.map((m, v) => [m, v]).sort((a, b) => b[0] - a[0]).slice(0, k);
    const top = order.map(([, v]) => ({ v, label: labels[v] ?? `v${v}` }));
    const rows = sampledIndices(pops.length, maxPoints).map((d) => {
        const row = { n: d };
        top.forEach(({ v, label }) => { row[label] = num(pops[d][v]); });
        return row;
    });
    return { labels: top.map((t) => t.label), rows };
}

/** Headline numbers for the tiles. */
export function quantumSummary(res) {
    const meta = res?.meta || {};
    const ad = res?.adiabatic || {};
    const crossings = ad.near_crossings || [];
    const gaps = (ad.instantaneous_gap || []).map(num).filter((v) => v != null);
    return {
        N: meta.N ?? null,
        nVertices: meta.N_v ?? null,
        Tdyn: meta.T_dyn ?? null,
        nu: num(meta.nu),
        lambda2: num(meta.lambda2),
        nCrossings: crossings.length,
        minGap: gaps.length ? Math.min(...gaps) : null,
        lastFidelity: lastFinite(ad.ground_fidelity),
        aThreshold: num(ad.a_threshold),
        unitarity: num(res?.diagnostics?.cumulative_unitarity),
        workResidual: num(res?.work?.relative_residual),
    };
}
