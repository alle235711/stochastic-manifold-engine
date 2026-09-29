import React, { Profiler, act } from "react";
import { createRoot } from "react-dom/client";

import WaveletCwtPage from "./WaveletCwtPage";
import RoughVolatilityPage from "./RoughVolatilityPage";
import QuantumDynamicsPage from "./QuantumDynamicsPage";
import { fetchWaveletTransform, fetchRoughVolatility, fetchQuantumDynamics } from "../../lib/api";

jest.mock("../../lib/api", () => ({
    fetchWaveletTransform: jest.fn(),
    fetchRoughVolatility: jest.fn(),
    fetchQuantumDynamics: jest.fn(),
}));
jest.mock("react-router-dom", () => ({
    useSearchParams: () => [new URLSearchParams(), () => {}],
}), { virtual: true });
jest.mock("../../context/TickerContext", () => ({ useTicker: () => ({ symbol: "AAPL" }) }));
jest.mock("recharts", () => {
    const R = require("react");
    const Pass = ({ children }) => R.createElement("div", null, children);
    return new Proxy({}, { get: (_t, prop) => (prop === "__esModule" ? true : Pass) });
}, { virtual: true });

global.IS_REACT_ACT_ENVIRONMENT = true;
global.ResizeObserver = global.ResizeObserver || class {
    observe() {}
    unobserve() {}
    disconnect() {}
};
// jsdom has no canvas backend: the heatmap must degrade silently
HTMLCanvasElement.prototype.getContext = () => null;

const waveletPayload = (marker = 0.05) => ({
    status: "ok", module: "wavelet_cwt", ticker: "AAPL",
    result: {
        status: "ok", series_mode: "returns",
        periods: [2, 4, 8], scales: [1.9, 3.9, 7.7],
        power: [[1, 2, 3, 1], [0.5, 4, 1, 1], [2, 2, 2, 2]],
        threshold95: [2, 2, 1], threshold99: [3, 3, 2],
        valid_range: [[0, 3], [1, 2], [2, 2]],
        coi_period: [1, 2, 2, 1],
        global_spectrum: { power: [1, 3, 2], threshold95: [2, 2, 3], threshold99: [2.5, 2.5, 3.5] },
        band_variance: { "2-8": { series: [0.1, 0.2, 0.3, 0.4] } },
        ridges: [{ period_grid: [null, 4, 4, 8], sig95: [null, true, false, true], frac_significant95: 0.5 }],
        shock_index: { intensity: [0, 1, 2, 3], significant_fraction: [0, 0.1, 0.2, 0.3] },
        diagnostics: { N: 4, J: 3, alpha: marker, variance_captured_window: 0.97, reconstruction_error: 0.02 },
        caveats: ["pointwise caveat"], warnings: [],
    },
});

const roughPayload = () => ({
    status: "ok", module: "rough_volatility", ticker: "AAPL",
    result: {
        status: "ok", n_days: 3, params: { window: 126 },
        meta: { dates: ["2026-01-01", "2026-01-02", "2026-01-05"] },
        H_ret: { global: { H: 0.512, se: 0.02 }, trailing: { H: [null, 0.5, 0.6], se: [null, 0.05, 0.05] } },
        H_vol: {
            global: { theoretical: { H: 0.118, se: 0.03, identifiable: true, snr: 1.2 } },
            trailing: { H: [0.1, 0.2, 0.3], identifiable: [false, true, true] },
        },
        regimes: {
            thresholds: { z_in: 2 },
            H_ret: { z: [null, 0.1, 2.5], state: [0, 0, 1], segments: [{ start: 2, end: 2, sign: 1, n_days: 1, mean_H: 0.6 }] },
            H_vol: { z: [null, null, -1], state: [0, 0, 0], segments: [], h_ref: 0.15 },
        },
        metrics: { horizon_factor: { 5: { factor: 1.01 }, 21: { factor: 1.05, ci95: [0.9, 1.2] } }, vol_of_vol: { nu: 0.321 } },
        mdd: { H_ret: 0.18, H_vol: 0.09 },
        caveats: ["log-volatility, not prices"], warnings: [],
    },
});

const qdPayload = () => ({
    status: "ok", module: "quantum_dynamics", ticker: "AAPL", basket: ["AAPL", "MSFT", "GOOGL", "NVDA", "META"],
    result: {
        status: "ok",
        meta: { N: 5, N_v: 5, T_dyn: 3, nu: 2.7, lambda2: 0.108, labels: ["AAPL", "GOOGL", "META", "MSFT", "NVDA"] },
        adiabatic: {
            n_track: 2, energies: [[0.1, 0.4], [0.2, 0.35], [0.3, 0.5]],
            instantaneous_gap: [0.3, 0.15, 0.2], A: [0.01, 0.2, 0.05], ground_fidelity: [1, 0.9, 0.8],
            near_crossings: [{ index: 1, gap_min: 0.15, A_max: 0.2, c0_before: 0.95, c0_after: 0.9 }], a_threshold: 0.1,
        },
        feynman_kac: { ground_fidelity: [1, 0.95, 0.97] },
        work: { W: [0, 0.1, -0.05], cumulative: [0, 0.1, 0.05], relative_residual: 1e-15 },
        participation_ratio: [2.5, 2.4, 2.2],
        populations: [[0.2, 0.5, 0.1, 0.1, 0.1], [0.1, 0.6, 0.1, 0.1, 0.1], [0.3, 0.4, 0.1, 0.1, 0.1]],
        diagnostics: { cumulative_unitarity: 7e-14 },
        caveats: ["descriptive model hypothesis, not a trading signal"], warnings: [],
    },
});

let container;
let root;

beforeEach(() => {
    jest.clearAllMocks();
    fetchWaveletTransform.mockImplementation(() => Promise.resolve(waveletPayload()));
    fetchRoughVolatility.mockImplementation(() => Promise.resolve(roughPayload()));
    fetchQuantumDynamics.mockImplementation(() => Promise.resolve(qdPayload()));
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
});

afterEach(() => {
    act(() => root.unmount());
    container.remove();
});

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const change = async (id, value) => {
    const sel = q(id);
    await act(async () => {
        sel.value = String(value);
        sel.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await flush();
};

describe("WaveletCwtPage", () => {
    it("fetches once on mount for the context ticker and renders the tiles", async () => {
        await act(async () => { root.render(<WaveletCwtPage />); });
        await flush();
        expect(fetchWaveletTransform).toHaveBeenCalledTimes(1);
        expect(fetchWaveletTransform.mock.calls[0]).toEqual(["AAPL", { lookbackDays: 504, seriesMode: "returns", nRidges: 1 }]);
        expect(q("wv-n-tile").textContent).toContain("4 · 3");
        expect(q("wv-peak-tile").textContent).toContain("4.0 d");
        expect(q("wv-scalogram-canvas")).not.toBeNull();
        expect(q("wv-caveats").textContent).toContain("pointwise caveat");
    });

    it("changing the series mode refetches exactly once with the new mode", async () => {
        await act(async () => { root.render(<WaveletCwtPage />); });
        await flush();
        await change("wv-mode-select", "abs_returns");
        expect(fetchWaveletTransform).toHaveBeenCalledTimes(2);
        expect(fetchWaveletTransform.mock.calls[1][1].seriesMode).toBe("abs_returns");
        await change("wv-lookback-select", 756);
        expect(fetchWaveletTransform.mock.calls[2][1].lookbackDays).toBe(756);   // numeric, not "756"
    });

    it("ignores a stale response that resolves after a newer one", async () => {
        let resolveFirst;
        fetchWaveletTransform
            .mockImplementationOnce(() => new Promise((r) => { resolveFirst = () => r(waveletPayload(0.999)); }))
            .mockImplementation(() => Promise.resolve(waveletPayload(0.05)));
        await act(async () => { root.render(<WaveletCwtPage />); });
        await change("wv-ridges-select", 2);
        await act(async () => { resolveFirst(); });
        await flush();
        expect(q("wv-alpha-tile").textContent).toContain("0.050");
        expect(q("wv-alpha-tile").textContent).not.toContain("0.999");
    });

    it("shows the degraded banner", async () => {
        fetchWaveletTransform.mockImplementation(() => Promise.resolve(
            { status: "ok", result: { status: "degraded", reason: "insufficient data", warnings: ["insufficient data"] } }));
        await act(async () => { root.render(<WaveletCwtPage />); });
        await flush();
        expect(q("wv-degraded").textContent).toContain("insufficient data");
    });

    it("does not loop renders", async () => {
        let renders = 0;
        await act(async () => {
            root.render(<Profiler id="p" onRender={() => { renders += 1; }}><WaveletCwtPage /></Profiler>);
        });
        await flush();
        const settled = renders;
        await act(async () => {});
        expect(renders).toBe(settled);
        expect(settled).toBeLessThanOrEqual(6);
    });
});

describe("RoughVolatilityPage", () => {
    it("fetches once with the defaults and shows estimates, alarms and segments", async () => {
        await act(async () => { root.render(<RoughVolatilityPage />); });
        await flush();
        expect(fetchRoughVolatility).toHaveBeenCalledTimes(1);
        expect(fetchRoughVolatility.mock.calls[0][1]).toEqual(
            { lookbackDays: 1260, window: 126, proxy: "parkinson", mode: "trailing", standardizeReturns: false });
        expect(q("rv-hret-tile").textContent).toContain("0.512");
        expect(q("rv-hvol-tile").textContent).toContain("0.118");
        expect(q("rv-vov-tile").textContent).toContain("0.321");
        expect(q("rv-state-ret-tile").textContent).toContain("sopra riferimento");
        expect(q("rv-segments").textContent).toContain("2026-01-05");
    });

    it("window, proxy and the standardisation toggle each trigger one refetch", async () => {
        await act(async () => { root.render(<RoughVolatilityPage />); });
        await flush();
        await change("rv-window-select", 63);
        await change("rv-proxy-select", "rogers_satchell");
        await act(async () => { q("rv-standardize-toggle").click(); });
        await flush();
        const calls = fetchRoughVolatility.mock.calls.map((c) => c[1]);
        expect(calls).toHaveLength(4);
        expect(calls[1].window).toBe(63);
        expect(calls[2].proxy).toBe("rogers_satchell");
        expect(calls[3].standardizeReturns).toBe(true);
    });

    it("surfaces a backend error", async () => {
        fetchRoughVolatility.mockImplementation(() => Promise.reject(
            { response: { data: { detail: [{ msg: "window must be ≥ 63" }] } } }));
        await act(async () => { root.render(<RoughVolatilityPage />); });
        await flush();
        expect(q("rv-error").textContent).toContain("window must be ≥ 63");
    });
});

describe("QuantumDynamicsPage", () => {
    it("fetches once, shows the basket, levels and crossings", async () => {
        await act(async () => { root.render(<QuantumDynamicsPage />); });
        await flush();
        expect(fetchQuantumDynamics).toHaveBeenCalledTimes(1);
        expect(fetchQuantumDynamics.mock.calls[0][1]).toEqual(
            { nPeers: 15, lookbackDays: 756, lambdaV: 1, tGap: 21, nTrack: 4 });
        expect(q("qd-basket").textContent).toContain("MSFT");
        expect(q("qd-crossings-tile").textContent).toContain("1");
        expect(q("qd-gap-tile").textContent).toContain("0.1500");
        expect(q("qd-crossings").textContent).toContain("0.200");
    });

    it("potential and tracked levels refetch with numeric values", async () => {
        await act(async () => { root.render(<QuantumDynamicsPage />); });
        await flush();
        await change("qd-lambda-select", 0.5);
        await change("qd-track-select", 6);
        const calls = fetchQuantumDynamics.mock.calls.map((c) => c[1]);
        expect(calls).toHaveLength(3);
        expect(calls[1].lambdaV).toBe(0.5);
        expect(calls[2].nTrack).toBe(6);
    });

    it("shows the degraded banner", async () => {
        fetchQuantumDynamics.mockImplementation(() => Promise.resolve(
            { status: "ok", basket: [], result: { status: "degraded", reason: "only 3 symbols fetched", warnings: [] } }));
        await act(async () => { root.render(<QuantumDynamicsPage />); });
        await flush();
        expect(q("qd-degraded").textContent).toContain("only 3 symbols fetched");
    });
});
