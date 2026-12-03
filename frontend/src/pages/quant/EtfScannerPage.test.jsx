import React, { act } from "react";
import { createRoot } from "react-dom/client";

import EtfScannerPage from "./EtfScannerPage";
import { ETF_SCANNER as T } from "../../constants/testIds";
import {
    fetchEtfScannerMonthly, fetchEtfScannerOutcomes, fetchEtfScannerSignals, fetchEtfScannerStatus,
    fetchEtfScannerUniverse,
} from "../../lib/api";
import { DISCLAIMER_TEXT, POLL_ACTIVE_MS, POLL_IDLE_MS } from "../../lib/etfScanner";
import {
    monthlyPayload, outcomesPayload, signalsPayload, statusPayload, universePayload,
} from "../../lib/__fixtures__/etfScannerPayload";

jest.mock("../../lib/api", () => ({
    API: "http://localhost:8000/api",
    fetchEtfScannerStatus: jest.fn(),
    fetchEtfScannerSignals: jest.fn(),
    fetchEtfScannerOutcomes: jest.fn(),
    fetchEtfScannerMonthly: jest.fn(),
    fetchEtfScannerUniverse: jest.fn(),
    etfScannerMonthlyCsvUrl: () => "http://localhost:8000/api/etf-scanner/monthly?format=csv",
}));

global.IS_REACT_ACT_ENVIRONMENT = true;

function backend(over = {}) {
    fetchEtfScannerStatus.mockImplementation(() => Promise.resolve(over.status ?? statusPayload()));
    fetchEtfScannerSignals.mockImplementation(() => Promise.resolve(over.signals ?? signalsPayload()));
    fetchEtfScannerOutcomes.mockImplementation(() => Promise.resolve(over.outcomes ?? outcomesPayload()));
    fetchEtfScannerMonthly.mockImplementation(() => Promise.resolve(over.monthly ?? monthlyPayload()));
    fetchEtfScannerUniverse.mockImplementation(() => Promise.resolve(universePayload()));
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
        root.render(<EtfScannerPage />);
        await flush();
    });
}

const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const qa = (id) => [...container.querySelectorAll(`[data-testid="${id}"]`)];

function setHidden(value) {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => value });
    document.dispatchEvent(new Event("visibilitychange"));
}

const setSelect = (el, v) => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(el, v);
    el.dispatchEvent(new Event("change", { bubbles: true }));
};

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

describe("EtfScannerPage", () => {
    it("shows the disclaimer top and bottom, the levels of the active signal and the outcomes", async () => {
        backend();
        await mount();
        expect(q(T.disclaimer).textContent).toContain(DISCLAIMER_TEXT);
        expect(q(T.disclaimerBottom).textContent).toContain(DISCLAIMER_TEXT);
        const rows = qa(T.activeRow);
        expect(rows).toHaveLength(1);
        const txt = rows[0].textContent;
        ["EUNL.DE", "100.00 EUR", "96.000 EUR", "99.500 EUR", "95.040 EUR", "+3.65 %", "2026-09-29"].forEach((s) => {
            expect(txt).toContain(s);
        });
        const out = qa(T.outcomeRow).map((r) => r.textContent);
        expect(out[0]).toContain("TP raggiunto");
        expect(out[1]).toContain("Stop");
        expect(out[1]).toContain("ambiguo");
        expect(q(T.summary).textContent).toContain("50.0 %");
        expect(q(T.universe).textContent).toContain("TQQQ");
        expect(q(T.dbNotice)).toBeNull();
        expectNoGarbage();
    });

    it("an empty or missing database shows the notice and no garbage", async () => {
        backend({
            status: statusPayload({ db: { state: "missing" }, counts: {}, monthly: {}, last_trigger_date: null }),
            signals: signalsPayload({ signals: [], n: 0, db: { state: "missing" } }),
            outcomes: outcomesPayload({ outcomes: [], n: 0, summary: { counts: {}, n_closed: 0 } }),
            monthly: monthlyPayload({ rows: [], n: 0, tickers: [] }),
        });
        await mount();
        expect(q(T.dbNotice).textContent).toContain("etf_scanner.runner");
        expect(q(T.activeEmpty)).not.toBeNull();
        expect(q(T.disclaimer).textContent).toContain(DISCLAIMER_TEXT);
        expectNoGarbage();
    });

    it("shows a backend error with the disclaimer still in place", async () => {
        fetchEtfScannerStatus.mockImplementation(() => Promise.reject(new Error("Network Error")));
        await mount();
        expect(q(T.error).textContent).toContain("Network Error");
        expect(q(T.disclaimer).textContent).toContain(DISCLAIMER_TEXT);
    });

    it("the outcome filter refetches with the state; the monthly ticker switch is local", async () => {
        backend();
        await mount();
        await act(async () => { setSelect(q(T.outcomeFilter), "SL_HIT"); await flush(); });
        expect(fetchEtfScannerOutcomes).toHaveBeenLastCalledWith({ state: "SL_HIT", limit: 200 });
        const calls = fetchEtfScannerMonthly.mock.calls.length;
        await act(async () => { setSelect(q(T.monthlyTicker), "SXR8.DE"); await flush(); });
        expect(fetchEtfScannerMonthly.mock.calls.length).toBe(calls);
        expect(q(T.monthly).textContent).toContain("510.20");
        expect(q(T.monthlyCsv).getAttribute("href")).toContain("format=csv");
    });

    it("polls every minute with open signals, every five minutes without, never while hidden", async () => {
        jest.useFakeTimers();
        backend();
        await mount();
        expect(fetchEtfScannerStatus).toHaveBeenCalledTimes(1);
        await act(async () => { jest.advanceTimersByTime(POLL_ACTIVE_MS); await flush(); });
        expect(fetchEtfScannerStatus).toHaveBeenCalledTimes(2);
        await act(async () => { setHidden(true); await flush(); });
        await act(async () => { jest.advanceTimersByTime(10 * POLL_IDLE_MS); await flush(); });
        expect(fetchEtfScannerStatus).toHaveBeenCalledTimes(2);
        await act(async () => { setHidden(false); await flush(); });
        expect(fetchEtfScannerStatus).toHaveBeenCalledTimes(3);              // immediate load on return
        await act(async () => root.unmount());
        container.remove();
        jest.clearAllMocks();
        backend({ signals: signalsPayload({ signals: [], n: 0 }) });
        await mount();
        await act(async () => { jest.advanceTimersByTime(POLL_ACTIVE_MS); await flush(); });
        expect(fetchEtfScannerStatus).toHaveBeenCalledTimes(1);
        await act(async () => { jest.advanceTimersByTime(POLL_IDLE_MS - POLL_ACTIVE_MS); await flush(); });
        expect(fetchEtfScannerStatus).toHaveBeenCalledTimes(2);
    });
});
