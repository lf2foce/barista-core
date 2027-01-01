"use client";

import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { useScreenFilters } from "@/components/pages/filter-context";
import { actionClass, Spinner } from "@/components/primitives";
import { cardToneVar } from "@/lib/format";
import type { HeadlinePart, ListItem } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Câu kết luận của thẻ (ui.b_headline). Mẩu có `pick` bấm được khi thẻ đang ở trong một màn: đặt ô lọc của màn, vd sang trang khác của thẻ. */
export function Headline({ parts }: { parts: HeadlinePart[] }) {
  const filters = useScreenFilters();
  const mark = (i: number) => /^[,.;:!?]+/.exec(parts[i]?.text ?? "")?.[0] ?? "";   // dấu câu mở đầu mẩu sau dính vào nút trước nó, không rơi xuống đầu dòng
  const tone = (p: HeadlinePart) => (p.tone === "muted" ? "text-muted-foreground" : undefined);
  return (
    <h2 className="tnum max-w-[46ch] py-1 text-[22px]/8 font-semibold text-balance select-text @min-[620px]:text-[28px]/10">
      {parts.map((p, i) => p.pick && filters ? (
        <span key={i} className="whitespace-nowrap"><button type="button" onClick={() => filters.set(p.pick!.param, p.pick!.value)}
                className="rounded underline decoration-primary/40 decoration-[3px] underline-offset-[6px] outline-none hover:decoration-primary focus-visible:ring-2 focus-visible:ring-ring">{p.text}</button>{mark(i + 1) ? <span className={tone(parts[i + 1])}>{mark(i + 1)}</span> : null}</span>
      ) : <span key={i} className={tone(p)}>{filters && parts[i - 1]?.pick ? p.text.slice(mark(i).length) : p.text}</span>)}
    </h2>
  );
}

/** Vài việc cần quyết (ui.b_list style "decide"): mỗi việc một ô, con số trước, nút làm luôn ở cuối ô. */
export function DecideList({ items, onRun }: { items: ListItem[]; onRun: (item: ListItem) => void }) {
  return (
    <ul className="grid grid-cols-[repeat(auto-fit,minmax(min(230px,100%),1fr))] gap-3">
      {items.map((it, i) => (
        <li key={i} className="flex flex-col rounded-[18px] bg-panel p-4">
          <p className="tnum text-[26px]/8 font-semibold" style={it.tone ? { color: cardToneVar(it.tone) } : undefined}>{it.badge}</p>
          <p className="t14m mt-1.5">{it.title}</p>
          {it.subtitle ? <p className="t14 mt-0.5 text-muted-foreground">{it.subtitle}</p> : null}
          {it.cta ? <div className="mt-auto pt-4"><button type="button" onClick={() => onRun(it)} className={actionClass("primary")}>{it.cta}</button></div> : null}
        </li>
      ))}
    </ul>
  );
}

/** Một hàng gập (ui.fold_row): tên, một câu, bấm mới mở, mở rồi mới vẽ bên trong (biểu đồ cần bề rộng thật). `busy`: phần bên trong đang tải, chưa có gì để mở. */
export function FoldRow({ title, text, busy, children }: { title: string; text: string; busy: boolean; children: React.ReactNode }) {
  const [opened, setOpened] = useState(false);
  const line = "grid grid-cols-[minmax(0,1fr)_16px] items-center gap-x-4 py-3 @min-[620px]:grid-cols-[110px_minmax(0,1fr)_16px]";
  const words = (
    <>
      <span className="t14m">{title}</span>
      <span className="t14 col-start-1 row-start-2 text-muted-foreground @min-[620px]:col-start-2 @min-[620px]:row-start-1 @min-[620px]:text-foreground">{text}</span>
    </>
  );
  if (busy) return <div className={cn(line, "border-t border-hairline")} role="status">{words}<Spinner className="col-start-2 row-span-2 row-start-1 size-3.5 @min-[620px]:col-start-3" /></div>;
  return (
    <details className="group/row border-t border-hairline" onToggle={(e) => setOpened(e.currentTarget.open)}>
      <summary className={cn(line, "cursor-pointer list-none rounded-md outline-none hover:bg-foreground/[0.02] focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden")}>
        {words}
        <ChevronRight className="col-start-2 row-span-2 row-start-1 size-4 text-muted-foreground transition-transform group-open/row:rotate-90 @min-[620px]:col-start-3" aria-hidden />
      </summary>
      {opened ? <div className="flex flex-col gap-4 pt-1 pb-5">{children}</div> : null}
    </details>
  );
}
