"use client";

import { useCallback, useState } from "react";
import { FilePlus, FileText } from "lucide-react";
import { StudioBlock } from "@/components/blocks/studio";
import { loadWord, WordEditor } from "@/components/blocks/word-editor";
import { UploadButton, useNewDocument } from "@/components/blocks/word-new";
import { useDesk } from "@/components/desk/desk-context";
import { actionClass } from "@/components/primitives";
import { api } from "@/lib/api";
import { datetime } from "@/lib/format";
import { newKey } from "@/lib/idempotency";
import type { WordData } from "@/lib/word";

/**
 * Văn bản Word sửa trong app (0227). Hai chế độ theo khối server gửi: THƯ VIỆN (chưa chọn văn bản: tải lên + danh sách) và VĂN BẢN (màn Soạn thảo với văn
 * bản đó). Máy chủ cũ không gửi mô tả màn Soạn thảo ⇒ chỉ trang giấy, không có trợ lý.
 */
export function WordDocBlock({ block }: { block: WordData }) {
  const desk = useDesk();
  if (!block.documentId) return <Library initial={block} />;
  if (block.studio) return <StudioBlock block={block.studio} initial={block} />;
  return <div className="flex min-h-0 flex-1 flex-col"><WordEditor initial={block} notify={desk.show} /></div>;
}

function Library({ initial }: { initial: WordData }) {
  const desk = useDesk();
  const [data, setData] = useState(initial);
  const reload = useCallback(async () => {
    const next = await loadWord(data.ops.home, {}).catch(() => null);
    if (next) setData(next);
  }, [data.ops.home]);
  // văn bản mở thành một thẻ của khung làm việc (trọn khung, đổi qua lại được), không phải hộp thoại đè lên màn
  const open = (id: string, title: string) => void desk.openTarget(data.ops.view, { document_id: id }, title);
  const add = useNewDocument((id, title) => { open(id, title); void reload(); });

  async function archive(id: string) {
    const r = await api.command(data.ops.archive, { document_id: id }, newKey());
    if (r.status !== "ok") desk.show(r.error || "Không cất được", true);
    await reload();
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        {data.ops.create ? (
          <button type="button" className={actionClass("primary")} disabled={add.busy} onClick={() => void add.blank(data.ops.create)} title="Trang trắng khổ A4 — tự viết hoặc nhờ trợ lý viết">
            <FilePlus className="size-4" aria-hidden />Văn bản mới
          </button>
        ) : null}
        <UploadButton busy={add.busy} onFile={(f) => void add.upload(data.uploadUrl, f)} />
      </div>
      {data.documents.length ? (
        <ul className="divide-y divide-hairline overflow-hidden rounded-2xl border border-border bg-surface">
          {data.documents.map((d) => (
            <li key={d.id} className="flex items-center gap-1 pr-2 hover:bg-foreground/3">
              <button type="button" className="flex min-w-0 flex-1 items-center gap-3 px-3.5 py-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring" onClick={() => open(d.id, d.title)}>
                <FileText className="size-5 shrink-0 text-primary" aria-hidden />
                <span className="min-w-0 flex-1">
                  <span className="t14m block truncate">{d.title}</span>
                  <span className="t12 text-muted-foreground">Sửa {datetime(d.updatedAt)}</span>
                </span>
              </button>
              <ArchiveButton onConfirm={() => archive(d.id)} />
            </li>
          ))}
        </ul>
      ) : <p className="t14 text-muted-foreground">Chưa có văn bản nào.</p>}
      {data.notes.map((n, i) => <p key={i} className="t12 text-muted-foreground">{n}</p>)}
    </div>
  );
}

function ArchiveButton({ onConfirm }: { onConfirm: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const btn = "t12m rounded-md px-2 py-1 outline-none focus-visible:ring-2 focus-visible:ring-ring";
  if (!asking) return <button type="button" className={`${btn} text-muted-foreground hover:bg-foreground/6 hover:text-foreground`} onClick={() => setAsking(true)}>Thùng rác</button>;
  return (
    <span className="flex items-center">
      <button type="button" className={`${btn} text-bad hover:bg-bad/10`} onClick={() => void onConfirm()} title="Các lượt chia sẻ cũ sẽ bị thu hồi. Khôi phục trong 30 ngày.">Đưa vào thùng rác</button>
      <button type="button" className={`${btn} text-muted-foreground hover:bg-foreground/6`} onClick={() => setAsking(false)}>Thôi</button>
    </span>
  );
}
