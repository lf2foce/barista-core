"use client";

import { Check, ChevronDown, ChevronLeft, ChevronRight, Maximize2, Minimize2, Pin, PinOff, Plus, RefreshCw, X, XCircle } from "lucide-react";
import { activeKey, menuScreens, tabGroupHas } from "@/lib/tabs";
import { waitingForAppContent } from "@/lib/chat";
import { cn } from "@/lib/utils";
import type { ChatCard, Input, ScreenSpec } from "@/lib/types";
import { usePage } from "@/hooks/use-page";
import { api } from "@/lib/api";
import { IconTile, moduleTint, screenTint, SfIcon } from "@/components/icons";
import { actionClass, Spinner } from "@/components/primitives";
import { newKey } from "@/lib/idempotency";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { FormBody } from "@/components/forms/form-body";
import { ScreenView } from "@/components/pages/screen-view";
import { CardView } from "@/components/pages/card";
import { DetailView } from "@/components/pages/detail";
import { TableTools, useReloadAfterChild } from "@/components/pages/table-tools";
import { DataTable, KpiRow, HeaderCharts } from "@/components/pages/table";
import { Empty } from "@/components/pages/page-content";
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { AwayToggle, headerBtn, Orb, PANE_HEADER, RailToggle } from "./column";
import { screenItemId, useDesk, type CanvasItem } from "./desk-context";
import { useChat } from "./chat-context";
import { ProposalRow, ResolveActions } from "./chat-cards";
import { BriefView, SettledLine } from "./brief";
import { FullFrameProvider } from "./full-frame";
import { EntityPick, useEntityBar } from "./entity-scope";
import { FrameHeadProvider, FrameShellProvider, HEAD_TABS, isDocument, isSelfFramed, useBareFrame, useFrameHead } from "./frame-context";
import { useFullScreen, useSolo } from "./solo";
import { TableNote } from "@/components/clamp-note";
import { BuilderBack, BuilderPreview, builderStatus } from "./builder-preview";

/** Khung làm việc: câu trả lời của trợ lý (hoặc màn bấm mở) hiện thành MỘT thẻ lớn; những thứ đang mở nằm ở MỘT hàng thẻ trên đầu, như tab trình duyệt
 *  (23/12/2026 — trước đó có hai hàng: màn ghim ở trên, "Đã mở" ở dưới). */
export function CanvasView() {
  const desk = useDesk();
  const chat = useChat();
  const solo = useSolo();
  const fullScreen = useFullScreen();
  const hero = desk.canvas.find((c) => c.id === desk.activeId);
  if (chat.builder && desk.section.kind === "assistant") {
    const builder = chat.builder;
    const app = builder.appId ? desk.canvas.find(c => c.kind === "screen" && c.spec.query === "apps.open" && c.spec.input?.app_id === builder.appId) : undefined;
    // Chỉ mở nội dung khác khi người dùng chọn một thẻ chi tiết trong lúc làm việc.
    const detail = hero && hero.id !== builder.entryId && hero.id !== app?.id &&
      (hero.kind === "card" ? hero.card.query !== "apps.open" && hero.card.query !== "apps.brief" : !!app && hero.spec.query !== "apps.home" && hero.spec.query !== "apps.open");
    if (detail) {
      return <div className="flex h-full min-h-0 flex-col bg-canvas p-2">
        <CardFrame key={hero.id} item={hero} onClose={() => {
          desk.closeItem(hero.id);
          if (app) desk.setActiveId(app.id);
        }} closeLabel="Về bản xem app" />
      </div>;
    }
    if (app?.kind !== "screen" || (chat.live && waitingForAppContent(chat.live.steps))) return <BuilderPreview/>;
    return <section className="flex h-full min-h-0 flex-col bg-surface" aria-label="Bản xem app">
      <header className="flex h-16 shrink-0 items-center gap-2 border-b border-hairline px-3 sm:px-5">
        <BuilderBack/>
        <h2 className="t14m flex min-w-0 flex-1 items-center gap-2" role="status">
          {chat.live ? <Spinner className="size-4 shrink-0 text-primary"/> : <IconTile icon={app.spec.icon} tint={screenTint(app.spec)} size={26}/>}
          <span className="truncate">{chat.live ? builderStatus(chat.live) : "Bản xem app"}</span>
        </h2>
        <PinButton spec={app.spec}/>
        <button className="t12m rounded-full border border-hairline px-3 py-1.5 disabled:opacity-40 min-[980px]:hidden"
          type="button" disabled={!!chat.live} onClick={chat.exitBuilder}>Xong</button>
        <button type="button" className={headerBtn} onClick={() => desk.refreshItem(app.id)} title="Tải lại app" aria-label="Tải lại app"><RefreshCw size={15}/></button>
        <button type="button" className={cn(headerBtn, "max-[979px]:hidden")} onClick={desk.toggleCanvasMax} aria-label={desk.canvasMax ? "Hiện chat" : "Mở rộng bản xem"}>
          {desk.canvasMax ? <Minimize2 size={16}/> : <Maximize2 size={16}/>}
        </button>
      </header>
      <div className="@container flex min-h-0 flex-1 flex-col overflow-auto p-3 sm:p-5">
        <FrameContent key={app.id} item={app}/>
      </div>
    </section>;
  }
  // phân hệ một màn: màn là CẢ khung (không đầu khung, không thẻ bọc) — màn tự vẽ các ngăn của mình (FullFrame)
  // …hoặc màn tự khai ``full_frame`` (vd Soạn: agent + văn bản) — trọn khung dù phân hệ có nhiều màn
  const bare = hero?.kind === "screen" && ((!!solo && hero.id === solo.id) || fullScreen?.id === hero.id);
  if (bare) {
    // phân hệ một màn: màn là CẢ khung — không đầu khung, không đệm, không kệ; màn tự vẽ ngăn của mình (FullFrame)
    return (
      <FullFrameProvider>
        <div className="relative flex h-full min-h-0 flex-col bg-background"><FrameContent key={hero.id} item={hero} /></div>
      </FullFrameProvider>
    );
  }
  // phân hệ một màn đang mở một thẻ TỰ VẼ KHUNG (vd một dự án): thẻ là cả ngăn, một thanh trên cùng có nút về danh sách — không hàng thẻ, không khung lồng khung
  if (solo && hero?.kind === "card" && isSelfFramed(hero.card.page)) {
    const back = () => {
      desk.openScreen(solo.screen);
      desk.closeItem(hero.id);
    };
    return (
      <div className="relative flex h-full min-h-0 flex-col bg-canvas">
        <CardFrame key={hero.id} item={hero} inCanvasView back={back} />
      </div>
    );
  }
  // một VĂN BẢN đang mở trong phân hệ nhiều màn: màn riêng dùng trọn khung (29/12) — không hàng màn ghim, nút quay lại đóng văn bản về màn vừa đứng
  if (desk.section.kind === "workspace" && hero?.kind === "card" && isDocument(hero.card.page)) {
    const back = () => {
      const first = desk.canvas.length < 2 && desk.section.kind === "workspace" ? menuScreens(desk.manifest?.workspaces.find((w) => desk.section.kind === "workspace" && w.key === desk.section.key))[0] : null;
      desk.closeItem(hero.id);
      if (first) desk.openScreen(first);
    };
    return <div className="relative flex h-full min-h-0 flex-col bg-canvas"><CardFrame key={hero.id} item={hero} inCanvasView back={back} /></div>;
  }
  return (
    <div className="relative flex h-full min-h-0 flex-col bg-canvas">
      {desk.canvasMax && hero ? null : <CanvasHeader />}
      {hero ? (
        <div className={cn("flex min-h-0 flex-1 flex-col gap-3", desk.canvasMax ? "p-2" : "p-2 pt-0 sm:p-3 sm:pt-0 min-[980px]:p-4 min-[980px]:pt-0")}>
          <CardFrame key={hero.id} item={hero} inCanvasView />
        </div>
      ) : desk.manifest ? (
        <EmptyCanvas />
      ) : (
        <div className="grid flex-1 place-items-center"><Spinner className="size-6" /></div>
      )}
    </div>
  );
}

/** Màn ghim trên đầu khung THEO CHỖ ĐANG ĐỨNG: trong một phân hệ ⇒ ghim của phân hệ đó; trợ lý / việc / tin nhắn ⇒ bộ ghim chung; trình tạo app
 *  (0098) ⇒ không có (khung dành cho app đang dựng). */
function useContextPins(): ScreenSpec[] {
  const desk = useDesk();
  const m = desk.manifest;
  if (desk.section.kind !== "workspace" || !m) return desk.quickScreens;
  const ws = m.workspaces.find((w) => w.key === (desk.section as { key: string }).key);
  const keys = new Set((m.pins ?? []).filter((p) => p.workspace === ws?.key).map((p) => p.key));
  return ws ? ws.screens.filter((s) => keys.has(s.key)) : [];
}

/** Màn liệt kê trong menu thả xuống ở đầu khung khi hẹp (không có chỗ cho một hàng nút): trong phân hệ ⇒ MỌI màn của phân hệ (như cột danh sách bên
 *  trái ở bề rộng đủ); ngoài phân hệ ⇒ màn ghim. */
function useMenuScreens(): { title: string; screens: ScreenSpec[] } {
  const desk = useDesk();
  const pins = useContextPins();
  if (desk.section.kind !== "workspace") return { title: "Màn ghim", screens: pins };
  const key = desk.section.key;
  const ws = desk.manifest?.workspaces.find((w) => w.key === key);
  return { title: ws?.title ?? "Màn", screens: menuScreens(ws) };
}

function CanvasHeader() {
  const chat = useChat();
  const desk = useDesk();
  const solo = useSolo();
  const menu = useMenuScreens();
  const entityBar = useEntityBar();
  const inbox = chat.builder ? null : desk.manifest?.inbox;
  const inWorkspace = desk.section.kind === "workspace";
  // phân hệ một màn: khi đang mở thêm thẻ (vd một dự án) thì hàng thẻ là đường quay lại màn — tên phân hệ chỉ hiện lúc chưa có thẻ nào
  const title = solo && !desk.canvas.length ? solo.ws.title : "";
  // Quy tắc chung của mọi phân hệ: hàng trên cùng mở đầu bằng TÊN phân hệ (nút mở menu các màn), rồi tới màn ghim và thẻ đang mở. Hẹp (< 980px): gộp thành một nút
  // "Vận hành › Nhật ký thao tác". Cột danh sách đang đứng cạnh thì tên đã ở đầu cột ⇒ không lặp.
  const showMenu = !solo && inWorkspace && menu.screens.length > 1;
  const pins = useRowPins();
  const hero = desk.canvas.find((c) => c.id === desk.activeId);
  const nowTitle = hero ? itemStyle(hero).title : null;
  const tabs = !title && desk.canvas.length + pins.length > 0;
  return (
    <header className={cn(PANE_HEADER, "pr-3 pl-4 min-[980px]:pr-4")}>
      {solo ? <RailToggle /> : <AwayToggle />}
      <button type="button" onClick={() => desk.setNarrowShowsCanvas(false)} className={cn("grid size-8 shrink-0 place-items-center rounded-full border border-border bg-surface hover:bg-accent min-[980px]:hidden", solo && "!hidden")} aria-label="Quay lại" title="Quay lại">
        <ChevronLeft className="size-4" />
      </button>
      {title ? (
        <div className="min-w-0 shrink-0">
          <h2 className="t16 whitespace-nowrap">{title}</h2>
        </div>
      ) : null}
      {showMenu ? (
        <ScreenMenu title={menu.title} screens={menu.screens} pins={pins}
                    trigger={<>
                      <span className={cn("shrink-0", nowTitle && "max-[979px]:font-normal max-[979px]:text-muted-foreground max-sm:hidden")}>{menu.title}</span>
                      {nowTitle ? <><ChevronRight className="size-4 shrink-0 text-muted-foreground max-sm:hidden min-[980px]:hidden" aria-hidden /><span className="min-w-0 truncate min-[980px]:hidden">{nowTitle}</span></> : null}
                      <ChevronDown className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                    </>}
                    className={cn("t16 -ml-2 inline-flex h-8 min-w-0 items-center gap-1 rounded-lg px-2 hover:bg-foreground/5 data-popup-open:bg-foreground/5 min-[980px]:shrink-0", !desk.menuAway && "min-[980px]:hidden")} label={`${menu.title} — chọn màn`} />
      ) : null}
      {tabs ? <OpenTabs pins={pins} className={cn(showMenu && "max-[979px]:hidden")} /> : <span className="flex-1" />}
      {tabs && showMenu ? <span className="flex-1 min-[980px]:hidden" /> : null}
      {entityBar && !chat.builder ? <EntityPick /> : null}
      {inbox && desk.inboxCount > 0 ? (
        <button type="button" onClick={() => desk.openScreen(inbox)} className="t14m inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full bg-ok px-3 text-white outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <SfIcon name="checkmark.seal.fill" className="size-3.5" />
          {desk.inboxCount} chờ duyệt
        </button>
      ) : null}
      {tabs && desk.canvas.length > 2 ? (
        <button type="button" onClick={desk.clearCanvas} className={cn("grid size-8 shrink-0 place-items-center rounded-full text-muted-foreground outline-none hover:bg-foreground/5 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring", showMenu && "max-[979px]:hidden")} aria-label="Đóng mọi thẻ" title="Đóng mọi thẻ">
          <XCircle className="size-[18px]" />
        </button>
      ) : null}
      {!title && !solo && menu.screens.length ? (
        <ScreenMenu title={menu.title} screens={menu.screens} trigger={<Plus className="size-4" aria-hidden />} label="Mở thêm màn" align="end"
                    className={cn(headerBtn, showMenu && (desk.menuAway ? "hidden" : "max-[979px]:hidden"))} />
      ) : null}
    </header>
  );
}

/** Danh sách màn mở được từ đầu khung (tên phân hệ, hoặc nút +); màn đã ghim đứng trên cùng. */
function ScreenMenu({ title, screens, pins = [], trigger, label, className, align = "start" }: { title: string; screens: ScreenSpec[]; pins?: ScreenSpec[]; trigger: React.ReactNode; label: string; className: string; align?: "start" | "end" }) {
  const desk = useDesk();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className={cn("outline-none focus-visible:ring-2 focus-visible:ring-ring", className)} aria-label={label} title={label}>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent align={align} className="w-72 max-w-[calc(100vw-1.5rem)]">
        <DropdownMenuGroup>
          <DropdownMenuLabel>{title}</DropdownMenuLabel>
          {[...pins, ...screens.filter((x) => !pins.some((p) => p.key === x.key))].map((s, i) => {
            const on = desk.activeId === screenItemId(s) || tabGroupHas(s, activeKey(desk.activeId));
            return (
              <Fragment key={s.key + s.query}>
                {i > 0 && i === pins.length ? <DropdownMenuSeparator /> : null}
                <DropdownMenuItem onClick={() => desk.openScreen(s)} aria-current={on ? "true" : undefined} className="gap-2.5 px-2 py-1.5">
                  <IconTile icon={s.icon} tint={screenTint(s)} size={24} />
                  <span className={cn("min-w-0 flex-1 truncate text-[14px]", on ? "font-medium" : "font-normal")}>{s.title}</span>
                  {s.badge ? <span className="t12m shrink-0 rounded-full bg-primary/12 px-2 py-px text-primary">{s.badge}</span> : null}
                  {i < pins.length ? <Pin className="size-3 shrink-0 text-muted-foreground/60" fill="currentColor" aria-label="Đã ghim" /> : null}
                  {on ? <Check className="size-4 shrink-0 text-primary" aria-hidden /> : null}
                </DropdownMenuItem>
              </Fragment>
            );
          })}
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Màn ghim đứng đầu hàng thẻ khi đang ở một phân hệ (ghim của vai + tự ghim). Ngoài phân hệ hàng chỉ có thẻ đang mở. */
function useRowPins(): ScreenSpec[] {
  const desk = useDesk();
  const solo = useSolo();
  const pins = useContextPins();
  return desk.section.kind === "workspace" && !solo ? pins : [];
}

/** MỘT hàng thẻ (tab Safari): màn GHIM của phân hệ đứng trước, luôn có, không đóng được; sau vạch là các thẻ đang mở. Thẻ đang xem nền trắng + nút đóng; bấm thẻ
 *  khác ⇒ chuyển sang, nội dung cũ không mất. Tràn ngang thì cuộn, thẻ đang xem luôn được kéo vào tầm nhìn. */
function OpenTabs({ pins, className }: { pins: ScreenSpec[]; className?: string }) {
  const desk = useDesk();
  const row = useRef<HTMLDivElement>(null);
  useEffect(() => {
    row.current?.querySelector('[data-on="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [desk.activeId, desk.canvas.length]);
  // màn đang mở đã có chỗ ở phần ghim (chính nó, hoặc một tab của nó) ⇒ không hiện lần nữa
  const pinOf = (id: string | null) => pins.find((p) => screenItemId(p) === id || tabGroupHas(p, activeKey(id)));
  const rest = desk.canvas.filter((item) => !pinOf(item.id));
  const now = pinOf(desk.activeId);
  return (
    <div ref={row} role="tablist" aria-label="Màn ghim và đang mở" className={cn("no-scrollbar flex min-w-0 flex-1 items-center gap-1 overflow-x-auto py-1", className)}>
      {pins.map((p) => (
        <RowTab key={`pin:${p.key}`} icon={p.icon} tint={screenTint(p)} title={p.title} on={p === now} pinned
                onOpen={() => { const open = desk.canvas.find((c) => pinOf(c.id) === p); if (open) desk.setActiveId(open.id); else desk.openScreen(p); }} />
      ))}
      {pins.length && rest.length ? <span className="mx-1.5 h-4 w-px shrink-0 bg-foreground/15" aria-hidden /> : null}
      {rest.map((item) => {
        const st = itemStyle(item);
        return <RowTab key={item.id} icon={st.icon} tint={st.tint} title={st.title} on={item.id === desk.activeId} onOpen={() => desk.setActiveId(item.id)} onClose={() => desk.closeItem(item.id)} />;
      })}
    </div>
  );
}

function RowTab({ icon, tint, title, on, pinned = false, onOpen, onClose }: { icon: string; tint: string; title: string; on: boolean; pinned?: boolean; onOpen: () => void; onClose?: () => void }) {
  return (
    <div data-on={on} className={cn("flex h-8 max-w-[220px] shrink-0 items-center rounded-full border", on ? "border-border bg-surface" : "border-transparent text-muted-foreground hover:bg-foreground/5 hover:text-foreground")}>
      <button type="button" role="tab" aria-selected={on} onClick={onOpen} title={pinned ? `${title} (đã ghim)` : title}
              className={cn("t14m flex h-full min-w-0 items-center gap-1.5 rounded-full pl-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring", on && onClose ? "pr-0.5" : "pr-2.5")}>
        <span className="shrink-0" style={{ color: tint }}><SfIcon name={icon} className="size-3.5" /></span>
        <span className="truncate">{title}</span>
        {pinned ? <Pin className="size-3 shrink-0 text-muted-foreground/60" fill="currentColor" aria-hidden /> : null}
      </button>
      {on && onClose ? (
        <button type="button" onClick={onClose} aria-label={`Đóng ${title}`} title="Đóng" className="mr-1 grid size-6 shrink-0 place-items-center rounded-full text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
          <X className="size-3.5" />
        </button>
      ) : null}
    </div>
  );
}

function itemStyle(item: CanvasItem): { icon: string; tint: string; title: string } {
  if (item.kind === "screen") return { icon: item.spec.icon, tint: screenTint(item.spec), title: item.spec.title };
  const c = item.card;
  if (c.kind === "proposal") return { icon: "sparkles", tint: "#af52de", title: `Đề xuất: ${c.title}` };
  return { icon: iconOfCard(c), tint: moduleTint(c.query ?? c.command ?? ""), title: c.title };
}
function iconOfCard(c: ChatCard): string {
  return c.page?.kind === "card" && c.page.icon ? c.page.icon : "list.bullet.rectangle";
}

/** Thẻ lớn: MỌI màn chuẩn là một mặt trắng bo 20, viền mảnh, chiếm trọn khung; khối con trong thẻ là ô xám nhạt. Màn tự vẽ khung (dự án, soạn thảo, giao diện riêng của gói) đứng ngoài. */
/** `onClose`: thay hành vi nút đóng (vd ngăn kiểm tra cạnh cuộc trò chuyện chỉ ẩn ngăn, không đóng thẻ). */
export function CardFrame({ item, onClose, closeLabel = "Đóng thẻ", inCanvasView = false, back = null }: { item: CanvasItem; back?: (() => void) | null; onClose?: () => void; closeLabel?: string; inCanvasView?: boolean }) {
  const desk = useDesk();
  const st = itemStyle(item);
  // nội dung tự vẽ khung (khối soạn với AI — 0231) ⇒ thẻ không vẽ đầu / viền, chỉ giao các nút cho khối (không lồng hai lớp khung)
  const [bare, setBare] = useState(() => item.kind !== "screen" && isSelfFramed(item.card.page));
  // màn mở từ menu / ghim: phụ đề nói màn thuộc đâu (phân hệ · nhóm) — không ghi "Màn ghim" cho mọi màn
  const home = item.kind === "screen" ? desk.manifest?.workspaces.find((w) => w.screens.some((s) => s.key === item.spec.key && s.query === item.spec.query)) : undefined;
  // màn là một tab của nhóm: đầu thẻ mang tên CẢ NHÓM, tên màn đã nằm ở tab đang chọn
  const family = item.kind === "screen" && item.spec.tab_of ? home?.screens.find((s) => s.key === item.spec.tab_of)?.title : undefined;
  const title = family ?? st.title;
  const sub =
    item.kind === "screen"
      ? [...new Set([home?.title, item.spec.group])].filter((x) => x && x !== title).join(" · ")
      : item.card.kind === "proposal"
        ? (desk.settled(item.card)?.label ?? "Trợ lý soạn sẵn và đã chạy thử — chưa ghi gì cho tới khi bạn xác nhận")
        : item.card.id.startsWith("open:")
          ? "Mở từ tin nhắn / thông báo"
          : `Trợ lý mở${item.card.subtitle ? ` · ${item.card.subtitle}` : ""}${item.card.page?.kind === "table" ? ` → ${item.card.page.rows.length} dòng` : ""}`;
  const actions = (
    <>
      {inCanvasView && !back ? (
        <button type="button" onClick={desk.toggleCanvasMax} className="grid size-7 max-sm:hidden place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" aria-label={desk.canvasMax ? "Thu nhỏ" : "Phóng to"} aria-pressed={desk.canvasMax} title={desk.canvasMax ? "Thu nhỏ (Esc)" : "Phóng to — thẻ chiếm trọn màn hình"}>
          {desk.canvasMax ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
        </button>
      ) : null}
      {item.kind === "screen" ? <PinButton spec={item.spec} /> : null}
      {item.kind === "screen" ? (
        <button type="button" onClick={() => desk.refreshItem(item.id)} className="grid size-7 place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" aria-label="Tải lại" title="Tải lại">
          <RefreshCw className="size-4" />
        </button>
      ) : null}
      {inCanvasView && !desk.canvasMax ? null : (   // trong khung: đóng ở thẻ trên đầu — không hai nút đóng
        <button type="button" onClick={onClose ?? (() => desk.closeItem(item.id))} className="grid size-7 place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" aria-label={closeLabel} title={closeLabel}>
          <X className="size-4" />
        </button>
      )}
    </>
  );
  // đầu thẻ gọn: màn cắm bộ lọc chính + nút hỏi trợ lý vào `tools`, đặt khoảng ngày làm phụ đề (`ownSub`) — ô số lên sát đầu thẻ.
  // Thẻ đủ rộng (đo theo THẺ, không theo cửa sổ): công cụ nằm cùng hàng tên, bên phải; hẹp: xuống một hàng riêng ngay dưới tên.
  const [tools, setTools] = useState<HTMLElement | null>(null);
  const [middle, setMiddle] = useState<HTMLElement | null>(null);
  const [ownSub, setOwnSub] = useState<string | null>(null);
  // điện thoại: tên màn đã ở hàng trên cùng ⇒ đầu thẻ chỉ còn phụ đề và nút, không nhắc lại tên
  const named = inCanvasView && !desk.canvasMax && item.kind === "screen";
  const tabbed = named && item.spec.tab_group?.length !== undefined && item.spec.tab_group.length <= HEAD_TABS;   // điện thoại: nhóm ít tab thì thanh tab thế chỗ tên thẻ, khỏi thêm một hàng
  const head = useMemo(() => (bare ? null : { tools, middle, setSub: setOwnSub }), [bare, tools, middle]);
  // cùng một cây (section › [đầu] › nội dung) ở cả hai kiểu ⇒ đổi kiểu không dựng lại nội dung (không tải lại màn)
  return (
    <FrameShellProvider value={{ actions: bare ? actions : null, back, setBare, setTitle: (t) => desk.retitleItem(item.id, t) }}>
      {/* điện thoại: CẢ thẻ cuộn (đầu thẻ + bộ lọc trôi đi theo) — đầu thẻ ghim cố định ăn mất nửa màn hình nhỏ, bảng chỉ còn vài dòng */}
      <section className={cn("@container flex min-h-0 flex-1 flex-col", !bare && "gap-3 rounded-[20px] border border-border bg-surface p-3 [--edge:12px] max-sm:overflow-y-auto min-[980px]:p-4 min-[980px]:[--edge:16px]")} aria-label={st.title}>
        {bare ? null : (
          <div className="group/head grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2.5 gap-y-2 @min-[760px]:grid-cols-[minmax(220px,1fr)_auto_auto] @min-[760px]:has-[[data-middle]:not(:empty)]:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)_auto]">
            <div className={cn("flex min-w-0 items-center gap-2.5", tabbed && "max-sm:hidden")}>
            <span className={cn("contents", named && "max-sm:hidden")}><IconTile icon={st.icon} tint={st.tint} /></span>
            <div className="min-w-0 flex-1">
              <h3 className={cn("t16 truncate", named && "max-sm:sr-only")}>{title}</h3>
              {(ownSub ?? sub) && (ownSub ?? sub) !== title ? <p className={cn("t12 text-muted-foreground", ownSub ? "line-clamp-2 select-text" : "truncate")} title={ownSub ? [sub, ownSub].join(" · ") : undefined}>{ownSub ?? sub}</p> : null}
            </div>
            </div>
            <div ref={setTools} className="col-span-2 row-start-2 flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-2 empty:hidden @min-[760px]:col-span-1 @min-[760px]:col-start-2 @min-[760px]:row-start-1 @min-[760px]:justify-end group-has-[[data-middle]:not(:empty)]/head:row-start-3 @min-[760px]:group-has-[[data-middle]:not(:empty)]/head:col-start-3 @min-[760px]:group-has-[[data-middle]:not(:empty)]/head:row-start-1" />
            <div ref={setMiddle} data-middle className={cn("col-span-2 row-start-2 min-w-0 empty:hidden", tabbed && "max-sm:col-span-1 max-sm:row-start-1", "@min-[760px]:col-span-1 @min-[760px]:col-start-2 @min-[760px]:row-start-1")} />
            <div className="col-start-2 row-start-1 flex shrink-0 items-center @min-[760px]:col-start-3 @min-[760px]:group-has-[[data-middle]:not(:empty)]/head:col-start-4">{actions}</div>
          </div>
        )}
        <div className={cn("flex min-h-0 flex-1 flex-col", !bare && "overflow-y-auto max-sm:flex-none max-sm:overflow-visible",
                         // vùng cuộn phủ tới mép thẻ: vạch cuộn sát mép, dòng bảng trôi tới tận đáy thẻ chứ không bị cắt lơ lửng
                         !bare && "-mx-(--edge) -mb-(--edge) rounded-b-[19px] px-(--edge) pb-(--edge)")}>
          <FrameHeadProvider value={head}>
            <FrameContent item={item} />
          </FrameHeadProvider>
        </div>
      </section>
    </FrameShellProvider>
  );
}

/** Ghim / bỏ ghim màn của CHÍNH mình (0098): màn ghim luôn đứng đầu hàng thẻ của phân hệ. Màn ghim mặc định theo vai không có nút (vai quyết). */
function PinButton({ spec }: { spec: ScreenSpec }) {
  const desk = useDesk();
  const [busy, setBusy] = useState(false);
  const ws = desk.manifest?.workspaces.find((w) => w.screens.some((s) => s.key === spec.key && s.query === spec.query))?.key;
  if (!ws) return null;
  const pin = desk.manifest?.pins.find((p) => p.workspace === ws && p.key === spec.key);
  if (pin && !pin.mine) return null;
  const label = pin ? "Bỏ ghim" : "Ghim lên hàng trên đầu";
  const toggle = async () => {
    setBusy(true);
    try {
      const r = await api.command(pin ? "core.unpin" : "core.pin", { workspace: ws, key: spec.key }, newKey());
      if (r.status !== "ok") desk.show(r.error || label, true);
      else await desk.reloadManifest();
    } catch (e) {
      desk.show(e instanceof Error ? e.message : label, true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" disabled={busy} onClick={() => void toggle()} aria-pressed={!!pin} aria-label={label} title={label}
            className={cn("grid size-7 place-items-center rounded-md hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring", pin ? "text-primary" : "text-muted-foreground hover:text-foreground")}>
      {pin ? <PinOff className="size-4" /> : <Pin className="size-4" />}
    </button>
  );
}

function FrameContent({ item }: { item: CanvasItem }) {
  const desk = useDesk();
  if (item.kind === "screen") return <ScreenView viewId={item.id} spec={item.spec} refresh={item.rev} onChanged={() => void desk.refreshInbox()} />;
  const card = item.card;
  if (card.kind === "proposal") return <ProposalBody card={card} />;
  const spec = desk.screenFor(card.query ?? "");
  // cùng truy vấn với một màn ghim ⇒ có luôn bộ lọc, nút thao tác dòng, xuất Excel của màn đó
  if (spec) return <ScreenView viewId={item.id} refresh={item.rev} initialSort={card.sort} initialFind={card.find} spec={spec} initialFilters={card.input ?? {}} initialPage={card.page ?? null} onChanged={() => void desk.refreshInbox()} />;
  if (card.page?.kind === "detail" && card.page.sheet?.compose && card.query) return <LiveSheetPage card={card} />;
  if (card.page && card.query) return <LivePage card={card} rev={item.rev} />;
  if (card.page) return <StaticPage page={card.page} />;
  return <Empty text="Thẻ không có nội dung" />;
}

/** TỜ GIẤY ĐANG LẬP (0251 lát 2 "Soạn với agent"): chat bên cạnh viết đoạn / điền ô ⇒ mỗi lần một lệnh chạy xong (``desk.changes``) đọc lại đúng
 *  trang đó bằng quyền người xem — số trên giấy luôn sống, không có gì để đồng bộ. Lỗi tải lại ⇒ giữ bản đang có. */
function LiveSheetPage({ card }: { card: ChatCard }) {
  const desk = useDesk();
  const [page, setPage] = useState(card.page!);
  const [rev, setRev] = useState(0);
  const { changes } = desk;
  useEffect(() => {
    if (!changes && !rev) return;
    let alive = true;
    void api.query(card.query!, card.input ?? {}).then((p) => alive && setPage(p)).catch(() => null);
    return () => {
      alive = false;
    };
  }, [changes, rev, card.query, card.input]);
  if (page.kind !== "detail") return <StaticPage page={page} onChanged={() => setRev((n) => n + 1)} />;
  return <DetailView page={page} onChanged={() => setRev((n) => n + 1)} />;
}

/** Thẻ mở từ một truy vấn (phiếu duyệt, hồ sơ…): bấm thao tác trong thẻ xong ⇒ đọc lại đúng truy vấn đó bằng quyền người xem, để thẻ nói trạng thái
 *  mới (vd phiếu đã duyệt thì hết nút "Duyệt") — không giữ bản cũ rồi bấm lần hai mới báo "đã xử lý". Lỗi tải lại ⇒ giữ bản đang có. */
function LivePage({ card, rev }: { card: ChatCard; rev?: number }) {
  const desk = useDesk();
  const { page, reload, more } = usePage(card.query!, card.input ?? {}, card.page);
  useReloadAfterChild(reload);
  const seen = useRef(rev);
  useEffect(() => {
    if (rev === seen.current) return;
    seen.current = rev;
    void reload();
  }, [rev, reload]);
  if (!page) return null;
  const changed = () => { void reload(); void desk.refreshInbox(); };
  return (
    <>
      {page.kind === "table" && card.query ? <TableTools page={page} query={card.query} input={card.input ?? {}} onChanged={changed} /> : null}
      <StaticPage page={page} onMore={more} onChanged={changed} />
    </>
  );
}

/** Trang không gắn màn ghim nào (gợi ý căn, profile căn, kết quả tìm…): vẽ thẳng KPI + bảng / chi tiết / thẻ. */
function StaticPage({ page, onChanged, onMore }: { onMore?: () => Promise<void>; page: NonNullable<ChatCard["page"]>; onChanged?: () => void }) {
  const head = useFrameHead();
  useBareFrame(isSelfFramed(page));
  if (page.kind === "detail") return <DetailView page={page} onChanged={onChanged} />;
  if (page.kind === "card") return <FrameHeadProvider value={null}><CardView page={page} head={head} onChanged={onChanged} /></FrameHeadProvider>;
  return (
    <div className="flex flex-col gap-3">
      <KpiRow kpis={page.kpis} inset />
      <TableNote page={page} at="top" />
      <HeaderCharts page={page} />
      {page.rows.length ? <DataTable page={page} onMore={onMore} /> : <Empty text={page.empty} />}
      <TableNote page={page} at="foot" />
    </div>
  );
}

/**
 * Thẻ đề xuất trên khung làm việc: bản chạy thử chuẩn trước (hồ sơ · cũ → mới · vì sao · đảo được) cùng nút Xác nhận / Xem, sửa / Bỏ — cùng hình với thẻ trong chat.
 * "Xem, sửa" mới mở form đủ ô (thẻ không bày cả form lên màn). Đã quyết ⇒ server nói trạng thái (`state`), kèm đường mở đúng phiếu nếu thành "Đã gửi duyệt".
 */
function ProposalBody({ card }: { card: ChatCard }) {
  const desk = useDesk();
  const chat = useChat();
  const [editing, setEditing] = useState(!card.brief || card.source !== "morning");
  const [dismissing, setDismissing] = useState(false);
  const done = desk.settled(card);
  const resumable = card.resumable === true;
  const morning = card.source === "morning"; // đề xuất soạn sẵn buổi sáng (0074 A) — quyết qua morning/{id}/decide
  if (done)
    return (
      <div className="flex flex-col gap-2">
        <SettledLine settled={done} className="t16" />
        <ResolveActions card={card} />
      </div>
    );
  const finish = (message: string, approvalId?: string, status?: string) => {
    desk.setConfirmed(card.id, message, approvalId, status);
    if (status === "dismissed") chat.addSystem(`✕ Đã bỏ đề xuất: ${card.title}`);
    else if (!status || status === "ok" || status === "pending_approval") chat.addSystem(`✓ ${message}`);
    void desk.refreshInbox();
  };
  const confirm = async (input: Input, key: string) => {
    const o = morning ? await chat.decideMorning(card, "confirm", input, key) : await chat.decide(card, "confirm", input, key);
    if (o.done) finish(o.message, o.approvalId, o.status);
    return o;
  };
  const dismiss = async () => {
    setDismissing(true);
    try {
      const o = morning ? await chat.decideMorning(card, "dismiss", {}, newKey()) : await chat.decide(card, "dismiss", {}, newKey());
      if (o.done) finish(o.message, o.approvalId, o.status);
      else desk.show(o.message || o.status, true);
    } finally {
      setDismissing(false);
    }
  };
  if (!editing) {
    return (
      <ProposalRow card={card} onEdit={() => setEditing(true)} />
    );
  }
  return (
    <div className="flex flex-col gap-3">
      {card.brief ? <BriefView brief={card.brief} className="rounded-[var(--panel-r)] bg-panel px-3.5 py-3" /> : null}
      <FormBody
        key={card.id}
        action={{ command: card.command ?? "", title: "Xác nhận", style: "primary", bind: {}, preset: {}, when: {}, importable: false }}
        initial={desk.proposalEdits[card.id] ?? card.input ?? {}}
        prefetched={card.fields}
        embedded
        onEdit={(v) => desk.setProposalEdit(card.id, v)}
        // lượt đang dừng (0049): Xác nhận chạy lệnh bằng quyền NGƯỜI qua `decide` rồi trợ lý làm tiếp; thẻ cũ: gọi lệnh trực tiếp
        submitter={morning || resumable ? confirm : undefined}
        onDone={(m) => { if (!morning && !resumable) finish(m.replace("Xác nhận: ", "")); }}
      />
      {resumable || morning ? (
        <div className="flex flex-wrap items-center gap-2.5">
          <button type="button" onClick={() => void dismiss()} disabled={dismissing} className={actionClass("destructive")}>
            <XCircle className="size-3.5" aria-hidden />
            {dismissing ? "Đang bỏ…" : "Bỏ đề xuất"}
          </button>
        </div>
      ) : null}
    </div>
  );
}

function EmptyCanvas() {
  const desk = useDesk();
  const chat = useChat();
  const pins = useContextPins();
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-4 px-6 text-center">
      <Orb size={64} busy={!!chat.live} />
      <h3 className="t16">Chưa có gì mở</h3>
      <p className="t14 max-w-[420px] text-balance text-muted-foreground">Hỏi trợ lý hoặc chọn một mục trên thanh bên để mở ở đây.</p>
      <div className="flex max-w-[560px] flex-wrap justify-center gap-2">
        {pins.map((p) => (
          <button key={p.key + p.query} type="button" onClick={() => desk.openScreen(p)} className={cn(actionClass("default"), "rounded-full")}>
            <span style={{ color: screenTint(p) }}><SfIcon name={p.icon} className="size-3.5" /></span>
            {p.title}
          </button>
        ))}
      </div>
    </div>
  );
}
