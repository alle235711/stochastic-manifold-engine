import React, { Profiler, act } from "react";
import { createRoot } from "react-dom/client";

import MetricGraphPage from "./MetricGraphPage";
import { fetchMetricGraph } from "../../lib/api";

jest.mock("../../lib/api", () => ({ fetchMetricGraph: jest.fn() }));
jest.mock("react-router-dom", () => ({
    useSearchParams: () => [new URLSearchParams(), () => {}],
}), { virtual: true });
jest.mock("../../context/TickerContext", () => ({ useTicker: () => ({ symbol: "SPY" }) }));
// Recharts v3 ships an `exports` map CRA's Jest 27 resolver can't follow; a
// pass-through virtual mock lets us assert on tiles/text, not the SVG.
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

const payload = () => ({
    status: "ok",
    graph: {
        N: 6, n_vertices: 5, n_edges: 6, beta_1: 2, n_components: 1, L_tot: 8.5,
        n_tree_edges: 4, n_extra_edges: 2, contracted_pairs: [[1, 2]],
        vertex_labels: ["AAPL", "MSFT+GOOG", "NVDA", "XOM", "CVX"],
        edges: [
            { u: 0, v: 1, length: 1.0, is_tree: true },
            { u: 1, v: 2, length: 1.1, is_tree: true },
            { u: 2, v: 3, length: 1.2, is_tree: true },
            { u: 3, v: 4, length: 0.9, is_tree: true },
            { u: 0, v: 2, length: 1.4, is_tree: false },
            { u: 1, v: 4, length: 1.5, is_tree: false },
        ],
        mp_clip: true, q: 0.1, sigma2: 0.9, lambda_plus: 1.4,
    },
    spectrum: {
        extrapolated: [0.0, 1.2, 4.5, 4.5, 9.0],
        raw: [0.0, 1.25, 4.6, 4.6, 9.2],
        multiplicities: [1, 1, 2, 2, 1],
    },
    modes: [
        { index: 1, eigenvalue: 0.0, eigenvalue_raw: 0.0, multiplicity: 1, weyl_remainder: 0.0,
          ipr: 0.82, mass_by_vertex: [0.1, 0.65, 0.1, 0.1, 0.05], nodal_count: 0, nodal_surplus: 0 },
        { index: 2, eigenvalue: 1.2, eigenvalue_raw: 1.25, multiplicity: 1, weyl_remainder: 0.1,
          ipr: 0.4, mass_by_vertex: [0.3, 0.2, 0.2, 0.2, 0.1], nodal_count: 1, nodal_surplus: 1 },
        { index: 3, eigenvalue: 4.5, eigenvalue_raw: 4.6, multiplicity: 2, weyl_remainder: 0.2,
          ipr: 0.3, mass_by_vertex: [0.2, 0.2, 0.2, 0.2, 0.2], nodal_count: null, nodal_surplus: null },
        { index: 4, eigenvalue: 4.5, eigenvalue_raw: 4.6, multiplicity: 2, weyl_remainder: 0.2,
          ipr: 0.3, mass_by_vertex: [0.2, 0.2, 0.2, 0.2, 0.2], nodal_count: null, nodal_surplus: null },
        { index: 5, eigenvalue: 9.0, eigenvalue_raw: 9.2, multiplicity: 1, weyl_remainder: 0.3,
          ipr: 0.25, mass_by_vertex: [0.1, 0.1, 0.1, 0.3, 0.4], nodal_count: 4, nodal_surplus: 0 },
    ],
    spectral_gap: 1.2,
    potential: {
        mode: "linear", Lambda: 1.0, epsilon: 0.05, L_bar: 1.2, D_ref: 0.01,
        D_asset: { AAPL: 0.01, MSFT: 0.5, GOOG: 0.4, NVDA: 0.02, XOM: 0.08, CVX: 0.03 },
        D_vertex: [0.01, 0.45, 0.02, 0.08, 0.03], v_tilde: [1.0, 0.02, 0.8, 0.3, 0.6],
    },
    diagnostics: { n_dof: 1500, h: 0.006, residual_max: 1e-15, ortho_err: 1e-15, error_estimator: 5e-5 },
    warnings: [],
});

let container;
let root;

beforeEach(() => {
    fetchMetricGraph.mockReset();
    fetchMetricGraph.mockImplementation(() => Promise.resolve({ result: payload() }));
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


it("fetches once on mount", async () => {
    await act(async () => { root.render(<MetricGraphPage />); });
    await flush();
    expect(fetchMetricGraph).toHaveBeenCalledTimes(1);
    expect(fetchMetricGraph.mock.calls[0][1].lambda).toBeCloseTo(1, 10);   // Λ=10^0
});

it("commits Λ once per arrow key with lambda = 10^(x+0.1)", async () => {
    await act(async () => { root.render(<MetricGraphPage />); });
    await flush();
    const thumb = q("mg-lambda-slider-thumb");
    await act(async () => {
        thumb.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    });
    await flush();
    await flush();
    expect(fetchMetricGraph).toHaveBeenCalledTimes(2);
    expect(fetchMetricGraph.mock.calls[1][1].lambda).toBeCloseTo(Math.pow(10, 0.1), 6);
});

it("V≡0 sends lambda 0", async () => {
    await act(async () => { root.render(<MetricGraphPage />); });
    await flush();
    await act(async () => { q("mg-vzero-toggle").click(); });
    await flush();
    await flush();
    expect(fetchMetricGraph).toHaveBeenCalledTimes(2);
    expect(fetchMetricGraph.mock.calls[1][1].lambda).toBe(0);
});

it("changing k triggers exactly one fetch with the new k", async () => {
    await act(async () => { root.render(<MetricGraphPage />); });
    await flush();
    const sel = q("mg-k-select");
    await act(async () => {
        sel.value = "30";
        sel.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await flush();
    await flush();
    expect(fetchMetricGraph).toHaveBeenCalledTimes(2);
    expect(fetchMetricGraph.mock.calls[1][1].k).toBe(30);
});

it("ignores a stale response that resolves after a newer one", async () => {
    let resolveFirst;
    const stale = { ...payload() };
    stale.graph = { ...stale.graph, beta_1: 999 };            // marker for the stale one
    fetchMetricGraph
        .mockImplementationOnce(() => new Promise((r) => { resolveFirst = () => r({ result: stale }); }))
        .mockImplementation(() => Promise.resolve({ result: payload() }));
    await act(async () => { root.render(<MetricGraphPage />); });
    await act(async () => { q("mg-vzero-toggle").click(); });  // supersedes the first request
    await flush();
    await act(async () => { resolveFirst(); });                // stale resolves last
    await flush();
    expect(q("mg-beta1-tile").textContent).toContain("2");     // newest wins, not 999
    expect(q("mg-beta1-tile").textContent).not.toContain("999");
});

it("does not loop renders after a commit", async () => {
    let renders = 0;
    function Host() {
        return (
            <Profiler id="p" onRender={() => { renders += 1; }}>
                <MetricGraphPage />
            </Profiler>
        );
    }
    await act(async () => { root.render(<Host />); });
    await flush();
    const afterMount = renders;
    await act(async () => {
        q("mg-lambda-slider-thumb").dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    });
    await flush();
    const settled = renders;
    await act(async () => {});
    expect(renders).toBe(settled);
    expect(settled - afterMount).toBeLessThanOrEqual(6);       // one commit + fetch resolve
});

it("renders topological tiles and localizes the ground state on the max-mass (fused) vertex", async () => {
    await act(async () => { root.render(<MetricGraphPage />); });
    await flush();
    expect(q("mg-beta1-tile").textContent).toContain("2");
    expect(q("mg-surplus-tile").textContent).toContain("1 / 2");   // max simple surplus / β₁
    const firstRow = q("mg-gs-row-0");
    expect(firstRow.textContent).toContain("MSFT+GOOG");           // vertex 1 has max mass 0.65
    expect(firstRow.textContent).toContain("+");
});

it("shows the degraded banner for a degraded payload", async () => {
    fetchMetricGraph.mockImplementation(() => Promise.resolve(
        { result: { status: "degraded", reason: "insufficient data", warnings: ["insufficient data"] } }));
    await act(async () => { root.render(<MetricGraphPage />); });
    await flush();
    expect(q("mg-degraded")).not.toBeNull();
});
