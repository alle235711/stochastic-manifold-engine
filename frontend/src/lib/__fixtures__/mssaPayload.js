/**
 * Synthetic, internally consistent GET /api/mssa/analysis payload (log_price,
 * M = 3 channels, 60 dates, analysis window N = 40, L = 10) with Monte Carlo,
 * breaks (two alarm runs, the last one open), reconstruction and the mssa.v1 features. Shared by
 * lib/mssa.test.js and pages/quant/MssaPage.test.jsx.
 */

const CHANNELS = ["AAPL", "MSFT", "NVDA"];
const N_RAW = 60;
const N = 40;
const L = 10;

/** Business days from 2026-01-05 (UTC), ISO YYYY-MM-DD. */
function businessDates(n) {
    const out = [];
    const d = new Date(Date.UTC(2026, 0, 5));
    while (out.length < n) {
        const wd = d.getUTCDay();
        if (wd !== 0 && wd !== 6) out.push(d.toISOString().slice(0, 10));
        d.setUTCDate(d.getUTCDate() + 1);
    }
    return out;
}

const EIG = [50, 12, 11.5, 4, 2, 1.5, 1, 0.8, 0.6, 0.5, 0.4, 0.3];
const TOTAL = EIG.reduce((s, v) => s + v, 0) / 0.95;     // the 12 reported carry 95 %
const SHARE = EIG.map((v) => v / TOTAL);
const FREQ = [0, 0.1, 0.1, 0.05, 0.3, 0.25, 0.4, 0.15, 0.35, 0.45, 0.2, 0.5];
const KIND = ["trend", "oscillatory", "oscillatory", "noise", "noise", "noise", "noise", "noise",
    "noise", "noise", "noise", "noise"];

function wcorr(n) {
    return Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => {
        if (i === j) return 1;
        if ((i === 1 && j === 2) || (i === 2 && j === 1)) return -0.91;
        if (i === 5 && j === 7) return null;                       // NaN in the backend
        return Number((0.3 / (1 + Math.abs(i - j))).toFixed(4));
    }));
}

function series(m, f) {
    return Array.from({ length: N }, (_, t) => f(m, t));
}

export function mssaResult() {
    const dates = businessDates(N_RAW);
    const evalIdx = Array.from({ length: 30 }, (_, i) => 30 + i);
    const inAlarm = (i) => (i >= 10 && i <= 12) || i >= 25;         // the second run is still open
    const alarm = evalIdx.map((_, i) => (inAlarm(i) ? 1 : 0));
    const Z_ALARM = { 10: 2.4, 11: 2.6, 12: 2.1, 25: 2.2, 26: 2.5, 27: 2.9, 28: 3.1, 29: 3.35 };
    const z = evalIdx.map((_, i) => (i < 5 ? null : Z_ALARM[i] ?? Number((0.1 * (i % 7) - 0.3).toFixed(2))));
    const trend = CHANNELS.map((_, m) => series(m, (mm, t) => 4.5 + 0.1 * mm + 0.004 * t));
    const osc = CHANNELS.map((_, m) => series(m, (mm, t) => 0.02 * Math.sin((2 * Math.PI * t) / 10 + mm)));
    const signal = trend.map((row, m) => row.map((v, t) => v + osc[m][t]));
    const y = signal.map((row, m) => row.map((v, t) => v + 0.003 * Math.cos(1.7 * t + m)));
    const etaTrend = SHARE[0];
    const etaOsc = SHARE[1] + SHARE[2];
    const etaSignal = etaTrend + etaOsc;
    return {
        status: "ok",
        meta: {
            version: "mssa.v1", noise_method: "montecarlo", svd_driver: "gesdd",
            covariance_estimator: "broomhead_king", N_raw: N_RAW, N, M: 3, L, K: N - L + 1,
            n_classified: 12, k_star: 3, calibration_status: "uncalibrated", breaks_error: null,
            dropped: ["ZZZ"], as_of_date: null, first_date: dates[0], last_date: dates[N_RAW - 1], dates,
        },
        params: { window_length: L, transform: "log_price", standardize: "zscore", analysis_length: N, alpha: 0.05, n_surrogates: 199 },
        break_params: { base_length: 20, test_length: 10, gap: 0, break_rank: 3, break_stride: 1, z_window: 20, z_min_obs: 5, z_in: 2, z_out: 1, m: 3 },
        channels: CHANNELS,
        dimensions: { N, M: 3, L, K: N - L + 1, d: 30, numerical_rank: 30 },
        spectrum: {
            singular_values: EIG.map((v) => Math.sqrt(v * (N - L + 1))),
            eigenvalues: EIG, energy_share: SHARE, total_energy: TOTAL * (N - L + 1),
            dominant_freq: FREQ, period_bars: FREQ.map((f) => (f === 0 ? null : 1 / f)), kind: KIND,
            pairs: [[1, 2]], adjacent_wcorr: [0.1, 0.91, 0.2, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1],
            n_classified: 12, frequency_resolution: 1 / L,
        },
        signal_set: [0, 1, 2],
        k_signal: 3,
        energy: { eta_trend: etaTrend, eta_osc: etaOsc, eta_other: 0, eta_signal: etaSignal, eta_noise: 1 - etaSignal, eta_leading: SHARE[0] },
        monte_carlo: {
            lambda_data: EIG.slice(0, 8),
            lambda_null_quantile: [30, 10, 6, 5, 3, 2, 1.5, 1.2],
            p_value_own: [0.005, 0.01, 0.02, 0.4, 0.6, 0.7, 0.8, 0.9],
            p_value_data: [0.03, 0.04, 0.05, 0.3, 0.5, 0.6, 0.7, 0.8],
            k_signal: 3, alpha: 0.05, n_surrogates: 199,
            null_phi: [0.1, 0.05, -0.02], null_sigma: [0.012, 0.011, 0.02], integrated: true,
        },
        wcorr: wcorr(12),
        channel_signal_share: [0.62, 0.48, 0.71],
        mode1_loading_rel: [1.12, 0.79, 1.09],
        breaks: {
            eval_idx: evalIdx,
            S: evalIdx.map((_, i) => 1 + 0.05 * i),
            e_in: evalIdx.map(() => 0.8),
            e_out: evalIdx.map((_, i) => 0.8 - 0.01 * i),
            delta_explained: evalIdx.map((_, i) => 0.01 * i),
            delta_eta: evalIdx.map(() => 0),
            subspace_dist: evalIdx.map((_, i) => 0.05 + 0.002 * i),
            energy_ratio: evalIdx.map(() => 1.1),
            z,
            alarm_state: alarm,
            channel_contrib_last: [0.2, 0.5, 0.3],
            n_evaluated: 30, rank: 3, svd_fallback_idx: [], calibration_status: "uncalibrated",
        },
        reconstruction: { units: "log_price", channels: CHANNELS, y, trend, oscillatory: osc, signal },
        features: {
            schema: "mssa.v1", family: "risk_context",
            global: {
                mssa_signal_share: etaSignal, mssa_trend_share: etaTrend, mssa_osc_share: etaOsc,
                mssa_noise_share: 1 - etaSignal, mssa_n_signal: 3, mssa_leading_share: SHARE[0],
                mssa_dominant_period_bars: 10, mssa_break_s: 2.45, mssa_break_z: 3.35, mssa_break_alarm: 1,
                mssa_delta_explained: 0.29, mssa_subspace_dist: 0.108, mssa_energy_ratio: 1.1,
            },
            statuses: Object.fromEntries([
                "mssa_signal_share", "mssa_trend_share", "mssa_osc_share", "mssa_noise_share", "mssa_n_signal",
                "mssa_leading_share", "mssa_dominant_period_bars", "mssa_break_s", "mssa_break_z",
                "mssa_break_alarm", "mssa_delta_explained", "mssa_subspace_dist", "mssa_energy_ratio",
            ].map((k) => [k, "ok"])),
            labels: { structure: "strong", break: "alarm" },
            label_edges: { structure: { weak_below: 0.2, moderate_below: 0.5 }, calibration_status: "uncalibrated" },
            asset_schema: ["mssa_signal_share_i", "mssa_mode1_loading_rel_i", "mssa_break_contrib_i"],
            assets: {
                AAPL: { mssa_signal_share_i: 0.62, mssa_mode1_loading_rel_i: 1.12, mssa_break_contrib_i: 0.2 },
                MSFT: { mssa_signal_share_i: 0.48, mssa_mode1_loading_rel_i: 0.79, mssa_break_contrib_i: 0.5 },
                NVDA: { mssa_signal_share_i: 0.71, mssa_mode1_loading_rel_i: 1.09, mssa_break_contrib_i: 0.3 },
            },
            content_hash: "c706b0bd6f60ea4b2bbe87c2a2d3231db55910637fbcba92cc715732e724b585",
        },
        warnings: ["synthetic run warning"],
        caveats: ["M-SSA outputs are descriptive / advisory context, not trading signals."],
    };
}

/** Route envelope around mssaResult(). */
export function mssaPayload(result = mssaResult()) {
    return { status: "ok", module: "mssa", ticker: "AAPL", basket: [...CHANNELS, "ZZZ"], result };
}
