"use client";

import { FileText, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useDesk } from "@/components/desk/desk-context";
import { actionClass } from "@/components/primitives";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { api } from "@/lib/api";
import { newKey } from "@/lib/idempotency";
import type { Input, ListAttach, ListItem } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Khối "Tệp" của hồ sơ (ADR 0249): danh sách server vẽ sẵn + gắn tệp (nút "Thêm tệp" hoặc thả tệp lên khối). Khi hiện, khối báo cho bàn làm việc
 *  biết hồ sơ nào đang mở — tài liệu thả vào chat trợ lý mặc định gắn vào đây (người xác nhận). Quyền, cỡ, loại tệp do server kiểm. */
export function RecordFilesBlock({ title, items, attach, onOpen, onChanged }: {
  title: string; items: ListItem[]; attach: ListAttach;
  onOpen: (q: string, input: Input, title?: string) => void; onChanged?: () => void;
}) {
  const desk = useDesk();
  const { setOpenRecord, recordFilesRev } = desk;
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState("");
  const [over, setOver] = useState(false);
  const kind = useRef("");   // loại chọn ở nút "Thêm tệp" (Hợp đồng, Biên bản…); thả tệp thẳng vào khối thì không ghi loại
  const seenRev = useRef(recordFilesRev);

  useEffect(() => {
    setOpenRecord({ subjectKind: attach.subject_kind, subjectId: attach.subject_id, title: attach.subject_title || "hồ sơ này", path: attach.path });
    return () => setOpenRecord(null, attach.subject_id);
  }, [setOpenRecord, attach.subject_kind, attach.subject_id, attach.subject_title, attach.path]);

  useEffect(() => {   // tệp vừa gắn từ chat trợ lý ⇒ thẻ đang mở tải lại
    if (recordFilesRev !== seenRev.current) {
      seenRev.current = recordFilesRev;
      onChanged?.();
    }
  }, [recordFilesRev, onChanged]);

  const kept = items.filter((i) => i.open);   // server gửi một dòng "chưa có tệp" cho app chưa vẽ được khối này — ở đây là ô thả tệp
  const pick = (l: string) => { kind.current = l; input.current?.click(); };
  const add = <><Plus className="size-3.5" aria-hidden />Thêm tệp</>;
  const upload = async (files: File[], label = "") => {
    if (!files.length || busy) return;
    let done = 0;
    for (const [i, f] of files.entries()) {
      setBusy(`Đang gắn ${i + 1}/${files.length}: ${f.name}…`);
      try {
        const r = await api.recordFileUpload(attach.path, f, { subject_kind: attach.subject_kind, subject_id: attach.subject_id, label }, newKey());
        if (r.status === "ok") done++;
        else desk.show(r.error || `Không gắn được ${f.name}`, true);
      } catch (e) {
        desk.show(e instanceof Error ? e.message : `Không gắn được ${f.name}`, true);
      }
    }
    setBusy("");
    if (done) {
      desk.show(`Đã gắn ${done} tệp vào “${attach.subject_title || "hồ sơ"}”`);
      onChanged?.();
    }
  };

  return (
    <section
      className={cn("flex flex-col gap-2 rounded-xl", over && "outline-2 outline-dashed outline-primary")}
      onDragOver={(e) => {
        if (!Array.from(e.dataTransfer.types).includes("Files")) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
        if (!over) setOver(true);
      }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); }}
      onDrop={(e) => {
        if (!Array.from(e.dataTransfer.types).includes("Files")) return;
        e.preventDefault();
        setOver(false);
        void upload(Array.from(e.dataTransfer.files));
      }}
    >
      <input ref={input} type="file" multiple hidden onChange={(e) => { void upload(Array.from(e.target.files ?? []), kind.current); e.target.value = ""; }} />
      <div className="flex min-h-8 items-center gap-2">
        <h3 className="t16 flex-1">{title}</h3>
        {attach.labels.length ? (
          <DropdownMenu>
            <DropdownMenuTrigger className={cn(actionClass("default"), "h-7 rounded-full px-3 text-[13px]")} disabled={!!busy} title={`Nhận ${attach.file_kinds}`}>{add}</DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-52">
              {[...attach.labels, ""].map((l) => <DropdownMenuItem key={l} className="t14 min-h-9 px-2.5" onClick={() => pick(l)}>{l || "Loại khác"}</DropdownMenuItem>)}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : <button type="button" className={cn(actionClass("default"), "h-7 rounded-full px-3 text-[13px]")} disabled={!!busy} onClick={() => pick("")} title={`Nhận ${attach.file_kinds}`}>{add}</button>}
      </div>
      {kept.length ? (
        <ul className="sheet">
          {kept.map((it, i) => (
            <li key={i} className="border-b border-hairline last:border-0">
              <button type="button" onClick={() => onOpen(it.open!.query, it.open!.input, it.open!.title ?? it.title)} className="flex w-full items-center gap-3 rounded-lg py-2 text-left outline-none hover:bg-accent/50 focus-visible:ring-2 focus-visible:ring-ring">
                <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary"><FileText className="size-4" aria-hidden /></span>
                <span className="min-w-0 flex-1">
                  <span className="t14 block truncate">{it.title}</span>
                  <span className="t12 line-clamp-2 text-muted-foreground">{[it.badge, it.subtitle].filter(Boolean).join(" · ")}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : <p className="t12 rounded-[var(--panel-r)] border border-dashed border-border px-4 py-6 text-center text-muted-foreground">Chưa có tệp. Ai xem được hồ sơ thì xem được tệp.</p>}
      {busy ? <p className="t12 text-muted-foreground">{busy}</p> : null}
    </section>
  );
}
