import React, { Profiler, act } from "react";
import { createRoot } from "react-dom/client";

import MssaPage from "./MssaPage";
import { fetchMssaAnalysis } from "../../lib/api";
import { mssaPayload, mssaResult } from "../../lib/__fixtures__/mssaPayload";

jest.mock("../../lib/api", () => ({
    fetchMssaAnalysis: jest.fn(),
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

const DEFAULTS = {
    nPeers: 15, lookbackDays: 504, L: 63, analysisLength: 252, transform: "log_price",
    standardize: "zscore", nSurrogates: 199, breakRank: 3,
};
const pctText = (v) => `${(v * 100).toFixed(1)}%`;

let container;
let root;

beforeEach(() => {
    jest.clearAllMocks();
    fetchMssaAnalysis.mockImplementation(() => Promise.resolve(mssaPayload()));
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
const mount = async (result) => {
    if (result !== undefined) fetchMssaAnalysis.mockImplementation(() => Promise.resolve(mssaPayload(result)));
    await act(async () => { root.render(<MssaPage />); });
    await flush();
};
const expectClean = () => {
    expect(container.textContent).not.toMatch(/NaN|undefined/);
    expect(container.innerHTML).not.toMatch(/NaN|undefined/);
};

describe("MssaPage", () => {
    it("fetches once on mount with the exact defaults and renders k*, the η tiles and the break label", async () => {
        await mount();
        expect(fetchMssaAnalysis).toHaveBeenCalledTimes(1);
        expect(fetchMssaAnalysis.mock.calls[0]).toEqual(["AAPL", DEFAULTS]);
        const e = mssaResult().energy;
        expect(q("mssa-k-tile").textContent).toContain("3");
        expect(q("mssa-k-tile").textContent).toContain("Monte Carlo AR(1)");
        expect(q("mssa-eta-signal-tile").textContent).toContain(pctText(e.eta_signal));
        expect(q("mssa-eta-signal-tile").textContent).toContain("forte");
        expect(q("mssa-eta-trend-tile").textContent).toContain(pctText(e.eta_trend));
        expect(q("mssa-eta-osc-tile").textContent).toContain(pctText(e.eta_osc));
        expect(q("mssa-eta-osc-tile").textContent).toContain("10.0 barre");
        expect(q("mssa-eta-noise-tile").textContent).toContain(pctText(e.eta_noise));
        expect(q("mssa-break-tile").textContent).toContain("2.45 · 3.35");
        expect(q("mssa-break-tile").textContent).toContain("allarme");
        expect(q("mssa-dist-tile").textContent).toContain("0.108");
        expect(q("mssa-basket").textContent).toContain("MSFT");
        expect(q("mssa-dates").textContent).toContain("2026-01-05");
        expect(q("mssa-uncalibrated").textContent).toContain("uncalibrated");
        expect(q("mssa-scree-table").querySelectorAll("tbody tr")).toHaveLength(8);   // tested components
        expect(q("mssa-scree").textContent).toContain("quantile nullo");
        expect(q("mssa-channels").querySelectorAll("tbody tr")[0].textContent).toContain("MSFT");
        expect(q("mssa-dropped").textContent).toContain("ZZZ");
        expect(q("mssa-features").querySelectorAll("tbody tr")).toHaveLength(13);
        expect(q("mssa-content-hash").textContent).toBe(mssaResult().features.content_hash);
        expect(q("mssa-features-panel").textContent).toContain("non collegato al ciclo Elfo v2");
        expect(q("mssa-alarm-segments").textContent).toContain("2 intervalli");
    });

    it("L, surrogates and the lookback window each refetch exactly once with numeric values", async () => {
        await mount();
        await change("mssa-l-select", 42);
        expect(fetchMssaAnalysis).toHaveBeenCalledTimes(2);
        await change("mssa-surrogates-select", 0);
        expect(fetchMssaAnalysis).toHaveBeenCalledTimes(3);
        await change("mssa-lookback-select", 756);
        expect(fetchMssaAnalysis).toHaveBeenCalledTimes(4);
        const calls = fetchMssaAnalysis.mock.calls.map((c) => c[1]);
        expect(calls[1]).toEqual({ ...DEFAULTS, L: 42 });
        expect(calls[2]).toEqual({ ...DEFAULTS, L: 42, nSurrogates: 0 });
        expect(calls[3]).toEqual({ ...DEFAULTS, L: 42, nSurrogates: 0, lookbackDays: 756 });
        expect(typeof calls[1].L).toBe("number");
        expect(typeof calls[2].nSurrogates).toBe("number");
        expect(typeof calls[3].lookbackDays).toBe("number");
    });

    it("switching the reconstruction channel does not refetch", async () => {
        await mount();
        expect(q("mssa-recon-channel").textContent).toBe("AAPL");
        expect(q("mssa-reconstruction").textContent).toContain("unità: log-prezzo standardizzato riportato in scala trasformata");
        await change("mssa-channel-select", "MSFT");
        expect(q("mssa-recon-channel").textContent).toBe("MSFT");
        expect(fetchMssaAnalysis).toHaveBeenCalledTimes(1);
        expect(q("mssa-empty-signal")).toBeNull();
    });

    it("flags an empty signal set in the reconstruction panel", async () => {
        const res = mssaResult();
        res.k_signal = 0;
        res.signal_set = [];
        await mount(res);
        expect(q("mssa-empty-signal").textContent).toContain("k* = 0");
        expectClean();
    });

    it("degraded payload: banner with the reason and no chart", async () => {
        fetchMssaAnalysis.mockImplementation(() => Promise.resolve({
            status: "ok", module: "mssa", ticker: "AAPL", basket: ["AAPL"],
            result: { status: "degraded", reason: "analysis_length = 504 exceeds the 251 available points", warnings: [] },
        }));
        await mount();
        expect(q("mssa-degraded").textContent).toContain("analysis_length = 504 exceeds the 251 available points");
        ["mssa-scree", "mssa-energy", "mssa-reconstruction", "mssa-wcorr-canvas", "mssa-breaks", "mssa-k-tile"]
            .forEach((id) => expect(q(id)).toBeNull());
        expectClean();
    });

    it("network error: shows the ErrorBlock", async () => {
        fetchMssaAnalysis.mockImplementation(() => Promise.reject(new Error("timeout of 180000ms exceeded")));
        await mount();
        expect(q("mssa-error").textContent).toContain("timeout of 180000ms exceeded");
        expect(q("mssa-scree")).toBeNull();
    });

    it("monte_carlo: null → heuristic label, no null-quantile line, no crash", async () => {
        const res = mssaResult();
        res.monte_carlo = null;
        res.meta.noise_method = "cumulative_energy";
        res.params.energy_threshold = 0.9;
        await mount(res);
        expect(q("mssa-noise-method").textContent).toContain("euristica");
        expect(q("mssa-k-tile").textContent).toContain("euristica energia");
        expect(q("mssa-scree").textContent).not.toContain("quantile nullo");
        expect(q("mssa-scree-table").querySelectorAll("tbody tr")).toHaveLength(12);   // n_classified, no p-values
        expectClean();
    });

    it("breaks: null (or a breaks_error) → notice instead of the break charts", async () => {
        const res = mssaResult();
        res.breaks = null;
        res.features.global.mssa_break_s = null;
        res.features.global.mssa_break_z = null;
        res.features.global.mssa_break_alarm = null;
        res.features.labels.break = null;
        await mount(res);
        expect(q("mssa-no-breaks")).not.toBeNull();
        expect(q("mssa-break-z")).toBeNull();
        expect(q("mssa-break-tile").textContent).toContain("— · —");
        expectClean();

        act(() => root.unmount());
        root = createRoot(container);
        const res2 = mssaResult();
        res2.meta.breaks_error = "break_rank 5 exceeds the base trajectory rank";
        await mount(res2);
        expect(q("mssa-no-breaks").textContent).toContain("break_rank 5 exceeds the base trajectory rank");
        expect(q("mssa-break-s")).toBeNull();
    });

    it("never renders NaN or undefined, even with non-finite values in the payload", async () => {
        await mount();
        expectClean();
        act(() => root.unmount());
        root = createRoot(container);
        const res = mssaResult();
        res.energy.eta_osc = NaN;
        res.k_signal = undefined;
        res.spectrum.eigenvalues[2] = NaN;
        res.monte_carlo.p_value_own[1] = NaN;
        res.channel_signal_share[0] = NaN;
        res.mode1_loading_rel = [];
        res.breaks.z[29] = NaN;
        res.features.global.mssa_subspace_dist = NaN;
        res.features.global.mssa_dominant_period_bars = undefined;
        res.meta.svd_driver = undefined;
        delete res.reconstruction;
        await mount(res);
        expect(q("mssa-no-reconstruction")).not.toBeNull();
        expectClean();
    });

    it("shows the caveats and the run warnings", async () => {
        await mount();
        expect(q("mssa-caveats").textContent).toContain("not trading signals");
        expect(q("mssa-caveats").textContent).toContain("synthetic run warning");
    });

    it("renders the w-correlation heatmap with its legend", async () => {
        await mount();
        expect(q("mssa-wcorr-canvas")).not.toBeNull();
        expect(q("mssa-wcorr-legend").textContent).toContain("blocchi 2×2 ad alta correlazione = coppie oscillatorie");
        expect(q("mssa-wcorr-hover").textContent).toContain("ρ_w(i, j)");
    });

    describe("structural-break badge", () => {
        const badge = () => q("mssa-break-badge");
        const remount = async (res) => {
            act(() => root.unmount());
            root = createRoot(container);
            await mount(res);
        };
        const lastZ = (res, value) => {
            res.breaks.z[res.breaks.z.length - 1] = value;
            res.features.global.mssa_break_z = value;
        };

        it("ALLARME when the last alarm_state is 1", async () => {
            await mount();
            expect(badge().getAttribute("data-state")).toBe("alarm");
            expect(badge().textContent).toContain("ALLARME");
            expect(badge().textContent).toContain("z = 3.35");
            expect(badge().textContent).toContain("soglie non calibrate");
            expectClean();
        });

        it("ELEVATO when the alarm is off but z ≥ z_in", async () => {
            const res = mssaResult();
            res.breaks.alarm_state = res.breaks.alarm_state.map(() => 0);
            res.features.global.mssa_break_alarm = 0;
            res.features.labels.break = null;
            lastZ(res, 2.3);                                              // z_in = 2
            await mount(res);
            expect(badge().getAttribute("data-state")).toBe("elevated");
            expect(badge().textContent).toContain("ELEVATO");
            expect(badge().textContent).toContain("soglie non calibrate");
            await remount((() => {
                const r = mssaResult();
                r.breaks.alarm_state = r.breaks.alarm_state.map(() => 0);
                lastZ(r, 0.4);
                r.features.labels.break = "elevated";                     // backend label wins over z < z_in
                return r;
            })());
            expect(badge().textContent).toContain("ELEVATO");
            expectClean();
        });

        it("NORMALE when the alarm is off and z < z_in", async () => {
            const res = mssaResult();
            res.breaks.alarm_state = res.breaks.alarm_state.map(() => 0);
            res.features.global.mssa_break_alarm = 0;
            res.features.labels.break = "normal";
            lastZ(res, 0.4);
            await mount(res);
            expect(badge().getAttribute("data-state")).toBe("normal");
            expect(badge().textContent).toContain("NORMALE");
            expect(badge().textContent).toContain("soglie non calibrate");
            expect(q("mssa-break-badge-reason")).toBeNull();
            expectClean();
        });

        it("N/D with the reason when the breaks are absent or failed", async () => {
            const res = mssaResult();
            res.breaks = null;
            res.features.labels.break = null;
            await mount(res);
            expect(badge().getAttribute("data-state")).toBe("na");
            expect(badge().textContent).toContain("N/D");
            expect(q("mssa-break-badge-reason").textContent).toContain("serie dei break assente nel payload");
            expect(badge().textContent).toContain("soglie non calibrate");

            const res2 = mssaResult();
            res2.meta.breaks_error = "break_rank 5 exceeds the base trajectory rank";
            await remount(res2);
            expect(badge().getAttribute("data-state")).toBe("na");
            expect(q("mssa-break-badge-reason").textContent).toContain("break_rank 5 exceeds the base trajectory rank");
            expectClean();
        });
    });

    it("rank ↔ energy panel: cumulative η_k with k* and the S boundary, the levers and the Wildi note", async () => {
        await mount();
        const markers = q("mssa-rank-markers").textContent;
        expect(markers).toContain("k* = 3");
        expect(markers).toContain("confine di S = 3");                     // signal_set = {0, 1, 2}
        const levers = q("mssa-rank-levers").textContent;
        ["surrogati", "α", "L"].forEach((w) => expect(levers).toContain(w));
        expect(q("mssa-wildi-note").textContent).toContain("arXiv 2602.13722");
        expect(q("mssa-wildi-note").textContent).toContain("non implementato in questo backend");
        expectClean();
    });

    it("the α control is a refetching select and the default sends no α", async () => {
        await mount();
        expect(fetchMssaAnalysis.mock.calls[0][1].alpha).toBeUndefined();          // dropped by definedParams
        await change("mssa-alpha-select", 0.01);
        expect(fetchMssaAnalysis).toHaveBeenCalledTimes(2);
        expect(fetchMssaAnalysis.mock.calls[1][1]).toEqual({ ...DEFAULTS, alpha: 0.01 });
    });

    it("has no holding-time control and no Holding Time / MSE panel", async () => {
        await mount();
        const holding = /holding|mse/i;
        container.querySelectorAll("select, input, button, [role='slider'], [role='combobox']").forEach((el) => {
            expect(`${el.getAttribute("data-testid") || ""} ${el.getAttribute("aria-label") || ""} ${el.textContent}`)
                .not.toMatch(holding);
        });
        container.querySelectorAll("[data-testid]").forEach((el) => {
            expect(el.getAttribute("data-testid")).not.toMatch(holding);
        });
        // the only mention of the holding time is the note that it belongs to a different method
        const mentions = [...container.querySelectorAll("*")]
            .filter((el) => el.children.length === 0 && /holding time/i.test(el.textContent));
        expect(mentions.map((el) => el.getAttribute("data-testid"))).toEqual(["mssa-wildi-note"]);
        expect(container.textContent).not.toMatch(/Holding Time \/ MSE/);
    });

    it("does not loop renders", async () => {
        let renders = 0;
        await act(async () => {
            root.render(<Profiler id="p" onRender={() => { renders += 1; }}><MssaPage /></Profiler>);
        });
        await flush();
        const settled = renders;
        await act(async () => {});
        expect(renders).toBe(settled);
        expect(settled).toBeLessThanOrEqual(6);
    });
});
