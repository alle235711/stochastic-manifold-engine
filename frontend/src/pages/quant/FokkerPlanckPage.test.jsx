import React, { act } from "react";
import { createRoot } from "react-dom/client";

import FokkerPlanckPage from "./FokkerPlanckPage";
import { fetchPredictFokkerPlanck } from "../../lib/api";

jest.mock("../../lib/api", () => ({ fetchPredictFokkerPlanck: jest.fn() }));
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
        current_price: 200,
        expected_price_t5: 201, expected_price_t21: 205,
        var_95_t5: 190, var_95_t21: 180,
        prob_up_t5: 0.52, prob_up_t21: 0.55,
        x_grid: [190, 200, 210], pdf_t1: [0.1, 0.3, 0.1], pdf_t5: [0.1, 0.25, 0.12], pdf_t21: [0.1, 0.2, 0.15],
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
    fetchPredictFokkerPlanck.mockReset();
    fetchPredictFokkerPlanck.mockImplementation((ticker, opts) => Promise.resolve(payload(opts)));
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

it("fetches once on mount then once per ψ commit, forwarding sentimentIndex, and shows the counterfactual badge", async () => {
    await act(async () => { root.render(<FokkerPlanckPage />); });
    await flush();
    expect(fetchPredictFokkerPlanck).toHaveBeenCalledTimes(1);
    expect(fetchPredictFokkerPlanck.mock.calls[0][1].sentimentIndex).toBe(0);
    // ψ = 0 on mount ⇒ no counterfactual badge yet.
    expect(q("fp-counterfactual-badge")).toBeNull();

    const thumb = q("predict-sentiment-slider-thumb");
    for (let i = 0; i < 3; i += 1) {
        await act(async () => {
            thumb.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
        });
    }
    await flush();
    await flush();
    // 3 commits (0 → -0.1 → -0.2 → -0.3) ⇒ exactly 3 additional fetches, no loop.
    expect(fetchPredictFokkerPlanck).toHaveBeenCalledTimes(4);
    expect(fetchPredictFokkerPlanck.mock.calls.map((c) => c[1].sentimentIndex)).toEqual([0, -0.1, -0.2, -0.3]);
    expect(q("fp-counterfactual-badge").textContent).toContain("-0.3");
});
