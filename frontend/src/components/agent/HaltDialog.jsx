/**
 * HaltDialog — halt one v2 book: a Radix alert dialog that requires the word
 * HALT typed by hand (no paste, no drop). Re-arming is CLI only.
 */

import React, { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { OctagonX } from "lucide-react";

import {
    AlertDialog,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogFooter,
    AlertDialogHeader,
    AlertDialogTitle,
    AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Input } from "@/components/ui/input";
import { postAgentHaltV2 } from "../../lib/api";
import { HALT_WORD, isHaltConfirmed } from "../../lib/agentMonitor";

export default function HaltDialog({ book, disabled, onHalted }) {
    const [open, setOpen] = useState(false);
    const [text, setText] = useState("");
    const [busy, setBusy] = useState(false);
    const [err, setErr] = useState(null);
    const alive = useRef(false);

    useEffect(() => {
        alive.current = true;
        return () => {
            alive.current = false;
        };
    }, []);

    const onOpenChange = (next) => {
        if (busy) return;
        setOpen(next);
        if (!next) {
            setText("");
            setErr(null);
        }
    };
    const confirmed = isHaltConfirmed(text);
    const submit = async (e) => {
        e.preventDefault();
        if (!confirmed || busy) return;
        setBusy(true);
        setErr(null);
        try {
            await postAgentHaltV2(book, text);
            if (!alive.current) return;
            toast.success(`Book ${book} in HALT`, {
                description: `Riarmo solo da CLI: python -m agent.daemon --v2 --rearm ${book}`,
            });
            setOpen(false);
            setText("");
            onHalted?.();
        } catch (error) {
            if (alive.current) setErr(error?.response?.data?.detail || error?.message || "Halt non riuscito");
        } finally {
            if (alive.current) setBusy(false);
        }
    };
    const block = (e) => e.preventDefault();

    return (
        <AlertDialog open={open} onOpenChange={onOpenChange}>
            <AlertDialogTrigger asChild>
                <button
                    type="button"
                    disabled={disabled}
                    aria-label={`Halt del book ${book}`}
                    data-testid={`agent-halt-open-${book}`}
                    className="inline-flex items-center gap-1 px-2 py-0.5 text-[9px] font-mono uppercase tracking-[0.2em] border border-[#FF4D5E]/50 text-[#FF4D5E] hover:bg-[#FF4D5E]/10 disabled:opacity-40 disabled:cursor-not-allowed"
                >
                    <OctagonX size={11} aria-hidden="true" /> Halt
                </button>
            </AlertDialogTrigger>
            <AlertDialogContent className="rounded-none sm:rounded-none border-[#2A3550] bg-[#0A0F1C] text-slate-100 font-mono">
                <form onSubmit={submit} className="grid gap-4">
                    <AlertDialogHeader>
                        <AlertDialogTitle className="text-base font-mono text-[#FF4D5E]">Halt del book {book}</AlertDialogTitle>
                        <AlertDialogDescription className="text-xs font-mono text-slate-400 leading-relaxed">
                            Dal prossimo ciclo il book simulato {book} non opera più. Il riarmo è possibile solo da
                            CLI. Per confermare digita {HALT_WORD}.
                        </AlertDialogDescription>
                    </AlertDialogHeader>
                    <Input
                        value={text}
                        onChange={(e) => setText(e.target.value)}
                        onPaste={block}
                        onDrop={block}
                        placeholder={HALT_WORD}
                        autoComplete="off"
                        spellCheck={false}
                        aria-label={`Digita ${HALT_WORD} per confermare l'halt del book ${book}`}
                        data-testid={`agent-halt-input-${book}`}
                        className="rounded-none border-[#2A3550] bg-[#070B14] font-mono tracking-[0.3em]"
                    />
                    {err ? <p className="text-[11px] text-[#FF4D5E]">&gt; {String(err)}</p> : null}
                    <AlertDialogFooter>
                        <AlertDialogCancel type="button" disabled={busy}
                            className="rounded-none border-[#2A3550] bg-transparent text-slate-300 font-mono text-xs">
                            Annulla
                        </AlertDialogCancel>
                        <button
                            type="submit"
                            disabled={!confirmed || busy}
                            data-testid={`agent-halt-confirm-${book}`}
                            className="px-4 py-2 text-xs font-mono uppercase tracking-[0.2em] border border-[#FF4D5E] bg-[#FF4D5E]/15 text-[#FF4D5E] disabled:opacity-40"
                        >
                            {busy ? "Invio…" : "Conferma halt"}
                        </button>
                    </AlertDialogFooter>
                </form>
            </AlertDialogContent>
        </AlertDialog>
    );
}
