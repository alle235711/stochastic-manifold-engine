import React, { act } from "react";
import { createRoot } from "react-dom/client";

import AboutPage, { REPO_URL } from "./AboutPage";
import { ABOUT } from "../constants/testIds";
import { DISCLAIMER_TEXT } from "../lib/sniper";
import { ALL_NAV_ITEMS } from "../config/navigation";

jest.mock("react-router-dom", () => ({}), { virtual: true });

global.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;

beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    act(() => root.render(<AboutPage />));
});

afterEach(() => {
    act(() => root.unmount());
    container.remove();
});

const byId = (id) => container.querySelector(`[data-testid="${id}"]`);

describe("AboutPage", () => {
    it("shows the project disclaimer, the same text the other rooms use", () => {
        expect(byId(ABOUT.disclaimer).textContent).toBe(DISCLAIMER_TEXT);
        expect(byId(ABOUT.disclaimer).textContent).toMatch(/nessun ordine/i);
    });

    it("links the repository safely and nothing else external", () => {
        const link = byId(ABOUT.repoLink);
        expect(link.getAttribute("href")).toBe(REPO_URL);
        expect(link.getAttribute("rel")).toContain("noopener");
        const external = [...container.querySelectorAll("a[href^='http']")].map((a) => a.getAttribute("href"));
        expect(external).toEqual([REPO_URL]);
    });

    it("derives the room count from the navigation registry", () => {
        expect(container.textContent).toContain(`${ALL_NAV_ITEMS.length} stanze`);
    });
});
