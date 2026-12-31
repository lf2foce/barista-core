"use client";

import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { PanelIcon, SfIcon } from "@/components/icons";
import { cn } from "@/lib/utils";
import { activeKey, menuScreens, tabGroupHas } from "@/lib/tabs";
import type { WorkspaceSpec } from "@/lib/types";
import { Rail } from "./rail";
import { screenItemId, useDesk } from "./desk-context";

// Thanh bên + danh sách màn NỔI cạnh biểu tượng khi rê chuột: khung nhỏ vừa số màn, đè lên nội dung (không đẩy), rời chuột ⇒ thu lại. Nút thanh bên ⇒ ẩn hết;
// chạm mép trái ⇒ hiện lại tạm. "Luôn mở danh sách" ⇒ danh sách màn đứng cố định cạnh thanh bên. Cảm ứng không có rê chuột: chạm vào phân hệ là mở luôn danh sách.

const OPEN_MS = 110;    // lướt ngang qua thanh bên không làm bật danh sách
const SWITCH_MS = 140;  // đi chéo từ biểu tượng sang danh sách có thể cắt qua mục bên dưới — chưa đổi vội
const CLOSE_MS = 240;   // trượt tay ra ngoài một chút không mất danh sách

type Peek = { key: string | null; enter: (w: WorkspaceSpec | null, el?: HTMLElement) => void; openNow: (w: WorkspaceSpec, el: HTMLElement) => void };
const Ctx = createContext<Peek>({ key: null, enter: () => undefined, openNow: () => undefined });
export const useMenuPeek = () => useContext(Ctx);

/** Phân hệ có từ hai màn mới có danh sách để mở; một màn thì bấm là vào thẳng. */
const listable = (w: WorkspaceSpec | null | undefined) => (w && menuScreens(w).length > 1 ? w.key : null);

export function SideMenu() {
  const desk = useDesk();
  const hidden = desk.railHidden;
  const [key, setKey] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);   // giữ nội dung trong lúc trượt vào
  const [edge, setEdge] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const float = useRef<HTMLDivElement>(null);
  const anchor = useRef<HTMLElement | null>(null);   // biểu tượng mà khung nổi bám theo
  const here = desk.section.kind === "workspace" ? desk.section.key : null;
  const dockedKey = desk.menuDocked && !hidden ? here : null;   // danh sách này đang đứng cố định sẵn ⇒ không trượt ra thêm lần nữa

  const later = useCallback((ms: number, fn: () => void) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(fn, ms);
  }, []);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const put = useCallback((k: string | null) => { setKey(k); if (k) setShown(k); }, []);
  const close = useCallback(() => { if (timer.current) clearTimeout(timer.current); setKey(null); setEdge(false); }, []);

  const enter = useCallback((w: WorkspaceSpec | null, el?: HTMLElement) => {
    const k = listable(w);
    later(key ? SWITCH_MS : OPEN_MS, () => { if (el) anchor.current = el; put(k === dockedKey ? null : k); });
  }, [key, later, put, dockedKey]);
  const openNow = useCallback((w: WorkspaceSpec, el: HTMLElement) => {
    if (timer.current) clearTimeout(timer.current);
    anchor.current = el;
    const k = listable(w);
    put(k === dockedKey ? null : k);
  }, [put, dockedKey]);

  // hàng đầu của khung nằm ngang biểu tượng; gần đáy thì kéo lên cho vừa màn hình
  useLayoutEffect(() => {
    const el = float.current, at = anchor.current, root = box.current;
    if (!key || !el || !at || !root) return;
    const top = at.getBoundingClientRect().top - root.getBoundingClientRect().top - 4;
    el.style.top = `${Math.max(8, Math.min(top, root.clientHeight - el.offsetHeight - 8))}px`;
  }, [key, shown]);

  useEffect(() => {
    if (!key && !edge) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    // chạm / bấm ra ngoài (cảm ứng không có sự kiện rời chuột)
    const onDown = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) close(); };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener("pointerdown", onDown); };
  }, [key, edge, close]);

  const value = useMemo(() => ({ key, enter, openNow }), [key, enter, openNow]);
  if (desk.canvasMax) return null;
  const out = hidden && !edge;
  const revealAll = () => {
    setEdge(true);
    anchor.current = box.current?.querySelector<HTMLElement>("nav [aria-current=page]") ?? null;
    put(listable(desk.manifest?.workspaces.find((w) => w.key === here)));
  };
  return (
    <Ctx.Provider value={value}>
      {hidden ? (
        <button type="button" aria-label="Hiện thanh bên trái" title="Hiện thanh bên trái"
                onPointerEnter={(e) => e.pointerType === "mouse" && later(80, revealAll)}
                onPointerLeave={(e) => { if (e.pointerType === "mouse") later(CLOSE_MS, close); }}
                onClick={revealAll}
                className="group/edge absolute inset-y-0 left-0 z-30 w-3 outline-none max-sm:hidden">
          <span className="absolute top-1/2 left-[3px] h-14 w-1 -translate-y-1/2 rounded-full bg-foreground/15 transition-colors group-hover/edge:bg-primary/60 group-focus-visible/edge:bg-primary" aria-hidden />
        </button>
      ) : null}
      <div
        ref={box}
        onPointerEnter={() => { if (timer.current) clearTimeout(timer.current); }}
        onPointerLeave={(e) => { if (e.pointerType === "mouse") later(CLOSE_MS, close); }}
        onBlur={(e) => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget as Node)) close(); }}
        inert={out}
        className={cn(
          "max-sm:contents sm:h-full sm:shrink-0",
          hidden ? "max-sm:[&>nav]:hidden sm:absolute sm:inset-y-0 sm:left-0 sm:z-40 sm:transition-transform sm:duration-200 sm:ease-out motion-reduce:transition-none" : "sm:relative sm:z-40",
          hidden && (out ? "sm:-translate-x-[calc(100%+2px)]" : "sm:translate-x-0"),
        )}
      >
        <Rail />
        {/* đệm bên trái thuộc về khung này ⇒ đi từ biểu tượng sang danh sách không bị coi là rời chuột */}
        <div
          ref={float}
          inert={!key}
          // tay đã tới danh sách ⇒ bỏ lệnh đổi mục của biểu tượng vừa lướt chéo qua
          onPointerEnter={() => { if (timer.current) clearTimeout(timer.current); }}
          className={cn(
            "absolute left-full flex max-h-[calc(100%-16px)] w-max max-w-[320px] min-w-[216px] flex-col pl-1.5 transition-[opacity,scale] duration-150 ease-out motion-reduce:transition-none max-sm:hidden",
            key ? "scale-100 opacity-100" : "pointer-events-none scale-[0.98] opacity-0",
          )}
          style={{ transformOrigin: "left top" }}
        >
          <div className="flex min-h-0 flex-col overflow-hidden rounded-[18px] border border-border bg-popover/95 text-popover-foreground shadow-[0_14px_44px_-10px_rgb(0_0_0/0.28)] backdrop-blur-xl">
            {shown ? <FloatMenu wsKey={shown} onPick={close} /> : null}
          </div>
        </div>
      </div>
    </Ctx.Provider>
  );
}

/** Các màn của một phân hệ trong khung nổi: hàng gọn, biểu tượng nét một màu. Có thể là phân hệ KHÁC phân hệ đang đứng ⇒ bấm là vào phân hệ đó, đúng màn đã chọn. */
function FloatMenu({ wsKey, onPick }: { wsKey: string; onPick: () => void }) {
  const desk = useDesk();
  const w = desk.manifest?.workspaces.find((x) => x.key === wsKey);
  const screens = menuScreens(w);
  const groups = [...new Set(screens.map((s) => s.group))];
  const here = desk.section.kind === "workspace" && desk.section.key === wsKey;
  const row = "flex h-9 w-full items-center gap-2.5 rounded-[10px] px-2.5 text-left text-[14px] outline-none hover:bg-foreground/[0.06] focus-visible:ring-2 focus-visible:ring-ring";
  const dock = () => {
    if (!here) desk.select({ kind: "workspace", key: wsKey });
    if (desk.railHidden) desk.toggleRail();
    if (!desk.menuDocked) desk.toggleMenuDock();
    onPick();
  };
  return (
    <nav aria-label={`Màn ${w?.title ?? "ứng dụng"}`} className="flex min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
        {groups.map((g) => (
          <section key={g || "_"} aria-label={g || w?.title}>
            {g && groups.length > 1 ? <h3 className="t12m px-2.5 pt-2 pb-1 text-muted-foreground">{g}</h3> : null}
            {screens.filter((s) => s.group === g).map((s) => {
              const id = screenItemId(s);
              const on = here && (desk.activeId === id || tabGroupHas(s, activeKey(desk.activeId)));
              return (
                <button key={id} type="button" aria-current={on ? "true" : undefined} className={cn(row, on && "bg-primary/12 font-medium text-primary hover:bg-primary/12")}
                        onClick={() => { if (here) desk.openScreen(s); else desk.select({ kind: "workspace", key: wsKey }, s); onPick(); }}>
                  <SfIcon name={s.icon} className={cn("size-[18px] shrink-0", !on && "text-muted-foreground")} />
                  <span className="min-w-0 flex-1 truncate">{s.title}</span>
                  {s.badge ? <span className="t12m shrink-0 rounded-full bg-primary/12 px-2 py-px text-primary">{s.badge}</span> : null}
                </button>
              );
            })}
          </section>
        ))}
      </div>
      <div className="shrink-0 border-t border-hairline p-1.5 max-[979px]:hidden">
        <button type="button" onClick={dock} className={cn(row, "text-muted-foreground")} title="Danh sách đứng cố định cạnh thanh bên">
          <PanelIcon className="size-[18px] shrink-0" />
          <span className="truncate">Luôn mở danh sách</span>
        </button>
      </div>
    </nav>
  );
}
