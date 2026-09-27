import React, { act } from "react";
import { createRoot } from "react-dom/client";

import PredictiveDashboardPage from "./PredictiveDashboardPage";
import { fetchPredictUnified } from "../../lib/api";

jest.mock("../../lib/api", () => ({ fetchPredictUnified: jest.fn() }));
// react-router-dom v7 ships an `exports` map that CRA's Jest 27 resolver cannot
// follow; the page only needs <Link> and useSearchParams, so stub those.
jest.mock("react-router-dom", () => ({
    Link: ({ to, children, ...rest }) => <a href={to} {...rest}>{children}</a>,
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

const payload = (psi) => ({
    result: {
        signal: "FLAT", composite_score: 0, current_price: 200, weights: null, contributions: {}, terms: {},
        modules: {},
        parameter_field: {
            mu: 0, sigma: 0.2, sigma_base: 0.2, lambda_j: 1.5, jump_mu: -0.02, jump_sigma: 0.03,
            jump_mean_relative: -0.0195, kappa: 7, theta: 192, inputs: {},
            behavioral: { sentiment_index: psi, applied: psi !== 0, kappa_geom: 7, theta_geom: 192, lambda_j_geom: 1.5 },
        },
    },
});

let container;
let root;

beforeEach(() => {
    fetchPredictUnified.mockReset();
    fetchPredictUnified.mockImplementation((ticker, opts) => Promise.resolve(payload(opts.sentimentIndex)));
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
});

afterEach(() => {
    act(() => root.unmount());
    container.remove();
});

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it("fetches once on mount and exactly once per committed ψ, forwarding sentimentIndex", async () => {
    await act(async () => {
        root.render(<PredictiveDashboardPage />);
    });
    await flush();
    expect(fetchPredictUnified).toHaveBeenCalledTimes(1);
    expect(fetchPredictUnified.mock.calls[0][1].sentimentIndex).toBe(0);

    const thumb = container.querySelector('[data-testid="predict-sentiment-slider-thumb"]');
    for (let i = 0; i < 3; i += 1) {
        await act(async () => {
            thumb.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
        });
    }
    await flush();
    await flush();
    const psis = fetchPredictUnified.mock.calls.map((c) => c[1].sentimentIndex);
    expect(psis).toEqual([0, -0.1, -0.2, -0.3]);          // no extra (looping) fetches
    expect(container.querySelector('[data-testid="unified-counterfactual-badge"]').textContent).toContain("-0.3");
});

it("ignores a stale response that resolves after a newer one", async () => {
    let resolveFirst;
    fetchPredictUnified
        .mockImplementationOnce(() => new Promise((r) => { resolveFirst = () => r(payload(0)); }))
        .mockImplementation((ticker, opts) => Promise.resolve(payload(opts.sentimentIndex)));
    await act(async () => {
        root.render(<PredictiveDashboardPage />);
    });
    const thumb = container.querySelector('[data-testid="predict-sentiment-slider-thumb"]');
    await act(async () => {
        thumb.dispatchEvent(new KeyboardEvent("keydown", { key: "End", bubbles: true }));
    });
    await flush();
    await act(async () => { resolveFirst(); });
    await flush();
    const badge = container.querySelector('[data-testid="unified-counterfactual-badge"]');
    expect(badge).not.toBeNull();
    expect(badge.textContent).toContain("1.0");
});

it("refetches exactly once when γ is committed", async () => {
    await act(async () => {
        root.render(<PredictiveDashboardPage />);
    });
    await flush();
    expect(fetchPredictUnified).toHaveBeenCalledTimes(1);
    expect(fetchPredictUnified.mock.calls[0][1].gamma).toBe(2.0);

    const thumb = container.querySelector('[data-testid="hjb-gamma-slider-thumb"]');
    await act(async () => {
        thumb.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    });
    await flush();
    await flush();
    // one γ commit (2.0 → 2.5) ⇒ a single additional fetch, no loop
    expect(fetchPredictUnified).toHaveBeenCalledTimes(2);
    expect(fetchPredictUnified.mock.calls[1][1].gamma).toBe(2.5);
});
