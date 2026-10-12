import React, { act } from "react";
import { createRoot } from "react-dom/client";

import IntradaySniperPage from "./IntradaySniperPage";
import {
    activateSniper, deactivateSniper, fetchSniperBars, fetchSniperSignals, fetchSniperStats,
    fetchSniperStatus,
} from "../../lib/api";
import { DISCLAIMER_TEXT } from "../../lib/sniper";

jest.mock("../../lib/api", () => ({
    API: "http://localhost:8000/api",
    fetchSniperStatus: jest.fn(),
    fetchSniperSignals: jest.fn(),
    fetchSniperStats: jest.fn(),
    fetchSniperBars: jest.fn(),
    activateSniper: jest.fn(),
    deactivateSniper: jest.fn(),
}));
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

const DISCLAIMER = DISCLAIMER_TEXT;
const status = (state, over = {}) => ({
    state, ticker: state === "off" ? null : "AAPL", interval: state === "off" ? null : "5m",
    data_source: "yahoo", fallback_reason: "disabled", last_bar_end: "2026-10-09 15:00:00",
    last_bar_end_ny: "2026-10-09 11:00", data_age_s: 182, market_open: state !== "waiting_market",
    next_open_utc: "2026-10-12 13:30:00", next_open_ny: "2026-10-12 09:30", rule: "breakout_z",
    process: { supported: true, running: state !== "off" && state !== "crashed", pid: 4242 },
    disclaimer: DISCLAIMER, ...over,
});
const openSig = {
    signal_id: "AAPL|5m|breakout_z|2026-10-09 15:00:00", side: "SHORT", status: "open", filled: true,
    e_ref: 230.12, entry: 230.1, tp: 228.9, sl: 230.7, tp_ref: 228.95, sl_ref: 230.71, rr: 2, H: 6,
    bar_end_ny: "2026-10-09 11:00", expiry_ny: "2026-10-09 11:30", z: -2.4, z_star: 2,
    p_tp_T: 0.0456, p_tp_inf: 0.3343, ev_h0_bps: -12.1, cost_bps: 12.1, rule: "breakout_z",
    mark: { price: 229.8, bar_end: "2026-10-09 15:05:00" }, unrealized_r: 0.5, outcome: null,
};
const signals = () => ({
    ticker: "AAPL", open: openSig, disclaimer: DISCLAIMER,
    history: [openSig, {
        ...openSig, signal_id: "old", status: "resolved", z: null, p_tp_T: null,
        outcome: { reason: "tp", r_multiple: 1.9, net_bps: 38.2, ambiguous: false, source: "yahoo", bars_used: "5m" },
    }, { ...openSig, signal_id: "void", status: "void", filled: false, entry: null, outcome: null, data_source: null }],
});
const stats = (n = 12) => ({
    ticker: "AAPL", rule: "breakout_z", interval: "5m", n_open: 1, n_void: 1, disclaimer: DISCLAIMER,
    stats: n < 30 ? { n, tp: 2, ambiguous: 0, min_n: 30, status: "insufficient_sample" } : {
        n, tp: 7, ambiguous: 1, min_n: 30, status: "ok",
        tp_test: { freq: 0.175, p_bar: 0.046, z: 3.9, p_value: 0.0004, method: "exact_poisson_binomial" },
        net_return_bps: { mean: -4.2, se_hac: 3.1, t: -1.35, p_one_sided: 0.91, lag: 3 },
    },
});
const bars = () => ({
    ticker: "AAPL", interval: "5m", session: "2026-10-09", signal: openSig, disclaimer: DISCLAIMER,
    bars: [{ t_ny: "09:30", close: 230, high: 230.4, low: 229.9 }, { t_ny: "09:35", close: null }],
});

function backend(state = "off", over = {}) {
    fetchSniperStatus.mockImplementation(() => Promise.resolve(status(state, over.status)));
    fetchSniperSignals.mockImplementation(() => Promise.resolve(over.signals ?? signals()));
    fetchSniperStats.mockImplementation(() => Promise.resolve(over.stats ?? stats()));
    fetchSniperBars.mockImplementation(() => Promise.resolve(over.bars ?? bars()));
    activateSniper.mockImplementation(() => Promise.resolve(status("starting")));
    deactivateSniper.mockImplementation(() => Promise.resolve(status("off")));
}

let container;
let root;

const flush = async () => {
    for (let i = 0; i < 12; i += 1) {
        // eslint-disable-next-line no-await-in-loop
        await Promise.resolve();
    }
};

async function mount() {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    await act(async () => {
        root.render(<IntradaySniperPage />);
        await flush();
    });
}

const q = (id) => container.querySelector(`[data-testid="${id}"]`);

function setHidden(value) {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => value });
    document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
    jest.clearAllMocks();
    setHidden(false);
});

afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    jest.useRealTimers();
});

const expectNoGarbage = () => {
    expect(container.textContent).not.toMatch(/\bNaN\b|\bundefined\b|\bnull\b|Infinity/);
};

describe("IntradaySniperPage", () => {
    it.each(["off", "starting", "running", "waiting_market", "stale_data", "crashed", "uncalibrated"])(
        "always shows the disclaimer, top and bottom (%s)", async (state) => {
            backend(state);
            await mount();
            expect(q("sniper-disclaimer").textContent).toContain(DISCLAIMER);
            expect(q("sniper-disclaimer-bottom").textContent).toContain(DISCLAIMER);
            expect(q("sniper-state-badge").getAttribute("data-state")).toBe(state);
            expectNoGarbage();
        });

    it("shows the disclaimer while loading and on a backend error", async () => {
        fetchSniperStatus.mockImplementation(() => new Promise(() => {}));
        await mount();
        expect(q("sniper-disclaimer").textContent).toContain(DISCLAIMER);
        expect(q("sniper-disclaimer-bottom")).not.toBeNull();
        await act(async () => root.unmount());
        container.remove();
        fetchSniperStatus.mockImplementation(() => Promise.reject(new Error("Network Error")));
        await mount();
        expect(q("sniper-error").textContent).toContain("Network Error");
        expect(q("sniper-disclaimer").textContent).toContain(DISCLAIMER);
        expectNoGarbage();
    });

    it("toggle ON calls activateSniper once with ticker and interval, OFF calls deactivateSniper", async () => {
        backend("off");
        let release;
        activateSniper.mockImplementation(() => new Promise((res) => { release = res; }));
        await mount();
        const sw = q("sniper-switch");
        expect(sw.getAttribute("aria-checked")).toBe("false");
        await act(async () => { sw.click(); await flush(); });
        expect(q("sniper-switch").disabled).toBe(true);          // request in flight
        await act(async () => { q("sniper-switch").click(); await flush(); });
        expect(activateSniper).toHaveBeenCalledTimes(1);
        expect(activateSniper).toHaveBeenCalledWith("AAPL", "5m", false);
        fetchSniperStatus.mockImplementation(() => Promise.resolve(status("running")));
        await act(async () => { release(status("starting")); await flush(); });
        expect(q("sniper-switch").getAttribute("aria-checked")).toBe("true");
        await act(async () => { q("sniper-switch").click(); await flush(); });
        expect(deactivateSniper).toHaveBeenCalledTimes(1);
        expect(activateSniper).toHaveBeenCalledTimes(1);
    });

    it("sends the chosen interval and refuses an invalid ticker", async () => {
        backend("off");
        await mount();
        const input = q("sniper-ticker-input");
        const select = q("sniper-interval-select");
        const setValue = (el, v) => {
            const proto = el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
            Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);
            el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
        };
        await act(async () => { setValue(input, "aa pl"); await flush(); });
        expect(q("sniper-ticker-error")).not.toBeNull();
        expect(q("sniper-switch").disabled).toBe(true);
        await act(async () => { setValue(input, "msft"); setValue(select, "15m"); await flush(); });
        await act(async () => { q("sniper-switch").click(); await flush(); });
        expect(activateSniper).toHaveBeenCalledWith("MSFT", "15m", false);
    });

    it("polls every 60 s with the Sniper off and every 15 s with it on", async () => {
        jest.useFakeTimers();
        backend("off");
        await mount();
        expect(fetchSniperStatus).toHaveBeenCalledTimes(1);
        await act(async () => { jest.advanceTimersByTime(15000); await flush(); });
        expect(fetchSniperStatus).toHaveBeenCalledTimes(1);
        await act(async () => { jest.advanceTimersByTime(45000); await flush(); });
        expect(fetchSniperStatus).toHaveBeenCalledTimes(2);
        await act(async () => root.unmount());
        container.remove();
        jest.clearAllMocks();
        backend("running");
        await mount();
        expect(fetchSniperStatus).toHaveBeenCalledTimes(1);
        await act(async () => { jest.advanceTimersByTime(15000); await flush(); });
        expect(fetchSniperStatus).toHaveBeenCalledTimes(2);
        await act(async () => { jest.advanceTimersByTime(15000); await flush(); });
        expect(fetchSniperStatus).toHaveBeenCalledTimes(3);
    });

    it("pauses polling while the tab is hidden and resumes on return", async () => {
        jest.useFakeTimers();
        backend("running");
        await mount();
        expect(fetchSniperStatus).toHaveBeenCalledTimes(1);
        await act(async () => { setHidden(true); await flush(); });
        await act(async () => { jest.advanceTimersByTime(120000); await flush(); });
        expect(fetchSniperStatus).toHaveBeenCalledTimes(1);
        await act(async () => { setHidden(false); await flush(); });
        expect(fetchSniperStatus).toHaveBeenCalledTimes(2);           // immediate reload
        await act(async () => { jest.advanceTimersByTime(15000); await flush(); });
        expect(fetchSniperStatus).toHaveBeenCalledTimes(3);
    });

    it("renders crashed with the log link, stale data and uncalibrated", async () => {
        backend("crashed");
        await mount();
        expect(q("sniper-state-badge").textContent).toBe("Interrotto");
        expect(q("sniper-log-link").getAttribute("href")).toBe("http://localhost:8000/api/sniper/log?ticker=AAPL");
        expect(q("sniper-switch").getAttribute("aria-checked")).toBe("false");
        await act(async () => root.unmount());
        container.remove();
        backend("stale_data");
        await mount();
        expect(q("sniper-state-badge").textContent).toBe("Dati non aggiornati");
        expect(q("sniper-state-hint").textContent).toMatch(/ritardo/);
        await act(async () => root.unmount());
        container.remove();
        backend("uncalibrated");
        await mount();
        expect(q("sniper-state-badge").textContent).toBe("Non calibrato");
        expect(q("sniper-state-hint").textContent).toMatch(/segnali spenti/);
        await act(async () => root.unmount());
        container.remove();
        backend("waiting_market");
        await mount();
        expect(q("sniper-state-hint").textContent).toContain("2026-10-12 09:30");
    });

    it("renders the open signal, the history and the source without NaN or undefined", async () => {
        backend("running");
        await mount();
        expect(q("sniper-side-badge").textContent).toBe("SHORT");
        expect(q("sniper-eref").textContent).toBe("230.12");
        expect(q("sniper-entry").textContent).toBe("230.10");
        expect(q("sniper-tp").textContent).toBe("228.90");
        expect(q("sniper-rr").textContent).toBe("2.00 : 1");
        expect(q("sniper-evh0").textContent).toContain("-12.1 bps");
        expect(q("sniper-pt").textContent).toContain("4.6%");
        expect(container.querySelectorAll('[data-testid="sniper-signal-row"]')).toHaveLength(3);
        expect(q("sniper-source").textContent).toContain("Yahoo");
        expect(q("sniper-source").textContent).toContain("IBKR disabilitato");
        expect(q("sniper-stats-insufficient").textContent).toContain("campione insufficiente");
        expectNoGarbage();
    });

    it("shows the inferential statistics from n = 30 on", async () => {
        backend("running", { stats: stats(40) });
        await mount();
        expect(q("sniper-stats-insufficient")).toBeNull();
        expect(q("sniper-stats-tp").textContent).toContain("17.5% vs 4.6%");
        expect(q("sniper-stats-mean").textContent).toContain("-4.2 bps");
        expectNoGarbage();
    });

    it("renders an empty backend (no signal, no bars, no stats) cleanly", async () => {
        backend("off", {
            signals: { ticker: null, open: null, history: [], disclaimer: DISCLAIMER },
            stats: { stats: {}, disclaimer: DISCLAIMER },
            bars: { bars: [], signal: null, session: null, disclaimer: DISCLAIMER },
        });
        await mount();
        expect(q("sniper-no-signal")).not.toBeNull();
        expect(q("sniper-no-history")).not.toBeNull();
        expect(q("sniper-no-bars")).not.toBeNull();
        expectNoGarbage();
    });
});
