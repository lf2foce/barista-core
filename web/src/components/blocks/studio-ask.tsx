"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { KbMultiPicker, type KbRef } from "@/components/blocks/composer";
import { DictateMic } from "@/components/desk/dictate-mic";
import { SendStopButton } from "@/components/desk/send-button";
import { cn } from "@/lib/utils";

/** Ô nhờ trợ lý của màn Văn bản: chữ ở trên, hàng nút ở dưới. `big`: ở trang đầu. Tài liệu tham chiếu giữ qua các lượt nhắn. */
export function AskBox({ big = false, placeholder, label, busy, kb, sources, setSources, onSend }: {
  big?: boolean; placeholder: string; label: string; busy: boolean; kb?: string; sources: KbRef[]; setSources: (s: KbRef[]) => void; onSend: (text: string) => void;
}) {
  const [draft, setDraft] = useState("");
  const ta = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ta.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [draft]);
  const has = draft.trim().length > 0;
  const submit = () => {
    if (!has || busy) return;
    onSend(draft);
    if (!big) setDraft("");   // trang đầu: giữ chữ tới khi văn bản mở ra — tạo hỏng thì không phải gõ lại
  };
  return (
    <div className={cn("flex flex-col transition-shadow focus-within:ring-2 focus-within:ring-ring/40",
                       big ? "gap-3 rounded-[18px] bg-surface p-3 pt-4 shadow-[0_1px_2px_rgb(23_22_58/0.08),0_14px_40px_rgb(50_70_160/0.16)]" : "gap-1.5 rounded-[18px] bg-surface2 p-2 pt-2.5")}>
      <textarea ref={ta} value={draft} rows={1} autoFocus onChange={(e) => setDraft(e.target.value)} placeholder={placeholder} aria-label={label}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); } }}
                className={cn("block w-full resize-none bg-transparent px-2 outline-none placeholder:text-muted-foreground", big ? "min-h-7 text-[17px] leading-7" : "min-h-6 text-[15px] leading-6")} />
      <div className="flex items-center gap-1">
        {kb ? <KbMultiPicker query={kb} picked={sources} max={3} onChange={setSources} /> : null}
        <span className="flex-1" />
        <DictateMic onText={(text) => { setDraft((d) => (d.trim() ? `${d.trimEnd()} ${text}` : text)); ta.current?.focus(); }} />
        <SendStopButton canSend={has} running={busy} canStop={false} stopping={false} onSend={submit} onStop={() => undefined} />
      </div>
    </div>
  );
}
