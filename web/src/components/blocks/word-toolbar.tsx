"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  AlignCenter, AlignJustify, AlignLeft, AlignRight, ArrowUp, Baseline, Bold, Check, ChevronDown, IndentDecrease, IndentIncrease, Italic, List, ListMinus, ListOrdered, Redo2, Rows3,
  Underline, Undo2,
} from "lucide-react";
import type { ListKind } from "@/components/blocks/word-paste";
import type { PenState, WordPen } from "@/components/blocks/word-pen";
import { Orb } from "@/components/desk/column";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { WordAlign, WordData } from "@/lib/word";
import { cn } from "@/lib/utils";

// Dải công cụ của trình soạn văn bản + thanh nổi cạnh chữ đang bôi đen. Nút sáng lên đúng theo chữ tại con trỏ; bấm nút không lấy tiêu điểm khỏi trang giấy.

const FONTS = ["Times New Roman", "Arial", "Calibri", "Tahoma", "Verdana", "Courier New"];
const SIZES = [8, 9, 10, 11, 12, 13, 14, 16, 18, 20, 24, 28, 36];
const COLORS = ["000000", "7F7F7F", "C00000", "FF0000", "ED7D31", "FFC000", "00B050", "0070C0", "002060", "7030A0"];
const LINES = [1, 1.15, 1.5, 2];
const ALIGNS: { key: WordAlign; title: string; icon: typeof AlignLeft }[] = [
  { key: "left", title: "Căn trái", icon: AlignLeft }, { key: "center", title: "Căn giữa", icon: AlignCenter },
  { key: "right", title: "Căn phải", icon: AlignRight }, { key: "justify", title: "Căn đều hai bên", icon: AlignJustify },
];
const LISTS: { key: ListKind; title: string; icon: typeof List }[] = [
  { key: "bullet", title: "Danh sách dấu chấm (gõ “* ” ở đầu dòng)", icon: List }, { key: "dash", title: "Danh sách gạch đầu dòng (gõ “- ” ở đầu dòng)", icon: ListMinus },
  { key: "number", title: "Danh sách đánh số (gõ “1. ” ở đầu dòng)", icon: ListOrdered },
];
const RING = "outline-none focus-visible:ring-2 focus-visible:ring-ring";
const BTN = cn("grid h-8 min-w-8 shrink-0 place-items-center rounded-lg text-foreground/75 hover:bg-foreground/6 hover:text-foreground disabled:pointer-events-none disabled:opacity-30", RING);
const ON = "bg-primary/12 text-primary hover:bg-primary/18 hover:text-primary";
const PICK = cn("t14 h-8 shrink-0 cursor-default appearance-none rounded-lg bg-transparent px-2 hover:bg-foreground/6", RING);
const keep = (e: React.SyntheticEvent) => e.preventDefault();
const mod = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl+";

function Tool({ title, on, disabled, onPress, children }: { title: string; on?: boolean; disabled?: boolean; onPress: () => void; children: React.ReactNode }) {
  return (
    <button type="button" title={title} aria-label={title} aria-pressed={on} disabled={disabled} className={cn(BTN, on && ON)} onMouseDown={keep} onClick={onPress}>{children}</button>
  );
}

/** Nút mở bảng chọn nhỏ (căn lề, giãn dòng, màu): tự đóng khi chọn xong, trả tiêu điểm về trang giấy. */
function Pick({ title, face, children }: { title: string; face: React.ReactNode; children: (done: () => void) => React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger className={cn(BTN, "inline-flex items-center gap-0.5 px-1.5")} title={title} aria-label={title}>
        {face}<ChevronDown className="size-3 opacity-60" aria-hidden />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-auto gap-0.5 p-1.5" finalFocus={false}>{children(() => setOpen(false))}</PopoverContent>
    </Popover>
  );
}

function Row({ on, onPress, children }: { on: boolean; onPress: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-current={on ? "true" : undefined} onClick={onPress} className={cn("t14 flex min-w-40 items-center gap-2 rounded-lg px-2.5 py-1.5 text-left hover:bg-accent", RING, on && "t14m text-primary")}>
      {children}{on ? <Check className="ml-auto size-3.5" aria-hidden /> : null}
    </button>
  );
}

/** Dải công cụ dài đúng bằng tờ giấy bên dưới (`pageW`: bề ngang khổ giấy, pt) — cùng cách tính với `Fit` trong word-editor.tsx. */
export function WordToolbar({ pen, state, kinds, pageW }: { pen: WordPen | null; state: PenState | null; kinds: WordData["listKinds"]; pageW: number }) {
  const s = state;
  const run = (fn: (p: WordPen) => void) => { if (pen) fn(pen); };
  const fonts = s?.font && !FONTS.includes(s.font) ? [s.font, ...FONTS] : FONTS;
  const sizes = s?.sz && !SIZES.includes(s.sz) ? [...SIZES, s.sz].sort((a, b) => a - b) : SIZES;
  const align = ALIGNS.find((a) => a.key === s?.align) ?? ALIGNS[0];
  const gap = <span className="mx-1 h-4 w-px shrink-0 bg-border" aria-hidden />;
  return (
    <div role="toolbar" aria-label="Định dạng" style={{ "--page": `${(pageW * 96) / 72 + 2}px` } as React.CSSProperties}
         className="no-scrollbar mb-2 flex w-[min(var(--page),calc(100%-3rem))] shrink-0 items-center justify-between gap-0.5 self-center overflow-x-auto rounded-[10px] bg-surface px-1.5 py-1 shadow-[0_1px_2px_rgb(23_22_58/0.08),0_4px_14px_rgb(50_70_160/0.1)] @max-[640px]:w-[calc(100%-1rem)]">
      <Tool title={`Hoàn tác (${mod}Z)`} disabled={!s?.undo} onPress={() => run((p) => p.undo())}><Undo2 className="size-4" /></Tool>
      <Tool title={`Làm lại (${mod}Y)`} disabled={!s?.redo} onPress={() => run((p) => p.redo())}><Redo2 className="size-4" /></Tool>
      {gap}
      <select aria-label="Phông chữ" title="Phông chữ" className={cn(PICK, "w-36 truncate @max-3xl:w-28")} value={s?.font ?? ""} onChange={(e) => run((p) => p.font(e.target.value))}>
        {s?.font ? null : <option value="">Phông chữ</option>}
        {fonts.map((f) => <option key={f} value={f}>{f}</option>)}
      </select>
      <select aria-label="Cỡ chữ" title="Cỡ chữ" className={cn(PICK, "tnum w-14")} value={s?.sz || ""} onChange={(e) => run((p) => p.setSize(Number(e.target.value)))}>
        {s?.sz ? null : <option value="">Cỡ</option>}
        {sizes.map((x) => <option key={x} value={x}>{x}</option>)}
      </select>
      {gap}
      <Tool title={`Đậm (${mod}B)`} on={s?.b} onPress={() => run((p) => p.bold())}><Bold className="size-4" /></Tool>
      <Tool title={`Nghiêng (${mod}I)`} on={s?.i} onPress={() => run((p) => p.italic())}><Italic className="size-4" /></Tool>
      <Tool title={`Gạch chân (${mod}U)`} on={s?.u} onPress={() => run((p) => p.underline())}><Underline className="size-4" /></Tool>
      <Pick title="Màu chữ" face={<span className="relative"><Baseline className="size-4" /><span className="absolute inset-x-0 -bottom-0.5 h-0.5 rounded-full" style={{ background: s?.color === "rgb(0, 0, 0)" ? "currentColor" : s?.color }} /></span>}>
        {(done) => (
          <div className="grid grid-cols-5 gap-1.5 p-1">
            {COLORS.map((hex) => (
              <button key={hex} type="button" aria-label={`Màu ${hex}`} className={cn("size-6 rounded-full border border-border transition-transform hover:scale-110", RING)}
                      style={{ backgroundColor: `#${hex}` }} onClick={() => { run((p) => p.color(hex)); done(); }} />
            ))}
          </div>
        )}
      </Pick>
      {gap}
      {LISTS.filter((l) => kinds.has(l.key)).map((l) => (
        <Tool key={l.key} title={l.title} on={s?.list === l.key} onPress={() => run((p) => p.list(l.key))}><l.icon className="size-4" /></Tool>
      ))}
      <Tool title="Giảm thụt lề (Shift+Tab)" onPress={() => run((p) => p.indent(-1))}><IndentDecrease className="size-4" /></Tool>
      <Tool title="Tăng thụt lề (Tab)" onPress={() => run((p) => p.indent(1))}><IndentIncrease className="size-4" /></Tool>
      {gap}
      <Pick title="Căn lề" face={<align.icon className="size-4" />}>
        {(done) => ALIGNS.map((a) => <Row key={a.key} on={a.key === align.key} onPress={() => { run((p) => p.align(a.key)); done(); }}><a.icon className="size-4" aria-hidden />{a.title}</Row>)}
      </Pick>
      <Pick title="Giãn dòng" face={<Rows3 className="size-4" />}>
        {(done) => LINES.map((x) => (
          <Row key={x} on={s?.line === x} onPress={() => { run((p) => p.line(x)); done(); }}><span className="tnum">{x.toLocaleString("vi-VN", { minimumFractionDigits: 1 })}</span></Row>
        ))}
      </Pick>
    </div>
  );
}

const ASKS = ["Viết trang trọng hơn", "Viết ngắn gọn hơn", "Sửa lỗi chính tả"];
const HELD = "word-ask";   // vệt giữ chỗ bôi đen khi con trỏ đang ở ô nhập (globals.css)

/**
 * Thanh nổi cạnh chữ đang bôi đen: định dạng nhanh và nhờ trợ lý sửa đúng đoạn đó, không rời trang giấy. `box` = vùng cuộn chứa trang giấy.
 * Chỉ hiện khi đã thả chuột / phím và khi thiết bị có con trỏ chính xác (điện thoại đã có thanh chọn của hệ điều hành).
 */
export function SelectionBar({ pen, state, box, busy, onAsk }: {
  pen: WordPen | null; state: PenState | null; box: React.RefObject<HTMLDivElement | null>; busy: boolean; onAsk?: (text: string) => void;
}) {
  const [at, setAt] = useState<{ x: number; y: number; below: boolean } | null>(null);
  const [asking, setAsking] = useState(false);
  const [text, setText] = useState("");
  const bar = useRef<HTMLDivElement>(null);
  const some = state?.some ?? false;

  useEffect(() => {
    const host = box.current;
    if (!host || !pen || !window.matchMedia("(pointer: fine)").matches) return;
    const place = () => {
      const r = pen.range();
      const rect = r && !r.collapsed && String(r).trim() ? r.getBoundingClientRect() : null;
      if (!rect || (!rect.width && !rect.height)) return setAt(null);
      const b = host.getBoundingClientRect();
      const below = rect.top - b.top < 52;
      setAt({ x: Math.min(b.width - 8, Math.max(8, rect.left - b.left + rect.width / 2)), y: (below ? rect.bottom + 8 : rect.top - 8) - b.top + host.scrollTop, below });
    };
    const up = (e: Event) => { if (!bar.current?.contains(e.target as Node)) setTimeout(place, 0); };
    const down = (e: Event) => { if (!bar.current?.contains(e.target as Node)) { setAt(null); setAsking(false); } };
    host.addEventListener("pointerdown", down);
    window.addEventListener("pointerup", up);
    host.addEventListener("keyup", up);
    return () => {
      host.removeEventListener("pointerdown", down);
      window.removeEventListener("pointerup", up);
      host.removeEventListener("keyup", up);
    };
  }, [box, pen]);

  // ô nhập lấy tiêu điểm ⇒ trình duyệt thôi tô chỗ bôi đen: tự tô thay để người dùng còn thấy đang sửa đoạn nào
  useEffect(() => {
    const r = pen?.range();
    const marks = typeof CSS !== "undefined" && "highlights" in CSS ? CSS.highlights : null;
    if (!asking || !r || !marks) return;
    marks.set(HELD, new Highlight(r.cloneRange()));
    return () => { marks.delete(HELD); };
  }, [asking, pen]);

  // giữ thanh nằm trọn trong khung (chữ sát mép trái / phải)
  useLayoutEffect(() => {
    const el = bar.current, host = box.current;
    if (!el || !host || !at) return;
    const half = el.offsetWidth / 2 + 8;
    el.style.left = `${Math.min(host.clientWidth - half, Math.max(half, at.x))}px`;
  }, [at, asking, box]);

  if (!at || (!some && !asking)) return null;
  const ask = (t: string) => {
    if (!t.trim() || busy || !onAsk) return;
    onAsk(t.trim());
    setText("");
    setAsking(false);
    setAt(null);
  };
  return (
    <div ref={bar} role="toolbar" aria-label="Sửa chữ đang chọn"
         className={cn("absolute z-20 flex -translate-x-1/2 flex-col rounded-xl border border-border bg-popover p-1 text-popover-foreground shadow-md", at.below ? "" : "-translate-y-full")}
         style={{ left: at.x, top: at.y }}>
      {asking ? (
        <form className="flex w-80 flex-col gap-1.5 p-1" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
          <span className="flex items-center gap-1.5 rounded-lg bg-surface2 pl-2.5">
            <Orb size={18} />
            <input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="Nhờ trợ lý sửa đoạn này…" aria-label="Nhờ trợ lý sửa đoạn đang chọn"
                   onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setAsking(false); pen?.focus(); } }}
                   className="t14 h-9 min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground" />
            <button type="submit" disabled={!text.trim()} aria-label="Gửi" className={cn("mr-1 grid size-7 place-items-center rounded-full bg-primary text-primary-foreground disabled:opacity-30", RING)}><ArrowUp className="size-4" /></button>
          </span>
          <span className="flex flex-wrap gap-1">
            {ASKS.map((x) => <button key={x} type="button" onClick={() => ask(x)} className={cn("t12 rounded-full border border-hairline px-2.5 py-1 hover:bg-accent", RING)}>{x}</button>)}
          </span>
        </form>
      ) : (
        <div className="flex items-center gap-0.5">
          <Tool title="Đậm" on={state?.b} onPress={() => pen?.bold()}><Bold className="size-4" /></Tool>
          <Tool title="Nghiêng" on={state?.i} onPress={() => pen?.italic()}><Italic className="size-4" /></Tool>
          <Tool title="Gạch chân" on={state?.u} onPress={() => pen?.underline()}><Underline className="size-4" /></Tool>
          {onAsk ? (
            <button type="button" disabled={busy} onMouseDown={keep} onClick={() => setAsking(true)}
                    className={cn("t12m ml-0.5 inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-primary hover:bg-primary/10 disabled:opacity-40", RING)}>
              <Orb size={16} />Nhờ trợ lý
            </button>
          ) : null}
        </div>
      )}
    </div>
  );
}
