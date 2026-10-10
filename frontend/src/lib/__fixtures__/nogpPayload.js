/**
 * Synthetic /api/neural-operator-gp/analysis payloads with the exact shape of
 * services/neural_operator_gp_service.py: analyze_checkpoint() (status ok)
 * and degraded() (no ML extra, no checkpoint). Numbers are made up; the keys
 * are the backend's. Shared by lib/neuralOperators.test.js and
 * NeuralOperatorsPage.test.jsx.
 */

const TICKERS = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"];
const CAVEATS = [
    "Overfitting risk is high: see the reported ratio of parameters to observations (T x N).",
    "Granger directions are predictive, not causal; the Orca structural causal model is not implemented.",
];
const CLI = "python -m services.neural_operator_gp_service train --symbols-file agent/universe_v2.csv --as-of YYYY-MM-DD";

const dates = (n) => Array.from({ length: n }, (_, i) => {
    const d = new Date(Date.UTC(2026, 6, 1 + i));
    return d.toISOString().slice(0, 10);
});

export function okPayload() {
    const hd = dates(63);
    return {
        status: "ok",
        module: "neural_operator_gp",
        ticker: "BBB",
        result: {
            status: "ok",
            meta: {
                version: "nogp.v1", checkpoint: "ab12cd34ef", params_hash: "f00d",
                trained_as_of: "2026-06-30", trained_data_sha256: "beef",
                n_seeds: 5, n_assets: 6, first_date: "2024-07-01", last_date: "2026-09-30",
                params_per_observation: 0.42, calibration_status: "uncalibrated",
                evaluated: true, in_sample: false,
            },
            tickers: TICKERS,
            spectrum: {
                lambda: [0, 0.31, 0.74, 1.02, 1.37, 1.66],
                spectral_gap: 0.31,
                band_shares: { low: 0.62, mid: 0.25, high: 0.13 },
                history: {
                    dates: hd,
                    spectral_gap: hd.map((_, i) => 0.25 + 0.001 * i),
                    low_freq_share: hd.map((_, i) => (i === 10 ? null : 0.5 + 0.002 * i)),
                },
            },
            covariance: { effective_rank: 3.6, effective_rank_ratio: 0.6, mean_implied_corr: 0.41 },
            assets: TICKERS.map((t, i) => ({
                ticker: t,
                idio_share: 0.2 + 0.05 * i,
                mode1_contrib: [0.3, 0.25, 0.15, 0.12, 0.1, 0.08][i],
                centrality: [0.2, 0.18, 0.17, 0.16, 0.15, 0.14][i],
                granger_out_share: i === 5 ? null : [0.5, 0.25, 0.25, 0, 0][i],
                sigma: 0.012 + 0.001 * i,
            })),
            features: {
                schema: "nogp.v1", family: "risk_context",
                global: {
                    nogp_spectral_gap: 0.31, nogp_low_freq_share: 0.62, nogp_effective_rank_ratio: 0.6,
                    nogp_mean_implied_corr: 0.41, nogp_intraday_mahalanobis_p: null, nogp_intraday_low_freq_share: null,
                },
                statuses: {
                    nogp_spectral_gap: "ok", nogp_low_freq_share: "ok", nogp_effective_rank_ratio: "ok",
                    nogp_mean_implied_corr: "ok", nogp_intraday_mahalanobis_p: "unavailable", nogp_intraday_low_freq_share: "unavailable",
                },
                units: {
                    nogp_spectral_gap: "eigenvalue", nogp_low_freq_share: "fraction", nogp_effective_rank_ratio: "fraction",
                    nogp_mean_implied_corr: "correlation", nogp_intraday_mahalanobis_p: "p_value", nogp_intraday_low_freq_share: "fraction",
                },
                asset_schema: ["nogp_idio_share_i", "nogp_mode1_contrib_i", "nogp_centrality_i", "nogp_granger_out_share_i"],
                granger_status: "ok",
                assets: {},
                content_hash: "c0ffee",
            },
            directions: {
                edges: [
                    { source: "AAA", target: "BBB", lag: 1, max_lag: 2, q_value: 0.012, effect_size: 0.034, attribution: 0.21, kind: "granger_predictive_direction" },
                    { source: "CCC", target: "AAA", lag: 1, max_lag: 2, q_value: 0.071, effect_size: 0.018, attribution: null, kind: "granger_predictive_direction" },
                ],
                label: "granger_predictive_direction",
                note: "predictive (Granger) directions on the test block; not interventional causality",
            },
            warnings: [],
            caveats: CAVEATS,
            focus_asset: null,
        },
    };
}

/** ok payload without every optional field (no directions, no history, no bands). */
export function sparsePayload() {
    const p = okPayload();
    const r = p.result;
    r.directions = null;
    r.spectrum = { lambda: r.spectrum.lambda, spectral_gap: null };
    r.covariance = null;
    r.assets = r.assets.map(({ ticker, sigma }) => ({ ticker, sigma }));
    r.features = null;
    r.meta = { version: "nogp.v1" };
    r.warnings = ["no out-of-sample evaluation in this checkpoint: no directions"];
    return p;
}

export function degradedNoCheckpoint() {
    return {
        status: "ok",
        module: "neural_operator_gp",
        ticker: "SPY",
        result: {
            status: "degraded",
            reason: `no trained checkpoint for these symbols and parameters (key 0123abcd): run \`${CLI}\``,
            warnings: [`no trained checkpoint for these symbols and parameters (key 0123abcd): run \`${CLI}\``],
            spectrum: null, covariance: null, assets: null, features: null, directions: null,
            caveats: CAVEATS,
            symbols: TICKERS,
        },
    };
}

export function degradedNoML() {
    const reason = "torch/gpytorch not installed (backend/requirements-ml.txt)";
    return {
        status: "ok",
        module: "neural_operator_gp",
        ticker: "SPY",
        result: {
            status: "degraded", reason, warnings: [reason],
            spectrum: null, covariance: null, assets: null, features: null, directions: null,
            caveats: CAVEATS,
        },
    };
}

export const NOGP_CLI = CLI;
