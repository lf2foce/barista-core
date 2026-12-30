"use client";

import { useState } from "react";
import { Sparkles, X } from "lucide-react";
import type { ComposerData, ComposerItem } from "@/lib/types";

// Only the server-owned print template has block markers. No scripts run in the frame.
export function PublicationSheet({doc, locked, onChoose, onEdit, onRemove, onCover}: {
  doc: ComposerData; locked: boolean;
  onChoose: (b: ComposerItem) => void;
  onEdit: (id: string, value: string) => void;
  onRemove: (id: string) => void;
  onCover: (id: string) => void;
}) {
  const [block, setBlock] = useState<ComposerItem | "title" | null>(null);
  const [value, setValue] = useState("");
  const editable = block === "title" || block?.type === "heading" || block?.type === "paragraph";
  function connect(frame: HTMLIFrameElement) {
    const page = frame.contentDocument;
    if (!page) return;
    const select = (event: Event) => {
      const id = (event.target as HTMLElement)?.closest?.("[data-b]")?.getAttribute("data-b");
      if (id === "title") {
        setBlock("title");
        setValue(doc.title);
        return;
      }
      const b = doc.blocks.find(row => row.id === id);
      setBlock(b ?? null);
      setValue(b?.text || "");
    };
    page.addEventListener("click", select);
    page.addEventListener("keydown", e => {
      if (e.key === "Escape") setBlock(null);
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        select(e);
      }
    });
  }
  return <div className="pub-artwork">
    {block && !locked && <div className="pub-edit" onKeyDown={e => { if (e.key === "Escape") setBlock(null); }}>
      <div className="rounded-xl border border-hairline bg-surface p-3 text-foreground shadow-lg">
        {editable && <textarea rows={3} aria-label="Sửa nội dung" autoFocus className="w-full resize-y p-1 text-sm" value={value} onChange={e => setValue(e.target.value)} />}
        <div className="flex flex-wrap items-center gap-3 text-sm">
          {editable && <>
            <button type="button" className="pub-action rounded-lg px-3 py-2 text-white" disabled={!value.trim() || value.trim() === (block === "title" ? doc.title : block.text)}
              onClick={() => { onEdit(block === "title" ? block : block.id, value.trim()); setBlock(null); }}>Lưu</button>
            {block !== "title" && <button type="button" className="inline-flex items-center gap-1" onClick={() => { onChoose(block); setBlock(null); }}><Sparkles size={14}/> Sửa qua chat</button>}
          </>}
          {block !== "title" && block.type === "image" && block.slot !== "cover" && <button type="button" onClick={() => { onCover(block.id); setBlock(null); }}>Đặt làm bìa</button>}
          {block !== "title" && <button type="button" className="text-red-500" onClick={() => { onRemove(block.id); setBlock(null); }}>Xoá</button>}
          <button type="button" className="ml-auto p-2" aria-label="Đóng chỉnh sửa" onClick={() => setBlock(null)}><X size={16}/></button>
        </div>
      </div>
    </div>}
    <iframe title="Xem trước ấn phẩm" srcDoc={doc.layout.html} sandbox="allow-same-origin" referrerPolicy="no-referrer"
      onLoad={e => connect(e.currentTarget)} className="block w-full rounded-sm border-0 bg-white shadow-md" style={{aspectRatio:"210/297"}} />
  </div>;
}
