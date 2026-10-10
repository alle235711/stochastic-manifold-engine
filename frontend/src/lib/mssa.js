/**
 * mssa.js
 * ────────────────────────────────────────────────────────────────────────────
 * Pure view-model helpers for the M-SSA room (GET /api/mssa/analysis). They
 * only reshape the backend payload for Recharts / canvas, exactly like
 * lib/nonStationary.js: no statistic is recomputed here. Every non-finite
 * value becomes null so that NaN never reaches the DOM.
 */

import { num, sampledIndices } from "./nonStationary";

/** Global mssa.v1 fields in schema order (backend models/mssa/features.py). */
export const MSSA_GLOBAL_SCHEMA = [
    "mssa_signal_share", "mssa_trend_share", "mssa_osc_share", "mssa_noise_share",
    "mssa_n_signal", "mssa_leading_share", "mssa_dominant_period_bars",
    "mssa_break_s", "mssa_break_z", "mssa_break_alarm",
    "mssa_delta_explained", "mssa_subspace_dist", "mssa_energy_ratio",
];

/** Declared units of the global fields (MSSA_UNITS in features.py). */
export const MSSA_UNITS = {
    mssa_signal_share: "fraction", mssa_trend_share: "fraction", mssa_osc_share: "fraction",
    mssa_noise_share: "fraction", mssa_n_signal: "count", mssa_leading_share: "fraction",
    mssa_dominant_period_bars: "bars", mssa_break_s: "ratio", mssa_break_z: "robust_z",
    mssa_break_alarm: "flag", mssa_delta_explained: "fraction", mssa_subspace_dist: "fraction",
    mssa_energy_ratio: "ratio",
};

/** Component kinds in display order (classification of the backend). */
export const COMPONENT_KINDS = ["trend", "oscillatory", "signal_other", "noise"];

const arr = (v) => (Array.isArray(v) ? v : []);

/** Integer or null. */
const int = (v) => {
    const n = num(v);
    return n == null ? null : Math.round(n);
};

/** Headline numbers for the tiles and the info row. */
export function mssaSummary(res) {
    const meta = res?.meta || {};
    const dim = res?.dimensions || {};
    const e = res?.energy || {};
    const fg = res?.features?.global || {};
    const labels = res?.features?.labels || {};
    const bp = res?.break_params || {};
    const mc = res?.monte_carlo || null;
    const dates = arr(meta.dates);
    const N = int(dim.N ?? meta.N);
    return {
        kSignal: int(res?.k_signal),
        noiseMethod: meta.noise_method ?? null,
        etaSignal: num(e.eta_signal),
        etaTrend: num(e.eta_trend),
        etaOsc: num(e.eta_osc),
        etaOther: num(e.eta_other),
        etaNoise: num(e.eta_noise),
        etaLeading: num(e.eta_leading),
        dominantPeriod: num(fg.mssa_dominant_period_bars),
        structureLabel: labels.structure ?? null,
        breakLabel: labels.break ?? null,
        breakS: num(fg.mssa_break_s),
        breakZ: num(fg.mssa_break_z),
        alarm: int(fg.mssa_break_alarm),
        subspaceDist: num(fg.mssa_subspace_dist),
        N,
        M: int(dim.M ?? meta.M),
        L: int(dim.L ?? meta.L),
        K: int(dim.K ?? meta.K),
        d: int(dim.d),
        numericalRank: int(dim.numerical_rank),
        svdDriver: meta.svd_driver ?? null,
        firstDate: meta.first_date ?? null,
        lastDate: meta.last_date ?? null,
        analysisStart: N != null && N > 0 && dates.length >= N ? dates[dates.length - N] : null,
        calibrationStatus: meta.calibration_status ?? null,
        zIn: num(bp.z_in),
        zOut: num(bp.z_out),
        breakRank: int(bp.break_rank),
        alpha: num(mc?.alpha ?? res?.params?.alpha),
        nSurrogates: int(mc?.n_surrogates),
    };
}

/**
 * One row per reported component k (1-based): eigenvalue, energy share and
 * its running sum, Monte Carlo null quantile and p-values (tested components
 * only), kind, dominant period and membership of the signal set S.
 * `lambdaPlot` is λ when strictly positive (log axis), `signalMark` is λ for
 * the components in S (marker series).
 */
export function screeRows(res) {
    const sp = res?.spectrum || {};
    const mc = res?.monte_carlo || null;
    const S = new Set(arr(res?.signal_set).map(Number));
    const nTested = mc ? arr(mc.p_value_own).length : 0;
    let cum = 0;
    return arr(sp.eigenvalues).map((lam, i) => {
        const lambda = num(lam);
        const share = num(sp.energy_share?.[i]);
        if (share != null) cum += share;
        const freq = num(sp.dominant_freq?.[i]);
        const inSignal = S.has(i);
        return {
            k: i + 1,
            lambda,
            lambdaPlot: lambda != null && lambda > 0 ? lambda : null,
            share,
            cumShare: share != null ? cum : null,
            nullQ: num(mc?.lambda_null_quantile?.[i]),
            pOwn: num(mc?.p_value_own?.[i]),
            pData: num(mc?.p_value_data?.[i]),
            tested: i < nTested,
            kind: COMPONENT_KINDS.includes(sp.kind?.[i]) ? sp.kind[i] : "noise",
            freq,
            period: num(sp.period_bars?.[i]),
            periodInfinite: freq === 0,
            inSignal,
            signalMark: inSignal && lambda != null && lambda > 0 ? lambda : null,
        };
    });
}

/** Single stacked row: trend / oscillatory / other signal / noise shares. */
export function energyRows(res) {
    const e = res?.energy;
    if (!e) return [];
    return [{
        label: "η",
        trend: num(e.eta_trend),
        osc: num(e.eta_osc),
        other: num(e.eta_other),
        noise: num(e.eta_noise),
    }];
}

/** |ρ_w| as a row-major Float64Array; missing / non-finite cells stay NaN. */
export function wcorrMatrix(res) {
    const w = arr(res?.wcorr);
    const rows = w.length;
    const cols = rows ? arr(w[0]).length : 0;
    const abs = new Float64Array(rows * cols);
    for (let i = 0; i < rows; i += 1) {
        for (let j = 0; j < cols; j += 1) {
            const v = num(w[i]?.[j]);
            abs[i * cols + j] = v == null ? NaN : Math.abs(v);
        }
    }
    return { rows, cols, abs };
}

/**
 * Break statistics at the evaluated instants, dated through
 * meta.dates[eval_idx], sub-sampled to at most ~maxPoints (last kept).
 */
export function breakRows(res, maxPoints = 600) {
    const b = res?.breaks;
    if (!b) return [];
    const dates = arr(res?.meta?.dates);
    const idx = arr(b.eval_idx);
    return sampledIndices(idx.length, maxPoints).map((i) => {
        const t = int(idx[i]);
        return {
            date: (t != null ? dates[t] : null) ?? (t != null ? `t=${t}` : `#${i}`),
            t,
            S: num(b.S?.[i]),
            z: num(b.z?.[i]),
            alarm: int(b.alarm_state?.[i]) === 1 ? 1 : 0,
            delta: num(b.delta_explained?.[i]),
            dist: num(b.subspace_dist?.[i]),
            ratio: num(b.energy_ratio?.[i]),
        };
    });
}

/** Contiguous runs of rows with alarm === 1, as {start, end, n} on `date`. */
export function alarmSegments(rows) {
    const out = [];
    let cur = null;
    arr(rows).forEach((r) => {
        if (r.alarm === 1) {
            if (cur) {
                cur.end = r.date;
                cur.n += 1;
            } else {
                cur = { start: r.date, end: r.date, n: 1 };
            }
        } else if (cur) {
            out.push(cur);
            cur = null;
        }
    });
    if (cur) out.push(cur);
    return out;
}

/**
 * Per channel: signal share ζ, mode-1 loading ℓ (mean 1) and break-residual
 * contribution c_m; sorted by c_m descending, nulls last (stable).
 */
export function channelRows(res) {
    const chans = arr(res?.channels);
    const zeta = arr(res?.channel_signal_share);
    const load = arr(res?.mode1_loading_rel);
    const contribLast = arr(res?.breaks?.channel_contrib_last);
    const assets = res?.features?.assets || {};
    const rows = chans.map((ticker, i) => ({
        ticker,
        zeta: num(zeta[i]),
        loading: num(load[i]),
        contrib: num(contribLast[i] ?? assets[ticker]?.mssa_break_contrib_i),
        order: i,
    }));
    rows.sort((a, b) => {
        if (a.contrib == null && b.contrib == null) return a.order - b.order;
        if (a.contrib == null) return 1;
        if (b.contrib == null) return -1;
        return b.contrib - a.contrib || a.order - b.order;
    });
    return rows.map(({ order, ...r }) => r);
}

/**
 * Observed y, signal, trend and oscillatory part of one channel on the
 * analysis window (transformed units) with noise = y − signal; dates are the
 * last N entries of meta.dates. Empty when the reconstruction is absent or
 * the channel unknown (null channel → the first one).
 */
export function reconstructionRows(res, channel, maxPoints = 600) {
    const rec = res?.reconstruction;
    if (!rec) return [];
    const chans = arr(rec.channels);
    const m = channel == null ? 0 : chans.indexOf(channel);
    if (m < 0 || m >= chans.length) return [];
    const y = arr(rec.y?.[m]);
    const n = y.length;
    const dates = arr(res?.meta?.dates);
    const off = dates.length - n;
    return sampledIndices(n, maxPoints).map((t) => {
        const yy = num(y[t]);
        const sig = num(rec.signal?.[m]?.[t]);
        return {
            date: (off >= 0 ? dates[off + t] : null) ?? `t=${t}`,
            y: yy,
            trend: num(rec.trend?.[m]?.[t]),
            signal: sig,
            osc: num(rec.oscillatory?.[m]?.[t]),
            noise: yy != null && sig != null ? yy - sig : null,
        };
    });
}

/** The 13 global mssa.v1 entries with value, unit and status. */
export function featureRows(res) {
    const f = res?.features;
    if (!f) return [];
    const g = f.global || {};
    const st = f.statuses || {};
    const extra = Object.keys(g).filter((k) => !MSSA_GLOBAL_SCHEMA.includes(k));
    return [...MSSA_GLOBAL_SCHEMA, ...extra]
        .filter((name) => name in g || name in st)
        .map((name) => ({
            name,
            value: num(g[name]),
            unit: MSSA_UNITS[name] ?? null,
            status: st[name] ?? null,
        }));
}

/**
 * Structural-break badge of the latest evaluated instant, from the
 * backend's own fields (no statistic recomputed): the last alarm_state of
 * result.breaks (or mssa_break_alarm), the last z against break_params.z_in
 * (or mssa_break_z) and features.labels.break.
 *   alarm_state = 1            -> "alarm"    (ALLARME)
 *   z >= z_in                  -> "elevated" (ELEVATO)
 *   otherwise                  -> "normal"   (NORMALE)
 *   breaks absent / breaks_error / no z at all -> "na" (N/D) with a reason
 * The thresholds are declared presets: the badge is always "uncalibrated".
 */
export function breakBadge(res) {
    const err = res?.meta?.breaks_error;
    const b = res?.breaks;
    if (err) return { state: "na", reason: String(err) };
    if (!b) return { state: "na", reason: "serie dei break assente nel payload" };
    const alarms = arr(b.alarm_state);
    const zs = arr(b.z);
    const g = res?.features?.global || {};
    const lastAlarm = alarms.length ? int(alarms[alarms.length - 1]) : int(g.mssa_break_alarm);
    const lastZ = zs.length ? num(zs[zs.length - 1]) : num(g.mssa_break_z);
    const zIn = num(res?.break_params?.z_in);
    const label = res?.features?.labels?.break ?? null;
    const base = { z: lastZ, zIn, label };
    if (lastAlarm === 1 || label === "alarm") return { ...base, state: "alarm" };
    if (label === "elevated" || (lastZ != null && zIn != null && lastZ >= zIn)) return { ...base, state: "elevated" };
    if (lastZ == null && label == null) return { ...base, state: "na", reason: "z non definito all'ultima data" };
    return { ...base, state: "normal" };
}

/** k* (size of S) and the right edge of S (largest 1-based index in S). */
export function rankMarkers(res) {
    const S = arr(res?.signal_set).map(Number).filter((v) => Number.isInteger(v) && v >= 0);
    return {
        kStar: int(res?.k_signal),
        sBoundary: S.length ? Math.max(...S) + 1 : null,
        sSize: S.length,
    };
}
