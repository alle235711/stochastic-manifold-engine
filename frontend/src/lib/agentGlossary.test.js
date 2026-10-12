import payloads from "./__fixtures__/agentV2Payloads.json";
import { GLOSSARY, glossaryEntry, hasEntry, thresholdText } from "./agentGlossary";
import { COLUMNS } from "./agentMonitorV2";

const FEATURES = ["S_H", "S_C", "VOL_H", "RV_ALARM", "NU_TOP", "LZ_EXP", "ILLIQ", "HF_Z",
    "MODE_STRESS", "GAP_Z", "BASE_GROSS", "DRAWDOWN"];
const STANCES = ["EXIT", "REDUCE", "HOLD", "ACCEPT", "ADD", "OVERRIDE"];
const REASONS = ["PERSISTENCE", "REVERSION", "CYCLE", "SIGNAL_CONFLICT", "RISK_ALARM", "MODE_REORG",
    "MARKET_INTEGRATION", "ILLIQUIDITY", "WEAK_EVIDENCE", "COST_INERTIA"];
const REGIMES = ["RISK_ON", "NEUTRAL", "RISK_OFF", "HALT_REQUEST", "GROSS_MULTIPLIER"];
const CONSTRAINTS = ["w_max", "liquidity", "loss_day", "cluster", "gross", "vol", "turnover", "derisk",
    "min_trade", "participation", "rounding", "kill_switch", "protective_exit", "target_exit", "cooldown"];
const STEPS = ["w_core", "tilt", "haircut", "g", "stance", "kill_switch", "clip", "cluster", "gross", "vol",
    "turnover", "exits", "min_trade", "participation", "rounding", "w_final", "action"];
const STATUSES = ["new", "acknowledged", "accepted", "rejected", "noted", "expired"];
const BOOKS = ["book_C", "book_A", "book_B", "book_A0", "book_X", "book_H"];

function keysFromPayloads() {
    const out = new Set();
    Object.keys(payloads.meta.thresholds.review.weights).forEach((k) => out.add(k));
    for (const s of payloads.explain.waterfall.B.steps) out.add(s.step);
    for (const r of payloads.universe.rows) {
        Object.keys(r.features).forEach((k) => out.add(k));
        Object.values(r.exits).forEach((k) => out.add(k));
    }
    for (const d of payloads.explain.decisions_B) (d.binding || []).forEach((b) => out.add(b));
    for (const e of payloads.pulse.events) out.add(e.type);
    for (const i of payloads.queue) out.add(i.type);
    return [...out];
}

it("has a non-empty entry for every rendered metric, stance, event, constraint and step", () => {
    const keys = [...COLUMNS.map((c) => c.glossary), ...FEATURES, ...STANCES, ...REASONS, ...REGIMES,
        ...CONSTRAINTS, ...STEPS, ...STATUSES, ...BOOKS, ...keysFromPayloads(),
        "level_s", "level_t", "first_passage", "z_star", "B_star", "heartbeat", "epoch"];
    const missing = [...new Set(keys)].filter((k) => !hasEntry(k));
    expect(missing).toEqual([]);
    for (const e of Object.values(GLOSSARY)) {
        expect(e.label.length).toBeGreaterThan(1);
        expect(e.what.length).toBeGreaterThan(10);
        expect(typeof e.howToRead).toBe("string");
    }
});

it("reads every threshold from /api/agent/meta, never hard-coded", () => {
    const meta = payloads.meta;
    expect(thresholdText(glossaryEntry("S_H"), meta)).toContain("0,02");
    expect(thresholdText(glossaryEntry("MODE_STRESS"), meta)).toContain("0,5");
    expect(thresholdText(glossaryEntry("protective_exit"), meta)).toContain("k_s = 2,5");
    expect(thresholdText(glossaryEntry("shock_down"), meta)).toContain("z* = 3");
    const altered = JSON.parse(JSON.stringify(meta));
    altered.thresholds.exits.k_s = 3.25;
    expect(thresholdText(glossaryEntry("protective_exit"), altered)).toContain("k_s = 3,25");
    expect(thresholdText(glossaryEntry("S_H"), null)).toBeNull();
    const withKey = Object.values(GLOSSARY).filter((e) => e.thresholdsKey);
    for (const e of withKey) expect(thresholdText(e, meta)).toEqual(expect.any(String));
});

it("uses the Italian lexicon and the fixed disclaimer", () => {
    expect(glossaryEntry("protective_exit").label).toBe("Uscita protettiva");
    expect(glossaryEntry("target_exit").label).toBe("Uscita su obiettivo");
    expect(GLOSSARY.S_H.what).toContain("Hurst");
    const all = JSON.stringify(GLOSSARY).toLowerCase();
    for (const w of ["consiglio", "compra ", "vendi ", "raccomand"]) expect(all).not.toContain(w);
});
