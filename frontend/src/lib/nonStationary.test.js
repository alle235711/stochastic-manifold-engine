import axios from "axios";

import {
    strideFor,
    sampledIndices,
    waveletGlobalSeries,
    waveletTimeRows,
    scalogramMatrix,
    waveletSummary,
    roughRows,
    roughSummary,
    quantumRows,
    topPopulations,
    quantumSummary,
} from "./nonStationary";
import {
    fetchWaveletTransform,
    fetchRoughVolatility,
    fetchQuantumDynamics,
    fetchPdeSurface,
    fetchRegimeDetect,
} from "./api";

jest.mock("axios");

const WAVELET = {
    periods: [2, 4, 8],
    power: [[1, 2, 3, null], [0.5, 4, 1, 1], [2, 2, 2, 2]],
    threshold95: [2, 2, 1],
    valid_range: [[0, 3], [1, 2], [2, 2]],
    global_spectrum: { power: [1, 3, 2], threshold95: [2, 2, 3], threshold99: [2.5, 2.5, 3.5] },
    band_variance: { "2-8": { series: [0.1, 0.2, null, 0.4] }, "8-32": { series: [1, 1, 1, 1] } },
    ridges: [{ period_grid: [null, 4, 4, 8], sig95: [null, true, false, true], frac_significant95: 0.5 }],
    shock_index: { intensity: [0, 1, 2, 3], significant_fraction: [0, 0.1, 0.2, 0.3] },
    diagnostics: { N: 4, J: 3, alpha: 0.05, variance_captured_window: 0.97, reconstruction_error: 0.02 },
};

describe("sampling", () => {
    it("keeps every point below the budget and always the last one above it", () => {
        expect(strideFor(10, 600)).toBe(1);
        expect(strideFor(1200, 600)).toBe(2);
        const idx = sampledIndices(1001, 100);
        expect(idx[0]).toBe(0);
        expect(idx[idx.length - 1]).toBe(1000);
        expect(idx.length).toBeLessThanOrEqual(102);
    });
});

describe("wavelet", () => {
    it("global spectrum rows align periods with thresholds", () => {
        const rows = waveletGlobalSeries(WAVELET);
        expect(rows).toHaveLength(3);
        expect(rows[1]).toEqual({ period: 4, power: 3, thr95: 2, thr99: 2.5 });
    });

    it("time rows carry bands, ridge (and its significant subset) and shock", () => {
        const rows = waveletTimeRows(WAVELET);
        expect(rows.map((r) => r.t)).toEqual([0, 1, 2, 3]);
        expect(rows[2]["band_2-8"]).toBeNull();
        expect(rows[1].ridge).toBe(4);
        expect(rows[1].ridgeSig).toBe(4);
        expect(rows[2].ridgeSig).toBeNull();          // not significant
        expect(rows[3].shock).toBe(3);
    });

    it("scalogram ratio = power / threshold95 with the COI mask outside valid_range", () => {
        const m = scalogramMatrix(WAVELET);
        expect([m.rows, m.cols]).toEqual([3, 4]);
        expect(m.ratio[0 * 4 + 2]).toBeCloseTo(1.5, 6);
        expect(Number.isNaN(m.ratio[3])).toBe(true);  // null power
        expect(m.coi[1 * 4 + 0]).toBe(1);             // t=0 < lo=1
        expect(m.coi[1 * 4 + 1]).toBe(0);
        expect(m.max).toBeCloseTo(2, 6);              // 4 / 2 and 2 / 1
    });

    it("summary finds the peak period and the periods above the 95 % threshold", () => {
        const s = waveletSummary(WAVELET);
        expect(s.peakPeriod).toBe(4);
        expect(s.nSignificantPeriods).toBe(1);
        expect(s.ridgeSignificant).toBe(0.5);
    });
});

const ROUGH = {
    n_days: 3,
    meta: { dates: ["2026-01-01", "2026-01-02", "2026-01-05"] },
    H_ret: { global: { H: 0.52, se: 0.02 }, trailing: { H: [null, 0.5, 0.6], se: [null, 0.05, 0.05] } },
    H_vol: {
        global: { theoretical: { H: 0.12, se: 0.03, identifiable: true, snr: 1.2 } },
        trailing: { H: [0.1, 0.2, 0.3], identifiable: [false, true, true] },
    },
    regimes: {
        thresholds: { z_in: 2 },
        H_ret: { z: [null, 0.1, 2.5], state: [0, 0, 1], segments: [{ start: 2, end: 2, sign: 1 }] },
        H_vol: { z: [null, null, -1], state: [0, 0, 0], segments: [], h_ref: 0.15 },
    },
    metrics: { horizon_factor: { 5: { factor: 1.01 }, 21: { factor: 1.05, ci95: [0.9, 1.2] } }, vol_of_vol: null },
    mdd: { H_ret: 0.18, H_vol: 0.09 },
};

describe("rough volatility", () => {
    it("rows use the payload dates, a ±1.96 SE band and split identifiable H_vol", () => {
        const rows = roughRows(ROUGH);
        expect(rows.map((r) => r.date)).toEqual(ROUGH.meta.dates);
        expect(rows[0].hRetBand).toBeNull();
        expect(rows[1].hRetBand[0]).toBeCloseTo(0.5 - 1.96 * 0.05, 10);
        expect(rows[0].hVol).toBeNull();
        expect(rows[0].hVolUnident).toBe(0.1);
        expect(rows[2].hVol).toBe(0.3);
        expect(rows[2].stateRet).toBe(1);
    });

    it("summary exposes global estimates, horizon factors, current states and segments", () => {
        const s = roughSummary(ROUGH);
        expect(s.hRet).toBe(0.52);
        expect(s.hVolIdentifiable).toBe(true);
        expect(s.factor21).toBe(1.05);
        expect(s.stateRet).toBe(1);
        expect(s.hRetLast).toBe(0.6);
        expect(s.segments).toEqual([{ start: 2, end: 2, sign: 1, series: "H_ret" }]);
    });
});

const QD = {
    meta: { N: 3, N_v: 3, T_dyn: 3, nu: 2.7, lambda2: 0.1, labels: ["A", "B", "C"] },
    adiabatic: {
        n_track: 2,
        energies: [[0.1, 0.4], [0.2, 0.35], [0.3, 0.5]],
        instantaneous_gap: [0.3, 0.15, 0.2],
        A: [0.01, 0.2, 0.05],
        ground_fidelity: [1, 0.9, 0.8],
        near_crossings: [{ index: 1, gap_min: 0.15, A_max: 0.2 }],
        a_threshold: 0.1,
    },
    feynman_kac: { ground_fidelity: [1, 0.95, 0.97] },
    work: { W: [0, 0.1, -0.05], cumulative: [0, 0.1, 0.05], relative_residual: 1e-15 },
    participation_ratio: [2.5, 2.4, 2.2],
    populations: [[0.2, 0.5, 0.3], [0.1, 0.6, 0.3], [0.3, 0.4, 0.3]],
    diagnostics: { cumulative_unitarity: 7e-14 },
};

describe("quantum dynamics", () => {
    it("rows hold one column per tracked level plus gap, A, fidelities and work", () => {
        const rows = quantumRows(QD);
        expect(rows).toHaveLength(3);
        expect(rows[1]).toMatchObject({ n: 1, E0: 0.2, E1: 0.35, gap: 0.15, A: 0.2, fidelity: 0.9, fkFidelity: 0.95, W: 0.1 });
    });

    it("top populations are ranked by mean population", () => {
        const top = topPopulations(QD, 2);
        expect(top.labels).toEqual(["B", "C"]);
        expect(top.rows[0]).toEqual({ n: 0, B: 0.5, C: 0.3 });
    });

    it("summary counts crossings and finds the minimum gap", () => {
        const s = quantumSummary(QD);
        expect(s.nCrossings).toBe(1);
        expect(s.minGap).toBe(0.15);
        expect(s.lastFidelity).toBe(0.8);
    });
});

describe("API clients", () => {
    beforeEach(() => {
        axios.get.mockReset();
        axios.get.mockResolvedValue({ data: { status: "ok" } });
    });

    it.each([
        ["wavelet", () => fetchWaveletTransform("AAPL", { lookbackDays: 756, seriesMode: "abs_returns", nRidges: 2 }),
            "/wavelet/cwt", { ticker: "AAPL", lookback_days: 756, series_mode: "abs_returns", n_ridges: 2 }],
        ["rough", () => fetchRoughVolatility("AAPL", { window: 63, proxy: "garman_klass", mode: "centered", standardizeReturns: true }),
            "/rough-volatility/analysis", { ticker: "AAPL", window: 63, proxy: "garman_klass", mode: "centered", standardize_returns: true }],
        ["quantum", () => fetchQuantumDynamics("AAPL", { nPeers: 12, lambdaV: 0.5, tGap: 42, nTrack: 6 }),
            "/quantum-dynamics/evolve", { ticker: "AAPL", n_peers: 12, Lambda_V: 0.5, T_gap: 42, n_track: 6 }],
        ["pde", () => fetchPdeSurface("AAPL", { horizon: "short", nDays: 10, sentimentIndex: -0.30000000000000004 }),
            "/pde/surface", { ticker: "AAPL", horizon: "short", n_days: 10, sentiment_index: -0.3 }],
        ["regime", () => fetchRegimeDetect("AAPL", { nStates: 2, timelineDays: 30 }),
            "/regime/detect", { ticker: "AAPL", n_states: 2, timeline_days: 30 }],
    ])("%s sends only the given parameters", async (_n, call, path, params) => {
        await call();
        const [url, cfg] = axios.get.mock.calls[0];
        expect(url.endsWith(path)).toBe(true);
        expect(cfg.params).toEqual(params);
    });

    it("quantum dynamics joins an explicit symbol list", async () => {
        await fetchQuantumDynamics("SPY", { symbols: ["SPY", "QQQ", "IWM", "DIA", "TLT"] });
        expect(axios.get.mock.calls[0][1].params.symbols).toBe("SPY,QQQ,IWM,DIA,TLT");
    });
});
