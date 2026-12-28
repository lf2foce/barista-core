"use client";

import { useCallback, useEffect, useState } from "react";
import { LibraryBig } from "lucide-react";
import { ErrorLine, Spinner, actionClass } from "@/components/primitives";
import { DatePicker } from "@/components/forms/date-picker";
import { useDesk } from "@/components/desk/desk-context";
import { api } from "@/lib/api";
import { newKey } from "@/lib/idempotency";
import { longDate } from "@/lib/kb-intake";
import { shelfReaders, type Publication } from "@/lib/sharing";
import { cn } from "@/lib/utils";

const PICK = "t14 h-10 w-full rounded-lg border border-input bg-field px-3 outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40";

/**
 * ĐƯA VÀO KHO CÔNG TY (ADR 0299), một phần của hộp Chia sẻ: bản nháp của mình thành bản chính thức trên một kệ, ai đọc được kệ thì tìm thấy và trợ lý trả lời
 * theo nó. Kho giữ bản cố định: bản nháp sửa tiếp thì Kho không đổi tới khi bấm "Cập nhật bản trong Kho".
 */
export function ShelfSection({ kind, id, start, onChanged, onOpen }: { kind: string; id: string; /** Mở sẵn phần chọn kệ. */ start?: boolean; onChanged: () => void; /** Trước khi mở bản trong Kho: đóng hộp. */ onOpen: () => void }) {
  const desk = useDesk();
  const [got, setGot] = useState<Publication | null>(null);
  const [failed, setFailed] = useState("");
  const [open, setOpen] = useState(!!start);
  const [shelf, setShelf] = useState("");
  const [type, setType] = useState("policy");
  const [from, setFrom] = useState<string | undefined>();
  const [until, setUntil] = useState<string | undefined>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.queryRaw<Publication>("kb.publication", { kind, id }).then((p) => {
    setGot(p);
    if (p.shelves.length === 1) setShelf(p.shelves[0].value);      // một kệ thì không bắt chọn
  }), [kind, id]);
  useEffect(() => { load().catch((e: unknown) => setFailed(e instanceof Error ? e.message : "Không mở được Kho công ty")); }, [load]);

  if (failed) return start ? <ErrorLine>{failed}</ErrorLine> : null;
  if (!got || (!got.now && !got.may && !start)) return null;       // không được thêm vào Kho và tài liệu cũng chưa ở đó: không bày phần này
  const { now } = got, picked = got.shelves.find((s) => s.value === shelf);

  async function publish() {
    setBusy(true);
    setError("");
    try {
      const r = await api.command("kb.publish_document", { kind, id, shelf: now ? "" : shelf, doc_kind: type, ...(from ? { effective_from: from } : {}), ...(until ? { effective_to: until } : {}) }, newKey());
      if (r.status !== "ok") throw new Error(r.error || "Chưa đưa vào Kho được");
      const o = r.output as { summary?: string; warning?: string };
      desk.show([o.summary, o.warning].filter(Boolean).join(". ") || "Đã đưa vào Kho công ty");
      setOpen(false);
      setFrom(undefined);
      setUntil(undefined);
      onChanged();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Chưa đưa vào Kho được");
    } finally {
      setBusy(false);
    }
  }

  const dates = (
    <div className="grid grid-cols-2 gap-2">
      <label className="flex flex-col gap-1"><span className="t12 text-muted-foreground">Áp dụng từ</span><DatePicker label="Áp dụng từ" placeholder="Hôm nay" className="w-full" value={from ?? ""} onChange={setFrom} /></label>
      <label className="flex flex-col gap-1"><span className="t12 text-muted-foreground">Hết hiệu lực</span><DatePicker label="Hết hiệu lực" placeholder="Khi có bản thay" className="w-full" value={until ?? ""} onChange={setUntil} /></label>
    </div>
  );
  const go = (label: string, ready: boolean) => (
    <button type="button" disabled={busy || !ready} onClick={() => void publish()} className={cn(actionClass("primary"), "h-11 w-full rounded-xl")}>{busy ? <><Spinner />Đang đưa vào Kho…</> : label}</button>
  );
  return (
    <section aria-label="Kho công ty" className={cn("flex flex-col gap-3", !start && "rounded-xl bg-foreground/[0.04] p-3")}>
      <div className="flex items-start gap-3">
        <LibraryBig className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-hidden />
        <div className="min-w-0 flex-1">
          <h3 className="t14m">{now ? `Trong Kho công ty, kệ ${now.shelf_name}` : start ? "Ai sẽ đọc tài liệu này?" : "Kho công ty"}</h3>
          <p className="t12 text-muted-foreground">
            {now ? <>{now.state === "active" ? `Đang dùng${now.since ? ` từ ${longDate(now.since)}` : ""}` : now.state === "upcoming" && now.since ? `Áp dụng từ ${longDate(now.since)}` : now.state_label}. {shelfReaders(now)}.
              {now.changed ? <span className="text-foreground"> Bạn đã sửa thêm sau bản này, Kho vẫn giữ bản cũ.</span> : null}</>
              : !got.may ? `${got.why_not}.` : !got.shelves.length ? "Công ty chưa có kệ nào. Quản trị tạo kệ và chọn ai đọc được ở Cài đặt, mục Kệ & ai được đọc." : "Tài liệu đã xong thì đưa vào kệ: cả nhóm tìm thấy và trợ lý trả lời theo nó."}
          </p>
        </div>
        {now ? <button type="button" className={actionClass("default")} onClick={() => { onOpen(); desk.openPage("kb.document", { document_id: now.document_id }, now.title); }}>Mở</button>
          : got.may && got.shelves.length && !open ? <button type="button" className={actionClass("default")} onClick={() => setOpen(true)}>Đưa vào Kho</button> : null}
      </div>
      {now ? (now.changed && got.may ? (open
        ? <>{dates}{error ? <ErrorLine>{error}</ErrorLine> : null}{go("Cập nhật bản trong Kho", true)}</>
        : <button type="button" className={cn(actionClass("default"), "self-start")} onClick={() => setOpen(true)}>Cập nhật bản trong Kho</button>) : null)
        : open && got.may && got.shelves.length ? (
          <>
            <div className="grid grid-cols-2 gap-2">
              <label className="flex min-w-0 flex-col gap-1"><span className="t12 text-muted-foreground">Kệ</span>
                <select value={shelf} onChange={(e) => setShelf(e.target.value)} className={PICK}>
                  {picked ? null : <option value="">Chọn kệ</option>}
                  {got.shelves.map((s) => <option key={s.value} value={s.value}>{s.label}{s.everyone ? "" : " (hạn chế)"}</option>)}
                </select></label>
              <label className="flex min-w-0 flex-col gap-1"><span className="t12 text-muted-foreground">Loại</span>
                <select value={type} onChange={(e) => setType(e.target.value)} className={PICK}>{got.kinds.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}</select></label>
            </div>
            {picked ? <p className="t14">{shelfReaders(picked)}.</p> : null}
            {dates}
            {error ? <ErrorLine>{error}</ErrorLine> : null}
            {go(picked ? `Đưa vào kệ ${picked.label}` : "Chọn kệ trước", !!picked)}
          </>
        ) : null}
    </section>
  );
}
