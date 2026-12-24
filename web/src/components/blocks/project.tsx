"use client";

import { Check, ChevronDown, ChevronLeft, Ellipsis, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { RecordFilesBlock } from "@/components/blocks/record-files";
import { ThreadBlock, ThreadHeadSlot } from "@/components/blocks/thread";
import { TimelineBlock } from "@/components/blocks/timeline";
import { headerBtn, RailToggle } from "@/components/desk/column";
import { useDesk } from "@/components/desk/desk-context";
import { useFrameActions, useFrameBack } from "@/components/desk/frame-context";
import { actionClass, PersonDot } from "@/components/primitives";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Segmented } from "@/components/ui/segmented";
import { cardToneVar } from "@/lib/format";
import { api } from "@/lib/api";
import { undoOfOutput } from "@/lib/autonomy";
import { movePayload } from "@/lib/board";
import { newKey } from "@/lib/idempotency";
import { countOf, daysBetween, isDone, itemLabel } from "@/lib/timeline";
import type { ActionSpec, CardPage, ProjectData, ProjectMark, ProjectTask, TimelineData, TimelineItem } from "@/lib/types";
import { cn } from "@/lib/utils";

type Tab = "overview" | "tasks" | "timeline" | "talk";

/** `yyyy-mm-dd` ⇒ "15/01"; xa hơn hai tháng và khác năm ⇒ thêm năm (gần thì ai cũng hiểu là năm nào). */
const dm = (iso: string, today = "") => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}${today && iso.slice(0, 4) !== today.slice(0, 4) && Math.abs(daysBetween(today, iso)) > 60 ? `/${iso.slice(0, 4)}` : ""}` : "");
/** Chữ trên nền trắng phải đậm hơn màu tô: cam của hệ thống nhạt quá để đọc ở cỡ 14. */
const ink = (tone: string) => (tone === "warn" ? "color-mix(in oklab, var(--warn) 72%, var(--foreground))" : tone === "bad" ? "var(--bad)" : "var(--muted-foreground)");

/** Mặt trắng nổi trên nền xám: ranh giới là độ tương phản của nền, không viền, không đổ bóng (danh sách nhóm của iOS). */
const PANEL = "rounded-[20px] bg-surface";
const HEADING = "text-[20px] font-semibold tracking-[-0.015em]";

/**
 * Trang một dự án (ADR 0297). Mở ra đọc được ngay một câu: có đang vướng không, ai giữ, bấm gì. Máy chủ tính hết; ở đây chỉ bố cục bốn trang: Tổng quan · Việc ·
 * Dòng thời gian · Trao đổi & tệp. Việc trong dự án là CÙNG các việc ở mục Việc (một bảng) nên bấm vào là mở đúng thẻ việc đó.
 * Trang tự vẽ khung: MỘT thanh trên cùng (về danh sách + tên · bốn trang · nút), bên dưới là nền xám với các mặt trắng; không thẻ bọc ngoài.
 */
export function ProjectBlock({ block, page, timeline, onChanged }: {
  block: ProjectData; page: CardPage; timeline: TimelineData | null; onChanged?: () => void;
}) {
  const desk = useDesk();
  const back = useFrameBack();
  const frame = useFrameActions();
  const [tab, setTab] = useState<Tab>("overview");
  const [bell, setBell] = useState<HTMLElement | null>(null);   // chuông của luồng trao đổi đứng cùng các nút của thanh trên
  const run = (a: ActionSpec) => desk.openForm(a, { onDone: onChanged });
  const more = page.actions.filter((a) => a.command !== block.add?.command);
  const talk = page.blocks.some((b) => b.type === "thread" || (b.type === "list" && b.attach));
  const tabs: { key: Tab; title: string }[] = [
    { key: "overview", title: "Tổng quan" },
    ...(timeline ? [{ key: "tasks" as const, title: "Việc" }, { key: "timeline" as const, title: "Dòng thời gian" }] : []),
    ...(talk ? [{ key: "talk" as const, title: "Trao đổi & tệp" }] : []),
  ];
  const side = back ? "px-4 @min-[760px]:px-6" : "";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className={cn("grid shrink-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-3 pb-3 @min-[960px]:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]", side, back && "pt-3")}>
        <div className="flex min-w-0 items-center gap-2.5">
          {back && desk.railHidden ? <RailToggle /> : null}
          {back ? <button type="button" onClick={back} className={headerBtn} aria-label="Về danh sách" title="Về danh sách"><ChevronLeft className="size-[18px]" /></button> : null}
          <div className="min-w-0">
            <h2 className="t16 truncate" title={page.title}>{page.title}</h2>
            {page.subtitle ? <p className="t12 truncate text-muted-foreground" title={page.subtitle}>{page.subtitle}</p> : null}
          </div>
        </div>
        {tabs.length > 1 ? (
          <Segmented items={tabs} value={tab} onChange={setTab} label="Trang của dự án"
                     className="col-span-2 row-start-2 @min-[960px]:col-span-1 @min-[960px]:col-start-2 @min-[960px]:row-start-1" />
        ) : null}
        <div className="col-start-2 row-start-1 flex items-center justify-end gap-2 @min-[960px]:col-start-3">
          {page.open.map((o) => (
            <button key={o.query} type="button" className={cn(actionClass("default"), "hidden rounded-full px-3.5 @min-[560px]:inline-flex")} onClick={() => desk.openPage(o.query, o.input, o.title)}>{o.title ?? o.query}</button>
          ))}
          <div ref={setBell} className={cn("[&>button]:rounded-full", tab !== "talk" && "hidden")} />
          {more.length || page.ask || page.open.length ? (
            <DropdownMenu>
              <DropdownMenuTrigger className={cn(headerBtn, !more.length && !page.ask && "@min-[560px]:hidden")} aria-label="Thêm" title="Thêm"><Ellipsis className="size-4" aria-hidden /></DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-60">
                {page.open.map((o) => <DropdownMenuItem key={o.query} className="t14 min-h-9 px-2.5 sm:hidden" onClick={() => desk.openPage(o.query, o.input, o.title)}>{o.title ?? o.query}</DropdownMenuItem>)}
                {page.ask ? <DropdownMenuItem className="t14 min-h-9 px-2.5" onClick={() => desk.ask(page.ask!.prompt)}>{page.ask.title}</DropdownMenuItem> : null}
                {more.map((a) => (
                  <DropdownMenuItem key={a.title} className={cn("t14 min-h-9 px-2.5", a.style === "destructive" && "text-bad")} onClick={() => run(a)}>{a.title}</DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          ) : null}
          {frame}
        </div>
      </header>
      {tab === "talk" ? null : (
        <div className={cn("min-h-0 flex-1 overflow-y-auto pb-8", side)}>
          {tab === "overview" ? <Overview p={block} today={timeline?.today ?? ""} run={run} /> : null}
          {tab === "tasks" && timeline ? <Tasks p={block} data={timeline} run={run} onChanged={onChanged} /> : null}
          {tab === "timeline" && timeline ? <div className={cn(PANEL, "p-3 @min-[760px]:p-5")}><TimelineBlock data={timeline} onOpen={(o) => desk.openPage(o.query, o.input, o.title)} /></div> : null}
        </div>
      )}
      <Talk page={page} bell={bell} show={tab === "talk"} className={side} onChanged={onChanged} />
    </div>
  );
}

/**
 * Trao đổi & tệp: chat cao hết khung với ô nhập sát đáy (cùng khung chat của màn Tin nhắn), tệp là mặt bên phải; hẹp thì chọn một trong hai. Khối Tệp luôn dựng
 * sẵn: nó báo cho bàn làm việc biết hồ sơ đang mở, tài liệu thả vào chat trợ lý mới gắn đúng dự án này dù đang xem trang khác. Chat chỉ dựng khi mở tới (mở ra mới là đã đọc).
 */
function Talk({ page, bell, show, className, onChanged }: { page: CardPage; bell: HTMLElement | null; show: boolean; className: string; onChanged?: () => void }) {
  const desk = useDesk();
  const [side, setSide] = useState<"chat" | "files">("chat");
  const [seen, setSeen] = useState(show);
  if (show && !seen) setSeen(true);
  const thread = page.blocks.find((b) => b.type === "thread");
  const files = page.blocks.find((b) => b.type === "list" && b.attach);
  const both = thread?.type === "thread" && files?.type === "list";
  const count = files?.type === "list" ? files.items.filter((i) => i.open).length : 0;
  return (
    <div className={cn("flex min-h-0 flex-1 flex-col gap-3 pb-4", className, !show && "hidden")}>
      {both ? <Segmented size="sm" items={[{ key: "chat", title: "Trao đổi" }, { key: "files", title: count ? `Tệp (${count})` : "Tệp" }]} value={side} onChange={setSide} label="Trao đổi hoặc tệp" className="@min-[860px]:hidden" /> : null}
      <div className={cn("grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)] gap-4", both && "@min-[860px]:grid-cols-[minmax(0,1fr)_320px]")}>
        {thread?.type === "thread" && seen ? (
          <section aria-label={thread.title} className={cn(PANEL, "flex min-h-0 min-w-0 flex-col overflow-hidden", side === "files" && "@max-[860px]:hidden")}>
            <ThreadHeadSlot.Provider value={bell}><ThreadBlock block={thread} fill /></ThreadHeadSlot.Provider>
          </section>
        ) : null}
        {files?.type === "list" && files.attach ? (
          <div className={cn(PANEL, "min-h-0 min-w-0 overflow-y-auto p-4", both && side === "chat" && "@max-[860px]:hidden")}>
            <RecordFilesBlock title={files.title} items={files.items} attach={files.attach} onChanged={onChanged} onOpen={(q, input, title) => desk.openPage(q, input, title)} />
          </div>
        ) : null}
      </div>
    </div>
  );
}

function Overview({ p, today, run }: { p: ProjectData; today: string; run: (a: ActionSpec) => void }) {
  const lead = /^\d+\s+\S+/.exec(p.title)?.[0] ?? "";   // "3 mốc" đang vướng: con số là thứ mắt bắt đầu tiên
  const both = p.stuck.length > 0 && p.next.length > 0;
  return (
    <div className="mx-auto flex w-full max-w-[1120px] flex-col gap-9 pt-5 @min-[760px]:pt-9">
      <div className="flex flex-col gap-5 px-1 @min-[760px]:flex-row @min-[760px]:items-end @min-[760px]:gap-10">
        <div className="min-w-0 flex-1 select-text">
          <h2 className="text-[32px] font-semibold leading-[1.1] tracking-[-0.03em] [text-wrap:balance] @min-[760px]:text-[44px]">
            {lead ? <span style={{ color: p.tone === "bad" || p.tone === "warn" ? ink(p.tone) : undefined }}>{lead}</span> : null}{p.title.slice(lead.length)}
          </h2>
          {p.text ? <p className="mt-3 max-w-[62ch] text-[17px] leading-relaxed text-muted-foreground">{p.text}</p> : null}
          {p.goal ? <p className="t14 mt-1 line-clamp-2 text-muted-foreground" title={p.goal}>Mục tiêu: {p.goal}</p> : null}
        </div>
        {p.actions.length ? (
          <div className="flex shrink-0 flex-wrap gap-2" title={p.note || undefined}>
            {p.actions.map((a) => <button key={a.title} type="button" className={cn(actionClass(a.style), "h-11 rounded-full px-5 text-[15px]")} onClick={() => run(a)}>{a.title}</button>)}
          </div>
        ) : null}
      </div>
      {p.metric ? <div className={cn(PANEL, "p-5")}><Metric m={p.metric} /></div> : null}
      {p.milestones.length ? (
        <section className="flex flex-col gap-3">
          <h3 className={cn(HEADING, "px-1")}>Các mốc</h3>
          <div className={cn(PANEL, "px-5 pb-5 pt-4")}><Rail marks={p.milestones} today={today} /></div>
        </section>
      ) : null}
      {p.stuck.length || p.next.length ? (
        <div className={cn("grid items-start gap-9 @min-[760px]:gap-5", both && "@min-[760px]:grid-cols-2")}>
          {p.stuck.length ? (
            <section className="flex min-w-0 flex-col gap-3">
              <h3 className={cn(HEADING, "px-1")}>Đang vướng</h3>
              <div className={cn(PANEL, "px-5 pb-1.5 pt-1")}>
                {p.stuck.map((g) => (
                  <div key={g.holder} className="border-b border-hairline last:border-0">
                    <p className="t12m pt-3 text-muted-foreground">{g.holder}</p>
                    <ul>{g.items.map((t, i) => <TaskRow key={i} t={t} />)}</ul>
                    {g.more ? <p className="t12 pb-3 text-muted-foreground">và {g.more} việc nữa</p> : null}
                  </div>
                ))}
              </div>
            </section>
          ) : null}
          {p.next.length ? (
            <section className="flex min-w-0 flex-col gap-3">
              <h3 className={cn(HEADING, "px-1")}>{p.nextTitle}</h3>
              <div className={cn(PANEL, "px-5 py-1.5")}>
                <ul>{p.next.map((t, i) => <TaskRow key={i} t={t} dayFirst />)}</ul>
                {p.nextMore ? <p className="t12 pb-3 pt-1 text-muted-foreground">và {p.nextMore} việc nữa</p> : null}
              </div>
            </section>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function Metric({ m }: { m: NonNullable<ProjectData["metric"]> }) {
  const at = (n: number) => `${m.target ? Math.min(100, (n / m.target) * 100) : 0}%`;
  const slow = m.status === "risk" || m.status === "late";
  return (
    <div className="flex max-w-xl flex-col gap-2">
      <p className="t14 flex justify-between gap-3"><span className="t14m">{m.label}</span><span className="tnum text-muted-foreground">{m.value}/{m.target} {m.unit}</span></p>
      <div className="relative h-2 rounded-full bg-foreground/10" role="progressbar" aria-label={m.label} aria-valuenow={m.value} aria-valuemin={0} aria-valuemax={m.target}>
        <span className={cn("absolute inset-y-0 left-0 rounded-full", slow ? "bg-warn" : "bg-ok")} style={{ width: at(m.value) }} />
        <span className="absolute -inset-y-1 w-0.5 rounded-full bg-foreground/50" style={{ left: at(m.expected) }} title={`Tới hôm nay cần khoảng ${m.expected} ${m.unit}`} />
      </div>
    </div>
  );
}

/** Dải mốc nằm ngang: mốc đã ký xanh, mốc vướng cam / đỏ kèm lý do, mốc đúng hẹn chỉ viền xám. Nhiều mốc hơn khung ⇒ cuộn ngang, mở ra đứng ở mốc chưa ký đầu tiên. */
function Rail({ marks, today }: { marks: ProjectMark[]; today: string }) {
  const desk = useDesk();
  const box = useRef<HTMLOListElement>(null);
  const first = marks.findIndex((m) => m.state !== "signed");
  useEffect(() => {
    const el = box.current;
    if (el && first > 0) el.scrollLeft = (el.children[first] as HTMLElement).offsetLeft - el.offsetLeft - 20;
  }, [first]);
  return (
    <ol ref={box} className="no-scrollbar -mx-5 flex overflow-x-auto px-5" aria-label="Các mốc">
      {marks.map((m, i) => {
        const signed = m.state === "signed";
        const bad = m.tone === "warn" || m.tone === "bad";
        const color = signed ? "var(--ok)" : bad ? cardToneVar(m.tone) : "color-mix(in oklab, var(--foreground) 36%, transparent)";
        const inner = (
          <>
            {i < marks.length - 1 ? <span aria-hidden className={cn("absolute left-6 right-2 top-[9px] h-[3px] rounded-full", signed ? "bg-ok" : "bg-foreground/10")} /> : null}
            <span aria-hidden className="absolute left-[3px] top-1 size-3 rotate-45 rounded-[3px] border-[2.5px]" style={{ borderColor: color, background: signed || bad ? color : "transparent" }} />
            <span className="t12 tnum block text-muted-foreground">{[dm(m.due, today), signed ? m.label.toLowerCase() : m.days].filter(Boolean).join(" · ")}</span>
            <span className="mt-0.5 line-clamp-2 text-[15px] font-semibold leading-snug">{m.title}</span>
            {!signed ? <span className="t12 mt-1 line-clamp-2" style={{ color: ink(m.tone) }}>{bad ? m.wait || m.label : m.label}</span> : null}
            {m.first ? <span className="t12 block text-muted-foreground">hạn gốc {dm(m.first, today)}</span> : null}
          </>
        );
        const cls = "relative block w-full rounded-lg pb-1 pr-5 pt-8 text-left";
        return (
          <li key={i} className="min-w-[176px] flex-1">
            {m.open ? <button type="button" title={m.title} onClick={() => desk.openPage(m.open!.query, m.open!.input, m.open!.title)} className={cn(cls, "outline-none hover:opacity-75 focus-visible:ring-2 focus-visible:ring-ring")}>{inner}</button> : <div className={cls}>{inner}</div>}
          </li>
        );
      })}
    </ol>
  );
}

function TaskRow({ t, dayFirst = false }: { t: ProjectTask; dayFirst?: boolean }) {
  const desk = useDesk();
  const when = <span className={cn("t14 tnum shrink-0", dayFirst ? "w-[64px] text-muted-foreground" : "max-w-[45%] text-right font-medium")} style={dayFirst ? undefined : { color: ink(t.tone) }}>{t.when}</span>;
  const inner = (
    <>
      {dayFirst ? when : null}
      {t.milestone ? <Lozenge color="var(--muted-foreground)" /> : <PersonDot name={t.who} />}
      <span className="t14 min-w-0 flex-1">{t.title}</span>
      {dayFirst ? null : when}
    </>
  );
  const cls = "flex w-full items-center gap-3 rounded-lg py-2.5 text-left";
  return (
    <li className="border-b border-hairline last:border-0">
      {t.open ? <button type="button" onClick={() => desk.openPage(t.open!.query, t.open!.input, t.open!.title)} className={cn(cls, "outline-none hover:bg-accent/50 focus-visible:ring-2 focus-visible:ring-ring")}>{inner}</button> : <div className={cls}>{inner}</div>}
    </li>
  );
}

const Lozenge = ({ color }: { color: string }) => (
  <span aria-hidden className="grid size-[26px] shrink-0 place-items-center"><span className="size-3 rotate-45 rounded-[3px] border-[2.5px]" style={{ borderColor: color }} /></span>
);

/** Danh sách việc theo giai đoạn: chạm vòng tròn là xong (có hoàn tác); việc có bộ kiểm hay mốc thì mở thẻ để làm đúng cách, không có vòng tròn bấm được. */
function Tasks({ p, data, run, onChanged }: { p: ProjectData; data: TimelineData; run: (a: ActionSpec) => void; onChanged?: () => void }) {
  const desk = useDesk();
  const [ticked, setTicked] = useState<string[]>([]);   // vừa chạm: hiện dấu xong ngay, không chờ máy chủ; hỏng thì bỏ dấu và nói vì sao
  const finish = async (i: TimelineItem, t: NonNullable<ProjectData["tick"]>) => {
    setTicked((x) => [...x, i.id]);
    try {
      const r = await api.command(t.move.command, movePayload(t.move, i.id, t.value), newKey());
      if (r.status === "ok") desk.show(`Đã xong: ${i.title}`, false, undoOfOutput(r.output) ?? undefined, onChanged);
      else desk.show(r.error || r.status, true);
    } catch (e) {
      desk.show(e instanceof Error ? e.message : "Không gửi được", true);
    }
    onChanged?.();
    setTimeout(() => setTicked((x) => x.filter((id) => id !== i.id)), 1500);   // thẻ đã tải lại: trạng thái thật do máy chủ
  };
  const [show, setShow] = useState<"open" | "all">("open");
  const [shut, setShut] = useState<Record<string, boolean>>({});
  const can = new Set(p.tick?.ids ?? []);
  const groups = data.groups.map((g) => ({ g, items: show === "all" ? g.items : g.items.filter((i) => !isDone(i)) })).filter((x) => x.items.length);
  return (
    <div className="mx-auto flex w-full max-w-[920px] flex-col gap-7 pt-2">
      <div className="flex items-center justify-between gap-3">
        <Segmented size="sm" items={[{ key: "open", title: "Còn mở" }, { key: "all", title: "Tất cả" }]} value={show} onChange={setShow} label="Lọc việc" />
        {p.add ? <button type="button" className={cn(actionClass("default"), "rounded-full px-3.5")} onClick={() => run(p.add!)}><Plus className="size-3.5" aria-hidden />{p.add.title}</button> : null}
      </div>
      {groups.length ? groups.map(({ g, items }) => {
        const closed = shut[g.key] ?? g.collapsed;
        return (
          <section key={g.key} className="flex flex-col gap-2">
            <button type="button" aria-expanded={!closed} onClick={() => setShut((s) => ({ ...s, [g.key]: !closed }))} className="flex w-full items-center gap-1.5 rounded-lg px-1 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform", closed && "-rotate-90")} aria-hidden />
              <span className="min-w-0 flex-1 truncate text-[17px] font-semibold tracking-[-0.01em]">{g.title}</span>
              <span className="t14 tnum text-muted-foreground">{countOf(g).text}</span>
            </button>
            {closed ? null : (
              <ul className={cn(PANEL, "px-4 py-1")}>{items.map((i) => <OneTask key={i.id} i={i} today={data.today} busy={ticked.includes(i.id)} tick={p.tick && can.has(i.id) ? () => void finish(i, p.tick!) : undefined} />)}</ul>
            )}
          </section>
        );
      }) : <p className="t14 py-8 text-center text-muted-foreground">Không còn việc nào đang mở</p>}
    </div>
  );
}

function OneTask({ i, today, tick, busy }: { i: TimelineItem; today: string; tick?: () => void; busy: boolean }) {
  const desk = useDesk();
  const mark = i.kind === "milestone";
  const done = busy || isDone(i);
  const late = !done && i.tone === "bad";
  const ring = "grid size-[22px] shrink-0 place-items-center rounded-full border-[1.5px]";
  const body = (
    <>
      <span className={cn("t14 min-w-0 flex-1", done && "text-muted-foreground line-through", mark && "font-semibold")}>{i.title}</span>
      {i.tone === "accent" ? <span className="t12 shrink-0 text-[var(--cold)] max-sm:hidden">{i.status}</span> : null}
      {mark ? null : <PersonDot name={i.who} size={24} />}
      <span className={cn("t12m tnum w-[72px] shrink-0 text-right", late ? "text-bad" : "text-muted-foreground")}>{i.end ? dm(i.end, today) : "chưa hạn"}</span>
    </>
  );
  const row = "flex min-w-0 flex-1 items-center gap-3 py-2.5 text-left";
  return (
    <li className="flex items-center gap-2 border-b border-hairline last:border-0">
      {mark ? <Lozenge color={done ? "var(--ok)" : cardToneVar(i.tone)} />
        : tick && !done ? (
          <button type="button" onClick={tick} aria-label={`Xong: ${i.title}`} title="Đánh dấu xong" className="group/tick -m-1.5 grid size-[38px] shrink-0 place-items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <span className={cn(ring, "border-muted-foreground/60 text-transparent group-hover/tick:border-ok group-hover/tick:text-ok")}><Check className="size-3.5" aria-hidden /></span>
          </button>
        ) : <span className="grid size-[26px] shrink-0 place-items-center"><span className={cn(ring, done ? "border-ok bg-ok text-white" : "border-dashed border-muted-foreground/50")}>{done ? <Check className="size-3.5" aria-hidden /> : null}</span></span>}
      {i.open ? <button type="button" title={itemLabel(i)} onClick={() => desk.openPage(i.open!.query, i.open!.input, i.open!.title)} className={cn(row, "rounded-lg outline-none hover:bg-accent/50 focus-visible:ring-2 focus-visible:ring-ring")}>{body}</button> : <div className={row} title={itemLabel(i)}>{body}</div>}
    </li>
  );
}
