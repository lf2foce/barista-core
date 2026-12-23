"use client";

import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { bareMonth, toneVar, weeksOf } from "@/lib/calendar";
import { decodeCalendarMonth } from "@/lib/decode";
import type { CalendarData, CalendarMonth, CalendarNav } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Lịch tháng đang xem: theo ngày của màn, lật được sang tháng khác mà chưa đổi ngày. Lịch trơn hiện ngay, chấm màu + ghi chú ngày tới sau; hỏng ⇒ vẫn còn lịch trơn.
 *  `stamp` đổi (màn vừa tải lại sau khi thêm / dời lịch) ⇒ hỏi lại. */
export function useMonth(link: CalendarNav["month"], day: string, stamp: unknown): { month: CalendarMonth; show: (on: string) => void } {
  const [at, setAt] = useState({ day, on: day });
  if (at.day !== day) setAt({ day, on: day });
  const on = at.day === day ? at.on : day;
  const [got, setGot] = useState<{ who: string; month: CalendarMonth } | null>(null);
  const who = link ? JSON.stringify(link) : "";
  const first = `${on.slice(0, 7)}-01`;
  useEffect(() => {
    if (!who) return;
    let alive = true;
    const l = JSON.parse(who) as NonNullable<CalendarNav["month"]>;
    api.queryRaw<unknown>(l.query, { ...l.input, on: first }).then((r) => {
      const month = decodeCalendarMonth(r);
      if (alive && month) setGot({ who, month });
    }, () => {});
    return () => { alive = false; };
  }, [who, first, stamp]);
  return { month: got && got.who === who && got.month.month === on.slice(0, 7) ? got.month : bareMonth(on), show: (d) => setAt({ day, on: d }) };
}

const HEADS = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"];

/** LỊCH THÁNG của màn Lịch. Màn rộng: ngăn trái, đủ tháng. Màn hẹp: `folded` chỉ còn tuần đang xem, bấm tên tháng để mở. */
export function MonthPane({ month, block, onPick, onShow, folded, onFold, tools }: {
  month: CalendarMonth; block: CalendarData; onPick: (day: string) => void; onShow: (on: string) => void; folded?: boolean; onFold?: () => void; tools?: React.ReactNode;
}) {
  const inRange = (d: string) => block.start <= d && d <= block.end;
  const weeks = weeksOf(month.days).filter((w) => !folded || w.some((d) => d.on === block.start));
  return (
    <section aria-label="Lịch tháng" className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between">
        {onFold ? (
          <button type="button" onClick={onFold} aria-expanded={!folded} className="t16 inline-flex h-9 items-center gap-0.5 rounded-full pr-1 pl-1 font-semibold whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-ring">
            {month.title}<ChevronDown className={cn("size-4 text-muted-foreground transition-transform", !folded && "rotate-180")} aria-hidden />
          </button>
        ) : <h3 className={cn("pl-1 whitespace-nowrap", tools ? "t16 font-semibold" : "t20")}>{month.title}</h3>}
        <div className="flex items-center gap-2">
          {folded ? null : (
          <div className="flex">
            <RoundButton label="Tháng trước" onClick={() => onShow(month.prev)}><ChevronLeft className="size-[18px]" /></RoundButton>
            <RoundButton label="Tháng sau" onClick={() => onShow(month.next)}><ChevronRight className="size-[18px]" /></RoundButton>
          </div>
          )}
          {tools}
        </div>
      </div>
      <div className="grid grid-cols-7" aria-hidden>
        {HEADS.map((h, i) => <span key={h} className={cn("t12m text-center text-[11px]", i > 4 ? "text-muted-foreground/70" : "text-muted-foreground")}>{h}</span>)}
      </div>
      <div className="flex flex-col gap-0.5">
        {weeks.map((w) => (
          // tuần / danh sách: tô một dải các ngày đang xem ở bên phải, như dải chọn của app lịch
          <div key={w[0].on} className="grid grid-cols-7">
            {w.map((d, i) => {
              const picked = block.view === "day" && d.on === block.start;
              const band = block.view !== "day" && inRange(d.on);
              const today = d.on === block.today;
              const outside = !folded && d.on.slice(0, 7) !== month.month;
              const say = [`Ngày ${Number(d.on.slice(8))} tháng ${Number(d.on.slice(5, 7))}`, d.count ? `${d.count} mục` : "", d.note?.name || d.note?.label].filter(Boolean).join(", ");
              return (
                <button key={d.on} type="button" onClick={() => onPick(d.on)} aria-label={say} aria-current={today ? "date" : undefined} aria-pressed={picked} title={[d.note?.name, d.note?.label].filter(Boolean).join(" · ") || undefined}
                        className={cn("group relative flex h-[50px] flex-col items-center outline-none", outside && "opacity-35",
                                      band && "bg-primary/8", band && (i === 0 || d.on === block.start) && "rounded-l-2xl", band && (i === 6 || d.on === block.end) && "rounded-r-2xl")}>
                  <span className={cn("grid size-10 place-content-center rounded-full text-center transition-colors group-focus-visible:ring-2 group-focus-visible:ring-ring",
                                      picked ? (today ? "bg-bad text-white" : "bg-foreground text-background") : today ? "text-bad" : "group-hover:bg-accent", !picked && !today && d.off && "text-muted-foreground")}>
                    <span className={cn("tnum text-[16px] leading-[18px]", (picked || today) && "font-semibold")}>{Number(d.on.slice(8))}</span>
                    {d.note ? (
                      <span className={cn("tnum text-[10px] leading-[11px]", picked ? "opacity-85" : d.note.name ? "font-medium text-bad" : d.note.strong ? "font-medium text-foreground" : "text-muted-foreground")}>{d.note.short}</span>
                    ) : null}
                  </span>
                  <span className="mt-0.5 flex h-[5px] gap-[3px]" aria-hidden>
                    {d.tones.map((t) => <span key={t} className="size-[5px] rounded-full" style={{ background: toneVar(t) }} />)}
                  </span>
                </button>
              );
            })}
          </div>
        ))}
      </div>
    </section>
  );
}

export function RoundButton({ label, onClick, disabled, children, className }: { label: string; onClick: () => void; disabled?: boolean; children: React.ReactNode; className?: string }) {
  return (
    <button type="button" aria-label={label} title={label} onClick={onClick} disabled={disabled}
            className={cn("grid size-9 shrink-0 place-items-center rounded-full text-primary outline-none transition-colors hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40", className)}>
      {children}
    </button>
  );
}
