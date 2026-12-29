"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { BookOpen, Download, Ellipsis, ListChecks, Maximize2, Minimize2, Printer, RefreshCw, Users } from "lucide-react";
import { findGaps, paintGaps, selectNextGap } from "@/components/blocks/word-gaps";
import { ChangesButton, PILL, RecordPill, SendButton, VersionsButton, type Notify } from "@/components/blocks/word-menus";
import { WordPen, type PenState } from "@/components/blocks/word-pen";
import { WordSaver, type SaveState } from "@/components/blocks/word-saver";
import { focusBlock, Sheet } from "@/components/blocks/word-sheet";
import { ShareDialog } from "@/components/blocks/share-dialog";
import { SelectionBar, WordToolbar } from "@/components/blocks/word-toolbar";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { api } from "@/lib/api";
import { saveBlob } from "@/lib/download";
import { newKey } from "@/lib/idempotency";
import { buildOps, indexParas, remapRevisions, type WordData } from "@/lib/word";
import { cn } from "@/lib/utils";

/** Chạy một truy vấn và lấy khối `word` của trang trả về (không có ⇒ null). */
export async function loadWord(query: string, input: Record<string, string>): Promise<WordData | null> {
  const page = await api.query(query, input);
  const b = page.kind === "card" ? page.blocks.find((x) => x.type === "word") : undefined;
  return b?.type === "word" ? b : null;
}

/** Điều khiển trình soạn từ BÊN NGOÀI (màn Văn bản — trợ lý bên trái). `write` = một bước hoàn tác; `commit` = chốt thành một phiên bản. */
export type WordHandle = {
  sheet: () => HTMLDivElement | null; range: () => Range | null; write: <T>(fn: () => T) => T; commit: (note?: string) => Promise<boolean>; rename: (title: string) => void;
};

const STATUS: Record<SaveState, string> = { saved: "Đã tự lưu", dirty: "Đang lưu…", saving: "Đang lưu…", error: "Chưa lưu được", conflict: "Có bản mới hơn" };
const RING = "outline-none focus-visible:ring-2 focus-visible:ring-ring";
const countWords = (el: HTMLElement | null): number => (el?.innerText.match(/\S+/g) ?? []).length;

/**
 * TRÌNH SỬA văn bản Word (0227): tờ giấy vẽ từ mô hình máy chủ đọc trong file gốc, `WordPen` lo việc gõ, `WordSaver` tự lưu. Trang giấy chỉ vẽ lại khi nội
 * dung đến từ nơi khác (khôi phục bản cũ, nhận / bỏ thay đổi, tải lại) — lưu không bao giờ vẽ lại.
 */
export function WordEditor({ initial, notify, handleRef, lead, trail, onReview, reviewRefs = 0, onAsk, busy = false, onTitle, maximize, assistant, sheetClass, aside }: {
  initial: WordData; notify: Notify; handleRef?: React.RefObject<WordHandle | null>;
  /** Nút đặt ĐẦU hàng (☰, quay lại) và CUỐI hàng (nút của khung chứa). */
  lead?: React.ReactNode; trail?: React.ReactNode;
  /** Nút "Rà soát" — nơi chứa chạy rà soát (kết quả hiện ở cột trò chuyện). `reviewRefs`: số tài liệu tham chiếu đang tích ⇒ rà soát kiêm đối chiếu. */
  onReview?: () => void; reviewRefs?: number;
  /** Nhờ trợ lý sửa đoạn đang bôi đen, ngay tại trang giấy. */
  onAsk?: (text: string) => void; busy?: boolean;
  onTitle?: (title: string) => void;
  /** Màn phóng to được (màn Soạn thảo trọn khung): giữ nguyên giao diện, chỉ ẩn thanh bên và cột menu. */
  maximize?: { on: boolean; toggle: () => void };
  /** Ngăn đứng cạnh trang giấy (trợ lý), nút gọi lại khi ngăn đang ẩn, và lớp thêm cho ngăn giấy (màn hẹp: một ngăn một lúc). */
  aside?: React.ReactNode; assistant?: React.ReactNode; sheetClass?: string;
}) {
  const [data, setData] = useState(initial);      // mô hình đang vẽ trên trang giấy
  const [drawn, setDrawn] = useState(0);
  const [title, setTitle] = useState(initial.title);
  const [sharing, setSharing] = useState(false);
  const [save, setSave] = useState<{ state: SaveState; error: string }>({ state: "saved", error: "" });
  const [state, setState] = useState<PenState | null>(null);
  const [pen, setPen] = useState<WordPen | null>(null);
  const [words, setWords] = useState(0);
  const [gaps, setGaps] = useState(0);   // số chỗ "……" còn phải điền
  const sheet = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const saver = useRef<WordSaver | null>(null);
  const said = useRef(notify);
  useEffect(() => { said.current = notify; }, [notify]);

  // useLayoutEffect: lúc rời văn bản phải đọc chữ khi trang giấy CÒN trên màn (cỡ / phông đọc từ kiểu đã tính)
  useLayoutEffect(() => {
    const el = sheet.current;
    if (!el) return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const count = (wait: number) => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        setWords(countWords(el));
        const open = data.editable ? findGaps(el) : [];
        setGaps(open.length);
        paintGaps(open);
      }, wait);
    };
    count(0);
    if (!data.editable) return () => { if (timer) clearTimeout(timer); };
    const paras = indexParas(data.blocks);
    const p: WordPen = new WordPen(el, data, { change: () => { s.touch(); count(400); }, state: setState, save: () => void s.flush(), say: (t) => said.current(t, true) });
    const s = new WordSaver(data, () => buildOps(paras, p.segments()), (st, error) => setSave({ state: st, error }));
    saver.current = s;
    setPen(p);
    const hidden = () => { if (document.visibilityState === "hidden") void s.flush(); };
    const unload = (e: BeforeUnloadEvent) => { if (s.pending) e.preventDefault(); };
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("beforeunload", unload);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("beforeunload", unload);
      if (timer) clearTimeout(timer);
      paintGaps([]);
      s.leave();
      p.destroy();
    };
  }, [data]);

  const reload = useCallback(async () => {
    const next = await loadWord(data.ops.view, { document_id: data.documentId }).catch(() => null);
    if (!next) return said.current("Không tải lại được văn bản", true);
    saver.current?.drop();
    setSave({ state: "saved", error: "" });
    setState(null);
    setTitle(next.title);
    setData(next);
    setDrawn((n) => n + 1);
  }, [data.documentId, data.ops.view]);

  const renameRef = useRef<(next: string) => Promise<void>>(async () => undefined);
  useEffect(() => { renameRef.current = rename; });
  const commit = useCallback(async (note?: string) => (saver.current ? saver.current.commit(note) : true), []);

  useEffect(() => {
    if (!handleRef) return;
    handleRef.current = { sheet: () => sheet.current, range: () => pen?.range() ?? null, write: (fn) => (pen ? pen.write(fn) : fn()), commit, rename: (t) => void renameRef.current(t) };
    return () => { handleRef.current = null; };
  }, [handleRef, pen, commit]);

  /** Chốt thứ đang sửa rồi tìm lại đúng các thay đổi người dùng bấm trong phiên bản vừa chốt (mã theo file, có thể đã dịch chỗ). */
  async function settle(ids: string[]) {
    if (!(await commit())) return null;
    const now = await loadWord(data.ops.view, { document_id: data.documentId });
    if (!now) return null;
    const moved = remapRevisions(data.revisions, now.revisions, ids);
    if (ids.length && !moved.length) {   // danh sách rỗng nghĩa là "tất cả" ⇒ không bao giờ gửi rỗng thay cho thứ không tìm thấy
      notify("Chỗ sửa này vừa đổi — tải lại rồi thử lại", true);
      return null;
    }
    return { version: now.version, ids: moved };
  }

  async function rename(next: string) {
    const name = next.trim();
    if (!name || name === title) return;
    const old = title;
    setTitle(name);
    const r = await api.command(data.ops.rename, { document_id: data.documentId, title: name }, newKey()).catch(() => null);
    if (r?.status === "ok") onTitle?.(name);
    else {
      setTitle(old);
      notify(r?.error || "Không đổi được tên", true);
    }
  }

  async function download() {
    try {
      await saver.current?.flush();
      saveBlob(await api.download(data.docxUrl), `${title}.docx`);
    } catch (e) {
      notify(e instanceof Error ? e.message : "Không tải được file", true);
    }
  }

  /** Bản in: mở thẻ trước (trình duyệt chỉ cho mở lúc bấm), cất chữ đang gõ rồi mới nạp bản in. */
  async function print() {
    const tab = window.open("", "_blank");
    await saver.current?.flush();
    if (tab) tab.location.href = `/api/core${data.pdfUrl}`;
  }

  const wrong = save.state === "error" || save.state === "conflict";
  const status = !data.editable ? "Đã cất, chỉ xem" : busy ? "Trợ lý đang viết…" : STATUS[save.state];
  const changes = data.revisions.length > 0 || data.comments.some((c) => !c.done);
  const plain = cn("t14m inline-flex h-9 shrink-0 items-center gap-2 rounded-xl px-2.5 hover:bg-foreground/6 disabled:opacity-50", RING);
  return (
    <div className="@container flex h-full min-h-0 min-w-0 flex-1 flex-col">
      <header className="flex h-16 shrink-0 items-center gap-2.5 pr-3 pl-4 @max-xl:h-auto @max-xl:flex-wrap @max-xl:gap-y-1 @max-xl:pt-3.5 @max-xl:pb-2">
        {lead}
        {assistant}
        <div className="flex min-w-0 flex-1 items-center gap-2.5 @max-3xl:flex-col @max-3xl:items-start @max-3xl:gap-0">
          <Title value={title} editable={data.editable && !!data.ops.rename} onRename={(t) => void rename(t)} />
          <p className={cn("t12 flex shrink-0 items-center gap-2 whitespace-nowrap @max-3xl:px-1.5", wrong ? "text-bad" : "text-muted-foreground")}>
            <span role="status" title={`${words.toLocaleString("vi-VN")} từ`}>{status}</span>
            {gaps ? (
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { if (sheet.current) selectNextGap(sheet.current); }} title="Tới chỗ cần điền tiếp theo"
                      className={cn("t12m rounded-full bg-[#ffe9b8] px-2 py-0.5 text-[#7a4d00] hover:bg-[#ffdf98]", RING)}>Còn {gaps} chỗ cần điền</button>
            ) : null}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-0.5 @max-xl:w-full">
          {changes ? <ChangesButton data={data} settle={settle} notify={notify} onResolved={reload} onFocusBlock={(id) => focusBlock(sheet.current, id)} /> : null}
          {data.record ? <span className="@max-5xl:hidden"><RecordPill data={data} onDetached={() => void commit().then((ok) => (ok ? reload() : undefined))} notify={notify} /></span> : null}
          {onReview && data.editable ? (
            <button type="button" onClick={onReview} disabled={busy} aria-label="Rà soát" className={plain}
                    title={`Rà soát văn bản (hoặc đoạn đang bôi đen): chính tả, câu chữ, số liệu lệch nhau${reviewRefs ? ` — và đối chiếu với ${reviewRefs} tài liệu tham chiếu đang tích` : ""}`}>
              <ListChecks className="size-[18px]" /><span className="@max-4xl:hidden">Rà soát</span>
              {reviewRefs ? <span className="t12m inline-flex items-center gap-0.5 rounded-full bg-primary/15 px-1.5 py-px text-primary" aria-label={`đối chiếu ${reviewRefs} tài liệu`}><BookOpen className="size-3" aria-hidden />{reviewRefs}</span> : null}
            </button>
          ) : null}
          <button type="button" className={cn(plain, "@max-xl:hidden")} onClick={() => void download()} title="Tải file Word" aria-label="Tải file Word"><Download className="size-[18px]" /><span className="@max-4xl:hidden">Tải về</span></button>
          <span className="inline-flex h-9 items-center [&>button]:rounded-xl">
            {data.share && data.ops.send ? <SendButton op={data.ops.send} documentId={data.documentId} targets={data.share.targets} commit={commit} notify={notify} /> : null}
            <VersionsButton documentId={data.documentId} ops={data.ops} commit={commit} onRestored={reload} notify={notify} />
            <More onPrint={() => void print()} onDownload={() => void download()} maximize={maximize} />
          </span>
          {data.kind ? (
            <button type="button" onClick={() => void commit().then((ok) => { if (ok) setSharing(true); })} title="Chia sẻ cho đồng nghiệp hoặc khách" aria-label="Chia sẻ"
                    className={cn("t14m ml-1 inline-flex h-9 shrink-0 @max-xl:ml-auto items-center gap-2 rounded-xl bg-primary px-3 text-primary-foreground hover:bg-primary/90", RING)}>
              <Users className="size-4" aria-hidden /><span className="@max-3xl:hidden">Chia sẻ</span>
            </button>
          ) : null}
          {sharing ? <ShareDialog kind={data.kind} id={data.documentId} onClose={() => setSharing(false)} /> : null}
          {trail}
        </div>
      </header>
      {wrong ? (
        <div role="alert" className="t14 mx-3 mb-2 flex shrink-0 items-center gap-3 rounded-xl bg-surface px-4 py-2 text-bad">
          <span className="min-w-0 flex-1">{save.state === "conflict" ? "Văn bản vừa được sửa ở nơi khác nên chữ mới gõ ở đây chưa được lưu. Chép lại phần cần giữ, rồi tải lại để sửa tiếp trên bản mới." : save.error}</span>
          {save.state === "conflict"
            ? <button type="button" className={cn("t14m inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 hover:bg-bad/10", RING)} onClick={() => void reload()}><RefreshCw className="size-4" />Tải lại</button>
            : <button type="button" className={cn("t14m shrink-0 rounded-md px-2 py-1 hover:bg-bad/10", RING)} onClick={() => void saver.current?.flush()}>Lưu lại</button>}
        </div>
      ) : null}
      <div className="flex min-h-0 flex-1">
        {aside}
        <div className={cn("@container flex min-h-0 min-w-0 flex-1 flex-col", sheetClass)}>
          {data.editable ? <WordToolbar pen={pen} state={state} kinds={data.listKinds} pageW={data.page.w} /> : null}
          <div ref={box} className="relative min-h-0 flex-1 overflow-auto">
            <Fit width={data.page.w}><Sheet key={drawn} data={data} sheetRef={sheet} /></Fit>
            <SelectionBar key={`bar${drawn}`} pen={pen} state={state} box={box} busy={busy} onAsk={onAsk} />
          </div>
        </div>
      </div>
    </div>
  );
}

/** Tên văn bản: bấm vào là sửa tại chỗ (Enter / bấm ra ngoài = đổi, Esc = thôi). */
function Title({ value, editable, onRename }: { value: string; editable: boolean; onRename: (title: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  if (draft === null) {
    return (
      <button type="button" disabled={!editable} onClick={() => setDraft(value)} title={editable ? "Đổi tên văn bản" : value}
              className={cn("t16 block max-w-full truncate rounded-md px-1.5 text-left enabled:hover:bg-foreground/6", RING)}>{value}</button>
    );
  }
  const done = (keep: boolean) => {
    if (keep) onRename(draft);
    setDraft(null);
  };
  return (
    <input autoFocus value={draft} maxLength={200} aria-label="Tên văn bản" onChange={(e) => setDraft(e.target.value)} onFocus={(e) => e.target.select()} onBlur={() => done(true)}
           onKeyDown={(e) => {
             if (e.nativeEvent.isComposing) return;
             if (e.key === "Enter") e.currentTarget.blur();
             if (e.key === "Escape") { e.stopPropagation(); done(false); }
           }}
           className="t16 block w-full max-w-96 rounded-md bg-field px-1.5 outline-none ring-2 ring-ring/40" />
  );
}

/** Nút "…": bản in, tải file, phóng to. */
function More({ onPrint, onDownload, maximize }: { onPrint: () => void; onDownload: () => void; maximize?: { on: boolean; toggle: () => void } }) {
  const [open, setOpen] = useState(false);
  const row = cn("t14 flex items-center gap-2 rounded-lg px-2.5 py-2 text-left hover:bg-accent", RING);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger className={PILL} title="Thêm" aria-label="Thêm"><Ellipsis className="size-4" /></PopoverTrigger>
      <PopoverContent align="end" className="w-48 gap-0.5 p-1.5">
        <button type="button" className={row} onClick={() => { setOpen(false); onPrint(); }}><Printer className="size-4" aria-hidden />Bản in (PDF)</button>
        <button type="button" className={row} onClick={() => { setOpen(false); onDownload(); }}><Download className="size-4" aria-hidden />Tải file Word</button>
        {maximize ? (
          <button type="button" className={row} aria-pressed={maximize.on} onClick={() => { setOpen(false); maximize.toggle(); }}>
            {maximize.on ? <Minimize2 className="size-4" aria-hidden /> : <Maximize2 className="size-4" aria-hidden />}{maximize.on ? "Thu nhỏ" : "Phóng to"}
          </button>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}

const PHONE = 640;

/** Trang giấy trong khung: rộng ⇒ đúng khổ, có lề quanh; hẹp hơn khổ giấy ⇒ thu nhỏ đều; điện thoại ⇒ chữ giữ cỡ thật và chảy theo bề ngang (đọc và gõ được). */
function Fit({ width, children }: { width: number; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState({ zoom: 1, fluid: false });
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => {
      const room = el.clientWidth;
      const fluid = room < PHONE;
      const zoom = fluid ? 1 : Math.min(1, (room - 48) / ((width * 96) / 72 + 2));
      setFit((f) => (f.zoom === zoom && f.fluid === fluid ? f : { zoom, fluid }));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [width]);
  return (
    <div ref={box} className={fit.fluid ? "word-fluid min-h-full bg-white" : "px-6 pt-3 pb-10"}>
      <div className={fit.fluid ? "" : "mx-auto w-fit"} style={{ zoom: fit.zoom }}>{children}</div>
    </div>
  );
}
