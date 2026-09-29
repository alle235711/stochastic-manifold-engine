/**
 * AdvisorChatPanel — asks the single Gemini service to explain the Elfo's
 * proposal from the read-only context (POST /quant-agent/elfo-ask, SSE).
 * Numbers the grounding validator could not find in the context are marked.
 * Nothing here can change a decision.
 */

import React, { useEffect, useRef, useState } from "react";
import { Send, Square } from "lucide-react";

import { streamElfoAsk } from "../../lib/api";
import { DISCLAIMER, defaultQuestion, markUnverified } from "../../lib/agentMonitorV2";

export function AnswerText({ text, unverified }) {
    return (
        <span>
            {markUnverified(text, unverified).map((seg, i) => (seg.unverified ? (
                <mark key={i} data-unverified="true" title="Numero non trovato nel contesto"
                    className="bg-[#FFB020]/20 text-[#FFB020] px-0.5">{seg.text}</mark>
            ) : <span key={i}>{seg.text}</span>))}
        </span>
    );
}

export default function AdvisorChatPanel({ ticker, stance, asOf }) {
    const [question, setQuestion] = useState(() => defaultQuestion(ticker, stance));
    const [turns, setTurns] = useState([]);
    const [busy, setBusy] = useState(false);
    const ctrl = useRef(null);

    useEffect(() => () => ctrl.current?.abort(), []);

    const send = (e) => {
        e?.preventDefault();
        const q = question.trim();
        if (!q || busy) return;
        const history = turns.flatMap((t) => [{ role: "user", text: t.question },
            { role: "assistant", text: t.answer }]).slice(-10);
        setTurns((ts) => [...ts, { question: q, answer: "", unverified: [], status: "streaming" }]);
        setBusy(true);
        const update = (fn) => setTurns((ts) => ts.map((t, i) => (i === ts.length - 1 ? fn(t) : t)));
        ctrl.current = streamElfoAsk({ question: q, history, asOf }, (ev) => {
            if (ev.type === "delta") update((t) => ({ ...t, answer: t.answer + ev.text }));
            else if (ev.type === "grounding") update((t) => ({ ...t, unverified: ev.unverified || [] }));
            else if (ev.type === "done") {
                update((t) => ({ ...t, status: "done" }));
                setBusy(false);
            } else if (ev.type === "error") {
                update((t) => ({ ...t, status: "error", error: ev.message }));
                setBusy(false);
            }
        });
    };
    const stop = () => {
        ctrl.current?.abort();
        setBusy(false);
    };

    return (
        <div className="font-mono text-[11px]" data-testid="advisor-chat">
            <p className="text-[10px] text-slate-500 mb-2">{DISCLAIMER}</p>
            <ol className="space-y-3 mb-3" aria-live="polite">
                {turns.map((t, i) => (
                    <li key={i} data-testid={`advisor-turn-${i}`}>
                        <div className="text-[#00E5C0]">› {t.question}</div>
                        <div className="text-slate-200 whitespace-pre-wrap leading-relaxed" data-testid={`advisor-answer-${i}`}>
                            <AnswerText text={t.answer} unverified={t.unverified} />
                            {t.status === "streaming" ? <span className="text-slate-500"> …</span> : null}
                        </div>
                        {t.unverified?.length ? (
                            <div className="text-[10px] text-[#FFB020]" data-testid={`advisor-unverified-${i}`}>
                                Numeri non verificati nel contesto: {t.unverified.join(", ")}
                            </div>
                        ) : null}
                        {t.error ? <div className="text-[10px] text-[#FF4D5E]">&gt; {t.error}</div> : null}
                    </li>
                ))}
            </ol>
            <form onSubmit={send} className="flex gap-2">
                <textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={2}
                    aria-label="Domanda all'Advisor" data-testid="advisor-question"
                    className="flex-1 bg-[#070B14] border border-[#2A3550] p-1.5 text-[11px] text-slate-100" />
                {busy ? (
                    <button type="button" onClick={stop} aria-label="Interrompi"
                        className="px-2 border border-[#2A3550] text-slate-300"><Square size={12} aria-hidden="true" /></button>
                ) : (
                    <button type="submit" aria-label="Invia la domanda" data-testid="advisor-send"
                        className="px-2 border border-[#00E5C0]/50 text-[#00E5C0]"><Send size={12} aria-hidden="true" /></button>
                )}
            </form>
        </div>
    );
}
