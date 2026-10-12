import React, { act } from "react";
import { createRoot } from "react-dom/client";

import Sidebar from "./Sidebar";
import { ALL_NAV_ITEMS, NAV_MODE_STORAGE_KEY } from "../../config/navigation";

jest.mock("react-router-dom", () => {
    const R = require("react");
    const cls = (c) => (typeof c === "function" ? c({ isActive: false }) : c);
    return {
        Link: ({ to, children, className, ...rest }) => R.createElement("a", { href: to, className: cls(className), ...rest }, children),
        NavLink: ({ to, children, className, end, ...rest }) => R.createElement("a", { href: to, className: cls(className), ...rest }, children),
        useNavigate: () => () => {},
    };
}, { virtual: true });
jest.mock("../../context/AuthContext", () => ({ useAuth: () => ({ user: null, signOut: () => {} }) }));

global.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;

beforeEach(() => {
    window.localStorage.clear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
});

afterEach(() => {
    act(() => root.unmount());
    container.remove();
    jest.restoreAllMocks();
});

const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const navLinks = () => container.querySelectorAll('nav [data-testid^="nav-"][href]');
const render = (props = {}) => act(() => { root.render(<Sidebar {...props} />); });

it("defaults to the pipeline view with the four phases", () => {
    render();
    expect(q("nav-mode").getAttribute("data-mode")).toBe("pipeline");
    expect(q("nav-sections-pipeline")).not.toBeNull();
    ["phase-1", "phase-2", "phase-3", "phase-4"].forEach((k) => expect(q(`nav-section-${k}`)).not.toBeNull());
    expect(q("nav-section-nonstationary")).toBeNull();
    expect(q("nav-mode-switch").getAttribute("aria-checked")).toBe("false");
});

it("the switch moves to the academic view and persists the choice", () => {
    render();
    act(() => { q("nav-mode-switch").click(); });
    expect(q("nav-mode").getAttribute("data-mode")).toBe("academic");
    expect(q("nav-section-nonstationary")).not.toBeNull();
    expect(q("nav-section-phase-1")).toBeNull();
    expect(window.localStorage.getItem(NAV_MODE_STORAGE_KEY)).toBe("academic");
    act(() => { q("nav-mode-pipeline").click(); });
    expect(q("nav-mode").getAttribute("data-mode")).toBe("pipeline");
    expect(window.localStorage.getItem(NAV_MODE_STORAGE_KEY)).toBe("pipeline");
});

it("restores the saved mode on mount and ignores garbage values", () => {
    window.localStorage.setItem(NAV_MODE_STORAGE_KEY, "academic");
    render();
    expect(q("nav-mode").getAttribute("data-mode")).toBe("academic");
    act(() => root.unmount());
    root = createRoot(container);
    window.localStorage.setItem(NAV_MODE_STORAGE_KEY, "garbage");
    render();
    expect(q("nav-mode").getAttribute("data-mode")).toBe("pipeline");
});

it("renders every room exactly once in both modes (with the new pages)", () => {
    render();
    const pipelineHrefs = [...navLinks()].map((a) => a.getAttribute("href")).sort();
    act(() => { q("nav-mode-academic").click(); });
    const academicHrefs = [...navLinks()].map((a) => a.getAttribute("href")).sort();
    const expected = ALL_NAV_ITEMS.map((i) => i.path).sort();
    expect(pipelineHrefs).toEqual(expected);
    expect(academicHrefs).toEqual(expected);
    ["/wavelet-cwt", "/rough-volatility", "/quantum-dynamics"].forEach((p) => expect(pipelineHrefs).toContain(p));
});

it("collapsed rail keeps a compact mode toggle", () => {
    render({ collapsed: true });
    expect(q("nav-mode-switch")).toBeNull();
    act(() => { q("nav-mode-toggle-compact").click(); });
    expect(q("nav-mode").getAttribute("data-mode")).toBe("academic");
});

it("works when localStorage is unavailable", () => {
    jest.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("denied"); });
    jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("denied"); });
    render();
    expect(q("nav-mode").getAttribute("data-mode")).toBe("pipeline");
    act(() => { q("nav-mode-switch").click(); });
    expect(q("nav-mode").getAttribute("data-mode")).toBe("academic");
});
