"use client";

import { useState } from "react";
import { FilePlus, FileText, Search } from "lucide-react";
import { AskBox } from "@/components/blocks/studio-ask";
import { Failed, type KbRef } from "@/components/blocks/composer";
import { UploadButton } from "@/components/blocks/word-new";
import { PANE_HEADER } from "@/components/desk/column";
import { ScreensMenu } from "@/components/desk/screens-menu";
import { fold } from "@/lib/form-ui";
import { datetime } from "@/lib/format";
import type { StudioData } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { WordData } from "@/lib/word";

type DocRef = WordData["documents"][number];
const RING = "outline-none focus-visible:ring-2 focus-visible:ring-ring";
const FIRST = ["cong_van", "to_trinh", "quyet_dinh", "hop_dong", "de_nghi", "bien_ban"];   // mẫu công ty hay dùng nhất đứng trước; còn lại sau nút "Tất cả mẫu"
const ALL_FROM = 6;

/** TRANG ĐẦU màn Văn bản: nói cần gì · chọn mẫu đúng thể thức · mở lại văn bản của mình. */
export function StudioHome({ block, docs, busy, error, lead, uploading, uploadUrl, sources, setSources, onAsk, onForm, onOpen, onBlank, onUpload }: {
  block: StudioData; docs: DocRef[]; busy: boolean; error: string; lead: React.ReactNode; uploading: boolean; uploadUrl: string;
  sources: KbRef[]; setSources: (s: KbRef[]) => void;
  onAsk: (text: string) => void; onForm: (form: { key: string; label: string }) => void; onOpen: (d: DocRef) => void; onBlank: () => void; onUpload: (f: File) => void;
}) {
  const [all, setAll] = useState(false);
  const [q, setQ] = useState("");
  const forms = block.forms.filter((f) => f.key !== "trang");
  const ranked = [...FIRST.flatMap((k) => forms.filter((f) => f.key === k)), ...forms.filter((f) => !FIRST.includes(f.key))];
  const shown = all ? ranked : ranked.slice(0, ALL_FROM);
  const found = q.trim() ? docs.filter((d) => fold(d.title).includes(fold(q.trim()))) : docs;
  const top = "t14m inline-flex h-9 items-center gap-2 rounded-xl px-3 disabled:opacity-50";
  return (
    <div className="paper-app @container flex min-h-0 flex-1 flex-col overflow-y-auto">
      <header className={cn(PANE_HEADER, "pr-3 pl-4")}>
        {lead}
        <div className="min-w-0 flex-1"><ScreensMenu title="Văn bản" /></div>
        {uploadUrl ? <UploadButton busy={uploading} onFile={onUpload} className={cn(top, RING, "bg-surface hover:bg-surface/70 [&>svg]:shrink-0 @max-xl:w-9 @max-xl:justify-start @max-xl:overflow-hidden @max-xl:px-2.5 @max-xl:whitespace-nowrap")} /> : null}
        <button type="button" disabled={uploading || busy} onClick={onBlank} className={cn(top, RING, "bg-primary text-primary-foreground hover:bg-primary/90")}>
          <FilePlus className="size-4" aria-hidden />Trang trắng
        </button>
      </header>

      <div className="mx-auto w-full max-w-[47.5rem] px-4 pt-[clamp(0.5rem,4vh,2.25rem)]">
        <h2 className="mb-5 text-center text-[28px] leading-9 font-bold tracking-tight @max-xl:text-[24px]">Hôm nay soạn gì?</h2>
        <AskBox big placeholder="Ví dụ: đề nghị tạm ứng 5 triệu đi công tác Đà Nẵng 3 ngày" label="Cần soạn gì" busy={busy} kb={block.doc.kb_documents} sources={sources} setSources={setSources} onSend={onAsk} />
        {error ? <div className="mt-3"><Failed text={error} /></div> : null}
      </div>

      {shown.length ? (
        <section className="mx-auto w-full max-w-[72rem] px-4 pt-8" aria-label="Mẫu đúng thể thức">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-[15px] font-semibold">Mẫu đúng thể thức</h3>
            {ranked.length > ALL_FROM ? (
              <button type="button" onClick={() => setAll(!all)} aria-expanded={all} className={cn("t14 rounded-md px-1.5 text-muted-foreground hover:text-foreground", RING)}>{all ? "Thu gọn" : "Tất cả mẫu"}</button>
            ) : null}
          </div>
          <div className="grid grid-cols-6 gap-5 @max-4xl:grid-cols-4 @max-4xl:gap-4 @max-xl:grid-cols-3 @max-xl:gap-3">
            {shown.map((f) => (
              <button key={f.key} type="button" disabled={busy} onClick={() => onForm(f)} title={f.label} className={cn("group rounded-lg text-left disabled:opacity-60", RING)}>
                <Thumb form={f} />
                <span className="t14m mt-2.5 block truncate">{shortLabel(f.label)}</span>
              </button>
            ))}
          </div>
        </section>
      ) : null}

      <section className="mx-3 mt-9 flex-1 rounded-t-[18px] bg-surface px-4 pt-5 pb-8 @max-sm:mx-0" aria-label="Văn bản của tôi">
        <div className="mx-auto max-w-[70rem]">
          <div className="flex h-8 items-center justify-between gap-4">
            <h3 className="shrink-0 text-[15px] font-semibold">Văn bản của tôi</h3>
            {docs.length > 5 ? (
              <label className="-mr-2 flex h-8 w-40 items-center gap-2 rounded-lg px-2 text-muted-foreground focus-within:bg-surface2">
                <Search className="size-4 shrink-0" aria-hidden />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Tìm văn bản" aria-label="Tìm văn bản" className="t14 min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
              </label>
            ) : null}
          </div>
          <ul className="mt-2">
            {found.map((d) => (
              <li key={d.id} className="border-b border-hairline">
                <button type="button" onClick={() => onOpen(d)} className={cn("flex h-12 w-full items-center gap-3.5 rounded-lg px-1 text-left hover:bg-surface2", RING)}>
                  <FileText className="size-[18px] shrink-0 text-[#3a6cf0]" aria-hidden />
                  <span className="t14m min-w-0 flex-1 truncate">{d.title}</span>
                  <span className="t14 shrink-0 text-muted-foreground">{datetime(d.updatedAt).slice(0, 10)}</span>
                </button>
              </li>
            ))}
            {found.length ? null : <li className="t14 py-6 text-muted-foreground">{q ? "Không có văn bản nào khớp." : "Chưa có văn bản nào."}</li>}
          </ul>
        </div>
      </section>
    </div>
  );
}

/** "Giấy đề nghị (tạm ứng, thanh toán…)" ⇒ "Giấy đề nghị" — phần trong ngoặc nằm ở chú thích khi rê chuột. */
export const shortLabel = (label: string) => label.replace(/\s*\(.*$/, "").replace(/,.*$/, "");

// Tờ giấy thu nhỏ của từng mẫu: bố cục thật (quốc hiệu hai cột hoặc giữa trang, tên loại, số cột ký), phần chữ là vạch xám.
const SIGNS: Record<string, number> = { hop_dong: 2, uy_quyen: 2, bien_ban: 2, de_nghi: 3 };
const PLAIN = new Set(["hop_dong", "uy_quyen", "don", "giay", "thu"]);
const LINES = [84, 92, 62, 84, 92, 62, 84, 92, 58];

function Bar({ w, ink = false, className }: { w: number; ink?: boolean; className?: string }) {
  return <span className={cn("block h-[2px] rounded-full", ink ? "bg-[#77769a]" : "bg-[#cfceda]", className)} style={{ width: `${w}%` }} />;
}

function Thumb({ form }: { form: { key: string; label: string } }) {
  const name = form.key === "cong_van" ? "V/v …" : shortLabel(form.label).toUpperCase();
  return (
    <span aria-hidden className="flex h-44 flex-col gap-[5px] overflow-hidden rounded-md bg-white px-3.5 pt-3.5 pb-4 shadow-[0_1px_2px_rgb(23_22_58/0.12),0_8px_22px_rgb(50_70_160/0.14)] transition-transform group-hover:-translate-y-0.5 @max-xl:h-36">
      {PLAIN.has(form.key)
        ? <span className="flex flex-col items-center gap-[3px]"><Bar w={62} ink /><Bar w={40} ink /></span>
        : <span className="flex justify-between"><span className="flex w-[36%] flex-col items-center gap-[3px]"><Bar w={90} ink /><Bar w={50} /></span><span className="flex w-[52%] flex-col items-center gap-[3px]"><Bar w={100} ink /><Bar w={66} ink /></span></span>}
      <span className="my-1 truncate text-center font-serif text-[9.5px] leading-3 font-bold text-[#111]" style={{ fontFamily: '"Times New Roman", serif' }}>{name}</span>
      {LINES.map((w, i) => <Bar key={i} w={w} className={i % 3 === 0 ? "ml-[8%]" : ""} />)}
      <span className="mt-auto flex justify-around">{Array.from({ length: SIGNS[form.key] ?? 1 }, (_, i) => <Bar key={i} w={24} ink />)}</span>
    </span>
  );
}
