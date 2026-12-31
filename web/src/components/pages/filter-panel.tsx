"use client";

import { ChevronDown, ListFilter, X } from "lucide-react";
import { useState } from "react";
import { chipText, choices, cleared, isActive, isFlat, isShown, offered, picked } from "@/lib/filter-layout";
import { text } from "@/lib/format";
import type { FieldSpec, Input, Json, Option } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useMedia } from "@/hooks/use-media";
import { actionClass } from "@/components/primitives";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

type Apply = (next: Record<string, Json | undefined>) => void;

/**
 * Nút "Bộ lọc" kiểu iOS (anh Anh chốt 31/12/2026): mở ra là thấy hết lựa chọn, bày phẳng thành nút; chạm nút nào nút đó sáng và màn lọc ngay, không
 * có bước "Áp dụng". Máy tính: khung thả xuống; điện thoại: tấm trượt từ dưới lên. Ô không bày phẳng được (ngày, số, dự án, nhân viên) do `render` vẽ.
 */
/** `compact`: đứng cạnh ô tìm trên điện thoại ⇒ chỉ biểu tượng và số điều kiện đang bật. */
export function FilterPanel({ fields, values, options, open, onOpenChange, onApply, render, compact = false }: {
  compact?: boolean;
  fields: FieldSpec[];
  values: Input;
  options: Record<string, Option[]>;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onApply: Apply;
  render: (f: FieldSpec) => React.ReactNode;
}) {
  const phone = useMedia("(max-width: 639px)");
  const count = fields.filter((f) => isActive(f, values[f.key])).length;
  const groups = [...new Set(fields.flatMap((f) => f.group ?? []))];
  const row = (f: FieldSpec) => {
    const list = f.options ?? options[f.key];
    return (
      <div key={f.key} role="group" aria-label={f.label} className="flex flex-col gap-1.5 py-2.5 sm:flex-row sm:gap-3">
        <span className="t14 shrink-0 text-muted-foreground sm:w-28 sm:pt-1.5">{f.label}</span>
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
          {isFlat(f, list) ? <Choices items={choices(f, list)} value={text(values[f.key])} onPick={(v) => onApply({ [f.key]: picked(f, v) })} /> : render(f)}
        </div>
      </div>
    );
  };
  const body = (
    <>
      <div className="flex min-h-0 flex-col divide-y divide-hairline overflow-y-auto">
        {offered(fields, values).filter((f) => !f.group).map(row)}
        {groups.map((g) => {
          const own = fields.filter((f) => f.group === g);
          return (
            <Fold key={g} title={g} start={!fields.some((f) => !f.group) || own.some((f) => isActive(f, values[f.key]))}>{own.map(row)}</Fold>
          );
        })}
      </div>
      <div className="flex shrink-0 items-center gap-2 border-t border-hairline pt-3">
        <button type="button" disabled={!count} onClick={() => onApply(Object.fromEntries(fields.map((f) => [f.key, cleared(f)])))}
                className="t14m rounded-md px-1 text-primary outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:text-muted-foreground/60">Xoá lọc</button>
        <span className="flex-1" />
        <button type="button" onClick={() => onOpenChange(false)} className={actionClass("primary")}>Xong</button>
      </div>
    </>
  );
  const trigger = (
    <>
      <ListFilter className={compact ? "size-4" : "size-3.5"} aria-hidden />
      {compact ? null : "Bộ lọc"}
      {count ? <span className="t12m tnum grid min-w-5 place-items-center rounded-full bg-primary px-1.5 text-primary-foreground">{count}</span> : null}
    </>
  );
  const label = count ? `Bộ lọc, ${count} đang bật` : "Bộ lọc";
  if (phone) {
    return (
      <>
        <button type="button" className={cn(actionClass("default"), compact && "h-9 min-w-9 shrink-0 px-2", count && "border-primary/50")} onClick={() => onOpenChange(true)} aria-label={label} aria-haspopup="dialog">{trigger}</button>
        <Dialog open={open} onOpenChange={onOpenChange}>
          {/* tấm trượt từ dưới lên: rộng hết màn, bo hai góc trên, cao tối đa 85% — ngón cái với tới "Xong" */}
          <DialogContent showCloseButton={false}
                         className="top-auto bottom-0 left-0 flex max-h-[85vh] max-w-none translate-x-0 translate-y-0 flex-col gap-3 rounded-none rounded-t-2xl p-4 pb-[max(16px,env(safe-area-inset-bottom))] sm:max-w-none">
            <DialogTitle className="t16">Bộ lọc</DialogTitle>
            <DialogDescription className="sr-only">Chạm một lựa chọn để lọc ngay</DialogDescription>
            {body}
          </DialogContent>
        </Dialog>
      </>
    );
  }
  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger className={cn(actionClass("default"), count && "border-primary/50")} aria-label={label}>{trigger}</PopoverTrigger>
      <PopoverContent align="start" className="max-h-[min(70vh,600px)] w-[min(600px,calc(100vw-2rem))] gap-3 rounded-2xl p-4 pt-2">
        {body}
      </PopoverContent>
    </Popover>
  );
}

/** Các lựa chọn của một điều kiện: nút đang chọn sáng xanh, "Tất cả" (không lọc) chỉ xanh nhạt để mắt thấy ngay chỗ đang lọc thật. */
function Choices({ items, value, onPick }: { items: Option[]; value: string; onPick: (v: string) => void }) {
  return (
    <>
      {items.map((o) => {
        const on = o.value === value;
        return (
          <button key={o.value} type="button" aria-pressed={on} onClick={() => onPick(o.value)}
                  className={cn("t14 h-8 max-w-full truncate rounded-full px-3 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring max-sm:h-9",
                    !on ? "bg-foreground/5 text-foreground hover:bg-foreground/10" : o.value ? "bg-primary text-primary-foreground" : "bg-primary/10 text-primary")}>{o.label}</button>
        );
      })}
    </>
  );
}

function Fold({ title, start, children }: { title: string; start: boolean; children: React.ReactNode }) {
  const [open, setOpen] = useState(start);
  return (
    <section>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="t14m flex w-full items-center justify-between rounded-md py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring">
        {title}
        <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open ? <div className="divide-y divide-hairline border-t border-hairline">{children}</div> : null}
    </section>
  );
}

/** Điều kiện đang dùng thành nhãn cạnh nút Bộ lọc: bấm ⇒ mở bộ lọc để sửa. Xám = giá trị đặt sẵn của màn; xanh = người xem đã đổi, có × để về như cũ. */
export function FilterChips({ fields, values, options, onEdit, onApply }: {
  fields: FieldSpec[];
  values: Input;
  options: Record<string, Option[]>;
  onEdit: () => void;
  onApply: Apply;
}) {
  const shown = fields.filter((f) => isShown(f, values[f.key]));
  const on = shown.filter((f) => isActive(f, values[f.key]));
  if (!shown.length) return null;
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-1.5" aria-label="Điều kiện đang lọc">
      {shown.map((f) => {
        const mine = on.includes(f);
        const t = chipText(f, values[f.key], f.options ?? options[f.key]);
        return (
          <span key={f.key} className={cn("t14 inline-flex h-8 max-w-full items-center rounded-full", mine ? "bg-primary/10 text-primary" : "bg-foreground/5 text-foreground/80")}>
            <button type="button" onClick={onEdit} className={cn("min-w-0 truncate rounded-full py-1 pl-3 outline-none focus-visible:ring-2 focus-visible:ring-ring", mine ? "pr-1" : "pr-3")} title={`Sửa: ${t}`}>{t}</button>
            {mine ? <button type="button" onClick={() => onApply({ [f.key]: cleared(f) })} className="mr-1 grid size-6 shrink-0 place-items-center rounded-full outline-none hover:bg-primary/15 focus-visible:ring-2 focus-visible:ring-ring" aria-label={`Bỏ lọc ${f.label}`}>
              <X className="size-3" aria-hidden />
            </button> : null}
          </span>
        );
      })}
      {on.length > 1 ? (
        <button type="button" onClick={() => onApply(Object.fromEntries(on.map((f) => [f.key, cleared(f)])))} className="t12m rounded px-1 text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">Xoá lọc</button>
      ) : null}
    </div>
  );
}
