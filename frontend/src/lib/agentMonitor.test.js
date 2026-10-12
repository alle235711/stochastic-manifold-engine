import axios from "axios";

import {
    BOOKS,
    POLL_MS,
    HALT_WORD,
    isHaltConfirmed,
    heartbeatState,
    formatAge,
    normalizedNav,
    latestCycle,
    bookCards,
    violationLabel,
    telemetryRows,
    telemetryStats,
} from "./agentMonitor";
import {
    fetchAgentStatus,
    fetchAgentBooks,
    fetchAgentNav,
    fetchAgentDecisions,
    fetchAgentLlmCalls,
    postAgentHalt,
} from "./api";

jest.mock("axios");

it("polls every 60 s and halts only on the exact word HALT", () => {
    expect(POLL_MS).toBe(60000);
    expect(BOOKS).toEqual(["C", "A", "B"]);
    expect(HALT_WORD).toBe("HALT");
    expect(isHaltConfirmed("HALT")).toBe(true);
    for (const bad of ["halt", "Halt", " HALT", "HALT ", "HALT\n", "", null, undefined, "HALTT"]) {
        expect(isHaltConfirmed(bad)).toBe(false);
    }
});

it("classifies the daemon heartbeat by age", () => {
    const hb = (age) => heartbeatState({ heartbeat: { pid: 1 }, heartbeat_age_s: age });
    expect(heartbeatState(null)).toEqual({ state: "absent", tone: "neutral", age: null });
    expect(heartbeatState({ heartbeat: null, heartbeat_age_s: null }).state).toBe("absent");
    expect(hb(42)).toEqual({ state: "alive", tone: "positive", age: 42 });
    expect(hb(180).state).toBe("alive");
    expect(hb(181).state).toBe("late");
    expect(hb(600).state).toBe("late");
    expect(hb(601)).toEqual({ state: "stale", tone: "negative", age: 601 });
    expect(hb(-3).age).toBe(0);                            // clock skew
    expect(formatAge(42.4)).toBe("42 s");
    expect(formatAge(420)).toBe("7 min");
    expect(formatAge(3 * 3600 + 5)).toBe("3 h");
    expect(formatAge(2 * 86400)).toBe("2 g");
    expect(formatAge(null)).toBe("—");
});

it("normalizes NAV by the initial NAV on a common date axis", () => {
    const nav = {
        C: [{ as_of: "2026-09-24", nav: 50000 }, { as_of: "2026-09-25", nav: 50500 }],
        A: [{ as_of: "2026-09-25", nav: 51000 }, { as_of: "2026-09-24", nav: 50000 }],
        B: [{ as_of: "2026-09-25", nav: 49000 }],
    };
    const out = normalizedNav(nav, { C: 50000, A: 50000, B: 50000 });
    expect(out.map((r) => r.as_of)).toEqual(["2026-09-24", "2026-09-25"]);
    expect(out[1]).toEqual({ as_of: "2026-09-25", C: 1.01, A: 1.02, B: 0.98 });
    expect(out[0].B).toBeUndefined();                       // B has no row that day
    // without initial NAV the first snapshot is the base; bad rows are skipped
    const fallback = normalizedNav({ C: [{ as_of: "d1", nav: 200 }, { as_of: "d2", nav: 210 },
        { as_of: "d3", nav: null }] });
    expect(fallback).toEqual([{ as_of: "d1", C: 1 }, { as_of: "d2", C: 1.05 }]);
    expect(normalizedNav({}, {})).toEqual([]);
});

it("keeps only the latest cycle, one row per ticker with the three books", () => {
    const d = (as_of, book, ticker, extra = {}) => ({ as_of, book, ticker, w_a: 0.05, w_final: 0.04, ...extra });
    const decisions = [
        d("2026-09-25", "A", "MSFT"), d("2026-09-25", "B", "MSFT", { stance: "REDUCE",
            elfo: { summary: "prudenza", global: { regime: "NEUTRAL" } } }),
        d("2026-09-25", "C", "MSFT"), d("2026-09-25", "A", "AAPL"),
        d("2026-09-25", "B", "AAPL", { stance: "ADD" }), d("2026-09-25", "C", "AAPL"),
        d("2026-09-24", "B", "NVDA", { stance: "EXIT" }),
    ];
    const cyc = latestCycle(decisions);
    expect(cyc.as_of).toBe("2026-09-25");
    expect(cyc.rows.map((r) => r.ticker)).toEqual(["AAPL", "MSFT"]);
    expect(cyc.rows[0].B.stance).toBe("ADD");
    expect(Object.keys(cyc.rows[1]).sort()).toEqual(["A", "B", "C", "ticker"]);
    expect(cyc.elfo.summary).toBe("prudenza");
    expect(latestCycle([])).toEqual({ as_of: null, rows: [], elfo: null });
    expect(latestCycle(undefined).rows).toEqual([]);
});

it("builds one card per book from status and books", () => {
    const status = { books: {
        C: { halted: true, halt_reason: "kill_switch", last_cycle: { as_of: "2026-09-25", status: "halted" } },
        A: { halted: false, halt_reason: null, last_cycle: { as_of: "2026-09-25", status: "done" } },
    } };
    const books = [{ book: "A", initial_nav: 50000, last: { as_of: "2026-09-25", nav: 52000, drawdown: 0.01 } }];
    const cards = bookCards(status, books);
    expect(cards.map((c) => c.book)).toEqual(["C", "A", "B"]);
    expect(cards[0]).toMatchObject({ halted: true, haltReason: "kill_switch", nav: null, navNorm: null });
    expect(cards[1]).toMatchObject({ halted: false, nav: 52000, navNorm: 1.04, drawdown: 0.01 });
    expect(cards[2]).toMatchObject({ halted: false, lastCycle: null, nav: null });
    expect(bookCards(null, null)).toHaveLength(3);
});

it("flattens the LLM telemetry and summarizes it", () => {
    const calls = [
        { as_of: "2026-09-25", book: "B", attempt: 1, valid: false,
          violations: [{ scope: "A03", rule: "P3", message: "ADD without evidence" }, "LLMTruncated"],
          telemetry: { latency_s: 20, prompt_tokens: 1700, completion_tokens: 500, fingerprint: "sha|0.5",
                       finish_reason: "stop" } },
        { as_of: "2026-09-25", book: "B", attempt: 2, valid: true, violations: null,
          telemetry: { latency_s: 10, fingerprint: "sha|0.5" } },
        { as_of: "2026-09-24", book: "B", attempt: 1, valid: true, violations: null,
          telemetry: { latency_s: 30 } },
    ];
    const rows = telemetryRows(calls);
    expect(rows[0]).toMatchObject({ key: "2026-09-25-B-1", valid: false, latency_s: 20,
        prompt_tokens: 1700, completion_tokens: 500, violations: ["A03:P3", "LLMTruncated"] });
    expect(rows[1].violations).toEqual([]);
    const s = telemetryStats(calls);
    expect(s).toEqual({ n: 3, validFirst: 0.5, latencyMedian: 20, latencyMax: 30, fingerprint: "sha|0.5" });
    expect(telemetryStats([])).toEqual({ n: 0, validFirst: null, latencyMedian: null, latencyMax: null,
        fingerprint: null });
    expect(violationLabel({ message: "only a message" })).toBe("only a message");
});

// ── API client (axios mocked) ───────────────────────────────────────────────
it("calls the read-only agent endpoints and posts the halt confirmation", async () => {
    axios.get.mockResolvedValue({ data: [] });
    axios.post.mockResolvedValue({ data: { book: "B", halted: true } });
    await fetchAgentStatus();
    await fetchAgentBooks();
    await fetchAgentNav("B");
    await fetchAgentDecisions(100);
    await fetchAgentLlmCalls(10);
    const urls = axios.get.mock.calls.map((c) => c[0].replace(/^.*\/api/, "/api"));
    expect(urls).toEqual(["/api/agent/status", "/api/agent/books", "/api/agent/books/B/nav",
        "/api/agent/decisions", "/api/agent/llm-calls"]);
    expect(axios.get.mock.calls[3][1].params).toEqual({ limit: 100 });
    expect(axios.get.mock.calls[4][1].params).toEqual({ limit: 10 });
    const res = await postAgentHalt("B", "HALT");
    expect(res).toEqual({ book: "B", halted: true });
    const [url, body] = axios.post.mock.calls[0];
    expect(url).toMatch(/\/api\/agent\/halt$/);
    expect(body).toEqual({ book: "B", confirm: "HALT" });
});
