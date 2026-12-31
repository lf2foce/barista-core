"use client";

import { ChevronRight } from "lucide-react";
import { PersonDot } from "@/components/primitives";
import { cardToneVar, cell, text } from "@/lib/format";
import type { Column, Row, RowsViewSpec, TablePage } from "@/lib/types";
import { cn } from "@/lib/utils";

/** "7/53" ⇒ phần đã xong (0–1); không đọc được thì không vẽ thanh. */
const share = (s: string) => {
  const m = /^(\d+)\/(\d+)$/.exec(s);
  return m && Number(m[2]) > 0 ? Math.min(1, Number(m[1]) / Number(m[2])) : null;
};

/** Danh sách hồ sơ (``ui.rows_view``, 0297): gom theo tình hình, mỗi dòng một hồ sơ — tên, một câu tình hình, đã xong bao nhiêu, ai giữ, hạn. Bấm là mở. */
export function RowList({ page, view, onOpen }: { page: TablePage; view: RowsViewSpec; onOpen?: (r: Row) => void }) {
  const col = (key: string): Column | undefined => page.columns.find((c) => c.key === key);
  const by = col(view.group), when = col(view.when);
  const groups: { key: string; rows: Row[] }[] = [];
  for (const r of page.rows) {
    const key = view.group ? text(r.values[view.group]) : "";
    const g = groups.find((x) => x.key === key);
    if (g) g.rows.push(r);
    else groups.push({ key, rows: [r] });
  }
  return (
    <div className="@container mx-auto flex w-full max-w-[1120px] flex-col gap-8">
      {groups.map((g) => {
        const tone = by?.tones?.[g.key];
        return (
          <section key={g.key} className="flex flex-col gap-3">
            {g.key ? (
              <h3 className="flex items-center gap-2.5 px-1 text-[20px] font-semibold tracking-[-0.015em]">
                <span aria-hidden className="size-2.5 rounded-full" style={{ background: cardToneVar(tone ?? "muted") }} />
                {by?.labels?.[g.key] ?? g.key}
                <span className="font-normal text-muted-foreground">{g.rows.length}</span>
              </h3>
            ) : null}
            <ul className="rounded-[20px] bg-surface px-2 py-1.5">
              {g.rows.map((r) => <OneRow key={r.id} r={r} view={view} due={when ? cell(r.values[when.key], when.format, when.labels) : ""} onOpen={onOpen} />)}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

function OneRow({ r, view, due, onOpen }: { r: Row; view: RowsViewSpec; due: string; onOpen?: (r: Row) => void }) {
  const val = (key: string) => (key ? text(r.values[key]) : "");
  const done = val(view.progress), part = share(done), note = val(view.note);
  const inner = (
    <>
      <span className="min-w-0 flex-1 basis-full @min-[640px]:basis-0">
        <span className="block truncate text-[17px] font-semibold tracking-[-0.01em]">{val(view.title)}</span>
        {note ? <span className="t14 mt-0.5 line-clamp-2 text-muted-foreground" title={note}>{note}</span> : null}
      </span>
      {done ? (
        <span className="flex shrink-0 items-center gap-2.5" title={part !== null ? `Đã xong ${done} việc` : undefined}>
          {part !== null ? (
            <span className="h-1.5 w-24 overflow-hidden rounded-full bg-foreground/10" aria-hidden>
              <span className="block h-full rounded-full" style={{ width: `${part * 100}%`, background: part >= 1 ? "var(--ok)" : "var(--primary)" }} />
            </span>
          ) : null}
          <span className={cn("t14 tnum text-muted-foreground", part !== null && "w-12")}>{done}</span>
        </span>
      ) : null}
      {view.who ? <PersonDot name={val(view.who)} /> : null}
      {view.when ? <span className="t14 tnum shrink-0 text-right text-muted-foreground @max-[640px]:ml-auto @min-[640px]:w-[88px]">{due}</span> : null}
      {onOpen ? <ChevronRight className="size-4 shrink-0 text-muted-foreground/60 @max-[640px]:hidden" aria-hidden /> : null}
    </>
  );
  const cls = "flex w-full flex-wrap items-center gap-x-5 gap-y-2.5 rounded-[14px] px-3 py-3.5 text-left @min-[640px]:flex-nowrap";
  return (
    <li className="relative [&+li]:before:absolute [&+li]:before:inset-x-3 [&+li]:before:top-0 [&+li]:before:h-px [&+li]:before:bg-hairline">
      {onOpen ? <button type="button" onClick={() => onOpen(r)} className={cn(cls, "outline-none hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring")}>{inner}</button> : <div className={cls}>{inner}</div>}
    </li>
  );
}
