import payloads from "./__fixtures__/agentV2Payloads.json";
import {
    COLUMNS,
    FILTERS,
    PAGE_SIZE,
    exitSeries,
    filterRows,
    formatAge,
    heartbeatV2,
    markUnverified,
    navChart,
    paginate,
    sortRows,
    waterfallBars,
    waterfallResidual,
} from "./agentMonitorV2";

const rows = (n) => Array.from({ length: n }, (_, i) => ({
    ticker: `T${String(i).padStart(2, "0")}`,
    attention: { score: i % 3 },
    features: { S_H: { value: i % 4 === 0 ? null : (i % 5) / 100 } },
    held: i % 2 ? ["B"] : [],
    focus: i < 10,
    exits: i === 7 ? { B: "protective_exit" } : {},
    review: { n: 0, max_priority: 0 },
}));

it("sorts deterministically: value, nulls last, ties by ticker", () => {
    const r = rows(30);
    const a = sortRows(r, "S_H", "desc");
    const b = sortRows([...r].reverse(), "S_H", "desc");
    expect(a.map((x) => x.ticker)).toEqual(b.map((x) => x.ticker));
    const vals = a.map((x) => x.features.S_H.value);
    const firstNull = vals.indexOf(null);
    expect(vals.slice(firstNull).every((v) => v === null)).toBe(true);
    expect(vals.slice(0, firstNull)).toEqual([...vals.slice(0, firstNull)].sort((x, y) => y - x));
    const ties = a.filter((x) => x.features.S_H.value === 0.04).map((x) => x.ticker);
    expect(ties).toEqual([...ties].sort());
    const asc = sortRows(r, "S_H", "asc").map((x) => x.features.S_H.value);
    expect(asc[0]).toBe(0);
    expect(asc[asc.length - 1]).toBeNull();
    expect(COLUMNS.every((c) => typeof c.get === "function" && c.glossary)).toBe(true);
});

it("paginates by 25 and clamps the page", () => {
    const r = rows(30);
    expect(PAGE_SIZE).toBe(25);
    const p0 = paginate(r, 0);
    expect(p0.rows).toHaveLength(25);
    expect(p0.pages).toBe(2);
    expect(paginate(r, 1).rows.map((x) => x.ticker)).toEqual(r.slice(25).map((x) => x.ticker));
    expect(paginate(r, 9).page).toBe(1);
    expect(paginate([], 0)).toEqual({ rows: [], page: 0, pages: 1, total: 0 });
});

it("filters Tutti, Detenuti, Focus, Allerte", () => {
    const r = rows(30);
    expect(FILTERS.map((f) => f.label)).toEqual(["Tutti", "Detenuti", "Focus", "Allerte"]);
    expect(filterRows(r, "all")).toHaveLength(30);
    expect(filterRows(r, "held")).toHaveLength(15);
    expect(filterRows(r, "focus")).toHaveLength(10);
    expect(filterRows(r, "alerts").map((x) => x.ticker)).toEqual(["T07"]);
});

it("builds the waterfall bars from the persisted record and checks F1", () => {
    const rec = payloads.explain.waterfall.B;
    const bars = waterfallBars(rec);
    expect(bars[0].step).toBe("w_core");
    expect(bars[bars.length - 1].step).toBe("w_final");
    expect(bars).toHaveLength(rec.steps.length + 2);
    for (const b of bars.slice(1, -1)) expect(b.high - b.low).toBeCloseTo(Math.abs(b.delta), 12);
    expect(Math.abs(waterfallResidual(rec))).toBeLessThanOrEqual(1e-12);
});

it("aligns prices with exit levels (log levels become prices)", () => {
    const s = exitSeries(payloads.explain);
    expect(s.length).toBe(payloads.explain.prices.length);
    const withLevel = s.filter((x) => x.protective != null);
    for (const x of withLevel) expect(x.protective).toBeGreaterThan(0);
});

it("marks every unverified number of an answer", () => {
    const seg = markUnverified("Il peso è 1,23% e la soglia 9,87; ancora 9,87.", ["9,87"]);
    expect(seg.filter((s) => s.unverified).map((s) => s.text)).toEqual(["9,87", "9,87"]);
    expect(seg.map((s) => s.text).join("")).toBe("Il peso è 1,23% e la soglia 9,87; ancora 9,87.");
    expect(markUnverified("niente", [])).toEqual([{ text: "niente", unverified: false }]);
});

it("normalizes NAV of the six books on one axis and classifies the heartbeat", () => {
    const chart = navChart(payloads.nav);
    expect(Object.keys(chart[0])).toEqual(["as_of", "C", "A", "B", "A0", "X", "H"]);
    expect(chart.map((r) => r.as_of)).toEqual([...chart.map((r) => r.as_of)].sort());
    expect(heartbeatV2({ age_s: 42 }).state).toBe("alive");
    expect(heartbeatV2({ age_s: 400 }).state).toBe("late");
    expect(heartbeatV2({ age_s: 4000 }).state).toBe("stale");
    expect(heartbeatV2(null).state).toBe("absent");
    expect(formatAge(3700)).toBe("1h 1m");
});
