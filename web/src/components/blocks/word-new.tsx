"use client";

import { useRef, useState } from "react";
import { Upload } from "lucide-react";
import { useDesk } from "@/components/desk/desk-context";
import { actionClass } from "@/components/primitives";
import { api } from "@/lib/api";
import { newKey } from "@/lib/idempotency";

/** Thao tác tạo / tải lên, dùng chung cho thư viện và màn Soạn thảo. Xong ⇒ `onOpen` với văn bản mới. */
export function useNewDocument(onOpen: (id: string, title: string) => void) {
  const desk = useDesk();
  const [busy, setBusy] = useState(false);
  async function run(job: () => ReturnType<typeof api.command>, fail: string) {
    setBusy(true);
    try {
      const r = await job();
      const out = (r.output ?? {}) as { document_id?: unknown; title?: unknown };
      if (r.status === "ok" && typeof out.document_id === "string") onOpen(out.document_id, typeof out.title === "string" ? out.title : "Văn bản mới");
      else desk.show(r.error || fail, true);
    } catch (e) {
      desk.show(e instanceof Error ? e.message : fail, true);
    } finally {
      setBusy(false);
    }
  }
  return {
    busy,
    blank: (op: string) => run(() => api.command(op, {}, newKey()), "Không tạo được văn bản"),
    upload: (url: string, file: File) => run(() => api.wordUpload(url, file), "Không tải được file"),
  };
}

/** Nút tải file .docx lên. */
export function UploadButton({ busy, onFile, className }: { busy: boolean; onFile: (f: File) => void; className?: string }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <button type="button" className={className ?? actionClass("default")} disabled={busy} onClick={() => input.current?.click()} title="Chỉ nhận .docx, tối đa 20 MB">
        <Upload className="size-4" aria-hidden />{busy ? "Đang xử lý…" : "Tải file Word lên"}
      </button>
      <input ref={input} type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" className="hidden"
             onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onFile(f); }} />
    </>
  );
}
