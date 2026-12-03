import fs from "fs";
import path from "path";

import {
    NAV_ITEMS,
    ALL_NAV_ITEMS,
    pipelineNavigation,
    academicNavigation,
    navigationFor,
    DEFAULT_NAV_MODE,
} from "./navigation";

const ids = (sections) => sections.flatMap((s) => s.items.map((i) => i.id));
const ALL_IDS = Object.keys(NAV_ITEMS).sort();

describe("dual-mode navigation", () => {
    it.each([
        ["pipeline", pipelineNavigation],
        ["academic", academicNavigation],
    ])("%s view lists every room exactly once", (_name, sections) => {
        const list = ids(sections);
        expect(new Set(list).size).toBe(list.length);          // no duplicates
        expect([...list].sort()).toEqual(ALL_IDS);             // nothing missing
    });

    it("pipeline follows the four operational phases in order", () => {
        const titles = pipelineNavigation.map((s) => s.title);
        const phases = titles.filter((t) => t.startsWith("FASE"));
        expect(phases.map((t) => t.slice(0, 6))).toEqual(["FASE 1", "FASE 2", "FASE 3", "FASE 4"]);
        expect(titles[0]).toBe("Command Center");
    });

    it("FASE 2 (mathematical dissection) holds every mathematical room", () => {
        const phase2 = pipelineNavigation.find((s) => s.key === "phase-2").items.map((i) => i.id);
        ["wavelet", "rough-vol", "quantum-dynamics", "pde", "predict-fp", "predict-hjb",
            "metric-graph", "spectrum", "sheaf", "clique", "hodge", "scheme", "mssa"].forEach((id) => {
            expect(phase2).toContain(id);
        });
        expect(phase2).not.toContain("agent-monitor");
    });

    it("academic view has the six domains (plus account)", () => {
        expect(academicNavigation.map((s) => s.title)).toEqual([
            "Command Center",
            "Motore Stocastico",
            "Geometria & Topologia",
            "Analisi Spettrale",
            "Dinamica Non-Stazionaria",
            "Sintesi & Segnali",
            "Account",
        ]);
        const nonStat = academicNavigation.find((s) => s.key === "nonstationary").items.map((i) => i.id);
        expect(nonStat).toEqual(expect.arrayContaining(["wavelet", "rough-vol", "quantum-dynamics"]));
    });

    it("unknown modes fall back to the pipeline view", () => {
        expect(DEFAULT_NAV_MODE).toBe("pipeline");
        expect(navigationFor("nope")).toBe(pipelineNavigation);
        expect(navigationFor("academic")).toBe(academicNavigation);
    });

    it("paths are unique and every one is routed in App.js", () => {
        const paths = ALL_NAV_ITEMS.map((i) => i.path);
        expect(new Set(paths).size).toBe(paths.length);
        const app = fs.readFileSync(path.join(__dirname, "..", "App.js"), "utf8");
        paths.filter((p) => p !== "/").forEach((p) => {
            expect(app).toContain(`path="${p}"`);
        });
        expect(app).toContain("<Route index");
    });

    it("the ETF scanner room sits in FASE 4 and in Sintesi & Segnali", () => {
        expect(NAV_ITEMS["etf-scanner"]).toMatchObject({
            id: "etf-scanner", path: "/etf-scanner", status: "beta", badge: "PAPER",
        });
        const phase4 = pipelineNavigation.find((s) => s.key === "phase-4").items.map((i) => i.id);
        const synthesis = academicNavigation.find((s) => s.key === "synthesis").items.map((i) => i.id);
        expect(phase4).toContain("etf-scanner");
        expect(synthesis).toContain("etf-scanner");
    });

    it("the Intraday Sniper room sits in FASE 4 and in Sintesi & Segnali", () => {
        expect(NAV_ITEMS.sniper).toMatchObject({
            id: "sniper", path: "/sniper", label: "Intraday Sniper",
            short: "segnali simulati · ricerca", status: "beta", badge: "PAPER",
        });
        const phase4 = pipelineNavigation.find((s) => s.key === "phase-4").items.map((i) => i.id);
        const synthesis = academicNavigation.find((s) => s.key === "synthesis").items.map((i) => i.id);
        expect(phase4).toContain("sniper");
        expect(synthesis).toContain("sniper");
    });

    it.each([
        ["mssa", "/mssa", "M-SSA", "BETA", "nonstationary", "phase-2"],
        ["neural-operators", "/neural-operators", "Operatori Neurali · GP non stazionari", "RICERCA", "spectral", "phase-2"],
        ["sniper", "/sniper", "Intraday Sniper", "PAPER", "synthesis", "phase-4"],
    ])("research room %s: path, label, badge and its section in both views", (id, route, label, badge, academic, pipeline) => {
        expect(NAV_ITEMS[id]).toMatchObject({ id, path: route, label, badge });
        expect(NAV_ITEMS[id].icon).toBeTruthy();
        const where = (sections) => sections.filter((s) => s.items.some((i) => i.id === id)).map((s) => s.key);
        expect(where(academicNavigation)).toEqual([academic]);
        expect(where(pipelineNavigation)).toEqual([pipeline]);
        const app = fs.readFileSync(path.join(__dirname, "..", "App.js"), "utf8");
        expect(app).toContain(`path="${route}"`);
    });

    it("the About room lives in the Account section of both views", () => {
        expect(NAV_ITEMS.about).toMatchObject({ id: "about", path: "/about", label: "Informazioni", status: "live" });
        const where = (sections) => sections.filter((s) => s.items.some((i) => i.id === "about")).map((s) => s.key);
        expect(where(pipelineNavigation)).toEqual(["account"]);
        expect(where(academicNavigation)).toEqual(["account"]);
    });

    it("the rooms wired to live endpoints are no longer flagged as mock", () => {
        ["pde", "regime", "wavelet", "rough-vol", "quantum-dynamics", "clique", "scheme", "hodge", "spectrum"].forEach((id) => {
            expect(NAV_ITEMS[id].status).not.toBe("mock");
        });
    });

    it("only the rooms without a real endpoint stay flagged as mock", () => {
        const mock = Object.values(NAV_ITEMS).filter((i) => i.status === "mock").map((i) => i.id).sort();
        expect(mock).toEqual(["master", "neighborhoods"]);
    });
});
