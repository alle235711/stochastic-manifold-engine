/** ExplainerDrawer — "Come funziona l'Elfo" (content/agentExplainer.js). */

import React from "react";
import { X } from "lucide-react";

import {
    Drawer, DrawerClose, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle,
} from "@/components/ui/drawer";
import { EXPLAINER_SECTIONS, EXPLAINER_TITLE } from "../../content/agentExplainer";

export default function ExplainerDrawer({ open, onOpenChange }) {
    return (
        <Drawer open={open} onOpenChange={onOpenChange} direction="right">
            <DrawerContent
                data-testid="explainer-drawer"
                className="left-auto right-0 top-0 bottom-0 mt-0 h-full w-full max-w-[560px] rounded-none border-l border-[#2A3550] bg-[#0A0F1C] text-slate-100 overflow-y-auto"
            >
                <DrawerHeader className="flex items-start justify-between">
                    <div>
                        <DrawerTitle className="font-mono text-lg text-[#00E5C0]">{EXPLAINER_TITLE}</DrawerTitle>
                        <DrawerDescription className="font-mono text-[10px] text-slate-500">
                            Guida alla lettura del monitor dei portafogli simulati
                        </DrawerDescription>
                    </div>
                    <DrawerClose asChild>
                        <button type="button" aria-label="Chiudi la guida"
                            className="p-1 border border-[#2A3550] text-slate-400 hover:text-[#00E5C0]">
                            <X size={14} aria-hidden="true" />
                        </button>
                    </DrawerClose>
                </DrawerHeader>
                <div className="px-4 pb-8 space-y-5">
                    {EXPLAINER_SECTIONS.map((s) => (
                        <section key={s.id} aria-labelledby={`explainer-${s.id}`} data-testid={`explainer-${s.id}`}>
                            <h3 id={`explainer-${s.id}`} className="font-mono text-[12px] text-slate-100 mb-1">{s.title}</h3>
                            {s.body.map((p, i) => (
                                <p key={i} className="text-[12px] leading-relaxed text-slate-300 mb-1.5">{p}</p>
                            ))}
                        </section>
                    ))}
                </div>
            </DrawerContent>
        </Drawer>
    );
}
