"use client";

import { ArrowUp, Ellipsis, Pencil, Pin, PinOff, Plus, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { SfIcon } from "@/components/icons";
import { actionClass } from "@/components/primitives";
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useChat } from "@/components/desk/chat-context";
import { useDesk } from "@/components/desk/desk-context";
import * as fmt from "@/lib/format";
import type { AppTile, PromptData, Tile } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Màn chính của App của tôi: nói muốn app gì ở ô lớn (hoặc bấm một gợi ý) ⇒ mở trình tạo app với đúng câu đó; dưới là các app đã có. */
export function PromptBlock({ b }: { b: PromptData }) {
  const chat = useChat();
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const ready = !!text.trim() && !b.off && !chat.live;
  const go = () => { if (ready) chat.openBuilder({ prompt: text.trim() }); };
  return (
    <section className="mx-auto flex w-full max-w-[760px] flex-col gap-4 pt-6 pb-4 min-[980px]:pt-12" aria-label={b.title}>
      <h2 className="t20 text-center">{b.title}</h2>
      <div className={cn("flex flex-col gap-2 rounded-[18px] border border-border bg-surface p-3 focus-within:border-primary", b.off && "opacity-60")}>
        <textarea ref={box} id="app-prompt" rows={3} value={text} disabled={b.off} maxLength={1500} aria-label={b.title} placeholder={b.placeholder}
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); go(); } }}
                  className="t16 w-full resize-none bg-transparent px-1.5 pt-1 font-normal outline-none placeholder:text-muted-foreground" />
        <div className="flex items-center justify-between gap-3">
          <p className="t12 min-w-0 px-1.5 text-muted-foreground">{b.note}</p>
          <button type="button" className={cn(actionClass("primary"), "shrink-0 rounded-full")} disabled={!ready} onClick={go}>
            {b.submit}<ArrowUp className="size-4" aria-hidden />
          </button>
        </div>
      </div>
      {b.ideas.length && !b.off ? (
        <ul className="flex flex-col" aria-label="Gợi ý">
          {b.ideas.slice(0, 4).map((t) => (
            <li key={t} className="border-b border-hairline last:border-0">
              {/* điền vào ô để sửa thêm rồi mới tạo — không chạy ngay */}
              <button type="button" onClick={() => { setText(t); box.current?.focus(); }}
                      className="t14 flex w-full items-center gap-2.5 rounded-md px-2.5 py-2.5 text-left text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                <Plus className="size-4 shrink-0" aria-hidden /><span className="min-w-0">{t}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

export function AppTiles({ title, items, onChanged }: { title: string; items: Tile[]; onChanged?: () => void }) {
  const apps = items.flatMap((t) => (t.app ? [{ tile: t, app: t.app }] : []));
  if (!apps.length) return null;
  return (
    <section className="mx-auto flex w-full max-w-[760px] flex-col gap-3 pb-6">
      <h3 className="t16">{title}</h3>
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-4">
        {apps.map(({ tile, app }) => <AppCard key={app.key} tile={tile} app={app} onChanged={onChanged} />)}
      </ul>
    </section>
  );
}

function AppCard({ tile, app, onChanged }: { tile: Tile; app: AppTile; onChanged?: () => void }) {
  const desk = useDesk();
  const chat = useChat();
  const open = () => {
    const spec = desk.screenByKey(app.key);
    if (spec) desk.openScreen(spec);
    else if (tile.open) desk.openPage(tile.open.query, tile.open.input, tile.title);
  };
  return (
    <li className="group relative flex min-w-0 flex-col gap-2.5">
      <button type="button" onClick={open} aria-label={`Mở app ${tile.title}`}
              className="absolute inset-0 z-0 rounded-[16px] outline-none focus-visible:ring-2 focus-visible:ring-ring" />
      <div className="pointer-events-none h-[132px] overflow-hidden rounded-[16px] bg-surface2 p-3.5 transition-colors group-hover:bg-primary/10"><Sketch blocks={app.sketch} icon={app.icon} /></div>
      <div className="flex items-start gap-1.5 pl-1">
        <div className="pointer-events-none min-w-0 flex-1">
          <p className="t14m flex items-center gap-1.5"><span className="truncate">{tile.title}</span>{app.pinned ? <Pin className="size-3 shrink-0 text-muted-foreground" fill="currentColor" aria-label="Đã ghim" /> : null}</p>
          <p className="t12 truncate text-muted-foreground">{[tile.badge, tile.subtitle, app.at ? `sửa ${fmt.date(app.at)}` : ""].filter(Boolean).join(" · ")}</p>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger className="relative z-10 grid size-8 shrink-0 place-items-center rounded-full text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" aria-label={`Thao tác với ${tile.title}`}>
            <Ellipsis className="size-4" aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44">
            <DropdownMenuGroup>
              <DropdownMenuItem onClick={() => chat.openBuilder({ appId: app.id })}><Pencil className="size-4" aria-hidden />Sửa app</DropdownMenuItem>
              {app.actions.map((a) => (
                <DropdownMenuItem key={a.command} variant={a.style === "destructive" ? "destructive" : "default"}
                                  onClick={() => desk.openForm(a, { onDone: () => { onChanged?.(); void desk.reloadManifest(); } })}>
                  {a.style === "destructive" ? <Trash2 className="size-4" aria-hidden /> : app.pinned ? <PinOff className="size-4" aria-hidden /> : <Pin className="size-4" aria-hidden />}{a.title}</DropdownMenuItem>
              ))}
            </DropdownMenuGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </li>
  );
}

/** Hình thu nhỏ vẽ theo bố cục thật của trang đầu (loại khối + bề rộng), không có số liệu. App chưa có khối ⇒ biểu tượng của app. */
function Sketch({ blocks, icon }: { blocks: AppTile["sketch"]; icon: string }) {
  if (!blocks.length) return <div className="grid h-full place-items-center text-muted-foreground"><SfIcon name={icon} className="size-8" /></div>;
  return (
    <div className="grid grid-cols-12 gap-1.5" aria-hidden>
      {blocks.map((b, i) => (
        <div key={i} className="min-w-0 rounded-[6px] bg-surface p-1.5" style={{ gridColumn: `span ${b.w} / span ${b.w}` }}><Piece kind={b.kind} /></div>
      ))}
    </div>
  );
}

const BARS = [45, 70, 55, 90, 65, 80, 50, 75];
function Piece({ kind }: { kind: string }) {
  if (kind === "kpi" || kind === "source_kpis")
    return <div className="flex flex-col gap-1"><span className="h-1 w-1/2 rounded-full bg-foreground/15" /><span className="h-2 w-3/4 rounded-full bg-primary/60" /></div>;
  if (kind === "table")
    return <div className="flex flex-col gap-1.5">{[90, 75, 85, 60].map((w) => <span key={w} className="h-1 rounded-full bg-foreground/15" style={{ width: `${w}%` }} />)}</div>;
  if (kind === "pie" || kind === "donut")
    return <div className="grid h-12 place-items-center"><span className="size-10 rounded-full border-[7px] border-primary/25 border-t-primary/70 border-r-primary/70" /></div>;
  if (kind === "line" || kind === "area")
    return <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="h-12 w-full text-primary"><path d="M0 32 L18 24 L36 28 L56 12 L76 18 L100 5" fill="none" stroke="currentColor" strokeOpacity={0.7} strokeWidth={2} vectorEffect="non-scaling-stroke" /></svg>;
  return <div className="flex h-12 items-end gap-1">{BARS.map((h, i) => <span key={i} className="min-w-0 flex-1 rounded-t-[2px] bg-primary/45" style={{ height: `${h}%` }} />)}</div>;
}
