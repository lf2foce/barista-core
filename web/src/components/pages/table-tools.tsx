"use client";

import { FileSpreadsheet } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { PickerBlock } from "@/components/blocks/picker";
import { Callout, ListBlock } from "@/components/blocks/misc";
import { useChat } from "@/components/desk/chat-context";
import { useDesk } from "@/components/desk/desk-context";
import { actionClass } from "@/components/primitives";
import { api } from "@/lib/api";
import { saveBlob } from "@/lib/download";
import type { Input, TablePage } from "@/lib/types";

/** Khi đóng bảng con sau khi xử lý, cập nhật cả tổng và nút ký của trang cha. */
export function useReloadAfterChild(reload: () => void, id?: number) {
  const { pages, changes } = useDesk();
  const visible = pages.at(-1)?.id === id;
  const last = useRef(changes);
  const covered = useRef(false);
  useEffect(() => {
    if (visible) {
      if (covered.current && last.current !== changes) reload();
      last.current = changes;
    }
    covered.current = !visible;
  }, [visible, changes, reload]);
}

/** Bảng mở từ một thẻ vẫn dùng đúng truy vấn, bộ lọc và nút xử lý do máy chủ trả về. */
export function TableTools({ page, query, input, onChanged }: {
  page: TablePage;
  query: string;
  input: Input;
  onChanged: () => void;
}) {
  const desk = useDesk();
  const [busy, setBusy] = useState(false);
  if (!page.header?.some((b) => b.type === "callout" || b.type === "list")) return null;

  async function download() {
    setBusy(true);
    try {
      saveBlob(await api.xlsx(query, input), `${page.title || query}.xlsx`);
      desk.show("Đã xuất Excel");
    } catch (e) {
      desk.show(e instanceof Error ? e.message : "Xuất Excel lỗi", true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mb-3 flex flex-col gap-3">
      {!page.reference_only && <button type="button" disabled={busy} className={actionClass("default") + " self-start"} onClick={() => void download()}>
        <FileSpreadsheet className="size-4" aria-hidden />
        {busy ? "Đang xuất…" : "Tải Excel theo bộ lọc"}
      </button>}
      <TableHeader page={page} onChanged={onChanged} />
    </div>
  );
}

export function TableHeader({ page, onChanged }: { page: TablePage; onChanged: () => void }) {
  const desk = useDesk();
  const chat = useChat();
  return page.header?.map((b, i) => {
    if (b.type === "picker") return <PickerBlock key={i} block={b} onChanged={onChanged} />;
    if (b.type === "callout") return <Callout key={i} {...b} onAction={(a) => desk.openForm(a, { onDone: onChanged })} />;
    if (b.type !== "list" || b.attach) return null;
    return (
      <section key={i}>
        {b.title && <h3 className="t14 mb-2 font-medium">{b.title}</h3>}
        <div className="max-h-[35vh] overflow-auto">
          <ListBlock items={b.items} onOpen={desk.openPage} onAsk={(q) => { desk.select({ kind: "assistant" }); chat.send(q); }} />
        </div>
      </section>
    );
  });
}
