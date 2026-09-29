import React, { Profiler, act } from "react";
import { createRoot } from "react-dom/client";
import { toast } from "sonner";

import AgentMonitorPage from "./AgentMonitorPage";
import payloads from "../../lib/__fixtures__/agentV2Payloads.json";
import { glossaryEntry } from "../../lib/agentGlossary";
import { sortRows } from "../../lib/agentMonitorV2";
import {
    fetchAgentAssetExplain,
    fetchAgentMeta,
    fetchAgentPulse,
    fetchAgentReviewQueue,
    fetchAgentV2Nav,
    fetchAgentV2Overview,
    fetchAgentV2Universe,
    postAgentReviewAction,
    streamElfoAsk,
} from "../../lib/api";

jest.mock("../../lib/api", () => ({
    fetchAgentV2Overview: jest.fn(),
    fetchAgentV2Universe: jest.fn(),
    fetchAgentV2Nav: jest.fn(),
    fetchAgentReviewQueue: jest.fn(),
    fetchAgentPulse: jest.fn(),
    fetchAgentMeta: jest.fn(),
    fetchAgentAssetExplain: jest.fn(),
    postAgentReviewAction: jest.fn(),
    postAgentHaltV2: jest.fn(),
    streamElfoAsk: jest.fn(),
}));
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn(), warning: jest.fn() } }));
// Recharts v3 ships an `exports` map CRA's Jest 27 resolver can't follow; a
// pass-through virtual mock lets us assert on text, not the SVG.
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
window.matchMedia = window.matchMedia || (() => ({
    matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {},
}));

const clone = (x) => JSON.parse(JSON.stringify(x));
const universe30 = () => {
    const u = clone(payloads.universe);
    const base = u.rows;
    for (let i = 0; u.rows.length < 30; i += 1) {
        const r = clone(base[i % base.length]);
        r.ticker = `Z${String(i).padStart(2, "0")}`;
        r.focus = false;
        u.rows.push(r);
    }
    return u;
};
const liveQueue = () => {
    const q = clone(payloads.queue);
    q[0].status = "new";
    return q;
};

function mockBackend(over = {}) {
    fetchAgentV2Overview.mockImplementation(() => Promise.resolve(over.overview ?? clone(payloads.overview)));
    fetchAgentV2Universe.mockImplementation(() => Promise.resolve(over.universe ?? universe30()));
    fetchAgentV2Nav.mockImplementation(() => Promise.resolve(clone(payloads.nav)));
    fetchAgentReviewQueue.mockImplementation(() => Promise.resolve(over.queue ?? liveQueue()));
    fetchAgentPulse.mockImplementation(() => Promise.resolve(clone(payloads.pulse)));
    fetchAgentMeta.mockImplementation(() => Promise.resolve(clone(payloads.meta)));
    fetchAgentAssetExplain.mockImplementation(() => Promise.resolve(clone(payloads.explain)));
}

let container;
let root;

beforeEach(() => {
    jest.clearAllMocks();
    mockBackend();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
});

afterEach(() => {
    act(() => root.unmount());
    container.remove();
    document.body.innerHTML = "";
    jest.useRealTimers();
});

const flush = () => act(async () => {
    for (let i = 0; i < 10; i += 1) await Promise.resolve();
});
const q = (id) => document.body.querySelector(`[data-testid="${id}"]`);
const text = (id) => q(id)?.textContent ?? "";
const click = async (el) => {
    await act(async () => { el.click(); });
    await flush();
};
const mount = async (el = <AgentMonitorPage />) => {
    await act(async () => { root.render(el); });
    await flush();
};
const openAsset = async (ticker) => {
    const btn = [...document.body.querySelectorAll("button")].find((b) => b.textContent === ticker
        && b.getAttribute("aria-label") === `Apri il dettaglio di ${ticker}`);
    await click(btn);
};
const activateTab = async (id) => {
    await act(async () => {
        q(id).dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
        q(id).focus();
    });
    await flush();
};

it("renders the status bar, summary row, review queue, universe and advanced section", async () => {
    await mount();
    expect(text("agent-disclaimer")).toContain("Non esegue ordini reali");
    expect(text("agent-heartbeat")).toContain("vivo");
    expect(text("agent-epoch")).toContain(payloads.overview.epoch.epoch_id.slice(0, 8));
    expect(text("agent-last-eod")).toContain(payloads.overview.last_eod.as_of);
    expect(text("agent-regime")).toBe(payloads.overview.global.regime);
    expect(text("agent-elfo-summary")).toBe(payloads.overview.global.summary);
    for (const b of ["C", "A", "B", "A0", "X", "H"]) expect(q(`agent-book-${b}`)).not.toBeNull();
    expect(q("agent-pulse")).not.toBeNull();
    expect(text("universe-page")).toBe("pagina 1 di 2 · 30 righe");
    expect(document.body.querySelectorAll('[data-testid^="universe-row-"]')).toHaveLength(25);
    expect(q("agent-advanced").open).toBe(false);
    expect(text("agent-telemetry")).toContain("B:global");
    expect(fetchAgentMeta).toHaveBeenCalledTimes(1);
});

it("has a glossary entry for every metric, stance, event and constraint on screen", async () => {
    await mount();
    await openAsset(payloads.universe.rows[0].ticker);
    expect(document.body.querySelectorAll("[data-glossary-missing]")).toHaveLength(0);
    const keys = [...document.body.querySelectorAll("[data-glossary-key]")]
        .map((e) => e.getAttribute("data-glossary-key"));
    expect(keys.length).toBeGreaterThan(40);
    for (const k of new Set(keys)) {
        const e = glossaryEntry(k);
        expect([k, Boolean(e && e.label && e.what)]).toEqual([k, true]);
    }
});

it("opens an accessible tooltip on keyboard focus, with thresholds from meta", async () => {
    await mount();
    const help = document.body.querySelector('[data-testid="help-S_H"]');
    expect(help.getAttribute("aria-label")).toBe(`Spiegazione: ${glossaryEntry("S_H").label}`);
    expect(help.tagName).toBe("BUTTON");
    await act(async () => { help.focus(); });
    await flush();
    expect(document.body.textContent).toContain(glossaryEntry("S_H").what);
    expect(help.getAttribute("aria-describedby")).toBeTruthy();
    expect(text("threshold-S_H")).toContain("none < 0,02");
});

it("posts a review action and updates the item in place", async () => {
    const item = liveQueue()[0];
    postAgentReviewAction.mockResolvedValue({ ...item, status: "accepted", in_h_window: true });
    await mount();
    expect(text(`review-status-${item.id}`)).toContain("Nuova");
    await click(q(`review-accept-${item.id}`));
    expect(postAgentReviewAction).toHaveBeenCalledWith(item.id, "accept", null);
    expect(toast.success).toHaveBeenCalled();
    expect(q(`review-item-${item.id}`)).toBeNull();            // no longer open
    const toggle = document.body.querySelector('[aria-label="Mostra anche le voci chiuse e scadute"]');
    await click(toggle);
    expect(text(`review-status-${item.id}`)).toContain("Accettata");
    expect(q(`review-accept-${item.id}`)).toBeNull();          // terminal state: no actions
});

it("opens and closes the asset drawer and switches its tabs", async () => {
    await mount();
    const t = payloads.universe.rows[0].ticker;
    await openAsset(t);
    expect(fetchAgentAssetExplain).toHaveBeenCalledWith(t);
    expect(text("asset-drawer-title")).toBe(t);
    expect(q("decision-waterfall")).not.toBeNull();
    expect(text("waterfall-residual")).toContain("w_core + ΣΔ − w_final");
    await activateTab("tab-features");
    expect(q("feature-table")).not.toBeNull();
    await activateTab("tab-exits");
    expect(q("exit-levels")).not.toBeNull();
    await activateTab("tab-pulse");
    expect(q("pulse-timeline")).not.toBeNull();
    await click(q("asset-drawer-close"));
    await act(async () => { await new Promise((r) => setTimeout(r, 600)); });
    const d = q("asset-drawer");
    expect(d === null || d.getAttribute("data-state") === "closed").toBe(true);
});

it("streams the Advisor's answer and marks the unverified numbers", async () => {
    streamElfoAsk.mockImplementation((args, onEvent) => {
        onEvent({ type: "context", tickers: ["AAA"] });
        onEvent({ type: "delta", text: "Il peso finale è 0,0123 " });
        onEvent({ type: "delta", text: "e la soglia inventata è 9,87." });
        onEvent({ type: "grounding", unverified: ["9,87"], checked: 2 });
        onEvent({ type: "done" });
        return { abort: jest.fn() };
    });
    await mount();
    await openAsset("AAA");
    await activateTab("tab-advisor");
    const ta = q("advisor-question");
    expect(ta.value).toBe(`Perché l'Elfo propone ${payloads.explain.stance.stance} su AAA oggi?`);
    await click(q("advisor-send"));
    expect(streamElfoAsk).toHaveBeenCalledWith(
        expect.objectContaining({ question: ta.value, history: [] }), expect.any(Function));
    expect(text("advisor-answer-0")).toBe("Il peso finale è 0,0123 e la soglia inventata è 9,87.");
    const marks = [...q("advisor-answer-0").querySelectorAll("mark[data-unverified]")];
    expect(marks.map((m) => m.textContent)).toEqual(["9,87"]);
    expect(text("advisor-unverified-0")).toContain("9,87");
    expect(text("advisor-chat")).toContain("Non esegue ordini reali");
});

it("sorts and paginates the universe deterministically", async () => {
    await mount();
    const rowsOnPage = () => [...document.body.querySelectorAll('[data-testid^="universe-row-"]')]
        .map((r) => r.getAttribute("data-testid").slice("universe-row-".length));
    const expected = sortRows(universe30().rows, "attention", "desc").map((r) => r.ticker);
    expect(rowsOnPage()).toEqual(expected.slice(0, 25));
    await click(q("universe-next"));
    expect(rowsOnPage()).toEqual(expected.slice(25));
    await click(q("sort-S_H"));
    expect(text("universe-page")).toContain("pagina 1");
    expect(rowsOnPage()).toEqual(sortRows(universe30().rows, "S_H", "desc").map((r) => r.ticker).slice(0, 25));
    await click(q("sort-S_H"));
    expect(rowsOnPage()).toEqual(sortRows(universe30().rows, "S_H", "asc").map((r) => r.ticker).slice(0, 25));
    await click(q("universe-filter-held"));
    const held = universe30().rows.filter((r) => r.held.length).length;
    expect(text("universe-filter-held")).toContain(`(${held})`);
});

it("polls every 60 s with one interval, a bounded number of renders and no loop", async () => {
    jest.useFakeTimers();
    const setSpy = jest.spyOn(global, "setInterval");
    const clearSpy = jest.spyOn(global, "clearInterval");
    let commits = 0;
    await mount(<Profiler id="p" onRender={() => { commits += 1; }}><AgentMonitorPage /></Profiler>);
    const afterLoad = commits;
    expect(afterLoad).toBeLessThanOrEqual(8);
    expect(setSpy.mock.calls.filter((c) => c[1] === 60000)).toHaveLength(1);
    expect(fetchAgentV2Overview).toHaveBeenCalledTimes(1);
    await act(async () => { jest.advanceTimersByTime(60000); });
    await flush();
    expect(fetchAgentV2Overview).toHaveBeenCalledTimes(2);
    expect(commits - afterLoad).toBeLessThanOrEqual(4);
    await act(async () => { jest.advanceTimersByTime(9 * 60000); });
    await flush();
    expect(fetchAgentV2Overview).toHaveBeenCalledTimes(11);
    expect(commits).toBeLessThanOrEqual(afterLoad + 10 * 4);
    const id = setSpy.mock.results[setSpy.mock.calls.findIndex((c) => c[1] === 60000)].value;
    act(() => root.unmount());
    expect(clearSpy).toHaveBeenCalledWith(id);
    await act(async () => { jest.advanceTimersByTime(10 * 60000); });
    expect(fetchAgentV2Overview).toHaveBeenCalledTimes(11);
    root = createRoot(container);
    setSpy.mockRestore();
    clearSpy.mockRestore();
});

it("drops a stale response and notifies only new high-priority items", async () => {
    let resolveFirst;
    fetchAgentV2Overview
        .mockImplementationOnce(() => new Promise((r) => { resolveFirst = r; }))
        .mockImplementation(() => Promise.resolve(clone(payloads.overview)));
    await mount();
    await click(q("agent-refresh"));                         // newer request wins
    const late = clone(payloads.overview);
    late.global.regime = "HALT_REQUEST";
    await act(async () => { resolveFirst(late); });
    await flush();
    expect(text("agent-regime")).toBe(payloads.overview.global.regime);
    expect(toast.warning).not.toHaveBeenCalled();            // first load: no toast
    const fresh = liveQueue();
    fresh.push({ ...fresh[0], id: "fresh-1", type: "protective_exit", ticker: "BBB", priority: 12,
        status: "new", reason: "Uscita protettiva" });
    fetchAgentReviewQueue.mockImplementation(() => Promise.resolve(fresh));
    await click(q("agent-refresh"));
    expect(toast.warning).toHaveBeenCalledTimes(1);
    expect(toast.warning.mock.calls[0][0]).toContain("protective_exit · BBB");
});

it("shows the backend error, keeps the last snapshot and recovers", async () => {
    await mount();
    fetchAgentV2Overview.mockImplementationOnce(() => Promise.reject(new Error("rete giù")));
    await click(q("agent-refresh"));
    expect(text("agent-error")).toContain("rete giù");
    expect(text("agent-regime")).toBe(payloads.overview.global.regime);
    await click(q("agent-refresh"));
    expect(q("agent-error")).toBeNull();
});

it("opens the explainer with its eight sections", async () => {
    await mount();
    await click(q("agent-explain-open"));
    for (const id of ["pipeline", "elfo", "stances", "exits", "pulse", "books", "review", "limits"]) {
        expect(q(`explainer-${id}`)).not.toBeNull();
    }
    expect(text("explainer-limits")).toContain("Non esegue ordini reali");
});
