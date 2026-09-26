import React, { Profiler, act, useState } from "react";
import { createRoot } from "react-dom/client";

import { SentimentSlider } from "./primitives";

global.IS_REACT_ACT_ENVIRONMENT = true;
global.ResizeObserver = global.ResizeObserver || class {
    observe() {}
    unobserve() {}
    disconnect() {}
};

let container;
let root;

beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
});

afterEach(() => {
    act(() => root.unmount());
    container.remove();
});

const key = (el, k) =>
    act(() => {
        el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
    });

const q = (id) => container.querySelector(`[data-testid="${id}"]`);

it("commits once per key press with a quantized value and mirrors it", () => {
    const onCommit = jest.fn();
    function Host() {
        const [v, setV] = useState(0);
        return <SentimentSlider value={v} onCommit={(x) => { onCommit(x); setV(x); }} testId="s" />;
    }
    act(() => root.render(<Host />));
    const thumb = q("s-thumb");
    key(thumb, "ArrowRight");
    key(thumb, "ArrowRight");
    key(thumb, "ArrowRight");
    expect(onCommit.mock.calls.map((c) => c[0])).toEqual([0.1, 0.2, 0.3]);
    expect(q("s-value").textContent).toBe("+0.3");
    key(thumb, "Home");
    expect(onCommit).toHaveBeenLastCalledWith(-1);
    expect(q("s-value").textContent).toBe("-1.0");
});

it("renders a bounded number of times (no update loop)", () => {
    let renders = 0;
    function Host() {
        const [v, setV] = useState(0);
        return (
            <Profiler id="p" onRender={() => { renders += 1; }}>
                <SentimentSlider value={v} onCommit={setV} testId="s" />
            </Profiler>
        );
    }
    act(() => root.render(<Host />));
    const afterMount = renders;
    key(q("s-thumb"), "ArrowLeft");
    // one commit ⇒ parent state update + at most the draft sync pass
    expect(renders - afterMount).toBeLessThanOrEqual(3);
    const settled = renders;
    act(() => {});                       // flush: nothing else may be scheduled
    expect(renders).toBe(settled);
});

it("follows an external value change and reset commits 0", () => {
    const onCommit = jest.fn();
    act(() => root.render(<SentimentSlider value={-0.6} onCommit={onCommit} testId="s" />));
    expect(q("s-value").textContent).toBe("-0.6");
    act(() => root.render(<SentimentSlider value={0.4} onCommit={onCommit} testId="s" />));
    expect(q("s-value").textContent).toBe("+0.4");
    act(() => q("s-reset").click());
    expect(onCommit).toHaveBeenCalledWith(0);
});

it("does not commit when the value does not change (already at the bound)", () => {
    const onCommit = jest.fn();
    act(() => root.render(<SentimentSlider value={1} onCommit={onCommit} testId="s" />));
    key(q("s-thumb"), "ArrowRight");
    expect(onCommit).not.toHaveBeenCalled();
});
