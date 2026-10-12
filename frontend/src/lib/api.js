import axios from "axios";
import { quantizeSentiment } from "./sentiment";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "http://localhost:8000";
export const API = `${BACKEND_URL}/api`;

/** WebSocket origin derived from the backend URL (http→ws, https→wss). */
export const WS_BASE = BACKEND_URL.replace(/^http/, "ws");

/** Build the unified market-stream WebSocket URL for a ticker. */
export const marketStreamUrl = (ticker) =>
    `${WS_BASE}/ws/market-stream/${encodeURIComponent(ticker)}`;

/**
 * Fetch market data + metrics for a given ticker and period.
 * @param {string} ticker  Yahoo Finance ticker symbol
 * @param {"1y"|"2y"|"5y"|"max"} period
 */
export async function fetchMarketData(ticker, period = "2y") {
    const { data } = await axios.get(`${API}/market/data`, {
        params: { ticker, period },
        timeout: 30000,
    });
    return data;
}

/**
 * Full OHLCV candles + live last price (Yahoo history + hybrid quote).
 */
export async function fetchMarketOhlc(ticker, period = "2y") {
    const { data } = await axios.get(`${API}/market/ohlc`, {
        params: { ticker, period },
        timeout: 45000,
    });
    return data;
}

// ---------------------------------------------------------------------------
// User-scoped endpoints (watchlist + broker keys).
// ---------------------------------------------------------------------------
const USER_TIMEOUT = 15000;

export async function getWatchlist(userId) {
    const { data } = await axios.get(`${API}/user/watchlist`, {
        params: { user_id: userId },
        timeout: USER_TIMEOUT,
    });
    return data;
}

export async function addWatchlistTicker(userId, ticker) {
    const { data } = await axios.post(
        `${API}/user/watchlist`,
        { user_id: userId, ticker },
        { timeout: USER_TIMEOUT },
    );
    return data;
}

export async function removeWatchlistTicker(userId, ticker) {
    const { data } = await axios.delete(`${API}/user/watchlist`, {
        params: { user_id: userId, ticker },
        timeout: USER_TIMEOUT,
    });
    return data;
}

export async function getBrokerKeys(userId) {
    const { data } = await axios.get(`${API}/user/broker-keys`, {
        params: { user_id: userId },
        timeout: USER_TIMEOUT,
    });
    return data;
}

export async function saveBrokerKeys(userId, payload) {
    const { data } = await axios.post(
        `${API}/user/broker-keys`,
        { user_id: userId, ...payload },
        { timeout: USER_TIMEOUT },
    );
    return data;
}

export async function deleteBrokerKeys(userId) {
    const { data } = await axios.delete(`${API}/user/broker-keys`, {
        params: { user_id: userId },
        timeout: USER_TIMEOUT,
    });
    return data;
}

/**
 * Fetch support/resistance probability matrix.
 */
export async function fetchSupportMatrix(ticker, period = "2y", params = {}) {
    const { data } = await axios.get(`${API}/market/support-matrix`, {
        params: { ticker, period, ...params },
        timeout: 60000,
    });
    return data;
}

// ---------------------------------------------------------------------------
// Topological Data Analysis (TDA) endpoints
// ---------------------------------------------------------------------------
const TDA_TIMEOUT = 120000; // TDA computations can be heavy

/**
 * FNN / Cao embedding dimension estimation.
 * Returns { status, module, data: { d_recommended, d_star_kennel, d_star_cao,
 *   tau_used, chart_fnn:[{d,fnn_pct,label}], chart_cao:[{d,E1,Estar}],
 *   summary:{interpretation,warning} }, warnings }
 */
export async function fetchTdaFnn(ticker, period = "1y", { interval = "1d", d_max = 10 } = {}) {
    const { data } = await axios.get(`${API}/tda/fnn`, {
        params: { ticker, period, interval, d_max },
        timeout: TDA_TIMEOUT,
    });
    return data;
}

/**
 * Mapper graph analysis.
 * Returns { status, module, data: { graph:{nodes:[{id,size,color,pts}],edges:[{source,target}]},
 *   meta:{n_nodes,n_edges,filter,d_used,tau_used,color_range:[min,max]},
 *   filter_series:[...] }, warnings }
 */
export async function fetchTdaMapper(ticker, period = "1y", params = {}) {
    const {
        interval = "1d",
        d = 4,
        tau = 3,
        filter_type = "pca1",
        n_cubes = 10,
        overlap_pct = 0.5,
        cluster_algo = "single",
    } = params;
    const { data } = await axios.get(`${API}/tda/mapper`, {
        params: { ticker, period, interval, d, tau, filter_type, n_cubes, overlap_pct, cluster_algo },
        timeout: TDA_TIMEOUT,
    });
    return data;
}

/**
 * Full TDA pipeline: topology series + persistence diagrams + GBM simulations.
 * Returns { status, module, data: { topology_series:[{t,Pi_H0,Pi_H1,E_H0,E_H1,beta_0,beta_1,eta_0,eta_1,regime}],
 *   persistence_diagrams:[...], simulations:{"t_idx":{paths_summary:{mean,q05,q95,std}}},
 *   meta:{n_timesteps,tau_used,n_sparse,windows_sampled} }, warnings }
 */
// ---------------------------------------------------------------------------
// Ensemble SDE Forecast
// ---------------------------------------------------------------------------
// 90s safety margin (not the primary fix - see FIX 1/2 in the timeout
// investigation: a single request takes ~50-60s; this just tolerates some
// extra load without masking a future regression).
const FORECAST_TIMEOUT = 90000;

/**
 * Ensemble SDE forecast: GBM + OU + Jump-diffusion with particle filtering.
 * Returns { status, module, ticker, period, result: {
 *   meta, predictive_distribution, trajectories, support_violation,
 *   dynamic_var, risk_scenarios, particle_filter, gbm: { mean, q05, q95 }
 * }}
 */
export async function fetchEnsembleSdeForecast(ticker, period = "2y", params = {}) {
    const {
        rolling_window = 60,
        n_particles = 300,
        n_paths = 2000,
        forecast_horizon = 20,
        var_alpha = 0.05,
        include_support = true,
        signal,
    } = params;
    const { data } = await axios.get(`${API}/forecast/ensemble-sde`, {
        params: {
            ticker,
            period,
            rolling_window,
            n_particles,
            n_paths,
            forecast_horizon,
            var_alpha,
            include_support,
        },
        timeout: FORECAST_TIMEOUT,
        signal,
    });
    return data;
}

// ---------------------------------------------------------------------------
// Paper Trading engine (PaperBroker) — Part 2
// ---------------------------------------------------------------------------
const PAPER_TIMEOUT = 20000;

/**
 * Submit a paper order to the backend PaperBroker. The fill price is the live
 * mark from the hybrid WebSocket feed (for market orders).
 * @param {{ticker:string, side:"buy"|"sell", quantity:number,
 *          order_type?:"market"|"limit"|"stop", limit_price?:number|null}} order
 */
export async function executePaperOrder(order) {
    const { data } = await axios.post(`${API}/execute`, order, { timeout: PAPER_TIMEOUT });
    return data;
}

/** Fetch the live-marked simulated portfolio. */
export async function getPaperPortfolio() {
    const { data } = await axios.get(`${API}/paper/portfolio`, { timeout: PAPER_TIMEOUT });
    return data;
}

/** Recent paper orders (blotter). */
export async function getPaperOrders(limit = 50) {
    const { data } = await axios.get(`${API}/paper/orders`, {
        params: { limit },
        timeout: PAPER_TIMEOUT,
    });
    return data;
}

/** Reset the simulated portfolio to its initial cash. */
export async function resetPaperPortfolio() {
    const { data } = await axios.post(`${API}/paper/reset`, {}, { timeout: PAPER_TIMEOUT });
    return data;
}

// ---------------------------------------------------------------------------
// Sheaf Cohomology (Model 10)
// ---------------------------------------------------------------------------
const SHEAF_TIMEOUT = 90000;

/**
 * Čech cohomology H¹ of market-data sheaf over peer nerve cover.
 * Returns { status, module, ticker, result: { nodes, edges, cocycles, series, metrics, meta } }
 */
export async function fetchSheafCohomology(ticker, { days = 30, horizon = "medium", connectivity } = {}) {
    const params = { ticker, days, horizon };
    if (connectivity != null) params.connectivity = connectivity;
    const { data } = await axios.get(`${API}/sheaf/cohomology`, {
        params,
        timeout: SHEAF_TIMEOUT,
    });
    return data;
}

// ---------------------------------------------------------------------------
// Geometry models (Clique, Affine Scheme, Hodge, Quantum Graph)
// ---------------------------------------------------------------------------
const GEOMETRY_TIMEOUT = 90000;

export async function fetchTdaClique(ticker, { days = 90, horizon = "medium", n_peers = 10 } = {}) {
    const { data } = await axios.get(`${API}/tda/clique`, {
        params: { ticker, days, horizon, n_peers },
        timeout: GEOMETRY_TIMEOUT,
    });
    return data;
}

export async function fetchAffineScheme(ticker, { days = 120, horizon = "medium" } = {}) {
    const { data } = await axios.get(`${API}/algebra/scheme`, {
        params: { ticker, days, horizon },
        timeout: GEOMETRY_TIMEOUT,
    });
    return data;
}

export async function fetchHodgeDecompose(ticker, { days = 60, horizon = "medium", n_assets = 8 } = {}) {
    const { data } = await axios.get(`${API}/hodge/decompose`, {
        params: { ticker, days, horizon, n_assets },
        timeout: GEOMETRY_TIMEOUT,
    });
    return data;
}

export async function fetchQuantumGraphSpectrum(ticker, { days = 180, horizon = "medium", n_assets = 30 } = {}) {
    const { data } = await axios.get(`${API}/spectral/quantum-graph`, {
        params: { ticker, days, horizon, n_assets },
        timeout: GEOMETRY_TIMEOUT,
    });
    return data;
}

/**
 * Schrödinger operator on the correlation metric graph (Kirchhoff–Neumann).
 * `symbols` (array) overrides the peer basket. `Lambda` keeps its exact
 * capitalisation for the backend query alias. Undefined options are omitted.
 */
export async function fetchMetricGraph(
    ticker,
    { symbols, nPeers, lambda, m, k, lookbackDays, mpClip, potentialMode } = {},
) {
    const params = { ticker };
    if (symbols !== undefined) params.symbols = Array.isArray(symbols) ? symbols.join(",") : symbols;
    if (nPeers !== undefined) params.n_peers = nPeers;
    if (lambda !== undefined) params.Lambda = lambda;
    if (m !== undefined) params.m = m;
    if (k !== undefined) params.k = k;
    if (lookbackDays !== undefined) params.lookback_days = lookbackDays;
    if (mpClip !== undefined) params.mp_clip = mpClip;
    if (potentialMode !== undefined) params.potential_mode = potentialMode;
    const { data } = await axios.get(`${API}/spectral/metric-graph`, {
        params,
        timeout: 180000,
    });
    return data;
}

// ---------------------------------------------------------------------------
// Non-stationary dynamics (wavelet CWT, rough volatility, quantum dynamics)
// and the PDE surface / regime rooms. Undefined options are omitted so the
// backend defaults apply.
// ---------------------------------------------------------------------------
const NONSTATIONARY_TIMEOUT = 180000;

/** Keep only the defined entries of a {queryName: value} map. */
function definedParams(entries) {
    const out = {};
    Object.entries(entries).forEach(([k, v]) => {
        if (v !== undefined && v !== null) out[k] = v;
    });
    return out;
}

/** Morlet CWT of the ticker's log-returns (scalogram, COI, ridges, bands). */
export async function fetchWaveletTransform(ticker, { lookbackDays, seriesMode, nRidges, asOfDate } = {}) {
    const params = definedParams({
        ticker, lookback_days: lookbackDays, series_mode: seriesMode, n_ridges: nRidges, as_of_date: asOfDate,
    });
    const { data } = await axios.get(`${API}/wavelet/cwt`, { params, timeout: NONSTATIONARY_TIMEOUT });
    return data;
}

/** Hurst exponents of returns and log-volatility with causal regime alarms. */
export async function fetchRoughVolatility(
    ticker,
    { lookbackDays, window, proxy, mode, standardizeReturns, asOfDate } = {},
) {
    const params = definedParams({
        ticker, lookback_days: lookbackDays, window, proxy, mode,
        standardize_returns: standardizeReturns, as_of_date: asOfDate,
    });
    const { data } = await axios.get(`${API}/rough-volatility/analysis`, { params, timeout: NONSTATIONARY_TIMEOUT });
    return data;
}

/** Unitary dynamics H(t) = H₀ + V(t) on the correlation metric graph. */
export async function fetchQuantumDynamics(
    ticker,
    { symbols, nPeers, lookbackDays, lambdaV, tGap, nTrack, initialState, asOfDate } = {},
) {
    const params = definedParams({
        ticker,
        symbols: Array.isArray(symbols) ? symbols.join(",") : symbols,
        n_peers: nPeers, lookback_days: lookbackDays, Lambda_V: lambdaV, T_gap: tGap,
        n_track: nTrack, initial_state: initialState, as_of_date: asOfDate,
    });
    const { data } = await axios.get(`${API}/quantum-dynamics/evolve`, { params, timeout: NONSTATIONARY_TIMEOUT });
    return data;
}

/**
 * Multichannel SSA of the ticker's peer basket (or explicit `symbols`):
 * spectrum, Monte Carlo signal rank, energies, w-correlation, causal
 * structural break, mssa.v1 vector and (by default) the per-channel
 * reconstructions on the analysis window.
 */
export async function fetchMssaAnalysis(
    ticker,
    {
        symbols, nPeers, lookbackDays, asOfDate, L, analysisLength, transform, standardize,
        nSurrogates, alpha, breakRank, includeReconstruction = true,
    } = {},
) {
    const params = definedParams({
        ticker,
        symbols: Array.isArray(symbols) ? symbols.join(",") : symbols,
        n_peers: nPeers, lookback_days: lookbackDays, as_of_date: asOfDate, L,
        analysis_length: analysisLength, transform, standardize, n_surrogates: nSurrogates,
        alpha, break_rank: breakRank, include_reconstruction: includeReconstruction,
    });
    const { data } = await axios.get(`${API}/mssa/analysis`, { params, timeout: NONSTATIONARY_TIMEOUT });
    return data;
}

/**
 * HG-GFNO + non-stationary GP (nogp.v1) from a CLI-trained checkpoint:
 * hybrid-Laplacian spectrum and its history, band shares, covariance summary,
 * per-asset values, Granger predictive directions, caveats. Inference only:
 * without the ML extra or a checkpoint the result is `degraded` (HTTP 200).
 */
export async function fetchNeuralOperatorGP(ticker, { symbols, lookbackDays, asOfDate } = {}) {
    const params = definedParams({
        ticker,
        symbols: Array.isArray(symbols) ? symbols.join(",") : symbols,
        lookback_days: lookbackDays,
        as_of_date: asOfDate,
    });
    const { data } = await axios.get(`${API}/neural-operator-gp/analysis`, { params, timeout: NONSTATIONARY_TIMEOUT });
    return data;
}

/** Fokker–Planck density surface u(X, T) for T = 1 … nDays trading days. */
export async function fetchPdeSurface(ticker, { horizon, days, nDays, sentimentIndex } = {}) {
    const params = definedParams({
        ticker, horizon, days, n_days: nDays,
        sentiment_index: sentimentIndex === undefined ? undefined : quantizeSentiment(sentimentIndex),
    });
    const { data } = await axios.get(`${API}/pde/surface`, { params, timeout: NONSTATIONARY_TIMEOUT });
    return data;
}

/** HMM volatility regime + persistence topology of the ticker's basket. */
export async function fetchRegimeDetect(
    ticker,
    { nStates, lookbackDays, basketLookbackDays, timelineDays, asOfDate } = {},
) {
    const params = definedParams({
        ticker, n_states: nStates, lookback_days: lookbackDays,
        basket_lookback_days: basketLookbackDays, timeline_days: timelineDays, as_of_date: asOfDate,
    });
    const { data } = await axios.get(`${API}/regime/detect`, { params, timeout: NONSTATIONARY_TIMEOUT });
    return data;
}

// ---------------------------------------------------------------------------
// Ticker validation & search
// ---------------------------------------------------------------------------
const TICKER_TIMEOUT = 15000;

export async function fetchTickerValidate(ticker) {
    const { data } = await axios.get(`${API}/ticker/validate`, {
        params: { ticker },
        timeout: TICKER_TIMEOUT,
    });
    return data;
}

export async function fetchTickerSearch(q) {
    const { data } = await axios.get(`${API}/ticker/search`, {
        params: { q },
        timeout: TICKER_TIMEOUT,
    });
    return data;
}

const BACKTEST_TIMEOUT = 600000;

export async function fetchBacktest({ ticker, model, start, end, horizon = 5 }) {
    const { data } = await axios.get(`${API}/backtest`, {
        params: { ticker, model, start, end, horizon },
        timeout: BACKTEST_TIMEOUT,
    });
    return data;
}

export async function fetchBacktestProgress() {
    const { data } = await axios.get(`${API}/backtest/progress`, { timeout: 10000 });
    return data;
}

export async function fetchBacktestSummary(ticker, model, { years = 2, horizon = 5 } = {}) {
    const { data } = await axios.get(`${API}/backtest/summary`, {
        params: { ticker, model, years, horizon },
        timeout: BACKTEST_TIMEOUT,
    });
    return data;
}

// ---------------------------------------------------------------------------
// Convergence Dashboard
// ---------------------------------------------------------------------------
const CONVERGENCE_TIMEOUT = 180000;

export async function fetchConvergence(ticker, { days = 90, horizon = "medium" } = {}) {
    const { data } = await axios.get(`${API}/convergence`, {
        params: { ticker, days, horizon },
        timeout: CONVERGENCE_TIMEOUT,
    });
    return data;
}

// ---------------------------------------------------------------------------
// Predictive Mathematics Engine (Fokker-Planck · HJB · Heat-Kernel · Holomorphic)
// ---------------------------------------------------------------------------
const PREDICT_TIMEOUT = 180000; // geometry + PDE solves over live data

/**
 * Forward price probability density (Fokker-Planck PDE solver).
 * `sentimentIndex` ψ ∈ [-1, 1] deforms the ParameterField (sent as the
 * `sentiment_index` query parameter, quantized to the 0.1 slider lattice).
 */
export async function fetchPredictFokkerPlanck(ticker, { horizon = "medium", days = 90, sentimentIndex = 0 } = {}) {
    const { data } = await axios.get(`${API}/predict/fokker-planck`, {
        params: { ticker, horizon, days, sentiment_index: quantizeSentiment(sentimentIndex) },
        timeout: PREDICT_TIMEOUT,
    });
    return data;
}

/** Optimal holding policy (Hamilton-Jacobi-Bellman value function). */
export async function fetchPredictHjb(ticker, { horizon = "medium", gamma = 2.0, days = 90, sentimentIndex = 0 } = {}) {
    const { data } = await axios.get(`${API}/predict/hjb`, {
        params: { ticker, horizon, gamma, days, sentiment_index: quantizeSentiment(sentimentIndex) },
        timeout: PREDICT_TIMEOUT,
    });
    return data;
}

/** Cross-asset stress propagation (heat kernel on peer correlation graph). */
export async function fetchPredictHeatKernel(ticker, { horizon = "medium", days = 90 } = {}) {
    const { data } = await axios.get(`${API}/predict/heat-kernel`, {
        params: { ticker, horizon, days },
        timeout: PREDICT_TIMEOUT,
    });
    return data;
}

/** Structural singularity detector (complex price+i·volume function). */
export async function fetchPredictHolomorphic(ticker, { horizon = "medium", days = 90, window = 21 } = {}) {
    const { data } = await axios.get(`${API}/predict/holomorphic`, {
        params: { ticker, horizon, days, window },
        timeout: PREDICT_TIMEOUT,
    });
    return data;
}

/** Unified composite predictive signal (all 4 modules synthesized). */
export async function fetchPredictUnified(ticker, { horizon = "medium", gamma = 2.0, days = 90, sentimentIndex = 0 } = {}) {
    const { data } = await axios.get(`${API}/predict/unified`, {
        params: { ticker, horizon, gamma, days, sentiment_index: quantizeSentiment(sentimentIndex) },
        timeout: PREDICT_TIMEOUT,
    });
    return data;
}

// ---------------------------------------------------------------------------
// Analysis Journal
// ---------------------------------------------------------------------------
const JOURNAL_TIMEOUT = 30000;

export async function createJournalEntry(payload) {
    const { data } = await axios.post(`${API}/journal/entry`, payload, {
        timeout: CONVERGENCE_TIMEOUT,
    });
    return data;
}

export async function listJournalEntries(params = {}) {
    const { data } = await axios.get(`${API}/journal/entries`, {
        params,
        timeout: JOURNAL_TIMEOUT,
    });
    return data;
}

export async function getJournalEntry(id) {
    const { data } = await axios.get(`${API}/journal/entry/${id}`, {
        timeout: JOURNAL_TIMEOUT,
    });
    return data;
}

export async function updateJournalEntry(id, payload) {
    const { data } = await axios.patch(`${API}/journal/entry/${id}`, payload, {
        timeout: JOURNAL_TIMEOUT,
    });
    return data;
}

export async function deleteJournalEntry(id) {
    const { data } = await axios.delete(`${API}/journal/entry/${id}`, {
        timeout: JOURNAL_TIMEOUT,
    });
    return data;
}

export async function exportJournalJson(ticker) {
    const { data } = await axios.get(`${API}/journal/export/json`, {
        params: ticker ? { ticker } : {},
        timeout: JOURNAL_TIMEOUT,
    });
    return data;
}

export async function exportJournalCsv(ticker) {
    const { data } = await axios.get(`${API}/journal/export/csv`, {
        params: ticker ? { ticker } : {},
        timeout: JOURNAL_TIMEOUT,
        responseType: "text",
    });
    return data;
}

export async function fetchAdvisorStats() {
    const { data } = await axios.get(`${API}/journal/advisor-stats`, {
        timeout: JOURNAL_TIMEOUT,
    });
    return data;
}

// ---------------------------------------------------------------------------
// Email Alerts
// ---------------------------------------------------------------------------
export async function getAlertConfig() {
    const { data } = await axios.get(`${API}/alerts/config`, { timeout: JOURNAL_TIMEOUT });
    return data;
}

export async function createAlertRule(rule) {
    const { data } = await axios.post(`${API}/alerts/rules`, rule, { timeout: JOURNAL_TIMEOUT });
    return data;
}

export async function updateAlertRule(id, updates) {
    const { data } = await axios.patch(`${API}/alerts/rules/${id}`, updates, { timeout: JOURNAL_TIMEOUT });
    return data;
}

export async function deleteAlertRule(id) {
    const { data } = await axios.delete(`${API}/alerts/rules/${id}`, { timeout: JOURNAL_TIMEOUT });
    return data;
}

export async function testAlertEmail() {
    const { data } = await axios.post(`${API}/alerts/test-email`, {}, { timeout: JOURNAL_TIMEOUT });
    return data;
}

export async function updateAlertEmailTo(email) {
    const { data } = await axios.put(`${API}/alerts/email-settings`, { email_to: email }, { timeout: JOURNAL_TIMEOUT });
    return data;
}

export async function runAlertChecks() {
    const { data } = await axios.post(`${API}/alerts/run-checks`, {}, { timeout: CONVERGENCE_TIMEOUT });
    return data;
}

export async function fetchTdaFull(ticker, period = "1y", params = {}) {
    const {
        interval = "1d",
        d = 4,
        tau = 3,
        W = 100,
        max_dim = 2,
    } = params;
    const { data } = await axios.get(`${API}/tda/full`, {
        params: { ticker, period, interval, d, tau, W, max_dim },
        timeout: TDA_TIMEOUT,
    });
    return data;
}


// ---------------------------------------------------------------------------
// Topological Quant Screener (Module 3) — exploratory, informational only.
// ---------------------------------------------------------------------------
const SCREENER_TIMEOUT = 90000;

export async function fetchScreenerBasket() {
    const { data } = await axios.get(`${API}/screener/basket`, { timeout: 15000 });
    return data;
}

export async function fetchScreenerFull({ basket, lookback_days = 252, top_k = 5 } = {}) {
    const params = { lookback_days, top_k };
    if (basket && basket.length) params.basket = basket.join(",");
    const { data } = await axios.get(`${API}/screener/full`, { params, timeout: SCREENER_TIMEOUT });
    return data;
}

export async function fetchScreenerM3({ basket, lookback_days = 252, primary_ticker, rendered = true } = {}) {
    const params = { lookback_days, rendered };
    if (basket && basket.length) params.basket = basket.join(",");
    if (primary_ticker) params.primary_ticker = primary_ticker;
    const { data } = await axios.get(`${API}/screener/m3`, { params, timeout: SCREENER_TIMEOUT });
    return data;
}

/** M0 Tier C — on-demand entropy vs realized-vol econometric check (single ticker). */
export async function fetchScreenerTierC({ ticker, lookback_days = 252 } = {}) {
    const { data } = await axios.get(`${API}/screener/tier-c`, {
        params: { ticker, lookback_days },
        timeout: 120000,
    });
    return data;
}

export async function fetchQuantAgentStatus() {
    const { data } = await axios.get(`${API}/quant-agent/status`, { timeout: 10000 });
    return data;
}

export async function postQuantAgentAnalyze({ ticker, query, lookback_days = 252, session_id, backtest }) {
    const { data } = await axios.post(
        `${API}/quant-agent/analyze`,
        { ticker, query, lookback_days, session_id, backtest },
        { timeout: 180000 },
    );
    return data;
}

/** Systemic Oraculum — aggregates all engine snapshots server-side. */
export async function postSystemicAnalysis({
    ticker,
    query,
    horizon = "medium",
    days = 90,
    lookback_days = 252,
    include_backtest = true,
}) {
    const { data } = await axios.post(
        `${API}/quant-agent/systemic-analysis`,
        { ticker, query, horizon, days, lookback_days, include_backtest },
        { timeout: 300000 },
    );
    return data;
}

/**
 * Stream the quant-agent response as Server-Sent Events.
 * Calls `onEvent({type, text, ticker, model, timestamp_utc, screener_status, message})`
 * for every parsed event. Returns an AbortController so the caller can cancel.
 */
export function streamQuantAgentAnalyze(
    { ticker, query, lookback_days = 252, session_id, backtest, tier_c },
    onEvent,
) {
    const ctrl = new AbortController();
    (async () => {
        try {
            const res = await fetch(`${API}/quant-agent/stream`, {
                method: "POST",
                headers: { "Content-Type": "application/json", "Accept": "text/event-stream" },
                body: JSON.stringify({ ticker, query, lookback_days, session_id, backtest, tier_c }),
                signal: ctrl.signal,
            });
            if (!res.ok || !res.body) {
                const detail = await res.text().catch(() => "");
                onEvent({ type: "error", message: detail || `HTTP ${res.status}` });
                return;
            }
            const reader = res.body.getReader();
            const decoder = new TextDecoder();
            let buf = "";
            while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buf += decoder.decode(value, { stream: true });
                // SSE frames are separated by a blank line.
                const frames = buf.split("\n\n");
                buf = frames.pop() || "";
                for (const frame of frames) {
                    const line = frame.split("\n").find((l) => l.startsWith("data:"));
                    if (!line) continue;
                    const payload = line.slice(5).trim();
                    if (!payload) continue;
                    try {
                        onEvent(JSON.parse(payload));
                    } catch {
                        // ignore malformed frame
                    }
                }
            }
        } catch (err) {
            if (err.name !== "AbortError") {
                onEvent({ type: "error", message: err.message || "stream failed" });
            }
        }
    })();
    return ctrl;
}

/**
 * Stream the Quant Advisor's response (full systemic context — geometry,
 * screener, unified predictive engine, support-probability matrix, regime,
 * sandbox backtest) as Server-Sent Events. Calls `onEvent({type, text,
 * ticker, model, timestamp_utc, modules_ok, modules_total, message})` for
 * every parsed event. Returns an AbortController so the caller can cancel.
 * Separate from streamQuantAgentAnalyze (/quant-agent/stream) — same SSE
 * framing, different endpoint and richer context.
 */
export function streamQuantAdvisor(
    {
        ticker, query, capital_eur, horizon = "medium", days = 90, lookback_days = 252,
        tier_c, include_rd_models = false, commission_per_trade_eur, sentiment_index = 0,
    },
    onEvent,
) {
    const ctrl = new AbortController();
    (async () => {
        try {
            const res = await fetch(`${API}/quant-agent/advisor`, {
                method: "POST",
                headers: { "Content-Type": "application/json", "Accept": "text/event-stream" },
                body: JSON.stringify({
                    ticker, query, capital_eur, horizon, days, lookback_days, tier_c, include_rd_models,
                    commission_per_trade_eur, sentiment_index: quantizeSentiment(sentiment_index),
                }),
                signal: ctrl.signal,
            });
            if (!res.ok || !res.body) {
                const detail = await res.text().catch(() => "");
                onEvent({ type: "error", message: detail || `HTTP ${res.status}` });
                return;
            }
            const reader = res.body.getReader();
            const decoder = new TextDecoder();
            let buf = "";
            while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buf += decoder.decode(value, { stream: true });
                // SSE frames are separated by a blank line.
                const frames = buf.split("\n\n");
                buf = frames.pop() || "";
                for (const frame of frames) {
                    const line = frame.split("\n").find((l) => l.startsWith("data:"));
                    if (!line) continue;
                    const payload = line.slice(5).trim();
                    if (!payload) continue;
                    try {
                        onEvent(JSON.parse(payload));
                    } catch {
                        // ignore malformed frame
                    }
                }
            }
        } catch (err) {
            if (err.name !== "AbortError") {
                onEvent({ type: "error", message: err.message || "stream failed" });
            }
        }
    })();
    return ctrl;
}

// ---------------------------------------------------------------------------
// Quant Sandbox — backtest API
// ---------------------------------------------------------------------------

export async function postSandboxBacktest({
    ticker,
    start_date,
    end_date,
    initial_capital = 1000,
    base_gamma = 2.0,
    bid_ask_bps = 5.0,
    n_regimes = 2,
    train_window = 252,
    refit_every = 10,
    wasserstein_window = 63,
    risk_free_rate = 0.04,
}) {
    const { data } = await axios.post(
        `${API}/sandbox/backtest`,
        {
            ticker,
            start_date,
            end_date,
            initial_capital,
            base_gamma,
            bid_ask_bps,
            n_regimes,
            train_window,
            refit_every,
            wasserstein_window,
            risk_free_rate,
        },
        { timeout: 240000 },
    );
    return data;
}


// ---------------------------------------------------------------------------
// Execution Agent (Elfo) — read-only monitor of the simulated books.
// GETs read the agent ledger in SQLite mode=ro; the only mutation is the halt
// of one book, which the backend accepts only with confirm === "HALT".
// ---------------------------------------------------------------------------
const AGENT_TIMEOUT = 15000;

export async function fetchAgentStatus() {
    const { data } = await axios.get(`${API}/agent/status`, { timeout: AGENT_TIMEOUT });
    return data;
}

export async function fetchAgentBooks() {
    const { data } = await axios.get(`${API}/agent/books`, { timeout: AGENT_TIMEOUT });
    return data;
}

export async function fetchAgentNav(book) {
    const { data } = await axios.get(
        `${API}/agent/books/${encodeURIComponent(book)}/nav`,
        { timeout: AGENT_TIMEOUT },
    );
    return data;
}

export async function fetchAgentDecisions(limit = 100) {
    const { data } = await axios.get(`${API}/agent/decisions`, {
        params: { limit },
        timeout: AGENT_TIMEOUT,
    });
    return data;
}

export async function fetchAgentLlmCalls(limit = 10) {
    const { data } = await axios.get(`${API}/agent/llm-calls`, {
        params: { limit },
        timeout: AGENT_TIMEOUT,
    });
    return data;
}

/** Halt one book (the backend rejects anything but confirm === "HALT"). */
export async function postAgentHalt(book, confirm) {
    const { data } = await axios.post(
        `${API}/agent/halt`,
        { book, confirm },
        { timeout: AGENT_TIMEOUT },
    );
    return data;
}


// ---------------------------------------------------------------------------
// Elfo DSS v2 — decision-support views of the simulated books (read-only
// GETs on the v2 archives) plus the two mutations: the analyst's action on a
// review item and the HALT of a v2 book. The explanation stream goes to the
// single Gemini service (/quant-agent/elfo-ask) and never alters a decision.
// ---------------------------------------------------------------------------

export async function fetchAgentV2Overview() {
    const { data } = await axios.get(`${API}/agent/v2/overview`, { timeout: AGENT_TIMEOUT });
    return data;
}

export async function fetchAgentV2Universe(asOf) {
    const { data } = await axios.get(`${API}/agent/v2/universe`, {
        params: asOf ? { as_of: asOf } : {},
        timeout: AGENT_TIMEOUT,
    });
    return data;
}

export async function fetchAgentV2Nav() {
    const { data } = await axios.get(`${API}/agent/v2/nav`, { timeout: AGENT_TIMEOUT });
    return data;
}

export async function fetchAgentReviewQueue({ status, since } = {}) {
    const params = {};
    if (status) params.status = status;
    if (since) params.since = since;
    const { data } = await axios.get(`${API}/agent/review-queue`, { params, timeout: AGENT_TIMEOUT });
    return data;
}

/** action ∈ acknowledge | accept | reject | note */
export async function postAgentReviewAction(id, action, note) {
    const { data } = await axios.post(
        `${API}/agent/review-queue/${encodeURIComponent(id)}/action`,
        { action, note: note || null },
        { timeout: AGENT_TIMEOUT },
    );
    return data;
}

export async function fetchAgentAssetExplain(ticker, { asOf, book = "B" } = {}) {
    const params = { book };
    if (asOf) params.as_of = asOf;
    const { data } = await axios.get(
        `${API}/agent/assets/${encodeURIComponent(ticker)}/explain`,
        { params, timeout: AGENT_TIMEOUT },
    );
    return data;
}

export async function fetchAgentPulse(since) {
    const { data } = await axios.get(`${API}/agent/pulse`, {
        params: since ? { since } : {},
        timeout: AGENT_TIMEOUT,
    });
    return data;
}

export async function fetchAgentExits(book) {
    const { data } = await axios.get(`${API}/agent/exits`, {
        params: book ? { book } : {},
        timeout: AGENT_TIMEOUT,
    });
    return data;
}

export async function fetchAgentMeta() {
    const { data } = await axios.get(`${API}/agent/meta`, { timeout: AGENT_TIMEOUT });
    return data;
}

/** Halt one v2 book (the backend accepts only confirm === "HALT"). */
export async function postAgentHaltV2(book, confirm) {
    const { data } = await axios.post(
        `${API}/agent/halt`,
        { book, confirm, epoch: "v2" },
        { timeout: AGENT_TIMEOUT },
    );
    return data;
}

/**
 * Stream the Advisor's explanation of the Elfo's proposals (SSE). Calls
 * onEvent({type: context|delta|grounding|done|error, ...}) for every frame.
 * Returns an AbortController so the caller can cancel.
 */
export function streamElfoAsk({ question, history = [], asOf }, onEvent) {
    const ctrl = new AbortController();
    (async () => {
        try {
            const res = await fetch(`${API}/quant-agent/elfo-ask`, {
                method: "POST",
                headers: { "Content-Type": "application/json", "Accept": "text/event-stream" },
                body: JSON.stringify({ question, history, as_of: asOf || null }),
                signal: ctrl.signal,
            });
            if (!res.ok || !res.body) {
                const detail = await res.text().catch(() => "");
                onEvent({ type: "error", message: detail || `HTTP ${res.status}`, status: res.status });
                return;
            }
            const reader = res.body.getReader();
            const decoder = new TextDecoder();
            let buf = "";
            while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buf += decoder.decode(value, { stream: true });
                const frames = buf.split("\n\n");
                buf = frames.pop() || "";
                for (const frame of frames) {
                    const line = frame.split("\n").find((l) => l.startsWith("data:"));
                    if (!line) continue;
                    const payload = line.slice(5).trim();
                    if (!payload) continue;
                    try {
                        onEvent(JSON.parse(payload));
                    } catch {
                        // ignore malformed frame
                    }
                }
            }
        } catch (err) {
            if (err.name !== "AbortError") {
                onEvent({ type: "error", message: err.message || "stream failed" });
            }
        }
    })();
    return ctrl;
}

// ---------------------------------------------------------------------------
// Intraday Sniper — control panel of the runner process and its SIMULATED
// signals (Entry / TP / SL). Reads are SQLite mode=ro on the backend; the
// only mutations start / stop the runner. No order is ever sent.
// ---------------------------------------------------------------------------
const SNIPER_TIMEOUT = 15000;

export async function fetchSniperStatus() {
    const { data } = await axios.get(`${API}/sniper/status`, { timeout: SNIPER_TIMEOUT });
    return data;
}

/** Start (or keep) the runner on `ticker` at `interval` ("5m" | "15m"). */
export async function activateSniper(ticker, interval, replace = false) {
    const { data } = await axios.post(
        `${API}/sniper/activate`,
        { ticker, interval, replace },
        { timeout: 45000 },
    );
    return data;
}

export async function deactivateSniper() {
    const { data } = await axios.post(`${API}/sniper/deactivate`, {}, { timeout: 45000 });
    return data;
}

export async function fetchSniperSignals({ ticker, limit = 100, since } = {}) {
    const { data } = await axios.get(`${API}/sniper/signals`, {
        params: { ticker, limit, since },
        timeout: SNIPER_TIMEOUT,
    });
    return data;
}

export async function fetchSniperStats({ ticker, rule, interval } = {}) {
    const { data } = await axios.get(`${API}/sniper/stats`, {
        params: { ticker, rule, interval },
        timeout: SNIPER_TIMEOUT,
    });
    return data;
}

export async function fetchSniperBars({ ticker, interval } = {}) {
    const { data } = await axios.get(`${API}/sniper/bars`, {
        params: { ticker, interval },
        timeout: SNIPER_TIMEOUT,
    });
    return data;
}
