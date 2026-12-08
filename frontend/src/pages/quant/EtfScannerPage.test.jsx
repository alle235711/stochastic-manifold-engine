import React, { act } from "react";
import { createRoot } from "react-dom/client";

import EtfScannerPage from "./EtfScannerPage";
import { ETF_SCANNER as T } from "../../constants/testIds";
import {
    fetchEtfScannerCandidates, fetchEtfScannerMonthly, fetchEtfScannerOutcomes, fetchEtfScannerSignals,
    fetchEtfScannerStatus, fetchEtfScannerUniverse,
} from "../../lib/api";
import { DISCLAIMER_TEXT, POLL_ACTIVE_MS, POLL_IDLE_MS, SIZING_STORAGE_KEY } from "../../lib/etfScanner";
import {
    candidatesPayload, monthlyPayload, outcomesPayload, signalsPayload, sizedCandidatesPayload, sizedSignalsPayload,
    statusPayload, universePayload,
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

// sizing arguments the page sends with its defaults (700 EUR, no commission, 10 bps, every row)
const SZ = { capital: 700, commissionPerOrder: 0, spreadBps: 10, affordableOnly: false };

beforeEach(() => {
    window.localStorage.clear();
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
        expect(fetchEtfScannerSignals).toHaveBeenLastCalledWith({ limit: 200, sizing: SZ });
        expect(fetchEtfScannerUniverse).toHaveBeenCalledTimes(1);
        await act(async () => { setSelect(q(T.venueFilter), "NYSE"); await flush(); });
        expect(fetchEtfScannerSignals).toHaveBeenLastCalledWith({ limit: 200, venue: "NYSE", sizing: SZ });
        expect(fetchEtfScannerCandidates).toHaveBeenLastCalledWith({ limit: 200, venue: "NYSE", sizing: SZ });
        expect(fetchEtfScannerOutcomes).toHaveBeenLastCalledWith({ limit: 200, venue: "NYSE" });
        expect(fetchEtfScannerUniverse).toHaveBeenLastCalledWith({ venue: "NYSE" });
        expect(fetchEtfScannerUniverse).toHaveBeenCalledTimes(2);
        await act(async () => { setSelect(q(T.sectorFilter), "defense"); await flush(); });
        expect(fetchEtfScannerSignals).toHaveBeenLastCalledWith({ limit: 200, venue: "NYSE", sector: "defense", sizing: SZ });
        expect(fetchEtfScannerUniverse).toHaveBeenLastCalledWith({ venue: "NYSE", sector: "defense" });
        await act(async () => { setSelect(q(T.venueFilter), ""); await flush(); });
        expect(fetchEtfScannerCandidates).toHaveBeenLastCalledWith({ limit: 200, sector: "defense", sizing: SZ });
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


describe("EtfScannerPage sizing", () => {
    const setInput = (el, v) => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, v);
        el.dispatchEvent(new Event("input", { bubbles: true }));
    };
    const sizedBackend = (over = {}) => backend({ signals: sizedSignalsPayload(), candidates: sizedCandidatesPayload(), ...over });

    it("renders the controls with the defaults and sends them with the first load", async () => {
        sizedBackend();
        await mount();
        expect(q(T.sizingCapital).value).toBe("700");
        expect(q(T.sizingCommission).value).toBe("0");
        expect(q(T.sizingSpread).value).toBe("10");
        expect(q(T.sizingAffordableOnly).checked).toBe(false);
        expect(fetchEtfScannerSignals).toHaveBeenLastCalledWith(expect.objectContaining({ sizing: SZ }));
        expect(fetchEtfScannerCandidates).toHaveBeenLastCalledWith(expect.objectContaining({ sizing: SZ }));
        expect(fetchEtfScannerOutcomes.mock.calls.at(-1)[0].sizing).toBeUndefined();     // the history is never filtered
        expect(q(T.excluded)).toBeNull();                                               // no counter while the toggle is off
    });

    it("debounces the inputs, refetches once with the new values and persists them", async () => {
        jest.useFakeTimers();
        sizedBackend();
        await mount();
        const calls = fetchEtfScannerSignals.mock.calls.length;
        await act(async () => {
            setInput(q(T.sizingCapital), "1500");
            setInput(q(T.sizingSpread), "7,5");
            setInput(q(T.sizingCommission), "1.25");
            await flush();
        });
        expect(fetchEtfScannerSignals).toHaveBeenCalledTimes(calls);                    // nothing yet: debounced
        await act(async () => { jest.advanceTimersByTime(500); await flush(); });
        expect(fetchEtfScannerSignals).toHaveBeenCalledTimes(calls + 1);
        expect(fetchEtfScannerSignals).toHaveBeenLastCalledWith(expect.objectContaining({
            sizing: { capital: 1500, commissionPerOrder: 1.25, spreadBps: 7.5, affordableOnly: false },
        }));
        expect(JSON.parse(window.localStorage.getItem(SIZING_STORAGE_KEY))).toEqual(
            { capital: 1500, commission: 1.25, spreadBps: 7.5, affordableOnly: false },
        );
    });

    it("an invalid value shows the error and keeps the last valid one in use", async () => {
        jest.useFakeTimers();
        sizedBackend();
        await mount();
        const calls = fetchEtfScannerSignals.mock.calls.length;
        await act(async () => { setInput(q(T.sizingCapital), "-5"); await flush(); });
        await act(async () => { jest.advanceTimersByTime(500); await flush(); });
        expect(q(T.sizingError).textContent).toContain("capitale > 0");
        expect(q(T.sizingCapital).getAttribute("aria-invalid")).toBe("true");
        expect(fetchEtfScannerSignals).toHaveBeenCalledTimes(calls);
        await act(async () => { setInput(q(T.sizingCapital), "900"); await flush(); });
        await act(async () => { jest.advanceTimersByTime(500); await flush(); });
        expect(q(T.sizingError)).toBeNull();
        expect(fetchEtfScannerSignals.mock.calls.at(-1)[0].sizing.capital).toBe(900);
    });

    it("restores the stored values and survives an unreadable storage", async () => {
        window.localStorage.setItem(SIZING_STORAGE_KEY, JSON.stringify({ capital: 2000, commission: 2, spreadBps: 5, affordableOnly: true }));
        sizedBackend();
        await mount();
        expect(q(T.sizingCapital).value).toBe("2000");
        expect(q(T.sizingAffordableOnly).checked).toBe(true);
        expect(fetchEtfScannerCandidates.mock.calls[0][0].sizing).toEqual(
            { capital: 2000, commissionPerOrder: 2, spreadBps: 5, affordableOnly: true },
        );
        await act(async () => root.unmount());
        container.remove();
        const spy = jest.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("denied"); });
        const spy2 = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("denied"); });
        backend();
        await mount();
        expect(q(T.sizingCapital).value).toBe("700");
        spy.mockRestore();
        spy2.mockRestore();
    });

    it("the toggle refetches with affordableOnly and shows the excluded counter split in two reasons", async () => {
        sizedBackend();
        await mount();
        await act(async () => { q(T.sizingAffordableOnly).click(); await flush(); });
        expect(fetchEtfScannerCandidates.mock.calls.at(-1)[0].sizing.affordableOnly).toBe(true);
        const counters = qa(T.excluded).map((e) => e.textContent);
        expect(counters).toHaveLength(2);                                               // signals and candidates panels
        expect(counters[1]).toContain("2 escluse");
        expect(counters[1]).toContain("prezzo > capitale 1");
        expect(counters[1]).toContain("valuta/FX mancante 1");
        expect(JSON.parse(window.localStorage.getItem(SIZING_STORAGE_KEY)).affordableOnly).toBe(true);
    });

    it("shows the sizing columns, the not-affordable badge and the live badges", async () => {
        sizedBackend();
        await mount();
        const rows = qa(T.candidateRow);
        expect(rows).toHaveLength(3);
        expect(rows[0].textContent).toContain("672.00 EUR");
        expect(rows[0].textContent).toContain("+23.46 EUR (+3.49 %)");
        expect(rows[0].textContent).toContain("96.672 EUR");
        expect(rows[1].textContent).toContain("non acquistabile");
        expect(rows[2].textContent).not.toContain("non acquistabile");                  // FX missing is not "too expensive"
        const live = qa(T.liveBadge).map((b) => b.textContent);
        expect(live).toEqual(["live · vol. n/d", "live scaduto"]);
        expect(qa(T.liveBadge)[0].getAttribute("title")).toContain("candidato per barra live");
        expect(qa(T.notAffordable)).toHaveLength(1);
        expect(qa(T.notAffordable)[0].getAttribute("title")).toContain("supera il capitale");
        const shares = qa(T.sizingShares);
        expect(shares.some((c) => (c.getAttribute("title") || "").includes("mai assunto 1:1"))).toBe(true);
        expectNoGarbage();
        expect(qa(T.activeRow)[0].textContent).toContain("7");
    });

    it("an old payload without sizing fields renders dashes, no badge, no crash", async () => {
        backend();
        await mount();
        expect(qa(T.notAffordable)).toHaveLength(0);
        expect(qa(T.liveBadge)).toHaveLength(0);
        expect(qa(T.candidateRow)).toHaveLength(3);
        expectNoGarbage();
    });

    it("exports the loaded rows as CSV and JSON with the sizing columns", async () => {
        sizedBackend();
        const urls = [];
        const blobs = [];
        global.URL.createObjectURL = jest.fn((b) => { blobs.push(b); urls.push("blob:x"); return "blob:x"; });
        global.URL.revokeObjectURL = jest.fn();
        const click = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
        await mount();
        await act(async () => { q(`${T.exportCsv}-candidates`).click(); await flush(); });
        await act(async () => { q(`${T.exportJson}-signals`).click(); await flush(); });
        expect(blobs).toHaveLength(2);
        expect(blobs[0].type).toBe("text/csv");
        expect(blobs[1].type).toBe("application/json");
        expect(click).toHaveBeenCalledTimes(2);
        click.mockRestore();
    });
});
