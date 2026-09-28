import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { toast } from "sonner";

import AgentMonitorPage from "./AgentMonitorPage";
import {
    fetchAgentStatus,
    fetchAgentBooks,
    fetchAgentNav,
    fetchAgentDecisions,
    fetchAgentLlmCalls,
    postAgentHalt,
} from "../../lib/api";

jest.mock("../../lib/api", () => ({
    fetchAgentStatus: jest.fn(),
    fetchAgentBooks: jest.fn(),
    fetchAgentNav: jest.fn(),
    fetchAgentDecisions: jest.fn(),
    fetchAgentLlmCalls: jest.fn(),
    postAgentHalt: jest.fn(),
}));
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn() } }));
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

const cycle = (status, orders = 2, fallback = null) =>
    ({ as_of: "2026-09-25", status, detail: { orders, fallback, kill_switch: false } });

const STATUS = {
    enabled: false,
    initialized: true,
    heartbeat: { id: 1, ts: "2026-09-25T21:31:00+00:00", pid: 4242, as_of: "2026-09-25", note: "alive" },
    heartbeat_age_s: 42,
    epoch: {
        epoch_id: "4a72f0545556a323", model_fingerprint: null,
        prompt_hash: "ccc2d07ee19c9dd4b093a6983f26dc81f341221f55b2a88ad1730b6402d7ba72",
        compiler_version: "compiler-v1",
        config_hash: "929563c0bb2f962a4592ce398560d90fd24879c2c5b07661d7dfbdc6914b5187",
        opened_as_of: "2026-09-01",
    },
    books: {
        A: { halted: false, halt_reason: null, last_cycle: cycle("done") },
        B: { halted: false, halt_reason: null, last_cycle: cycle("done", 0) },
        C: { halted: true, halt_reason: "manual_halt_api", last_cycle: cycle("halted") },
    },
};

const book = (b, nav) => ({ book: b, initial_nav: 50000, currency: "USD", halted: b === "C",
    reason: b === "C" ? "manual_halt_api" : null, last: { as_of: "2026-09-25", nav, drawdown: 0.012 } });
const BOOKS_ROWS = [book("A", 51000), book("B", 50500), book("C", 50250)];

const NAV = {
    A: [{ as_of: "2026-09-24", nav: 50000 }, { as_of: "2026-09-25", nav: 51000 }],
    B: [{ as_of: "2026-09-24", nav: 50000 }, { as_of: "2026-09-25", nav: 50500 }],
    C: [{ as_of: "2026-09-24", nav: 50000 }, { as_of: "2026-09-25", nav: 50250 }],
};

const dec = (book, ticker, extra = {}) => ({ as_of: "2026-09-25", book, ticker, w_cur: 0.03, w_a: 0.05,
    w_b: null, w_final: 0.04, stance: null, reason_code: null, evidence: null, binding: [], action: "buy",
    ...extra });
const ELFO = { summary: "Regime neutrale, riduco AAPL per illiquidità.",
    global: { regime: "NEUTRAL", gross_multiplier: 0.75, reason_code: "MIXED", evidence: ["MODE_STRESS"] } };
const DECISIONS = [
    dec("A", "AAPL"), dec("A", "MSFT"),
    dec("B", "AAPL", { w_b: 0.025, stance: "REDUCE", reason_code: "ILLIQUIDITY", evidence: ["ILLIQ"],
        binding: ["min_trade"], action: "hold", elfo: ELFO }),
    dec("B", "MSFT", { w_b: 0.05, stance: "ACCEPT", reason_code: "BASE", evidence: [], elfo: ELFO }),
    dec("C", "AAPL"), dec("C", "MSFT"),
    { ...dec("B", "NVDA", { stance: "EXIT" }), as_of: "2026-09-24" },          // older cycle
];

const CALLS = [
    { as_of: "2026-09-25", book: "B", attempt: 1, epoch_id: "4a72f0545556a323", valid: true, violations: null,
      telemetry: { latency_s: 23.4, prompt_tokens: 1712, completion_tokens: 548, fingerprint: "sha256:abc|0.6.2",
                   finish_reason: "stop" } },
];

function mockBackend(overrides = {}) {
    fetchAgentStatus.mockImplementation(() => Promise.resolve(overrides.status ?? STATUS));
    fetchAgentBooks.mockImplementation(() => Promise.resolve(overrides.books ?? BOOKS_ROWS));
    fetchAgentNav.mockImplementation((b) => Promise.resolve((overrides.nav ?? NAV)[b] || []));
    fetchAgentDecisions.mockImplementation(() => Promise.resolve(overrides.decisions ?? DECISIONS));
    fetchAgentLlmCalls.mockImplementation(() => Promise.resolve(overrides.calls ?? CALLS));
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
    jest.useRealTimers();
});

// microtask flush that also works under fake timers (Promise.all of mocks)
const flush = () => act(async () => {
    for (let i = 0; i < 10; i += 1) await Promise.resolve();
});
const q = (id) => document.body.querySelector(`[data-testid="${id}"]`);
const text = (id) => q(id)?.textContent ?? "";

const mount = async () => {
    await act(async () => { root.render(<AgentMonitorPage />); });
    await flush();
};

const typeInto = (input, value) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
};

it("renders heartbeat, epoch, books, normalized NAV, last cycle, Elfo summary and telemetry", async () => {
    await mount();
    expect(fetchAgentDecisions).toHaveBeenCalledWith(100);
    expect(fetchAgentLlmCalls).toHaveBeenCalledWith(10);
    expect(fetchAgentNav.mock.calls.map((c) => c[0])).toEqual(["C", "A", "B"]);

    expect(text("agent-heartbeat")).toContain("42 s");
    expect(text("agent-heartbeat")).toContain("pid 4242");
    expect(text("agent-epoch")).toContain("4a72f054");
    expect(text("agent-epoch")).toContain("config 929563c0");
    expect(text("agent-fingerprint")).toContain("non fissato");
    expect(text("agent-enabled")).toContain("disabilitato");
    expect(text("agent-last-cycle")).toContain("2026-09-25");

    expect(text("agent-book-A")).toContain("$51,000");
    expect(text("agent-book-A")).toContain("+2.00%");
    expect(text("agent-book-state-C")).toBe("HALTED");
    expect(text("agent-book-halt-reason-C")).toContain("manual_halt_api");
    expect(text("agent-book-state-B")).toBe("ATTIVO");

    expect(q("agent-nav-chart")).not.toBeNull();
    expect(text("agent-nav-last")).toContain("C 1.0050 · A 1.0200 · B 1.0100");

    expect(text("agent-cycle-panel")).toContain("sessione 2026-09-25");
    expect(q("agent-cycle-row-NVDA")).toBeNull();                 // older cycle excluded
    const aapl = text("agent-cycle-row-AAPL");
    expect(aapl).toContain("REDUCE");
    expect(aapl).toContain("ILLIQUIDITY · ILLIQ");
    expect(aapl).toContain("2.5%");                               // w_B
    expect(aapl).toContain("min_trade");

    expect(text("agent-elfo-summary")).toBe(ELFO.summary);
    expect(text("agent-elfo-global")).toContain("NEUTRAL");
    expect(text("agent-elfo-global")).toContain("0.75");
    expect(q("agent-elfo-fallback")).toBeNull();

    expect(text("agent-tele-row-0")).toContain("23.4 s");
    expect(text("agent-tele-row-0")).toContain("1712 / 548");
    expect(text("agent-tele-valid")).toBe("100%");
    expect(text("agent-telemetry-panel")).toContain("sha256:abc|0.6.2");
});

it("polls every 60 s with a single interval and clears it on unmount", async () => {
    jest.useFakeTimers();
    const setSpy = jest.spyOn(global, "setInterval");
    const clearSpy = jest.spyOn(global, "clearInterval");
    await mount();
    const polls = () => setSpy.mock.calls.filter((c) => c[1] === 60000);
    expect(polls()).toHaveLength(1);
    expect(fetchAgentStatus).toHaveBeenCalledTimes(1);

    await act(async () => { jest.advanceTimersByTime(59999); });
    await flush();
    expect(fetchAgentStatus).toHaveBeenCalledTimes(1);
    await act(async () => { jest.advanceTimersByTime(1); });
    await flush();
    expect(fetchAgentStatus).toHaveBeenCalledTimes(2);
    await act(async () => { jest.advanceTimersByTime(60000); });
    await flush();
    expect(fetchAgentStatus).toHaveBeenCalledTimes(3);

    await act(async () => { root.render(<AgentMonitorPage />); });  // re-render: no new interval
    await flush();
    expect(polls()).toHaveLength(1);

    const id = setSpy.mock.results[setSpy.mock.calls.findIndex((c) => c[1] === 60000)].value;
    act(() => root.unmount());
    expect(clearSpy).toHaveBeenCalledWith(id);
    await act(async () => { jest.advanceTimersByTime(10 * 60000); });
    await flush();
    expect(fetchAgentStatus).toHaveBeenCalledTimes(3);             // nothing after unmount
    root = createRoot(container);                                  // for afterEach
    setSpy.mockRestore();
    clearSpy.mockRestore();
});

it("drops responses that arrive after unmount or after a newer request", async () => {
    let resolveFirst;
    fetchAgentStatus.mockImplementationOnce(() => new Promise((r) => { resolveFirst = r; }));
    await act(async () => { root.render(<AgentMonitorPage />); });
    // a newer request (manual refresh) resolves first with the fresh epoch
    await act(async () => { q("agent-refresh").click(); });
    await flush();
    expect(text("agent-epoch")).toContain("4a72f054");
    await act(async () => {
        resolveFirst({ ...STATUS, epoch: { ...STATUS.epoch, epoch_id: "0ldstale0ldstale" } });
    });
    await flush();
    expect(text("agent-epoch")).toContain("4a72f054");            // stale one ignored
    expect(text("agent-epoch")).not.toContain("0ldstale");

    // a response landing after unmount must not touch React state
    let resolveLate;
    fetchAgentStatus.mockImplementationOnce(() => new Promise((r) => { resolveLate = r; }));
    await act(async () => { q("agent-refresh").click(); });
    const errors = jest.spyOn(console, "error").mockImplementation(() => {});
    act(() => root.unmount());
    await act(async () => { resolveLate(STATUS); });
    await flush();
    expect(errors).not.toHaveBeenCalled();
    errors.mockRestore();
    root = createRoot(container);
});

it("halts a book only after HALT is typed by hand", async () => {
    postAgentHalt.mockResolvedValue({ book: "B", halted: true });
    await mount();
    const calls = fetchAgentStatus.mock.calls.length;
    await act(async () => { q("agent-halt-open-B").click(); });
    await flush();
    expect(q("agent-halt-dialog-B")).not.toBeNull();
    const input = q("agent-halt-input-B");
    const confirm = q("agent-halt-confirm-B");
    expect(confirm.disabled).toBe(true);
    for (const wrong of ["halt", "Halt", "HALT ", " HALT", "HAL"]) {
        await act(async () => { typeInto(input, wrong); });
        expect(confirm.disabled).toBe(true);
    }
    const paste = new Event("paste", { bubbles: true, cancelable: true });
    await act(async () => { input.dispatchEvent(paste); });
    expect(paste.defaultPrevented).toBe(true);                    // no pasting
    await act(async () => { typeInto(input, "HALT"); });
    expect(confirm.disabled).toBe(false);

    await act(async () => { confirm.click(); });
    await flush();
    expect(postAgentHalt).toHaveBeenCalledTimes(1);
    expect(postAgentHalt).toHaveBeenCalledWith("B", "HALT");
    expect(toast.success).toHaveBeenCalledWith("Book B in HALT", expect.any(Object));
    expect(q("agent-halt-dialog-B")).toBeNull();                  // closed
    expect(fetchAgentStatus.mock.calls.length).toBe(calls + 1);   // refreshed
});

it("keeps the dialog open with the backend error when the halt fails", async () => {
    postAgentHalt.mockRejectedValue({ response: { data: { detail: "unknown book 'B'" } } });
    await mount();
    await act(async () => { q("agent-halt-open-B").click(); });
    await flush();
    await act(async () => { typeInto(q("agent-halt-input-B"), "HALT"); });
    await act(async () => { q("agent-halt-confirm-B").click(); });
    await flush();
    expect(text("agent-halt-error-B")).toContain("unknown book 'B'");
    expect(q("agent-halt-dialog-B")).not.toBeNull();
    expect(toast.success).not.toHaveBeenCalled();
});

it("cancel closes the dialog without calling the backend and resets the text", async () => {
    await mount();
    await act(async () => { q("agent-halt-open-A").click(); });
    await flush();
    await act(async () => { typeInto(q("agent-halt-input-A"), "HALT"); });
    const cancel = [...q("agent-halt-dialog-A").querySelectorAll("button")]
        .find((b) => b.textContent === "Annulla");
    await act(async () => { cancel.click(); });
    await flush();
    expect(q("agent-halt-dialog-A")).toBeNull();
    expect(postAgentHalt).not.toHaveBeenCalled();
    await act(async () => { q("agent-halt-open-A").click(); });
    await flush();
    expect(q("agent-halt-input-A").value).toBe("");
});

it("disables halt for a book that is already halted", async () => {
    await mount();
    expect(q("agent-halt-open-C").disabled).toBe(true);
    expect(q("agent-halt-open-A").disabled).toBe(false);
    expect(q("agent-halt-open-B").disabled).toBe(false);
});

it("shows the uninitialized ledger and the B fallback without crashing", async () => {
    mockBackend({
        status: { enabled: false, initialized: false, heartbeat: null, heartbeat_age_s: null, epoch: null,
                  books: {} },
        books: [], nav: {}, decisions: [], calls: [],
    });
    await mount();
    expect(q("agent-uninitialized")).not.toBeNull();
    expect(text("agent-heartbeat")).toContain("assente");
    expect(q("agent-nav-empty")).not.toBeNull();
    expect(q("agent-elfo-empty")).not.toBeNull();
    expect(text("agent-cycle-panel")).toContain("Nessun ciclo registrato");

    const withFallback = { ...STATUS, books: { ...STATUS.books,
        B: { halted: false, halt_reason: null, last_cycle: cycle("done", 0, "LLMUnavailable") } } };
    mockBackend({ status: withFallback });
    await act(async () => { q("agent-refresh").click(); });
    await flush();
    expect(q("agent-uninitialized")).toBeNull();
    expect(text("agent-elfo-fallback")).toContain("LLMUnavailable");
});

it("shows the API error, keeps the last snapshot and recovers on the next poll", async () => {
    jest.useFakeTimers();
    await mount();
    expect(text("agent-book-A")).toContain("$51,000");
    fetchAgentStatus.mockImplementationOnce(() => Promise.reject(new Error("Network Error")));
    await act(async () => { jest.advanceTimersByTime(60000); });
    await flush();
    expect(text("agent-error")).toContain("Network Error");
    expect(text("agent-book-A")).toContain("$51,000");            // last snapshot kept
    await act(async () => { jest.advanceTimersByTime(60000); });
    await flush();
    expect(q("agent-error")).toBeNull();
});
