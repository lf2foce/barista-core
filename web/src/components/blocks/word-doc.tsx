"use client";

import { createContext, memo, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  AlignCenter, AlignJustify, AlignLeft, AlignRight, Baseline, Bold, BookOpen, Check, Download, FileDiff, FileText, FilePlus, History, IndentDecrease, IndentIncrease, Italic, Maximize2, Minimize2,
  ListChecks, Printer, Redo2, RefreshCw, Save, Send, Underline, Undo2, Upload, X,
} from "lucide-react";
import { StudioBlock } from "@/components/blocks/studio";
import { api } from "@/lib/api";
import { saveBlob } from "@/lib/download";
import { datetime } from "@/lib/format";
import { newKey } from "@/lib/idempotency";
import {
  buildOps, indexParas, type EditedPara, type WordAlign, type EditedRun, type Segment, type WordBlock, type WordCell, type WordData, type WordFormat, type WordPara,
  type WordComment, type WordOps, type WordRevision, type WordRun, type WordTable, changeGroups, DELETED, INSERTED,
} from "@/lib/word";
import { actionClass } from "@/components/primitives";
import { cn } from "@/lib/utils";
import { useDesk } from "@/components/desk/desk-context";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

/**
 * Văn bản Word sửa trong app (0227). Hai chế độ theo khối server gửi: THƯ VIỆN (chưa chọn văn bản: tải lên + danh sách) và TRÌNH SỬA (trang giấy).
 * Trình sửa chỉ VẼ mô hình server dựng từ file gốc và THU LẠI chữ người gõ; lưu = gửi danh sách thay đổi, máy chủ áp vào file gốc rồi trả mô hình mới.
 * Trang giấy luôn nền trắng chữ đen (như Word), không theo giao diện sáng / tối.
 */
export function WordDocBlock({ block }: { block: WordData }) {
  return block.documentId ? <DeskEditor initial={block} /> : <Library initial={block} />;
}

/** Một giao diện soạn: văn bản mở trong bàn làm việc là MÀN SOẠN THẢO với văn bản đó (agent bên trái, văn bản bên phải — máy chủ gửi mô tả ``studio``).
 *  Máy chủ cũ không gửi ⇒ chỉ trang giấy (không có trợ lý). */
function DeskEditor({ initial }: { initial: WordData }) {
  const desk = useDesk();
  if (initial.studio) return <StudioBlock block={initial.studio} initial={initial} />;
  return <div className="flex min-h-[min(75vh,680px)] flex-col overflow-hidden rounded-xl border border-hairline"><WordEditor initial={initial} notify={desk.show} /></div>;
}

/** Chạy một truy vấn và lấy khối `word` của trang trả về (không có ⇒ null). */
export async function loadWord(query: string, input: Record<string, string>): Promise<WordData | null> {
  const page = await api.query(query, input);
  const b = page.kind === "card" ? page.blocks.find((x) => x.type === "word") : undefined;
  return b?.type === "word" ? b : null;
}

// ── Thư viện ──

function Library({ initial }: { initial: WordData }) {
  const desk = useDesk();
  const [data, setData] = useState(initial);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const reload = useCallback(async () => {
    const next = await loadWord(data.ops.home, {});
    if (next) setData(next);
  }, [data.ops.home]);

  async function upload(file: File) {
    setBusy(true);
    try {
      const r = await api.wordUpload(data.uploadUrl, file);
      const out = (r.output ?? {}) as { document_id?: unknown; title?: unknown };
      if (r.status !== "ok" || typeof out.document_id !== "string") {
        desk.show(r.error || "Không tải được file", true);
        return;
      }
      await reload();
      desk.openPage(data.ops.view, { document_id: out.document_id }, typeof out.title === "string" ? out.title : "Văn bản");
    } catch (e) {
      desk.show(e instanceof Error ? e.message : "Không tải được file", true);
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  async function createBlank() {
    setBusy(true);
    try {
      const r = await api.command(data.ops.create, {}, newKey());
      const out = (r.output ?? {}) as { document_id?: unknown; title?: unknown };
      if (r.status !== "ok" || typeof out.document_id !== "string") {
        desk.show(r.error || "Không tạo được văn bản", true);
        return;
      }
      await reload();
      desk.openPage(data.ops.view, { document_id: out.document_id }, typeof out.title === "string" ? out.title : "Văn bản mới");
    } catch (e) {
      desk.show(e instanceof Error ? e.message : "Không tạo được văn bản", true);
    } finally {
      setBusy(false);
    }
  }

  async function archive(id: string) {
    const r = await api.command(data.ops.archive, { document_id: id }, newKey());
    if (r.status !== "ok") desk.show(r.error || "Không cất được", true);
    await reload();
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        {data.ops.create && (
          <button type="button" className={actionClass("primary")} disabled={busy} onClick={() => void createBlank()} title="Trang trắng khổ A4 — tự viết hoặc nhờ trợ lý AI viết">
            <FilePlus className="size-4" />
            Văn bản mới
          </button>
        )}
        <button type="button" className={actionClass("default")} disabled={busy} onClick={() => input.current?.click()}>
          <Upload className="size-4" />
          {busy ? "Đang xử lý…" : "Tải file Word lên"}
        </button>
        <input ref={input} type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" className="hidden"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
        <span className="t12 text-muted-foreground">Chỉ nhận .docx, tối đa 20 MB</span>
      </div>
      {data.documents.length === 0 ? (
        <p className="t14 text-muted-foreground">Chưa có văn bản nào.</p>
      ) : (
        <ul className="divide-y divide-hairline rounded-xl border border-border bg-surface">
          {data.documents.map((d) => (
            <li key={d.id} className="flex items-center gap-3 px-3 py-2.5">
              <FileText className="size-4 shrink-0 text-muted-foreground" />
              <button type="button" className="min-w-0 flex-1 text-left outline-none" onClick={() => desk.openPage(data.ops.view, { document_id: d.id }, d.title)}>
                <span className="t14m block truncate">{d.title}</span>
                <span className="t12 text-muted-foreground">Phiên bản {d.version} · {datetime(d.updatedAt)}</span>
              </button>
              <ArchiveButton onConfirm={() => archive(d.id)} />
            </li>
          ))}
        </ul>
      )}
      {data.notes.map((n, i) => <p key={i} className="t12 text-muted-foreground">{n}</p>)}
    </div>
  );
}

function ArchiveButton({ onConfirm }: { onConfirm: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  if (!asking) return <button type="button" className="t12 text-muted-foreground hover:text-foreground" onClick={() => setAsking(true)}>Cất</button>;
  return (
    <span className="flex items-center gap-2">
      <button type="button" className="t12m text-bad" onClick={() => void onConfirm()}>Cất văn bản này</button>
      <button type="button" className="t12 text-muted-foreground" onClick={() => setAsking(false)}>Thôi</button>
    </span>
  );
}

// ── Trình sửa ──

type Version = { version: number; note: string; created_at: string; current: string };

type Notify = (text: string, isError?: boolean) => void;

// Nhóm phổ biến nhất của một trình soạn văn bản (không phải mọi thứ Word có)
const FONTS = ["Times New Roman", "Arial", "Calibri", "Tahoma", "Verdana", "Courier New"];
const SIZES = [8, 9, 10, 11, 12, 13, 14, 16, 18, 20, 24, 28, 36];
const COLORS = ["000000", "7F7F7F", "C00000", "FF0000", "ED7D31", "FFC000", "00B050", "0070C0", "002060", "7030A0"];
const LINES = [1, 1.15, 1.5, 2];
const INDENT_STEP = 36;   // nửa inch, như Word
const tool = "grid size-8 shrink-0 place-items-center rounded-md text-muted-foreground outline-none hover:bg-foreground/5 hover:text-foreground disabled:opacity-40";
// nút biểu tượng trong viên nút (đầu ngăn văn bản của màn Soạn) — cùng dáng nhóm nút đầu ngăn của Soạn với AI
const PILL = "grid h-full w-9 shrink-0 place-items-center text-foreground/80 outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring disabled:opacity-40";
const pick = "t14 h-8 shrink-0 rounded-md border border-border bg-surface px-1.5 outline-none hover:bg-foreground/5";

const countWords = (el: HTMLElement | null): number => (el?.innerText.match(/\S+/g) ?? []).length;

/** Điều khiển trình soạn từ BÊN NGOÀI (màn "Soạn" — agent bên trái): trang giấy, vùng chọn gần nhất, đánh dấu đã sửa, lưu thành phiên bản. */
export type WordHandle = { sheet: () => HTMLDivElement | null; range: () => Range | null; markDirty: () => void; save: () => Promise<void> };

export function WordEditor({ initial, notify, handleRef, lead, onReview, reviewRefs = 0, maximize }: {
  initial: WordData; notify: Notify; handleRef?: React.RefObject<WordHandle | null>;
  /** Nút "Rà soát" ở đầu ngăn — nơi chứa chạy rà soát (kết quả hiện ở cột trò chuyện). */
  onReview?: () => void;
  /** Số tài liệu tham chiếu đang tích ở cột trò chuyện: > 0 ⇒ nút "Rà soát" kèm số đó (rà soát kiêm đối chiếu với các tài liệu ấy). */
  reviewRefs?: number;
  /** Màn phóng to được (màn Soạn thảo trọn khung): nút đầu dãy là PHÓNG TO / THU NHỎ cả màn (giữ nguyên giao diện, chỉ ẩn thanh bên và cột menu). */
  maximize?: { on: boolean; toggle: () => void };
  /** Nút đặt ĐẦU hàng nút (vd chọn "Trò chuyện / Bản xem" khi màn hẹp). */
  lead?: React.ReactNode;
}) {
  const [data, setData] = useState(initial);
  const [nonce, setNonce] = useState(0);        // đổi ⇒ vẽ lại trang giấy từ mô hình (sau lưu / tải lại / khôi phục)
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [caret, setCaret] = useState({ font: "", sz: 0 });   // phông / cỡ tại con trỏ — hiện trên dải công cụ
  const [words, setWords] = useState(0);
  const sheet = useRef<HTMLDivElement>(null);
  const range = useRef<Range | null>(null);                  // vùng chọn gần nhất trong trang giấy (ô chọn phông / cỡ lấy mất tiêu điểm)
  const paras = useMemo(() => indexParas(data.blocks), [data]);

  const reload = useCallback(async () => {
    const next = await loadWord(data.ops.view, { document_id: data.documentId });
    if (!next) return;
    setData(next);
    setNonce((n) => n + 1);
    setDirty(false);
    setError("");
  }, [data.documentId, data.ops.view]);

  const save = useCallback(async () => {
    if (!sheet.current || saving) return;
    const ops = buildOps(paras, readSegments(sheet.current));
    if (!ops.length) {
      setDirty(false);
      return;
    }
    setSaving(true);
    setError("");
    try {
      const r = await api.command(data.ops.save, { document_id: data.documentId, base_version: data.version, ops_json: JSON.stringify(ops) }, newKey());
      if (r.status === "ok") {
        await reload();
        notify("Đã lưu phiên bản mới");
      } else setError(r.error || "Không lưu được");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không lưu được");
    } finally {
      setSaving(false);
    }
  }, [data.documentId, data.ops.save, data.version, notify, paras, reload, saving]);

  // Trang giấy là memo: hai hàm gọi lại phải GIỮ NGUYÊN danh tính, không thì mỗi lần đổi trạng thái React vẽ lại trang và xoá chữ đang gõ
  const count = useRef<ReturnType<typeof setTimeout> | null>(null);
  const markDirty = useCallback(() => {
    setDirty(true);
    if (count.current) clearTimeout(count.current);
    count.current = setTimeout(() => setWords(countWords(sheet.current)), 400);
  }, []);
  const saveRef = useRef(save);
  useEffect(() => { saveRef.current = save; }, [save]);
  const saveNow = useCallback(() => void saveRef.current(), []);
  useEffect(() => {
    if (!handleRef) return;
    handleRef.current = { sheet: () => sheet.current, range: () => range.current, markDirty, save: () => saveRef.current() };
    return () => {
      handleRef.current = null;
    };
  }, [handleRef, markDirty]);

  useEffect(() => {
    const t = setTimeout(() => setWords(countWords(sheet.current)), 0);   // sau khi trang giấy vẽ xong
    return () => clearTimeout(t);
  }, [nonce, data.version]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();   // rời trang khi còn thay đổi chưa lưu ⇒ trình duyệt hỏi lại
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  // Nhớ vùng chọn + đọc phông / cỡ tại con trỏ
  useEffect(() => {
    const onSel = () => {
      const sel = window.getSelection();
      const node = sel && sel.rangeCount ? sel.anchorNode : null;
      const el = node instanceof Element ? node : node?.parentElement ?? null;
      if (!sel || !el || !sheet.current?.contains(el) || !el.closest("[data-seg]")) return;
      range.current = sel.getRangeAt(0).cloneRange();
      const cs = getComputedStyle(el);
      const font = cs.fontFamily.split(",")[0].trim().replace(/^["']|["']$/g, "");
      const sz = Math.round(Number.parseFloat(cs.fontSize) * 0.75 * 2) / 2;
      setCaret((c) => (c.font === font && c.sz === sz ? c : { font, sz }));
    };
    document.addEventListener("selectionchange", onSel);
    return () => document.removeEventListener("selectionchange", onSel);
  }, []);

  /** Trả vùng chọn về trang giấy trước khi áp định dạng (bấm ô chọn / bảng màu làm mất tiêu điểm). */
  function restore(): Range | null {
    const r = range.current;
    const sel = window.getSelection();
    if (!r || !sel || !sheet.current?.contains(r.commonAncestorContainer)) return null;
    const host = r.startContainer instanceof Element ? r.startContainer : r.startContainer.parentElement;
    host?.closest<HTMLElement>("[data-seg]")?.focus({ preventScroll: true });
    sel.removeAllRanges();
    sel.addRange(r);
    return r;
  }

  function exec(cmd: string, value?: string) {
    if (!restore()) return;
    document.execCommand("styleWithCSS", false, "true");
    document.execCommand(cmd, false, value);
    setDirty(true);
  }

  function setSize(pt: number) {
    if (!restore() || !sheet.current) return;
    document.execCommand("styleWithCSS", false, "true");
    document.execCommand("fontSize", false, "7");   // trình duyệt chỉ có 7 nấc cỡ: đánh dấu bằng nấc 7 rồi đổi thành cỡ pt thật
    sheet.current.querySelectorAll<HTMLElement>('font[size="7"], [style*="xxx-large"]').forEach((el) => {
      el.removeAttribute("size");
      el.style.fontSize = `${pt}pt`;
      el.querySelectorAll<HTMLElement>("[style]").forEach((inner) => { if (inner.style.fontSize) inner.style.fontSize = `${pt}pt`; });
    });
    setDirty(true);
  }

  /** Các đoạn đang chọn (trong vùng sửa được). */
  function eachPara(fn: (p: HTMLElement) => void) {
    const r = restore();
    if (!r || !sheet.current) return;
    let n = 0;
    sheet.current.querySelectorAll<HTMLElement>("[data-seg] > *").forEach((p) => {
      if (!r.intersectsNode(p)) return;
      fn(p);
      n += 1;
    });
    if (n) setDirty(true);
  }
  // Đổi ngay trên trang giấy + đánh dấu `data-…` để lúc lưu biết người sửa đã chọn
  const setAlign = (to: WordAlign) => eachPara((p) => { p.style.textAlign = to; p.dataset.align = to; });
  const setLine = (x: number) => eachPara((p) => { p.style.lineHeight = String(x * 1.17); p.dataset.line = String(x); });
  const indent = (by: number) => eachPara((p) => {
    const next = Math.max(0, (Number.parseFloat(p.style.marginLeft) || 0) + by);
    p.style.marginLeft = `${next}pt`;
    p.dataset.indent = String(next);
  });

  async function download() {
    try {
      saveBlob(await api.download(data.docxUrl), `${data.title}.docx`);
    } catch (e) {
      notify(e instanceof Error ? e.message : "Không tải được file", true);
    }
  }

  const keep = (e: React.MouseEvent) => e.preventDefault();   // nút bấm không lấy tiêu điểm khỏi trang giấy
  const sep = <span className="mx-1 h-5 w-px shrink-0 bg-hairline" />;
  const fonts = caret.font && !FONTS.includes(caret.font) ? [caret.font, ...FONTS] : FONTS;
  const sizes = caret.sz && !SIZES.includes(caret.sz) ? [...SIZES, caret.sz].sort((a, b) => a - b) : SIZES;

  const ribbon = data.editable && (
    <>
      <button type="button" title="Hoàn tác (Ctrl+Z)" aria-label="Hoàn tác" className={tool} onMouseDown={keep} onClick={() => exec("undo")}><Undo2 className="size-4" /></button>
      <button type="button" title="Làm lại (Ctrl+Y)" aria-label="Làm lại" className={tool} onMouseDown={keep} onClick={() => exec("redo")}><Redo2 className="size-4" /></button>
      {sep}
      <select aria-label="Phông chữ" title="Phông chữ" className={`${pick} w-40`} value={caret.font} onChange={(e) => exec("fontName", e.target.value)}>
        {!caret.font && <option value="">Phông chữ</option>}
        {fonts.map((f) => <option key={f} value={f}>{f}</option>)}
      </select>
      <select aria-label="Cỡ chữ" title="Cỡ chữ" className={`${pick} w-16`} value={caret.sz || ""} onChange={(e) => setSize(Number(e.target.value))}>
        {!caret.sz && <option value="">Cỡ</option>}
        {sizes.map((s) => <option key={s} value={s}>{s}</option>)}
      </select>
      {sep}
      <button type="button" title="Đậm (Ctrl+B)" aria-label="Đậm" className={tool} onMouseDown={keep} onClick={() => exec("bold")}><Bold className="size-4" /></button>
      <button type="button" title="Nghiêng (Ctrl+I)" aria-label="Nghiêng" className={tool} onMouseDown={keep} onClick={() => exec("italic")}><Italic className="size-4" /></button>
      <button type="button" title="Gạch chân (Ctrl+U)" aria-label="Gạch chân" className={tool} onMouseDown={keep} onClick={() => exec("underline")}><Underline className="size-4" /></button>
      <Popover>
        <PopoverTrigger className={tool} title="Màu chữ" aria-label="Màu chữ"><Baseline className="size-4" /></PopoverTrigger>
        <PopoverContent align="start" className="w-auto p-2">
          <div className="grid grid-cols-5 gap-1.5">
            {COLORS.map((hex) => (
              <button key={hex} type="button" aria-label={`Màu ${hex}`} className="size-6 rounded-md border border-border outline-none hover:scale-110"
                style={{ backgroundColor: `#${hex}` }} onClick={() => exec("foreColor", `#${hex}`)} />
            ))}
          </div>
        </PopoverContent>
      </Popover>
      {sep}
      <button type="button" title="Căn trái" aria-label="Căn trái" className={tool} onMouseDown={keep} onClick={() => setAlign("left")}><AlignLeft className="size-4" /></button>
      <button type="button" title="Căn giữa" aria-label="Căn giữa" className={tool} onMouseDown={keep} onClick={() => setAlign("center")}><AlignCenter className="size-4" /></button>
      <button type="button" title="Căn phải" aria-label="Căn phải" className={tool} onMouseDown={keep} onClick={() => setAlign("right")}><AlignRight className="size-4" /></button>
      <button type="button" title="Căn đều hai bên" aria-label="Căn đều hai bên" className={tool} onMouseDown={keep} onClick={() => setAlign("justify")}><AlignJustify className="size-4" /></button>
      {sep}
      <select aria-label="Giãn dòng" title="Giãn dòng" className={`${pick} w-28`} value="" onChange={(e) => { if (e.target.value) setLine(Number(e.target.value)); }}>
        <option value="">Giãn dòng</option>
        {LINES.map((x) => <option key={x} value={x}>{x.toLocaleString("vi-VN", { minimumFractionDigits: 1 })}</option>)}
      </select>
      <button type="button" title="Giảm thụt lề" aria-label="Giảm thụt lề" className={tool} onMouseDown={keep} onClick={() => indent(-INDENT_STEP)}><IndentDecrease className="size-4" /></button>
      <button type="button" title="Tăng thụt lề" aria-label="Tăng thụt lề" className={tool} onMouseDown={keep} onClick={() => indent(INDENT_STEP)}><IndentIncrease className="size-4" /></button>
    </>
  );
  const status = saving ? "Đang lưu…" : dirty ? "Có thay đổi chưa lưu" : data.editable ? `Đã lưu · phiên bản ${data.version}` : `Phiên bản ${data.version} · đã cất, chỉ xem`;
  const problem = error && (
    <div className="t14 flex items-center gap-3 rounded-lg bg-bad/10 px-3 py-2 text-bad">
      <span className="min-w-0 flex-1">{error}</span>
      <button type="button" className="t14m inline-flex items-center gap-1.5" onClick={() => void reload()}><RefreshCw className="size-4" />Tải lại</button>
    </div>
  );
  const paper = <Sheet key={`${data.version}:${nonce}`} data={data} sheetRef={sheet} onDirty={markDirty} onSave={saveNow} />;

    return (
      <div className="flex h-full min-h-0 flex-col">
        {/* MỘT khối đầu ngăn (nền trắng, cùng lề): hàng nút + dải định dạng — không ba lớp rời nhau */}
        <div className="shrink-0 border-b border-hairline bg-surface">
        <div className="flex items-center gap-2 px-3 pt-2 pb-1.5">
          {lead}
          {data.editable ? (
            <button type="button" className={cn(actionClass(dirty ? "primary" : "default"), "h-8 px-3")} disabled={!dirty || saving} onClick={() => void save()} title="Lưu thành phiên bản mới (Ctrl+S)">
              <Save className="size-4" />{saving ? "Đang lưu…" : "Lưu"}
            </button>
          ) : null}
          {data.revisions.length || data.comments.some((c) => !c.done) ? (
            <ChangesButton data={data} dirty={dirty} notify={notify} onResolved={reload}
              onFocusBlock={(id) => focusBlock(sheet.current, id)} />
          ) : null}
          <span className="t12 min-w-0 flex-1 truncate text-muted-foreground"><span className="@max-md:hidden">{status} · {words.toLocaleString("vi-VN")} từ</span></span>
          {/* "Rà soát" = nút chính của ngăn (kể cả màn hẹp chỉ thấy "Bản xem"); một nút đặc mỗi lúc: đang sửa ⇒ "Lưu" đặc, "Rà soát" nhạt.
              Đang tích tài liệu tham chiếu ⇒ kèm số tài liệu sẽ đối chiếu (cùng tông nút, không thêm màu) */}
          {onReview && data.editable ? (
            <button type="button" onClick={onReview}
                    title={`Rà soát văn bản (hoặc đoạn đang bôi đen): chính tả, câu chữ, số liệu lệch nhau${reviewRefs ? ` — và đối chiếu với ${reviewRefs} tài liệu tham chiếu đang tích` : ""}`}
                    className={cn(dirty ? "bg-primary/10 text-primary hover:bg-primary/15" : "bg-primary text-primary-foreground hover:bg-primary/90",
                                  "t14m inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 outline-none focus-visible:ring-2 focus-visible:ring-ring")}>
              <ListChecks className="size-4" />Rà soát
              {reviewRefs ? (
                <span className={cn("t12m inline-flex items-center gap-0.5 rounded-full px-1.5 py-px", dirty ? "bg-primary/15" : "bg-primary-foreground/20")}
                      aria-label={`đối chiếu ${reviewRefs} tài liệu`}>
                  <BookOpen className="size-3" aria-hidden />{reviewRefs}
                </span>
              ) : null}
            </button>
          ) : null}
          {data.record ? <RecordPill data={data} disabled={dirty} onDetached={reload} notify={notify} /> : null}
          <span className="inline-flex h-8 shrink-0 items-center overflow-hidden rounded-full border border-border bg-surface">
            {maximize ? (
              <button type="button" className={PILL} onClick={maximize.toggle} aria-pressed={maximize.on} aria-label={maximize.on ? "Thu nhỏ" : "Phóng to"}
                      title={maximize.on ? "Thu nhỏ (Esc)" : "Phóng to — giữ nguyên màn, ẩn thanh bên và cột menu"}>
                {maximize.on ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
              </button>
            ) : null}
            {/* Gửi: biểu tượng trong dãy (khoá khi còn thay đổi chưa lưu — gửi đúng bản người khác sẽ thấy) */}
            {data.share && data.ops.send && (
              <SendButton op={data.ops.send} documentId={data.documentId} version={data.version} targets={data.share.targets} dirty={dirty} notify={notify} compact pill />
            )}
            <VersionsButton documentId={data.documentId} ops={data.ops} disabled={dirty} onRestored={reload} notify={notify} compact="always" pill />
            <a className={PILL} href={`/api/core${data.pdfUrl}`} target="_blank" rel="noreferrer" title="Bản in đúng từng trang (PDF)" aria-label="Bản in">
              <Printer className="size-4" />
            </a>
            <button type="button" className={PILL} onClick={() => void download()} title="Tải file Word của phiên bản đã lưu" aria-label="Tải Word">
              <Download className="size-4" />
            </button>
          </span>
        </div>
        {ribbon && (
          // hẹp: ô chọn phông / cỡ thu gọn, cuối dải mờ dần (còn cuộn ngang được)
          <div className="no-scrollbar flex items-center gap-0.5 overflow-x-auto px-2 pb-1.5 [&_select]:w-auto [&_select]:max-w-32 @max-md:[mask-image:linear-gradient(to_right,black_85%,transparent)]">{ribbon}</div>
        )}
        </div>
        {problem && <div className="px-3 pt-2">{problem}</div>}
        <div className="min-h-0 flex-1 overflow-auto">
          <FitWidth width={data.page.w} fixed={null} bare edge>{paper}</FitWidth>
        </div>
      </div>
    );

}

/**
 * Khung quanh trang giấy. `fixed` = hệ số thu phóng người chọn; null ⇒ co cho vừa bề rộng khung (hẹp hơn khổ giấy thì thu nhỏ đều, rộng hơn giữ đúng cỡ).
 * `bare` = nằm trong vùng cuộn của trang riêng (không tự có nền bo góc).
 */
function FitWidth({ width, fixed, bare = false, edge = false, children }: { width: number; fixed: number | null; bare?: boolean; edge?: boolean; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState(1);
  const [tight, setTight] = useState(false);   // `edge`: khung hẹp hơn khổ giấy ⇒ trang tràn trọn bề ngang, không lề (màn nhỏ đọc được chữ to hơn)
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => {
      const page = (width * 96) / 72 + 2;
      const narrow = edge && el.clientWidth < page + 48;
      setTight(narrow);
      setFit(Math.min(1, Math.max(0.3, (el.clientWidth - (narrow ? 0 : 48)) / page)));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [width, edge]);
  return (
    <div ref={box} className={tight ? "" : bare ? "p-6" : "rounded-xl bg-foreground/5 p-4"}>
      <div className="mx-auto w-fit" style={{ zoom: fixed ?? fit }}>{children}</div>
    </div>
  );
}

/**
 * Gửi PHIÊN BẢN ĐANG LƯU vào một phòng / cuộc nhắn riêng (máy chủ liệt kê nơi gửi theo quyền người xem): thành một tin kèm tệp .docx — người
 * trong phòng xem / tải về; bản của mình vẫn ở khu vực riêng, sửa tiếp được. Còn thay đổi chưa lưu ⇒ phải lưu trước (gửi đúng thứ người khác sẽ thấy).
 */
function SendButton({ op, documentId, version, targets, dirty, notify, compact, pill = false }: {
  op: string; documentId: string; version: number; targets: { value: string; label: string }[]; dirty: boolean; notify: Notify; compact: boolean; pill?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const key = useRef(newKey());   // một khoá cho một lần gửi (bấm hai lần không thành hai tin)

  async function send() {
    if (!target || busy) return;
    setBusy(true);
    try {
      const r = await api.command(op, { document_id: documentId, target, note }, key.current);
      if (r.status !== "ok") {
        notify(r.error || "Chưa gửi được", true);
        key.current = newKey();
        return;
      }
      notify(`Đã gửi phiên bản ${version} vào ${targets.find((t) => t.value === target)?.label ?? "phòng"}`);
      setOpen(false);
      setNote("");
      key.current = newKey();
    } catch (e) {
      notify(e instanceof Error ? e.message : "Chưa gửi được", true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (o && !target && targets.length === 1) setTarget(targets[0].value); }}>
      <PopoverTrigger className={pill ? PILL : actionClass("default")} title={dirty ? "Lưu thay đổi trước khi gửi" : "Gửi phiên bản đang lưu vào một phòng"} disabled={dirty}>
        <Send className="size-4" />
        <span className={pill ? "sr-only" : compact ? "max-lg:hidden" : ""}>Gửi vào phòng</span>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 gap-3 p-3">
        <p className="t14m">Gửi phiên bản {version} vào phòng</p>
        {targets.length === 0 ? (
          <p className="t12 text-muted-foreground">Anh/chị chưa ở phòng nào. Tạo phòng hoặc nhắn riêng ở mục Tin nhắn rồi quay lại gửi.</p>
        ) : (
          <>
            <select aria-label="Gửi vào" className="t14 h-8 w-full rounded-lg border border-input bg-field px-2 outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40"
              value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="" disabled>Chọn phòng…</option>
              {targets.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
            <textarea aria-label="Lời nhắn" value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={2000} placeholder="Lời nhắn kèm (không bắt buộc)"
              className="t14 resize-none rounded-lg border border-input bg-field px-2.5 py-2 outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40" />
            <p className="t12 text-muted-foreground">Người trong phòng xem và tải về được; bản của anh/chị vẫn ở đây, sửa tiếp không ảnh hưởng bản đã gửi.</p>
            <button type="button" className={actionClass("primary")} disabled={!target || busy} onClick={() => void send()}>
              <Send className="size-4" />
              {busy ? "Đang gửi…" : "Gửi"}
            </button>
          </>
        )}
      </PopoverContent>
    </Popover>
  );
}

/** `compact`: "narrow" = ẩn chữ khi cửa sổ hẹp (trang riêng) · "always" = chỉ biểu tượng (trong hộp thoại, chỗ hẹp) · không có = luôn có chữ. */
function VersionsButton({ documentId, ops, disabled, onRestored, notify, compact, pill = false }: {
  documentId: string; ops: WordOps; disabled: boolean; onRestored: () => Promise<void>; notify: Notify; compact?: "narrow" | "always"; pill?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<Version[] | null>(null);

  async function load(next: boolean) {
    setOpen(next);
    if (!next) return;
    setRows(null);
    try {
      const page = await api.queryRaw<{ rows?: Version[] }>(ops.versions, { document_id: documentId });
      setRows(Array.isArray(page.rows) ? page.rows : []);
    } catch {
      setRows([]);
    }
  }

  async function restore(version: number) {
    const r = await api.command(ops.restore, { document_id: documentId, version }, newKey());
    if (r.status !== "ok") {
      notify(r.error || "Không khôi phục được", true);
      return;
    }
    setOpen(false);
    await onRestored();
    notify(`Đã khôi phục bản ${version}`);
  }

  return (
    <Popover open={open} onOpenChange={(o) => void load(o)}>
      <PopoverTrigger className={pill ? PILL : actionClass("default")} title="Các phiên bản đã lưu" aria-label="Các phiên bản đã lưu">
        <History className="size-4" />
        <span className={compact === "always" ? "sr-only" : compact === "narrow" ? "max-lg:hidden" : ""}>Phiên bản</span>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 p-2">
        {rows === null ? <p className="t12 p-2 text-muted-foreground">Đang tải…</p> : (
          <ul className="max-h-80 overflow-y-auto">
            {rows.map((v) => (
              <li key={v.version} className="flex items-center gap-2 rounded-md px-2 py-1.5">
                <span className="min-w-0 flex-1">
                  <span className="t14m block truncate">Bản {v.version}{v.current === "yes" ? " · đang dùng" : ""}</span>
                  <span className="t12 block truncate text-muted-foreground">{v.note} · {datetime(String(v.created_at))}</span>
                </span>
                {v.current !== "yes" && (
                  <button type="button" className="t12m text-primary disabled:opacity-40" disabled={disabled} title={disabled ? "Lưu thay đổi trước khi khôi phục" : ""}
                    onClick={() => void restore(v.version)}>Khôi phục</button>
                )}
              </li>
            ))}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  );
}

// ── Trang giấy: vẽ MỘT lần từ mô hình, sau đó trình duyệt giữ nội dung người gõ (React không vẽ lại — memo + key theo phiên bản) ──

const HIGHLIGHT: Record<string, string> = {
  yellow: "#ffff00", green: "#00ff00", cyan: "#00ffff", magenta: "#ff00ff", blue: "#0000ff", red: "#ff0000", darkBlue: "#000080", darkCyan: "#008080",
  darkGreen: "#008000", darkMagenta: "#800080", darkRed: "#800000", darkYellow: "#808000", darkGray: "#808080", lightGray: "#c0c0c0", black: "#000000",
};

function runStyle(f: WordFormat): React.CSSProperties {
  const deco = [f.u ? "underline" : "", f.s ? "line-through" : ""].filter(Boolean).join(" ");
  return {
    fontWeight: f.b ? 700 : 400, fontStyle: f.i ? "italic" : "normal", textDecoration: deco || "none",
    ...(f.sz ? { fontSize: `${f.va ? f.sz * 0.7 : f.sz}pt` } : {}), ...(f.color ? { color: `#${f.color}` } : {}),
    ...(f.font ? { fontFamily: `"${f.font}", "Times New Roman", serif` } : {}), ...(f.hl && HIGHLIGHT[f.hl] ? { backgroundColor: HIGHLIGHT[f.hl] } : {}),
    ...(f.va ? { verticalAlign: f.va === "sup" ? "super" : "sub" } : {}),
  };
}

function paraStyle(p: WordPara): React.CSSProperties {
  const s = p.style;
  const indL = s.indL || p.list?.indL || 0;
  const first = s.indFirst || (p.list?.hang ? -p.list.hang : 0);
  return {
    margin: `${s.spBefore}pt 0 ${s.spAfter}pt`, marginLeft: `${indL}pt`, marginRight: `${s.indR}pt`, textIndent: `${first}pt`,
    textAlign: (s.align || "left") as React.CSSProperties["textAlign"], lineHeight: s.linePt ? `${s.linePt}pt` : (s.line ?? 1) * 1.17,
    whiteSpace: "pre-wrap", overflowWrap: "anywhere", tabSize: "36pt", minHeight: "1em",
    ...(s.rule ? { borderBottom: "0.75pt solid #000", minHeight: 0, lineHeight: 0.4 } : {}),
  };
}

// ── Thay đổi có theo dõi (ADR 0292): vẽ như Word — chữ thêm gạch chân, chữ xoá gạch ngang, mỗi người sửa một màu; di chuột thấy ai sửa, lúc nào ──

const REV_COLORS = ["#B3261E", "#1B5FAA", "#7A3E9D", "#18794E", "#A15C07", "#B0306A"];
type RevInfo = { byId: Map<string, WordRevision>; color: (author: string) => string };
const RevContext = createContext<RevInfo>({ byId: new Map(), color: () => REV_COLORS[0] });

function revInfo(revisions: WordRevision[]): RevInfo {
  const byId = new Map(revisions.map((r) => [r.id, r]));
  const authors = [...new Set(revisions.map((r) => r.author))];
  return { byId, color: (a) => REV_COLORS[Math.max(0, authors.indexOf(a)) % REV_COLORS.length] };
}

function when(iso: string): string {
  return iso && !Number.isNaN(Date.parse(iso)) ? datetime(iso) : "";
}

function revTitle(r: WordRevision | undefined, fallback: string): string {
  if (!r) return fallback;
  const label = r.label || fallback;
  return [label.charAt(0).toUpperCase() + label.slice(1), r.author || "Không rõ người sửa", when(r.date)].filter(Boolean).join(" · ");
}

function revStyle(kind: string, color: string): React.CSSProperties {
  if (DELETED.has(kind)) return { color, textDecoration: "line-through", textDecorationColor: color };
  if (INSERTED.has(kind)) return { color, textDecoration: "underline", textDecorationColor: color };
  return {};
}

function Runs({ p }: { p: WordPara }) {
  const info = useContext(RevContext);
  if (!p.runs.length && !p.mark) return <span data-pid={p.id} data-src={0} style={runStyle(p.base)}><br /></span>;   // đoạn trống: giữ chiều cao + cỡ chữ để gõ
  const mark = p.mark ? info.byId.get(p.mark.rev) : undefined;
  return (
    <>
      {p.runs.map((r, i) => {
        if (r.img !== null) return <Img key={i} r={r} />;
        const rev = r.rev ? info.byId.get(r.rev) : undefined;
        const fmt = !r.rev && r.revFmt ? info.byId.get(r.revFmt) : undefined;
        const color = info.color((rev ?? fmt)?.author ?? "");
        return (
          <span key={i} data-pid={p.id} data-src={r.src} data-rev={r.rev || r.revFmt || undefined}
            title={r.rev ? revTitle(rev, "Thay đổi") : fmt ? revTitle(fmt, "Đổi định dạng") : undefined}
            style={{ ...runStyle(r), ...(r.rev ? revStyle(r.revKind, color) : {}), ...(fmt ? { outline: `1px dotted ${color}`, outlineOffset: "1px" } : {}) }}>
            {r.text}
          </span>
        );
      })}
      {p.mark ? <span title={revTitle(mark, "Đổi dấu xuống dòng")} style={{ color: info.color(mark?.author ?? ""), fontFamily: "Arial, sans-serif" }}>¶</span> : null}
    </>
  );
}

function Img({ r }: { r: WordRun }) {
  const size = { width: r.w ? `${r.w}pt` : undefined, height: r.h ? `${r.h}pt` : undefined, maxWidth: "100%" };
  // eslint-disable-next-line @next/next/no-img-element -- ảnh nhúng sẵn trong file Word (data URI), không qua trình tối ưu ảnh
  if (r.img) return <img src={r.img} alt="" style={size} />;
  return <span style={{ ...size, display: "inline-block", minWidth: "24pt", minHeight: "18pt", border: "1px dashed #a1a1aa", color: "#71717a", fontSize: "9pt", textAlign: "center" }}>Hình</span>;
}

function Para({ p }: { p: WordPara }) {
  return <p data-id={p.id} data-label={p.list?.label || undefined} className={p.list?.label ? "word-li" : undefined} style={paraStyle(p)}><Runs p={p} /></p>;
}

type Group = { kind: "seg"; paras: WordPara[] } | { kind: "locked"; p: WordPara } | { kind: "table"; t: WordTable };

function groups(blocks: WordBlock[]): Group[] {
  const out: Group[] = [];
  for (const b of blocks) {
    if (b.t === "table") out.push({ kind: "table", t: b });
    else if (b.locked) out.push({ kind: "locked", p: b });
    else {
      const last = out[out.length - 1];
      if (last?.kind === "seg") last.paras.push(b);
      else out.push({ kind: "seg", paras: [b] });
    }
  }
  return out;
}

function Blocks({ blocks, editable }: { blocks: WordBlock[]; editable: boolean }) {
  return (
    <>
      {groups(blocks).map((g, i) => {
        if (g.kind === "table") return <Table key={i} t={g.t} editable={editable} />;
        if (g.kind === "locked") {
          const changed = Boolean(g.p.mark) || g.p.runs.some((r) => r.rev || r.revFmt);   // vạch đậm bên lề như Word đánh dấu dòng có thay đổi
          return (
            <div key={i} title={changed ? "Có thay đổi theo dõi — nhận hoặc bỏ ở nút “Thay đổi” rồi mới sửa chữ đoạn này" : `Chỉ xem: ${g.p.locked}`}
              style={changed ? { position: "relative" } : { boxShadow: "-3px 0 0 #e4e4e7" }}>
              {changed ? <span aria-hidden style={{ position: "absolute", left: "-14pt", top: 2, bottom: 2, width: 2, background: "#52525b" }} /> : null}
              <Para p={g.p} />
            </div>
          );
        }
        return (
          <div key={i} data-seg={g.paras.map((p) => p.id).join(",")} contentEditable={editable} suppressContentEditableWarning spellCheck={false}
            style={{ outline: "none" }}>
            {g.paras.map((p) => <Para key={p.id} p={p} />)}
          </div>
        );
      })}
    </>
  );
}

function Table({ t, editable }: { t: WordTable; editable: boolean }) {
  const total = t.cols.reduce((a, b) => a + b, 0) || 1;   // bảng rộng theo %: cột là tỷ lệ
  const line = (on: boolean) => (on ? "1px solid #000" : "1px dotted #e4e4e7");   // ô không viền: nét chấm mờ để thấy ô khi sửa (không có trong file)
  return (
    <table style={{ borderCollapse: "collapse", tableLayout: t.cols.length ? "fixed" : "auto", margin: t.wPct ? 0 : "0 0 0 -5.4pt", width: t.wPct ? `${t.wPct}%` : undefined }}>
      {t.cols.length > 0 && <colgroup>{t.cols.map((w, i) => <col key={i} style={{ width: t.wPct ? `${(w / total) * 100}%` : `${w}pt` }} />)}</colgroup>}
      <tbody>
        {t.rows.map((r, i) => (
          <tr key={i}>
            {r.cells.map((c: WordCell, j) => (
              <td key={j} colSpan={c.span} rowSpan={c.rowspan}
                style={{ border: line(c.borders ?? t.borders), padding: "0 5.4pt", verticalAlign: c.valign === "center" ? "middle" : c.valign || "top", backgroundColor: c.fill ? `#${c.fill}` : undefined }}>
                <Blocks blocks={c.blocks} editable={editable} />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const Sheet = memo(function Sheet({ data, sheetRef, onDirty, onSave }: {
  data: WordData; sheetRef: React.RefObject<HTMLDivElement | null>; onDirty: () => void; onSave: () => void;
}) {
  const pg = data.page;
  const info = useMemo(() => revInfo(data.revisions), [data.revisions]);
  useEffect(() => {
    try {
      document.execCommand("defaultParagraphSeparator", false, "p");   // Enter tạo <p> mới (không phải <div>)
      document.execCommand("styleWithCSS", false, "true");             // định dạng ghi bằng style (đọc lại được), không bằng thẻ <font>
    } catch {
      /* trình duyệt không hỗ trợ — bộ đọc vẫn nhận <div> */
    }
  }, []);
  return (
    <div ref={sheetRef} className="word-sheet mx-auto"
      style={{ width: `${pg.w}pt`, minHeight: `${Math.min(pg.h, 1200)}pt`, padding: `${pg.mt}pt ${pg.mr}pt ${pg.mb}pt ${pg.ml}pt`, background: "#fff", color: "#000",
        border: "1px solid #d4d4d8", fontFamily: '"Times New Roman", serif', fontSize: "11pt", boxSizing: "border-box" }}
      onInput={(e) => { keepParagraph(e.target); onDirty(); }}
      onPaste={(e) => {
        e.preventDefault();   // chỉ dán CHỮ: định dạng lạ từ nơi khác không vào được file
        document.execCommand("insertText", false, e.clipboardData.getData("text/plain"));
      }}
      onKeyDown={(e) => {
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
          e.preventDefault();
          onSave();
        }
      }}>
      <style>{`.word-sheet p.word-li::before{content:attr(data-label) "\\00a0\\00a0";} .word-sheet [contenteditable="true"]:focus-within{background:#fafafa}`}</style>
      <style>{`.word-sheet [data-id].word-flash{animation:word-flash 1.6s ease-out} @keyframes word-flash{0%{background:#fde68a}100%{background:transparent}}`}</style>
      <RevContext.Provider value={info}><Blocks blocks={data.blocks} editable={data.editable} /></RevContext.Provider>
    </div>
  );
});

/** Cuộn tới đoạn / bảng mang mã ``id`` và nháy nền một lần (bấm một thay đổi / ghi chú trong danh sách). */
function focusBlock(sheet: HTMLElement | null, id: string) {
  if (!sheet || !id) return;
  const el = sheet.querySelector<HTMLElement>(`[data-id="${CSS.escape(id)}"]`) ?? sheet.querySelector<HTMLElement>(`[data-id^="${CSS.escape(id)}."]`);
  if (!el) return;
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  el.classList.remove("word-flash");
  void el.offsetWidth;
  el.classList.add("word-flash");
}

// ── Danh sách thay đổi + ghi chú: nhận / bỏ từng chỗ hoặc tất cả (như Review › Accept / Reject của Word) ──

function ChangesButton({ data, dirty, notify, onResolved, onFocusBlock }: {
  data: WordData; dirty: boolean; notify: Notify; onResolved: () => Promise<void>; onFocusBlock: (block: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const info = useMemo(() => revInfo(data.revisions), [data.revisions]);
  const groups = useMemo(() => changeGroups(data.revisions), [data.revisions]);
  const notes = data.comments;
  const open = notes.filter((c) => !c.done).length;
  const can = data.editable && Boolean(data.ops.resolve) && !dirty && !busy;
  const why = dirty ? "Lưu thay đổi trước khi nhận / bỏ" : !data.editable ? "Văn bản đã cất, chỉ xem" : "";

  async function resolve(ids: string[], accept: boolean) {
    if (!can) return;
    setBusy(true);
    try {
      const r = await api.command(data.ops.resolve, { document_id: data.documentId, base_version: data.version, ids, accept }, newKey());
      if (r.status !== "ok") {
        notify(r.error || "Không xử lý được thay đổi", true);
        return;
      }
      const out = (r.output ?? {}) as { summary?: unknown };
      await onResolved();
      notify(typeof out.summary === "string" ? out.summary : accept ? "Đã nhận thay đổi" : "Đã bỏ thay đổi");
    } catch (e) {
      notify(e instanceof Error ? e.message : "Không xử lý được thay đổi", true);
    } finally {
      setBusy(false);
    }
  }

  const label = [groups.length ? `${groups.length} thay đổi` : "", open ? `${open} ghi chú` : ""].filter(Boolean).join(" · ");
  return (
    <Popover>
      <PopoverTrigger className="t14m inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border border-border bg-surface px-3 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring"
        title="Thay đổi có theo dõi và ghi chú chưa xử lý">
        <FileDiff className="size-4" /><span className="@max-md:sr-only">{label}</span>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[26rem] max-w-[92vw] gap-0 p-0">
        {groups.length > 0 && (
          <div className="flex items-center gap-2 border-b border-hairline px-3 py-2">
            <span className="t14m min-w-0 flex-1">{groups.length} chỗ sửa chưa nhận / bỏ</span>
            <button type="button" className="t12m inline-flex items-center gap-1 rounded-md px-2 py-1 text-primary hover:bg-primary/10 disabled:opacity-40" disabled={!can}
              title={why || "Nhận mọi chỗ sửa"} onClick={() => void resolve([], true)}><Check className="size-3.5" />Nhận tất cả</button>
            <button type="button" className="t12m inline-flex items-center gap-1 rounded-md px-2 py-1 text-muted-foreground hover:bg-foreground/5 disabled:opacity-40" disabled={!can}
              title={why || "Bỏ mọi chỗ sửa, trả về như trước"} onClick={() => void resolve([], false)}><X className="size-3.5" />Bỏ tất cả</button>
          </div>
        )}
        <ul className="max-h-[60vh] divide-y divide-hairline overflow-y-auto">
          {groups.map((g) => (
            <li key={g.key} className="flex items-start gap-2 px-3 py-2">
              <button type="button" className="min-w-0 flex-1 text-left outline-none" onClick={() => onFocusBlock(g.block)} title="Xem chỗ này trong văn bản">
                <span className="t12 flex items-center gap-1.5 text-muted-foreground">
                  <span className="size-2 shrink-0 rounded-full" style={{ backgroundColor: info.color(g.author) }} />
                  <span className="truncate">{g.author || "Không rõ người sửa"}{when(g.date) ? ` · ${when(g.date)}` : ""}</span>
                </span>
                <span className="t14 mt-0.5 block break-words">
                  {g.del || g.ins ? (
                    <>
                      {g.del && <span style={revStyle("del", info.color(g.author))}>{g.del}</span>}
                      {g.del && g.ins ? " → " : ""}
                      {g.ins && <span style={revStyle("ins", info.color(g.author))}>{g.ins}</span>}
                    </>
                  ) : <span className="text-muted-foreground">{g.label || "Đổi định dạng"}</span>}
                </span>
              </button>
              <button type="button" className="t12m shrink-0 rounded-md px-2 py-1 text-primary hover:bg-primary/10 disabled:opacity-40" disabled={!can} title={why || "Nhận chỗ sửa này"}
                onClick={() => void resolve(g.ids, true)}>Nhận</button>
              <button type="button" className="t12m shrink-0 rounded-md px-2 py-1 text-muted-foreground hover:bg-foreground/5 disabled:opacity-40" disabled={!can} title={why || "Bỏ chỗ sửa này"}
                onClick={() => void resolve(g.ids, false)}>Bỏ</button>
            </li>
          ))}
        </ul>
        {notes.length > 0 && <CommentList notes={notes} onFocusBlock={onFocusBlock} />}
      </PopoverContent>
    </Popover>
  );
}

function CommentList({ notes, onFocusBlock }: { notes: WordComment[]; onFocusBlock: (block: string) => void }) {
  return (
    <div className="border-t border-hairline">
      <p className="t14m px-3 pt-2">Ghi chú</p>
      <ul className="max-h-[40vh] overflow-y-auto pb-1">
        {notes.map((c) => (
          <li key={c.id}>
            <button type="button" className={cn("w-full px-3 py-1.5 text-left outline-none hover:bg-foreground/5", c.done && "opacity-60")}
              onClick={() => onFocusBlock(c.block)} title={c.block ? "Xem chỗ này trong văn bản" : "Ghi chú ở đầu / chân trang"}>
              {c.quote && <span className="t12 block truncate text-muted-foreground italic">“{c.quote}”</span>}
              <span className="t14 block break-words"><span className="t14m">{c.author || "Không rõ"}:</span> {c.text}{c.done ? " · đã xong" : ""}</span>
              {c.replies.map((r, i) => <span key={i} className="t12 block break-words pl-3 text-muted-foreground">↳ {r.author}: {r.text}</span>)}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Vùng sửa bị xoá sạch ⇒ trả lại một đoạn trống để còn chỗ gõ. */
function keepParagraph(target: EventTarget) {
  const seg = target instanceof Element ? target.closest<HTMLElement>("[data-seg]") : null;
  if (seg && !seg.querySelector("p, div")) {
    const p = document.createElement("p");
    p.appendChild(document.createElement("br"));
    while (seg.firstChild) p.insertBefore(seg.firstChild, p.firstChild);
    seg.appendChild(p);
  }
}

// ── Đọc lại trang giấy sau khi người sửa ──

type Inherit = { pid: string; src: number; b: boolean; i: boolean; u: boolean };

function inherit(el: HTMLElement, from: Inherit): Inherit {
  const next = { ...from };
  const tag = el.tagName;
  if (tag === "B" || tag === "STRONG") next.b = true;
  if (tag === "I" || tag === "EM") next.i = true;
  if (tag === "U") next.u = true;
  const st = el.style;
  if (st.fontWeight) next.b = st.fontWeight === "bold" || Number(st.fontWeight) >= 600;
  if (st.fontStyle) next.i = st.fontStyle === "italic" || st.fontStyle === "oblique";
  const deco = st.textDecorationLine || st.textDecoration;
  if (deco) next.u = deco.includes("underline");
  if (el.dataset.src !== undefined && el.dataset.pid !== undefined) {
    next.pid = el.dataset.pid;
    next.src = Number.parseInt(el.dataset.src, 10);
    if (!Number.isFinite(next.src)) next.src = -1;
  }
  return next;
}

/** Màu CSS (`rgb(…)` / `#rrggbb`) ⇒ sáu chữ số hex viết hoa; không đọc được ⇒ rỗng. */
function hexColor(css: string): string {
  const m = css.match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)/);
  if (m) return [m[1], m[2], m[3]].map((n) => Number(n).toString(16).padStart(2, "0")).join("").toUpperCase();
  return /^#[0-9a-fA-F]{6}$/.test(css) ? css.slice(1).toUpperCase() : "";
}

function readPara(el: HTMLElement): EditedRun[] {
  const runs: EditedRun[] = [];
  let endsWithBr = false;
  const walk = (node: Node, from: Inherit) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = (node.textContent ?? "").replace(/ /g, " ").replace(/\r/g, "");
      if (text) {
        // Cỡ / màu / phông = thứ ĐANG HIỂN THỊ của chữ: trình duyệt hay bỏ hẳn thuộc tính khi người chọn trùng giá trị kế thừa (vd chọn đen trên trang
        // chữ đen ⇒ không còn ghi màu) — đọc kiểu đã tính mới biết. Chỉ số trên / dưới vẽ nhỏ đi nên không đọc cỡ.
        const cs = node.parentElement ? getComputedStyle(node.parentElement) : null;
        const sz = cs && cs.verticalAlign !== "super" && cs.verticalAlign !== "sub" ? Math.round(Number.parseFloat(cs.fontSize) * 0.75 * 2) / 2 : 0;
        const font = cs ? cs.fontFamily.split(",")[0].trim().replace(/^["']|["']$/g, "") : "";
        runs.push({ pid: from.pid, src: from.src, text, b: from.b, i: from.i, u: from.u, sz: sz > 0 ? sz : null, color: (cs && hexColor(cs.color)) || null, font: font || null });
        endsWithBr = false;
      }
      return;
    }
    if (!(node instanceof HTMLElement)) return;
    if (node.tagName === "BR") {
      runs.push({ pid: from.pid, src: from.src, text: "\n", b: from.b, i: from.i, u: from.u });
      endsWithBr = true;
      return;
    }
    if (node.tagName === "IMG") return;
    const next = inherit(node, from);
    node.childNodes.forEach((c) => walk(c, next));
  };
  walk(el, { pid: "", src: -1, b: false, i: false, u: false });
  if (endsWithBr) runs.pop();   // <br> cuối đoạn là chỗ giữ dòng của trình duyệt, không phải xuống dòng người gõ
  return runs;
}

const ALIGNS: WordAlign[] = ["left", "center", "right", "justify"];

/** Mọi vùng sửa của trang giấy ⇒ dãy đoạn như người dùng đang thấy. */
function readSegments(sheet: HTMLElement): Segment[] {
  const out: Segment[] = [];
  sheet.querySelectorAll<HTMLElement>("[data-seg]").forEach((seg) => {
    const paras: EditedPara[] = [];
    seg.childNodes.forEach((n) => {
      if (n instanceof HTMLElement) {
        const num = (v: string | undefined) => (v !== undefined && Number.isFinite(Number(v)) ? Number(v) : null);
        paras.push({
          id: n.dataset.id ?? null, runs: readPara(n), align: ALIGNS.includes(n.dataset.align as WordAlign) ? (n.dataset.align as WordAlign) : null,
          line: num(n.dataset.line), indent: num(n.dataset.indent),
        });
      }
      else if (n.nodeType === Node.TEXT_NODE && (n.textContent ?? "").trim()) {
        paras.push({ id: null, runs: [{ pid: "", src: -1, text: n.textContent ?? "", b: false, i: false, u: false }] });
      }
    });
    out.push({ ids: (seg.dataset.seg ?? "").split(",").filter(Boolean), paras });
  });
  return out;
}



/** Hồ sơ văn bản đang gắn vào (ADR 0270): chạm mở đúng hồ sơ đó (lối mở do máy chủ gửi), nút × gỡ khỏi hồ sơ — văn bản không đổi. */
function RecordPill({ data, disabled, onDetached, notify }: { data: WordData; disabled: boolean; onDetached: () => void; notify: (text: string, bad?: boolean) => void }) {
  const desk = useDesk();
  const [busy, setBusy] = useState(false);
  const record = data.record;
  if (!record) return null;
  const go = record.open;
  async function detach() {
    if (!data.ops.attach || busy) return;
    setBusy(true);
    try {
      const r = await api.command(data.ops.attach, { document_id: data.documentId }, newKey());
      if (r.status !== "ok") notify(r.error || "Không gỡ được khỏi hồ sơ", true);
      else onDetached();
    } finally {
      setBusy(false);
    }
  }
  return (
    <span className="inline-flex h-8 max-w-64 shrink-0 items-center overflow-hidden rounded-full border border-border bg-surface">
      <button type="button" className="t14m min-w-0 truncate px-3 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
              disabled={!go} title={record.title ? `Thuộc hồ sơ: ${record.title}` : "Văn bản đang gắn vào một hồ sơ"}
              onClick={() => { if (go) desk.openPage(go.query, go.input, record.title || "Hồ sơ"); }}>
        {record.title || "Hồ sơ"}
      </button>
      {data.ops.attach ? (
        <button type="button" className="px-2 text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
                disabled={disabled || busy} onClick={() => void detach()} title="Gỡ khỏi hồ sơ (văn bản giữ nguyên)" aria-label="Gỡ khỏi hồ sơ">
          ×
        </button>
      ) : null}
    </span>
  );
}
