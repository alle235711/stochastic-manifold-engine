import React, { act } from "react";
import { createRoot } from "react-dom/client";

import NeuralOperatorsPage, { DISCLAIMER, NEGATIVE_CONTROL, LAMBDA2_NOTE } from "./NeuralOperatorsPage";
import { fetchNeuralOperatorGP } from "../../lib/api";
import { NOGP_CLI, degradedNoCheckpoint, degradedNoML, okPayload, sparsePayload } from "../../lib/__fixtures__/nogpPayload";

jest.mock("../../lib/api", () => ({ fetchNeuralOperatorGP: jest.fn() }));
jest.mock("react-router-dom", () => ({
    useSearchParams: () => [new URLSearchParams(), () => {}],
}), { virtual: true });
jest.mock("../../context/TickerContext", () => ({ useTicker: () => ({ symbol: "BBB" }) }));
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
// jsdom has no canvas backend
HTMLCanvasElement.prototype.getContext = () => null;

let container;
let root;

const flush = async () => {
    for (let i = 0; i < 8; i += 1) {
        // eslint-disable-next-line no-await-in-loop
        await Promise.resolve();
    }
};

async function mount() {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    await act(async () => {
        root.render(<NeuralOperatorsPage />);
        await flush();
    });
}

afterEach(async () => {
    if (root) await act(async () => root.unmount());
    if (container) container.remove();
    root = null;
    container = null;
    jest.clearAllMocks();
});

const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const all = (id) => container.querySelectorAll(`[data-testid="${id}"]`);
const expectClean = () => expect(container.textContent).not.toMatch(/\bNaN\b|\bundefined\b|Infinity/);
const expectBanners = () => {
    expect(q("nogp-disclaimer").textContent).toContain(DISCLAIMER);
    expect(q("nogp-negative-control").textContent).toContain(NEGATIVE_CONTROL);
};

describe("NeuralOperatorsPage", () => {
    it("renders a complete synthetic payload", async () => {
        fetchNeuralOperatorGP.mockResolvedValue(okPayload());
        await mount();
        expect(fetchNeuralOperatorGP).toHaveBeenCalledWith("BBB", { lookbackDays: 504 });
        expectBanners();
        expect(q("nogp-gap-tile").textContent).toContain("0.3100");
        expect(q("nogp-rank-tile").textContent).toContain("3.60");
        expect(q("nogp-spectrum")).not.toBeNull();
        expect(q("nogp-date-readout").textContent).toContain("2026-09-01");     // last of 63 dates
        expect(q("nogp-band-low").textContent).toBe("62.0%");
        expect(q("nogp-band-high").textContent).toBe("13.0%");
        expect(all("nogp-asset-row")).toHaveLength(6);
        expect(q("nogp-assets").textContent).toContain("σ̂ (scala EWMA)");
        expect(all("nogp-edge-row")).toHaveLength(2);
        expect(q("nogp-directions").textContent).toContain("direzioni predittive, non causali");
        expect(q("nogp-lambda2-note").textContent).toBe(LAMBDA2_NOTE);
        expect(q("nogp-no-adjacency").textContent).toContain("non presente nel payload");
        expect(q("nogp-no-eval").textContent).toContain("non presente nel payload");
        expect(q("nogp-evaluated").textContent).toBe("sì");
        expect(q("nogp-missing-columns").textContent).toContain("log det Σ(z)");
        expect(q("nogp-caveats").textContent).toContain("predictive, not causal");
        expect(q("nogp-degraded")).toBeNull();
        expectClean();
    });

    it("sorts the asset table locally", async () => {
        fetchNeuralOperatorGP.mockResolvedValue(okPayload());
        await mount();
        await act(async () => { q("nogp-sort-granger_out_share").click(); await flush(); });
        const rows = all("nogp-asset-row");
        expect(rows[0].textContent).toContain("AAA");
        expect(rows[rows.length - 1].textContent).toContain("FFF");
        expect(fetchNeuralOperatorGP).toHaveBeenCalledTimes(1);
    });

    it("moves the date slider without a new request", async () => {
        fetchNeuralOperatorGP.mockResolvedValue(okPayload());
        await mount();
        const slider = q("nogp-date-slider");
        const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
        await act(async () => {
            set.call(slider, "0");
            slider.dispatchEvent(new Event("input", { bubbles: true }));
            await flush();
        });
        expect(q("nogp-date-readout").textContent).toContain("2026-07-01");
        expect(q("nogp-date-readout").textContent).toContain("0.2500");
        await act(async () => {
            set.call(slider, "10");
            slider.dispatchEvent(new Event("input", { bubbles: true }));
            await flush();
        });
        expect(q("nogp-date-readout").textContent).toContain("2026-07-11");
        expect(q("nogp-date-readout").textContent).toContain("—");               // null share at i = 10
        expect(fetchNeuralOperatorGP).toHaveBeenCalledTimes(1);
        expectClean();
    });

    it.each([
        ["no checkpoint", degradedNoCheckpoint, true],
        ["no ML extra", degradedNoML, false],
    ])("renders the degraded state (%s) with the payload reason", async (_name, make, hasCli) => {
        fetchNeuralOperatorGP.mockResolvedValue(make());
        await mount();
        expectBanners();
        expect(q("nogp-degraded-reason").textContent).toBe(make().result.reason);
        if (hasCli) {
            expect(q("nogp-cli").textContent).toBe(NOGP_CLI);
            expect(q("nogp-degraded-symbols").textContent).toContain("6");
        } else {
            expect(q("nogp-cli")).toBeNull();
            expect(q("nogp-no-cli")).not.toBeNull();
        }
        ["nogp-no-spectrum", "nogp-no-history", "nogp-no-bands", "nogp-no-assets", "nogp-no-directions",
            "nogp-no-eval", "nogp-no-features"].forEach((id) => {
            expect(q(id).textContent).toContain("non presente nel payload");
        });
        expect(q("nogp-tiles")).toBeNull();
        expect(q("nogp-caveats").textContent).toContain("Overfitting");
        expectClean();
    });

    it("renders a network error with the banners", async () => {
        fetchNeuralOperatorGP.mockRejectedValue(new Error("Network Error"));
        await mount();
        expectBanners();
        expect(q("nogp-error").textContent).toContain("Network Error");
        expect(q("nogp-no-spectrum")).not.toBeNull();
        expectClean();
    });

    it("keeps the banners while loading", async () => {
        fetchNeuralOperatorGP.mockImplementation(() => new Promise(() => {}));
        await mount();
        expectBanners();
        expect(q("nogp-loading")).not.toBeNull();
        expectClean();
    });

    it("says which optional fields are absent", async () => {
        fetchNeuralOperatorGP.mockResolvedValue(sparsePayload());
        await mount();
        expectBanners();
        expect(q("nogp-no-history").textContent).toContain("non presente nel payload");
        expect(q("nogp-no-band-history")).not.toBeNull();
        expect(q("nogp-no-bands")).not.toBeNull();
        expect(q("nogp-no-directions")).not.toBeNull();
        expect(q("nogp-no-features")).not.toBeNull();
        expect(q("nogp-date-slider")).toBeNull();
        expect(q("nogp-spectrum")).not.toBeNull();
        expect(all("nogp-asset-row")).toHaveLength(6);
        const missing = q("nogp-missing-columns").textContent;
        expect(missing).toContain("quota idiosincratica");
        expect(missing).toContain("centralità");
        expect(q("nogp-directions").textContent).toContain("no out-of-sample evaluation");
        expect(q("nogp-evaluated").textContent).toBe("—");
        expectClean();
    });
});
