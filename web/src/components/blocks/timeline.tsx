"use client";

import { ChevronDown, TriangleAlert } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { arrows, barBox, countOf, type Arrow, flatten, GROUP_H, HEAD_H, itemLabel, marksOf, rangeOf, ROW_H, weekTicks, xOf, type FlatRow, type Range } from "@/lib/timeline";
import { cardToneVar } from "@/lib/format";
import type { OpenRef, TimelineData, TimelineItem } from "@/lib/types";
import { PersonDot } from "@/components/primitives";
import { cn } from "@/lib/utils";

const BAR_H = 14;

/**
 * Dòng thời gian / Gantt (0222, vẽ lại 0297). Server dựng nhóm, thanh, mốc, ngày nghỉ, việc trước — chỗ này chỉ vẽ. Cột trái = tên việc + người làm (đọc được
 * bằng bàn phím / trình đọc màn hình); cột phải = trục ngày cuộn ngang, mở ra là thấy hôm nay. Trên hình chỉ còn thứ phải nhìn: thanh, vạch hôm nay, vạch mốc;
 * ngày đủ, trạng thái, cảnh báo ở chữ khi rê chuột; mũi tên "chờ việc trước" chỉ hiện cho việc đang rê. Chỉ xem, không kéo thả.
 */
export function TimelineBlock({ data, onOpen }: { data: TimelineData; onOpen: (o: OpenRef) => void }) {
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const [hot, setHot] = useState("");
  const axis = useRef<HTMLDivElement>(null);
  const [avail, setAvail] = useState(960);
  const r = rangeOf(data, avail);
  const seen = data.today >= data.start && data.today <= data.end;
  const todayX = seen ? xOf(r, data.today) + r.px / 2 : null;
  const weekStarts = weekTicks(r).map((t) => t.x).join(",");
  useLayoutEffect(() => {
    const el = axis.current;
    if (!el) return;
    const ro = new ResizeObserver((e) => { const w = Math.floor(e[0]?.contentRect.width ?? 0); if (w) setAvail(w); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // mở ra là thấy hôm nay (cách mép trái một phần năm khung) — dự án dài không bắt người xem cuộn tìm; chỉ khi đổi khung hoặc đổi cỡ, không giật lúc bấm mở nhóm
  useLayoutEffect(() => {
    if (!axis.current || todayX === null) return;
    const from = todayX - axis.current.clientWidth / 5;
    axis.current.scrollLeft = weekStarts.split(",").map(Number).filter((x) => x <= from).pop() ?? 0;   // dừng đúng đầu một tuần: nhãn ngày không bị cắt nửa
  }, [todayX, weekStarts]);

  if (data.groups.every((g) => g.items.length === 0 && !g.start)) {
    return <p className="t12 rounded-[var(--panel-r)] bg-panel px-3 py-2.5 text-muted-foreground">Chưa có việc nào để vẽ.</p>;
  }
  const rows = flatten(data.groups, opened);
  const height = rows.reduce((h, row) => h + (row.kind === "group" ? GROUP_H : ROW_H), 0);
  const marks = marksOf(data, r);
  const lines = hot ? arrows(rows, r).filter((a) => a.pre === hot || a.next === hot) : [];
  const toggle = (key: string, open: boolean) => setOpened((cur) => ({ ...cur, [key]: !open }));
  return (
    <figure className="flex min-w-0 flex-col gap-2" aria-label={data.title || "Dòng thời gian"}>
      <div className="flex">
        {/* cột tên — đứng yên khi cuộn ngang; rộng theo khung, điện thoại còn 150px */}
        <ul className="w-[38%] min-w-[150px] max-w-[440px] shrink-0" style={{ paddingTop: HEAD_H }}>
          {rows.map((row, i) => (row.kind === "group"
            ? <GroupLabel key={`g${row.group.key}`} row={row} first={i === 0} onToggle={toggle} onOpen={onOpen} />
            : <ItemLabel key={row.item.id} item={row.item} onOpen={onOpen} onHot={setHot} />))}
        </ul>
        <div ref={axis} className="min-w-0 flex-1 overflow-x-auto" tabIndex={0} role="group" aria-label="Trục thời gian, cuộn ngang để xem thêm">
          <div className="relative" style={{ width: r.width, height: HEAD_H + height }}>
            {/* đầu trục: hàng trên là tuần, hàng dưới là hôm nay + mốc */}
            <div className="absolute inset-x-0 top-0" style={{ height: HEAD_H }} aria-hidden>
              {weekTicks(r).map((t) => <span key={t.x} className="t12 tnum absolute top-0.5 text-muted-foreground" style={{ left: t.x }}>{t.label}</span>)}
              {marks.map((m) => (m.label ? (
                <span key={`l${m.on}${m.title}`} title={m.title} className="t12m absolute bottom-0.5 -translate-x-1/2 whitespace-nowrap" style={{ left: m.x, color: m.tone === "bad" ? "var(--bad)" : "var(--muted-foreground)" }}>
                  ◆ {m.label}
                </span>
              ) : null))}
              {todayX !== null ? <span className="t12m absolute bottom-0.5 -translate-x-1/2 whitespace-nowrap text-bad" style={{ left: todayX }}>Hôm nay</span> : null}
            </div>
            <div className="absolute inset-x-0" style={{ top: HEAD_H, height }}>
              {data.off.filter((o) => o.kind === "holiday").map((o) => (
                <span key={o.from} title="Ngày nghỉ lễ" className="absolute inset-y-0 bg-warn/10" style={{ left: xOf(r, o.from), width: Math.max(r.px, xOf(r, o.to) + r.px - xOf(r, o.from)) }} />
              ))}
              {marks.map((m) => <span key={`v${m.on}${m.title}`} title={m.title} aria-hidden className="absolute top-0 h-full border-l border-dashed border-foreground/20" style={{ left: m.x }} />)}
              {todayX !== null ? <span aria-hidden className="absolute top-0 h-full w-0.5 -translate-x-1/2 bg-bad" style={{ left: todayX }} /> : null}
              {rows.map((row, i) => (row.kind === "group"
                ? <GroupTrack key={`g${row.group.key}`} row={row} r={r} first={i === 0} />
                : <ItemTrack key={row.item.id} item={row.item} y={row.y} r={r} onOpen={onOpen} onHot={setHot} />))}
              {lines.length ? (
                <svg className="pointer-events-none absolute inset-0" width={r.width} height={height} aria-hidden>
                  <defs>
                    <marker id="tlarrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="var(--primary)" /></marker>
                  </defs>
                  {lines.map((a) => <path key={`${a.pre}>${a.next}`} d={arrowPath(a)} fill="none" stroke="var(--primary)" strokeWidth="1.75" markerEnd="url(#tlarrow)" />)}
                </svg>
              ) : null}
            </div>
          </div>
        </div>
      </div>
      {data.note ? <figcaption className="t12 text-muted-foreground">{data.note}</figcaption> : null}
    </figure>
  );
}

/** Mũi tên "chờ việc trước": việc sau bắt đầu ngay sau / chồng lên việc trước ⇒ đi thẳng xuống mép thanh việc sau; việc sau ở xa ⇒ ra khỏi cuối thanh một chút, đi
 *  xuống (lên) hàng việc sau rồi rẽ ngang vào đầu thanh. */
function arrowPath(a: Arrow): string {
  const { from, to } = a;
  const down = to.y >= from.y ? 1 : -1;
  if (to.x >= from.x + 16) return `M${from.x},${from.y} H${from.x + 8} V${to.y} H${to.x}`;
  const x = to.x + 6;
  const edge = to.y - down * (BAR_H / 2 + 1);
  return x > from.x ? `M${from.x},${from.y} H${x} V${edge}` : `M${x},${from.y + down * (BAR_H / 2 + 1)} V${edge}`;
}

function GroupLabel({ row, first, onToggle, onOpen }: { row: Extract<FlatRow, { kind: "group" }>; first: boolean; onToggle: (key: string, open: boolean) => void; onOpen: (o: OpenRef) => void }) {
  const g = row.group;
  const label = g.subtitle ? `${g.title} — ${g.subtitle}` : g.title;
  return (
    <li className={cn("flex items-center gap-1 pr-3", !first && "border-t border-hairline")} style={{ height: GROUP_H }}>
      <button type="button" aria-expanded={row.open} aria-label={`${row.open ? "Gấp" : "Mở"} nhóm ${g.title}`} onClick={() => onToggle(g.key, row.open)}
              className="-ml-1 grid size-6 shrink-0 place-items-center rounded-md text-muted-foreground hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60">
        <ChevronDown className={cn("size-3.5 transition-transform", !row.open && "-rotate-90")} aria-hidden />
      </button>
      <button type="button" onClick={() => (g.open ? onOpen(g.open) : onToggle(g.key, row.open))} title={label} tabIndex={g.open ? 0 : -1}
              className={cn("min-w-0 flex-1 truncate rounded-sm text-left text-[14px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60", g.open && "hover:underline")}>{g.title}</button>
      <span className="t12m tnum shrink-0 text-muted-foreground">{countOf(g).text}</span>
    </li>
  );
}

function ItemLabel({ item, onOpen, onHot }: { item: TimelineItem; onOpen: (o: OpenRef) => void; onHot: (id: string) => void }) {
  const inner = (
    <>
      <span className="max-sm:hidden"><PersonDot name={item.who} size={22} /></span>
      <span className="t14 min-w-0 flex-1 truncate">{item.title}</span>
      {item.flag ? <TriangleAlert className="size-3.5 shrink-0 text-warn" aria-label={item.flag} /> : null}
    </>
  );
  const box = "flex h-full w-full items-center gap-2 rounded-lg pl-6 pr-3 text-left max-sm:pl-5";
  return (
    <li style={{ height: ROW_H }} onMouseEnter={() => onHot(item.id)} onMouseLeave={() => onHot("")}>
      {item.open ? (
        <button type="button" onClick={() => onOpen(item.open!)} aria-label={itemLabel(item)} title={itemLabel(item)}
                className={cn(box, "hover:bg-accent/60 focus-visible:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/60")}>
          {inner}
        </button>
      ) : (
        <div className={cn(box, "text-muted-foreground")} title={itemLabel(item)} aria-label={itemLabel(item)} role="group">{inner}</div>
      )}
    </li>
  );
}

function GroupTrack({ row, r, first }: { row: Extract<FlatRow, { kind: "group" }>; r: Range; first: boolean }) {
  const g = row.group;
  const box = g.start && g.end ? barBox(r, g.start, g.end) : null;
  return (
    <div aria-hidden className={cn("absolute inset-x-0", !first && "border-t border-hairline")} style={{ top: row.y, height: GROUP_H }}>
      {box ? (
        <span className="absolute top-1/2 h-2 -translate-y-1/2 overflow-hidden rounded-full bg-foreground/12" style={box}>
          <span className="absolute inset-y-0 left-0 rounded-full bg-primary" style={{ width: `${countOf(g).share * 100}%` }} />
        </span>
      ) : null}
      {g.milestones.map((m) => <Diamond key={m.on} x={xOf(r, m.on) + r.px / 2} y={GROUP_H / 2 - 6} tone={m.tone} title={`${m.title} ${m.on}`} />)}
    </div>
  );
}

function ItemTrack({ item, y, r, onOpen, onHot }: { item: TimelineItem; y: number; r: Range; onOpen: (o: OpenRef) => void; onHot: (id: string) => void }) {
  const color = item.tone === "muted" ? "color-mix(in oklab, var(--foreground) 24%, transparent)" : cardToneVar(item.tone);
  const box = barBox(r, item.start, item.end);
  return (
    <div className="absolute inset-x-0" style={{ top: y, height: ROW_H }} aria-hidden title={itemLabel(item)} onMouseEnter={() => onHot(item.id)} onMouseLeave={() => onHot("")}>
      {item.kind === "milestone" ? (
        <Diamond x={box.left + box.width / 2} y={ROW_H / 2 - 6} tone={item.tone} title={itemLabel(item)} />
      ) : (
        <button type="button" tabIndex={-1} disabled={!item.open} onClick={() => item.open && onOpen(item.open)} title={itemLabel(item)}
                className={cn("absolute top-1/2 -translate-y-1/2 rounded-full disabled:cursor-default", item.end === null && "border border-dashed")}
                style={{ ...box, height: BAR_H, ...(item.end === null ? { borderColor: color } : { backgroundColor: color }) }} />
      )}
    </div>
  );
}

function Diamond({ x, y, tone, title }: { x: number; y: number; tone: string; title: string }) {
  return <span className="absolute size-3 rotate-45 rounded-[2px]" title={title} style={{ left: x - 6, top: y, backgroundColor: cardToneVar(tone) }} />;
}
