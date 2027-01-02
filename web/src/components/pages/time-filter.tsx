"use client";

import { Check, ChevronDown } from "lucide-react";
import { useState } from "react";
import { byDays, isCustom, timeChoices, timeText, type TimeFields } from "@/lib/filter-layout";
import { text } from "@/lib/format";
import type { Input, Json } from "@/lib/types";
import { cn } from "@/lib/utils";
import { DatePicker } from "@/components/forms/date-picker";
import { actionClass } from "@/components/primitives";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

/** MỘT nút chọn thời gian cho mọi màn: kỳ có sẵn bấm là xem; "Chọn ngày…" mở hai ô ngày ngay tại chỗ. */
export function TimeFilter({ time, values, onApply }: { time: TimeFields; values: Input; onApply: (next: Record<string, Json | undefined>) => void }) {
  const [open, setOpen] = useState(false);
  const title = time.pick?.label ?? "Thời gian";
  const shown = timeText(time, values);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger className={cn(actionClass("default"), "min-w-0 max-sm:h-9")} aria-label={`${title}: ${shown}`}>
        <span className="text-muted-foreground">{title}</span>
        <span className="tnum truncate">{shown}</span>
        <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-64 gap-0 rounded-2xl p-1.5">
        <Choices time={time} values={values} onPick={(next) => { setOpen(false); onApply(next); }} />
      </PopoverContent>
    </Popover>
  );
}

function Choices({ time, values, onPick }: { time: TimeFields; values: Input; onPick: (next: Record<string, Json | undefined>) => void }) {
  const choices = timeChoices(time, values);
  const [days, setDays] = useState(isCustom(time, values) && !choices.some((c) => c.on));
  const [from, setFrom] = useState(text(values[time.from.key]));
  const [to, setTo] = useState(text(values[time.to.key]));
  const backwards = !!from && !!to && to < from;
  return (
    <>
      {choices.map((c) => <Row key={c.label} label={c.label} on={!days && c.on} onClick={() => onPick(c.next)} />)}
      <Row label="Chọn ngày…" on={days} onClick={() => setDays(true)} />
      {days ? (
        <div className="mt-1 flex flex-col gap-2 border-t border-hairline p-2.5">
          {([[time.from, from, setFrom], [time.to, to, setTo]] as const).map(([f, v, set]) => (
            <div key={f.key} className="t14 flex items-center justify-between gap-3">
              <label htmlFor={`time-${f.key}`} className="shrink-0 text-muted-foreground">{f.label}</label>
              <DatePicker id={`time-${f.key}`} size="sm" value={v} placeholder={f.placeholder || "Chọn ngày"} onChange={(d) => set(d ?? "")} className="w-36" />
            </div>
          ))}
          {backwards ? <p className="t12 text-bad">Đến ngày phải sau từ ngày</p> : null}
          <button type="button" disabled={(!from && !to) || backwards} onClick={() => onPick(byDays(time, from || undefined, to || undefined))}
                  className={cn(actionClass("primary"), "self-end disabled:opacity-50")}>Xem</button>
        </div>
      ) : null}
    </>
  );
}

function Row({ label, on, onClick }: { label: string; on: boolean; onClick: () => void }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
            className="t14 flex min-h-9 w-full items-center justify-between rounded-lg px-2.5 text-left outline-none hover:bg-foreground/5 focus-visible:ring-2 focus-visible:ring-ring max-sm:min-h-11">
      {label}
      {on ? <Check className="size-4 text-primary" aria-hidden /> : null}
    </button>
  );
}
