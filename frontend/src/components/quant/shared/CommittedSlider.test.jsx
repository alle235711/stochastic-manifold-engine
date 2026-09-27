import React, { Profiler, act, useState } from "react";
import { createRoot } from "react-dom/client";

import { CommittedSlider } from "./primitives";

global.IS_REACT_ACT_ENVIRONMENT = true;
global.ResizeObserver = global.ResizeObserver || class {
    observe() {}
    unobserve() {}
    disconnect() {}
};

// jsdom has no pointer capture; Radix's slide handlers gate slide-move/-end on
// hasPointerCapture, so it must report the element as captured during a drag.
HTMLElement.prototype.setPointerCapture = function () {};
HTMLElement.prototype.releasePointerCapture = function () {};
HTMLElement.prototype.hasPointerCapture = function () { return true; };

// jsdom ships no PointerEvent; Radix dispatches on it. MouseEvent carries
// clientX/button, so a thin subclass that adds pointerId/pointerType suffices.
if (typeof window.PointerEvent !== "function") {
    class PointerEvent extends MouseEvent {
        constructor(type, params = {}) {
            super(type, params);
            this.pointerId = params.pointerId ?? 1;
            this.pointerType = params.pointerType ?? "mouse";
        }
    }
    window.PointerEvent = PointerEvent;
}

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

const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const key = (el, k) =>
    act(() => {
        el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
    });

// A gamma-style slider: domain [0.5, 10], step 0.5, default lattice quantizer.
const fmt1 = (x) => Number(x).toFixed(1);
const Gamma = ({ onCommit, initial = 2.0 }) => {
    const [v, setV] = useState(initial);
    return (
        <CommittedSlider
            testId="g"
            min={0.5}
            max={10}
            step={0.5}
            value={v}
            onCommit={(x) => { onCommit(x); setV(x); }}
            format={fmt1}
        />
    );
};

it("commits exactly once per arrow key with lattice-quantized values", () => {
    const onCommit = jest.fn();
    act(() => root.render(<Gamma onCommit={onCommit} />));
    const thumb = q("g-thumb");
    key(thumb, "ArrowRight");
    key(thumb, "ArrowRight");
    key(thumb, "ArrowRight");
    // 2.0 → 2.5 → 3.0 → 3.5 on the 0.5 lattice, one commit each.
    expect(onCommit.mock.calls.map((c) => c[0])).toEqual([2.5, 3.0, 3.5]);
    expect(q("g-value").textContent).toBe("3.5");
});

it("does not commit when already at the upper bound", () => {
    const onCommit = jest.fn();
    act(() => root.render(
        <CommittedSlider testId="g" min={0.5} max={10} step={0.5} value={10}
            onCommit={onCommit} format={fmt1} />,
    ));
    key(q("g-thumb"), "ArrowRight");
    expect(onCommit).not.toHaveBeenCalled();
});

it("mirrors an external value change into the readout", () => {
    act(() => root.render(
        <CommittedSlider testId="g" min={0.5} max={10} step={0.5} value={2}
            onCommit={() => {}} format={fmt1} />,
    ));
    expect(q("g-value").textContent).toBe("2.0");
    act(() => root.render(
        <CommittedSlider testId="g" min={0.5} max={10} step={0.5} value={5}
            onCommit={() => {}} format={fmt1} />,
    ));
    expect(q("g-value").textContent).toBe("5.0");
});

it("resets to a value through the after() render-prop commit", () => {
    const onCommit = jest.fn();
    function Host() {
        const [v, setV] = useState(3.5);
        return (
            <CommittedSlider
                testId="g"
                min={0.5}
                max={10}
                step={0.5}
                value={v}
                onCommit={(x) => { onCommit(x); setV(x); }}
                format={fmt1}
                after={(draft, { commit, committed }) => (
                    <button
                        type="button"
                        data-testid="g-reset"
                        disabled={committed === 0.5 && draft === 0.5}
                        onClick={() => commit(0.5)}
                    >
                        reset
                    </button>
                )}
            />
        );
    }
    act(() => root.render(<Host />));
    act(() => q("g-reset").click());
    expect(onCommit).toHaveBeenCalledWith(0.5);
    expect(q("g-value").textContent).toBe("0.5");
});

it("commits exactly once for a full pointer drag (down → move×k → up)", () => {
    const onCommit = jest.fn();
    act(() => root.render(
        <CommittedSlider testId="g" min={0.5} max={10} step={0.5} value={2} onCommit={onCommit}
            sliderClassName="relative flex w-40 h-4 touch-none select-none items-center slider-under-test"
            format={fmt1} />,
    ));
    const rootEl = container.querySelector(".slider-under-test");
    // jsdom has no layout: give the slide handlers a rect to map clientX onto.
    rootEl.getBoundingClientRect = () => ({
        left: 0, top: 0, right: 100, bottom: 16, width: 100, height: 16, x: 0, y: 0,
    });
    const pointer = (type, clientX) =>
        act(() => rootEl.dispatchEvent(
            new window.PointerEvent(type, { clientX, button: 0, pointerId: 1, bubbles: true }),
        ));
    pointer("pointerdown", 30);
    pointer("pointermove", 45);
    pointer("pointermove", 60);
    pointer("pointermove", 75);
    pointer("pointerup", 75);
    // draft follows every move (onValueChange), but the parent is notified once.
    expect(onCommit).toHaveBeenCalledTimes(1);
});

it("renders a bounded number of times (no update loop)", () => {
    let renders = 0;
    function Host() {
        const [v, setV] = useState(2.0);
        return (
            <Profiler id="p" onRender={() => { renders += 1; }}>
                <CommittedSlider testId="g" min={0.5} max={10} step={0.5} value={v}
                    onCommit={setV} format={fmt1} />
            </Profiler>
        );
    }
    act(() => root.render(<Host />));
    const afterMount = renders;
    key(q("g-thumb"), "ArrowRight");
    // one commit ⇒ parent state update + at most the draft sync pass
    expect(renders - afterMount).toBeLessThanOrEqual(3);
    const settled = renders;
    act(() => {});                       // flush: nothing else may be scheduled
    expect(renders).toBe(settled);
});
