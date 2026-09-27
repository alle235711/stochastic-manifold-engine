import React, { act } from "react";
import { createRoot } from "react-dom/client";

import HjbPolicyPage from "./HjbPolicyPage";
import { fetchPredictHjb } from "../../lib/api";

jest.mock("../../lib/api", () => ({ fetchPredictHjb: jest.fn() }));
// react-router-dom v7 ships an `exports` map that CRA's Jest 27 resolver cannot
// follow; the page only needs useSearchParams, so stub it (no ?sentiment_index).
jest.mock("react-router-dom", () => ({
    useSearchParams: () => [new URLSearchParams(), () => {}],
}), { virtual: true });
jest.mock("../../context/TickerContext", () => ({ useTicker: () => ({ symbol: "AAPL" }) }));
jest.mock("../../context/HorizonContext", () => ({ useHorizon: () => ({ horizon: "medium" }) }));

global.IS_REACT_ACT_ENVIRONMENT = true;
global.ResizeObserver = global.ResizeObserver || class {
    observe() {}
    unobserve() {}
    disconnect() {}
};

const payload = (opts) => ({
    result: {
        optimal_action: "LONG",
        value_at_current_price: 1.23,
        risk_aversion_used: opts.gamma,
        confidence: 0.5,
        current_price: 200,
        x_grid: [190, 200, 210],
        value_grid: [0.1, 0.2, 0.15],
        policy_grid: [1, 1, 0],
        parameter_field: {
            mu: 0, sigma: 0.2, sigma_base: 0.2, lambda_j: 1.5, jump_mu: -0.02, jump_sigma: 0.03,
            jump_mean_relative: -0.0195, kappa: 7, theta: 192, inputs: {},
            behavioral: {
                sentiment_index: opts.sentimentIndex, applied: opts.sentimentIndex !== 0,
                kappa_geom: 7, theta_geom: 192, lambda_j_geom: 1.5,
            },
        },
    },
});

let container;
let root;

beforeEach(() => {
    fetchPredictHjb.mockReset();
    fetchPredictHjb.mockImplementation((ticker, opts) => Promise.resolve(payload(opts)));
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
const press = async (id, key) => {
    await act(async () => {
        q(id).dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
    });
};

it("fetches once on mount, once per γ commit and once per ψ commit — no extra fetches", async () => {
    await act(async () => { root.render(<HjbPolicyPage />); });
    await flush();
    expect(fetchPredictHjb).toHaveBeenCalledTimes(1);
    expect(fetchPredictHjb.mock.calls[0][1].gamma).toBe(2.0);
    expect(fetchPredictHjb.mock.calls[0][1].sentimentIndex).toBe(0);

    // 3 γ commits: 2.0 → 2.5 → 3.0 → 3.5 on the 0.5 lattice.
    for (let i = 0; i < 3; i += 1) await press("hjb-gamma-slider-thumb", "ArrowRight");
    await flush();
    await flush();
    expect(fetchPredictHjb).toHaveBeenCalledTimes(4);
    expect(fetchPredictHjb.mock.calls.slice(1, 4).map((c) => c[1].gamma)).toEqual([2.5, 3.0, 3.5]);

    // 2 ψ commits: 0 → -0.1 → -0.2 (γ stays at its last committed 3.5).
    for (let i = 0; i < 2; i += 1) await press("predict-sentiment-slider-thumb", "ArrowLeft");
    await flush();
    await flush();
    expect(fetchPredictHjb).toHaveBeenCalledTimes(6);
    expect(fetchPredictHjb.mock.calls.slice(4, 6).map((c) => c[1].sentimentIndex)).toEqual([-0.1, -0.2]);
    expect(fetchPredictHjb.mock.calls.slice(4, 6).map((c) => c[1].gamma)).toEqual([3.5, 3.5]);

    // Settle: no looping fetch appears after the flush.
    await flush();
    expect(fetchPredictHjb).toHaveBeenCalledTimes(6);
    expect(q("hjb-counterfactual-badge").textContent).toContain("-0.2");
});

it("ignores a stale response that resolves after a newer one", async () => {
    let resolveFirst;
    fetchPredictHjb
        .mockImplementationOnce(() => new Promise((r) => { resolveFirst = () => r(payload({ gamma: 2.0, sentimentIndex: 0 })); }))
        .mockImplementation((ticker, opts) => Promise.resolve(payload(opts)));
    await act(async () => { root.render(<HjbPolicyPage />); });

    await press("predict-sentiment-slider-thumb", "End");   // ψ → +1.0
    await flush();
    await act(async () => { resolveFirst(); });             // stale (ψ = 0) resolves last
    await flush();

    const badge = q("hjb-counterfactual-badge");
    expect(badge).not.toBeNull();
    expect(badge.textContent).toContain("1.0");             // newest ψ wins
});
