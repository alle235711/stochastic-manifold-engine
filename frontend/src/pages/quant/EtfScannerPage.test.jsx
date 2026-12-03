import React, { act } from "react";
import { createRoot } from "react-dom/client";

import EtfScannerPage from "./EtfScannerPage";
import { ETF_SCANNER as T } from "../../constants/testIds";
import {
    fetchEtfScannerCandidates, fetchEtfScannerMonthly, fetchEtfScannerOutcomes, fetchEtfScannerSignals,
    fetchEtfScannerStatus, fetchEtfScannerUniverse,
} from "../../lib/api";
import { DISCLAIMER_TEXT, POLL_ACTIVE_MS, POLL_IDLE_MS } from "../../lib/etfScanner";
import {
    candidatesPayload, monthlyPayload, outcomesPayload, signalsPayload, statusPayload, universePayload,
} from "../../lib/__fixtures__/etfScannerPayload";

jest.mock("../../lib/api", () => ({
    API: "http://localhost:8000/api",
    fetchEtfScannerStatus: jest.fn(),
    fetchEtfScannerSignals: jest.fn(),
    fetchEtfScannerCandidates: jest.fn(),
    fetchEtfScannerOutcomes: jest.fn(),
    fetchEtfScannerMonthly: jest.fn(),
    fetchEtfScannerUniverse: jest.fn(),
    etfScannerMonthlyCsvUrl: () => "http://localhost:8000/api/etf-scanner/monthly?format=csv",
}));

global.IS_REACT_ACT_ENVIRONMENT = true;

function backend(over = {}) {
    fetchEtfScannerStatus.mockImplementation(() => Promise.resolve(over.status ?? statusPayload()));
    fetchEtfScannerSignals.mockImplementation(() => Promise.resolve(over.signals ?? signalsPayload()));
    fetchEtfScannerCandidates.mockImplementation(() => Promise.resolve(over.candidates ?? candidatesPayload()));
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
        ["EUNL.DE", "100.00 EUR", "96.000 EUR", "99.500 EUR", "93.120 EUR", "+3.65 %", "−3.0 % · chiusura", "isolato",
            "2026-09-29"].forEach((s) => {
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

    it("shows the active universe size, the live parameters and the state of the two stages", async () => {
        backend();
        await mount();
        const tile = q(T.universeTile).textContent;
        expect(tile).toContain("Universo attivo");
        expect(tile).toContain("1043");
        expect(tile).toContain("universo costruito");
        const params = q(T.params).textContent;
        ["picco × (1 − 0.5 %)", "ingresso × (1 − 3.0 %) · sulla chiusura", "≥ 2.5 % dal picco", "SWDA.MI (UE)",
            "SPY (USA)"].forEach((t) => expect(params).toContain(t));
        const rows = qa(T.stage1Row).map((r) => r.textContent);
        expect(rows).toHaveLength(2);
        expect(rows[0]).toContain("NYSE");
        expect(rows[1]).toContain("XETRA");
        expect(rows[1]).toContain("41.5 s");
        const s2 = q(T.stage2).textContent;
        expect(s2).toContain("3 candidati controllati");
        expect(s2).toContain("1 segnali");
        expect(q(T.universe).textContent).toContain("NYSE · 480");
        expect(q(T.universe).textContent).toContain("1043 quotazioni attive");
        expectNoGarbage();
    });

    it("lists the Stage-1 candidates; none gives the empty message", async () => {
        backend();
        await mount();
        const rows = qa(T.candidateRow).map((r) => r.textContent);
        expect(rows).toHaveLength(3);
        expect(rows[0]).toContain("DFEN.DE");
        expect(rows[0]).toContain("-5.2 %");
        expect(rows[2]).toContain("97.300 USD");
        expect(q(T.candidatesEmpty)).toBeNull();
        await act(async () => root.unmount());
        container.remove();
        backend({ candidates: candidatesPayload({ candidates: [], n: 0 }) });
        await mount();
        expect(q(T.candidatesEmpty)).not.toBeNull();
        expect(qa(T.candidateRow)).toHaveLength(0);
        expectNoGarbage();
    });

    it("a stage that never ran, an unbuilt universe and a hand catalogue are reported, not hidden", async () => {
        backend({
            status: statusPayload({
                stages: { stage1: [], stage2: null },
                universe: { file: "etf_catalogue.csv", kind: "hand_catalogue", state: "ok", size: 72,
                    by_venue: { XETRA: 40 }, by_sector: { broad: 16 }, target_min: 1000, target_max: 1200 },
            }),
        });
        await mount();
        expect(qa(T.stage1Row)).toHaveLength(0);
        expect(q(T.stages).textContent).toContain("Stadio 1 non ancora eseguito");
        expect(q(T.stage2).textContent).toContain("Nessuna scansione intraday registrata");
        expect(q(T.universeTile).textContent).toContain("catalogo manuale");
        expect(q(T.universeTile).textContent).toContain("72");
        expectNoGarbage();
    });

    it("the venue and sector filters refetch the lists with the scope; the universe only when a filter changes", async () => {
        backend();
        await mount();
        expect(fetchEtfScannerSignals).toHaveBeenLastCalledWith({ limit: 200 });
        expect(fetchEtfScannerUniverse).toHaveBeenCalledTimes(1);
        await act(async () => { setSelect(q(T.venueFilter), "NYSE"); await flush(); });
        expect(fetchEtfScannerSignals).toHaveBeenLastCalledWith({ limit: 200, venue: "NYSE" });
        expect(fetchEtfScannerCandidates).toHaveBeenLastCalledWith({ limit: 200, venue: "NYSE" });
        expect(fetchEtfScannerOutcomes).toHaveBeenLastCalledWith({ limit: 200, venue: "NYSE" });
        expect(fetchEtfScannerUniverse).toHaveBeenLastCalledWith({ venue: "NYSE" });
        expect(fetchEtfScannerUniverse).toHaveBeenCalledTimes(2);
        await act(async () => { setSelect(q(T.sectorFilter), "defense"); await flush(); });
        expect(fetchEtfScannerSignals).toHaveBeenLastCalledWith({ limit: 200, venue: "NYSE", sector: "defense" });
        expect(fetchEtfScannerUniverse).toHaveBeenLastCalledWith({ venue: "NYSE", sector: "defense" });
        await act(async () => { setSelect(q(T.venueFilter), ""); await flush(); });
        expect(fetchEtfScannerCandidates).toHaveBeenLastCalledWith({ limit: 200, sector: "defense" });
        const opts = [...q(T.sectorFilter).querySelectorAll("option")].map((o) => o.textContent);
        expect(opts[0]).toBe("Tutti i settori");
        expect(opts).toContain("defense (25)");
    });

    it("a poll does not refetch the universe", async () => {
        jest.useFakeTimers();
        backend();
        await mount();
        await act(async () => { jest.advanceTimersByTime(POLL_ACTIVE_MS); await flush(); });
        expect(fetchEtfScannerStatus).toHaveBeenCalledTimes(2);
        expect(fetchEtfScannerUniverse).toHaveBeenCalledTimes(1);
    });

    it("an unreachable /universe leaves the rest of the page standing", async () => {
        backend();
        fetchEtfScannerUniverse.mockImplementation(() => Promise.reject(new Error("boom")));
        await mount();
        expect(qa(T.activeRow)).toHaveLength(1);
        expect(q(T.universe).textContent).toContain("1043 quotazioni attive");
        expect(q(T.error)).toBeNull();
        expectNoGarbage();
    });

    it("a stored 1 % intraday stop from before the two-stage scanner still renders", async () => {
        backend();
        await mount();
        const out = qa(T.outcomeRow).map((r) => r.textContent);
        expect(out[1]).toContain("95.040 EUR");
        expect(out[1]).toContain("ambiguo");
    });

    it("states the 3 % close stop, the absence of a backtest gate and the Stage-1 blind spot", async () => {
        backend();
        await mount();
        expect(q(T.disclaimer).textContent).toContain("SL = ingresso −3 % a chiusura di seduta");
        const caveats = q(T.caveats).textContent;
        expect(caveats).toContain("Nessun blocco passa/non passa da backtest");
        expect(caveats).toContain("Lo stadio 1 vede solo le chiusure giornaliere");
        expect(container.textContent).toContain("SL = ingresso × (1 − 3.0 %) · stop sulla chiusura");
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
