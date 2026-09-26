import React, { act } from "react";
import { createRoot } from "react-dom/client";

import QuantAdvisorPage from "./QuantAdvisorPage";
import {
    fetchEnsembleSdeForecast,
    fetchPredictUnified,
    fetchQuantAgentStatus,
    fetchSupportMatrix,
    streamQuantAdvisor,
} from "../../lib/api";

jest.mock("../../lib/api", () => ({
    fetchQuantAgentStatus: jest.fn(),
    fetchPredictUnified: jest.fn(),
    fetchSupportMatrix: jest.fn(),
    fetchEnsembleSdeForecast: jest.fn(),
    streamQuantAdvisor: jest.fn(),
}));
jest.mock("../../context/TickerContext", () => ({ useTicker: () => ({ symbol: "AAPL" }) }));

global.IS_REACT_ACT_ENVIRONMENT = true;
global.ResizeObserver = global.ResizeObserver || class {
    observe() {}
    unobserve() {}
    disconnect() {}
};

let container;
let root;

beforeEach(() => {
    jest.clearAllMocks();
    fetchQuantAgentStatus.mockResolvedValue({ configured: true, model: "test" });
    fetchPredictUnified.mockImplementation((t, opts) =>
        Promise.resolve({ result: { current_price: 200, parameter_field: { behavioral: { sentiment_index: opts.sentimentIndex } } } }));
    fetchSupportMatrix.mockResolvedValue(null);
    fetchEnsembleSdeForecast.mockResolvedValue(null);
    streamQuantAdvisor.mockReturnValue({ abort: () => {} });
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

it("ψ refetches only the unified engine and is forwarded to the advisor stream", async () => {
    await act(async () => { root.render(<QuantAdvisorPage />); });
    await flush();
    expect(fetchPredictUnified).toHaveBeenCalledTimes(1);
    expect(fetchSupportMatrix).toHaveBeenCalledTimes(1);
    expect(fetchEnsembleSdeForecast).toHaveBeenCalledTimes(1);

    const thumb = q("advisor-sentiment-slider-thumb");
    for (let i = 0; i < 4; i += 1) {
        await act(async () => {
            thumb.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
        });
    }
    await flush();
    expect(fetchPredictUnified.mock.calls.map((c) => c[1].sentimentIndex)).toEqual([0, -0.1, -0.2, -0.3, -0.4]);
    // sentiment-independent blocks are not refetched
    expect(fetchSupportMatrix).toHaveBeenCalledTimes(1);
    expect(fetchEnsembleSdeForecast).toHaveBeenCalledTimes(1);
    expect(q("advisor-counterfactual-note")).not.toBeNull();

    await act(async () => { q("advisor-analyze-button").click(); });
    expect(streamQuantAdvisor).toHaveBeenCalledTimes(1);
    expect(streamQuantAdvisor.mock.calls[0][0].sentiment_index).toBe(-0.4);
});
