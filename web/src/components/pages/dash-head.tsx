"use client";

import { ChevronDown, Pencil, Share2, SlidersHorizontal, Sparkles, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { LayoutOptions } from "./dashboard-look";
import { useDesk } from "@/components/desk/desk-context";
import { actionClass } from "@/components/primitives";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import type { CardPage } from "@/lib/types";
import { cn } from "@/lib/utils";

/** MỘT nút sửa cho cả dashboard: nhờ AI, sửa bằng tay, chia sẻ nằm bên trong — trước đây bốn lối sửa đứng rải rác trên đầu trang. */
export function EditMenu({ onHand, onAsk, share, onChanged }: { onHand?: () => void; onAsk?: () => void; share?: CardPage["actions"][number]; onChanged?: () => void }) {
  const desk = useDesk();
  if (!onHand && !onAsk && !share) return null;
  const item = "t14 min-h-9 gap-2 px-2.5";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className={actionClass("default")} aria-label="Sửa dashboard">
        <Pencil className="size-3.5" aria-hidden />
        <span className="max-sm:sr-only">Sửa</span>
        <ChevronDown className="size-3.5 text-muted-foreground" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60">
        {onAsk ? <DropdownMenuItem className={item} onClick={onAsk}><Sparkles className="size-4 text-primary" aria-hidden />Nhờ AI sửa</DropdownMenuItem> : null}
        {onHand ? <DropdownMenuItem className={item} onClick={onHand}><SlidersHorizontal className="size-4" aria-hidden />Tự sắp xếp, chọn số</DropdownMenuItem> : null}
        {share ? <DropdownMenuItem className={item} onClick={() => desk.openForm(share, { onDone: onChanged })}><Share2 className="size-4" aria-hidden />{share.title}</DropdownMenuItem> : null}
        <LayoutOptions />
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Đầu trang của dashboard tự dựng: tên + bộ lọc + nút trên một hàng, rồi tới tab, rồi câu kết luận máy chủ tính từ số. Con số đứng ngay sau đó. */
export function DashHead({ page, title, controls, buttons, tabs, summary = true }: { page: CardPage; summary?: boolean; title: boolean; controls?: ReactNode; buttons?: ReactNode; tabs?: ReactNode }) {
  const dash = page.dash;
  return (
    <header className="flex flex-col gap-3">
      {title || controls || buttons ? (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
          {title ? (
            <div className="min-w-0 flex-1 basis-[220px]">
              <h2 className="t20 [overflow-wrap:anywhere]">{page.title}</h2>
              {dash?.note ? <p className="t12 text-muted-foreground">{dash.note}</p> : null}
            </div>
          ) : null}
          <div className="flex flex-wrap items-center gap-2">{controls}{buttons}</div>
        </div>
      ) : null}
      {tabs}
      {summary && dash?.headline.length ? (
        <div className="report-summary flex flex-col gap-0.5" aria-label="Điểm chính">
          {dash.headline.map((h, i) => (
            <p key={h.text} className={cn("flex items-start gap-1.5 select-text", i === 0 ? "t16" : "t14 text-muted-foreground")}>
              {h.tone === "bad" ? <TriangleAlert className="mt-[3px] size-4 shrink-0 text-bad" aria-label="Cần chú ý" /> : null}
              {h.text}
            </p>
          ))}
        </div>
      ) : null}
    </header>
  );
}
