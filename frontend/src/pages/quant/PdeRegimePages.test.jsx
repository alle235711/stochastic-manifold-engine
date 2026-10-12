import React, { act } from "react";
import { createRoot } from "react-dom/client";

import PdeSurfacePage from "./PdeSurfacePage";
import RegimeDetectionPage from "./RegimeDetectionPage";
import { fetchPdeSurface, fetchRegimeDetect } from "../../lib/api";

jest.mock("../../lib/api", () => ({ fetchPdeSurface: jest.fn(), fetchRegimeDetect: jest.fn() }));
jest.mock("../../context/TickerContext", () => ({ useTicker: () => ({ symbol: "MSFT" }) }));
jest.mock("../../context/HorizonContext", () => ({ useHorizon: () => ({ horizon: "medium" }) }));
jest.mock("../../components/quant/shared/AnalystGuidePanel", () => () => null);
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
HTMLCanvasElement.prototype.getContext = () => null;

const pdePayload = () => ({
    status: "ok", module: "pde_surface", ticker: "MSFT",
    result: {
        status: "ok",
        X: [90, 100, 110], T: [1, 2],
        U: [[0.01, 0.02], [0.08, 0.06], [0.01, 0.02]],
        stats: [
            { T: 1, mean: 100.1, prob_up: 0.51, q05: 97, q25: 99, q50: 100, q75: 101, q95: 103 },
            { T: 2, mean: 100.2, prob_up: 0.52, q05: 95.5, q25: 98.5, q50: 100.1, q75: 101.8, q95: 104.6 },
        ],
        current_price: 100,
        meta: { equation: "∂p/∂t = …", method: "una soluzione per orizzonte", scheme: "Chang–Cooper + CN", dx: 10, dt: 0.001 },
        parameter_field: { sigma: 0.25, mu: 0.01, lambda_j: 1.5, kappa: 7, theta: 101 },
        warnings: [],
    },
});

const regimePayload = (topologyOk = true) => ({
    status: "ok", module: "regime_detection", ticker: "MSFT",
    result: {
        status: "ok", ticker: "MSFT", as_of: "2026-09-28",
        hmm: {
            n_states: 2, active_state: 1, active_label: "high_vol", p_high_vol: 0.83, converged: true, fallback: false,
            n_obs: 480,
            states: [
                { index: 0, label: "low_vol", posterior: 0.17, mean_log_return_daily: 0.0005, mean_realized_vol_ann: 0.15 },
                { index: 1, label: "high_vol", posterior: 0.83, mean_log_return_daily: -0.001, mean_realized_vol_ann: 0.41 },
            ],
            transition_matrix: [[0.98, 0.02], [0.05, 0.95]],
            timeline: [
                { date: "2026-09-25", state: 0, label: "low_vol" },
                { date: "2026-09-28", state: 1, label: "high_vol" },
            ],
        },
        topology: topologyOk
            ? { status: "ok", data_source: "live", labels: ["MSFT", "AAPL"], corr: [[1, 0.6], [0.6, 1]],
                h0_entropy: 2.71, h1_entropy: 0.4, start_date: "2025-09-01", end_date: "2026-09-28", dropped: [] }
            : { status: "unavailable", reason: "basket fetch failed: offline" },
        not_implemented: ["wasserstein_drift", "naive_bayes_classifier"],
        caveats: ["timeline in-sample"], warnings: [],
    },
});

let container;
let root;

beforeEach(() => {
    jest.clearAllMocks();
    fetchPdeSurface.mockImplementation(() => Promise.resolve(pdePayload()));
    fetchRegimeDetect.mockImplementation(() => Promise.resolve(regimePayload()));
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

describe("PdeSurfacePage (live)", () => {
    it("loads the live surface once, with the context ticker and horizon", async () => {
        await act(async () => { root.render(<PdeSurfacePage />); });
        await flush();
        expect(fetchPdeSurface).toHaveBeenCalledTimes(1);
        expect(fetchPdeSurface.mock.calls[0]).toEqual(["MSFT", { horizon: "medium", nDays: 21 }]);
        expect(q("data-source-badge-live")).not.toBeNull();
        expect(q("data-source-badge-mock")).toBeNull();          // no mock data any more
        expect(q("pde-grid-tile").textContent).toContain("3×2");
        expect(q("pde-probup-tile").textContent).toContain("52.0%");
        expect(q("pde-range-tile").textContent).toContain("95.5 – 104.6");
        expect(q("pde-heatmap-canvas")).not.toBeNull();
        expect(q("pde-slice").textContent).toContain("T+2");      // defaults to the last horizon
    });

    it("changing the number of horizons refetches once", async () => {
        await act(async () => { root.render(<PdeSurfacePage />); });
        await flush();
        await change("pde-ndays-select", 42);
        expect(fetchPdeSurface).toHaveBeenCalledTimes(2);
        expect(fetchPdeSurface.mock.calls[1][1].nDays).toBe(42);
    });

    it("shows an error block and the error badge when the endpoint fails", async () => {
        fetchPdeSurface.mockImplementation(() => Promise.reject(new Error("Network Error")));
        await act(async () => { root.render(<PdeSurfacePage />); });
        await flush();
        expect(q("pde-error").textContent).toContain("Network Error");
        expect(q("data-source-badge-error")).not.toBeNull();
    });
});

describe("RegimeDetectionPage (live)", () => {
    it("loads HMM + topology and renders posteriors, correlation and the declared gaps", async () => {
        await act(async () => { root.render(<RegimeDetectionPage />); });
        await flush();
        expect(fetchRegimeDetect).toHaveBeenCalledTimes(1);
        expect(fetchRegimeDetect.mock.calls[0]).toEqual(["MSFT", { nStates: 3, lookbackDays: 504 }]);
        expect(q("regime-active-tile").textContent).toContain("alta volatilità");
        expect(q("regime-phigh-tile").textContent).toContain("83%");
        expect(q("regime-entropy-tile").textContent).toContain("2.71");
        expect(q("corr-matrix").textContent).toContain("0.60");
        expect(q("regime-state-1").textContent).toContain("83%");
        expect(q("regime-not-implemented").textContent).toContain("Wasserstein");
        expect(q("regime-transitions").textContent).toContain("0.950");
    });

    it("degrades gracefully when the basket topology is unavailable", async () => {
        fetchRegimeDetect.mockImplementation(() => Promise.resolve(regimePayload(false)));
        await act(async () => { root.render(<RegimeDetectionPage />); });
        await flush();
        expect(q("regime-topology-unavailable").textContent).toContain("offline");
        expect(q("regime-entropy-tile").textContent).toContain("—");
        expect(q("regime-active-tile")).not.toBeNull();
    });

    it("state count change refetches once; degraded payload shows the banner", async () => {
        await act(async () => { root.render(<RegimeDetectionPage />); });
        await flush();
        fetchRegimeDetect.mockImplementation(() => Promise.resolve(
            { status: "ok", result: { status: "degraded", reason: "fetch failed for MSFT", warnings: [] } }));
        await change("regime-nstates-select", 2);
        expect(fetchRegimeDetect).toHaveBeenCalledTimes(2);
        expect(fetchRegimeDetect.mock.calls[1][1].nStates).toBe(2);
        expect(q("regime-degraded").textContent).toContain("fetch failed for MSFT");
    });
});
