/**
 * controls.jsx — compact header controls shared by the model rooms
 * (terminal style: mono, sharp borders, dark surfaces).
 */

import React from "react";
import { RefreshCw } from "lucide-react";

const selectCls = "bg-[#0A0F1C] border border-[#1B2335] text-[11px] font-mono px-2 py-2 text-slate-300 focus:outline-none focus:border-[#00E5C0]/60";

/** Labelled <select>; `options` = [{ value, label }]; values keep their type. */
export const SelectControl = ({ label, value, options, onChange, testId }) => (
    <label className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-slate-500">
        {label}
        <select
            data-testid={testId}
            value={String(value)}
            onChange={(e) => {
                const hit = options.find((o) => String(o.value) === e.target.value);
                onChange(hit ? hit.value : e.target.value);
            }}
            className={selectCls}
        >
            {options.map((o) => (
                <option key={String(o.value)} value={String(o.value)}>{o.label}</option>
            ))}
        </select>
    </label>
);

/** Labelled checkbox. */
export const ToggleControl = ({ label, checked, onChange, testId }) => (
    <label className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-slate-400">
        <input
            type="checkbox"
            data-testid={testId}
            checked={checked}
            onChange={(e) => onChange(e.target.checked)}
            className="accent-[#00E5C0]"
        />
        {label}
    </label>
);

/** Explicit re-run (bypasses nothing server-side; results are cached there). */
export const RunButton = ({ onClick, disabled, testId, label = "Run" }) => (
    <button
        type="button"
        onClick={onClick}
        disabled={disabled}
        data-testid={testId}
        className="inline-flex items-center gap-1.5 px-3 py-2 border border-[#1B2335] text-[10px] font-mono uppercase tracking-wider text-slate-400 hover:text-white hover:border-slate-500 disabled:opacity-40"
    >
        <RefreshCw size={12} className={disabled ? "animate-spin" : ""} />
        {label}
    </button>
);

/** Model caveats (always shown) and run-specific warnings. */
export const CaveatList = ({ caveats = [], warnings = [], testId }) => {
    if (!caveats?.length && !warnings?.length) return null;
    return (
        <div data-testid={testId} className="space-y-3">
            {caveats?.length ? (
                <ul className="list-disc list-inside text-[10px] font-mono text-slate-500 leading-relaxed space-y-1">
                    {caveats.map((c, i) => <li key={`c${i}`}>{c}</li>)}
                </ul>
            ) : null}
            {warnings?.length ? (
                <ul className="list-disc list-inside text-[10px] font-mono text-[#FFB020]/80 leading-relaxed space-y-1">
                    {warnings.map((w, i) => <li key={`w${i}`}>{w}</li>)}
                </ul>
            ) : null}
        </div>
    );
};
