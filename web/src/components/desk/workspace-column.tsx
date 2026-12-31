"use client";

import { ChevronRight, Pin } from "lucide-react";
import { activeKey, menuScreens, tabGroupHas } from "@/lib/tabs";
import { cn } from "@/lib/utils";
import { IconTile, PanelIcon, screenTint } from "@/components/icons";
import { ColumnHeader, headerBtn } from "./column";
import { screenItemId, useDesk } from "./desk-context";

/** Cột một phân hệ (Rail.swift WorkspaceColumn): các màn theo nhóm, ghim theo vai đánh dấu ghim; bấm ⇒ mở trên khung làm việc. */
export function WorkspaceColumn({ wsKey }: { wsKey: string }) {
  const desk = useDesk();
  const w = desk.manifest?.workspaces.find((x) => x.key === wsKey);
  const screens = menuScreens(w);   // màn là tab của màn khác (rà màn 06/12) mở qua thanh tab của màn gốc
  const groups = [...new Set(screens.map((s) => s.group))];
  const pinned = new Set(desk.quickScreens.map((s) => screenItemId(s)));
  return (
    <nav aria-label={`Màn ${w?.title ?? "ứng dụng"}`} className="flex h-full min-h-0 flex-col bg-surface">
      <ColumnHeader title={w?.title ?? ""}>
        <button type="button" onClick={desk.toggleMenuDock} className={cn(headerBtn, "border-transparent bg-transparent text-muted-foreground max-[979px]:hidden")} aria-label="Thu danh sách lại" title="Thu danh sách lại, rê chuột mới hiện">
          <PanelIcon className="size-5" />
        </button>
      </ColumnHeader>
      <div className="min-h-0 flex-1 overflow-y-auto px-1.5 py-2">
        {groups.map((g, gi) => {
          // GẤP LẠI (rà menu 20/11/2026): phân hệ nhiều nhóm (> 4) chỉ mở 3 nhóm đầu; nhóm gấp tự mở khi đang đứng ở một màn của nó, luôn ghi số màn.
          // Màn thiết lập không còn nằm trong phân hệ nghiệp vụ (đã về Cài đặt). Cài đặt là MỤC LỤC (như Cài đặt của macOS): mọi nhóm luôn mở (rà 06/12)
          const fold = wsKey !== "settings" && !!g && groups.length > 4 && gi >= 3;
          const Wrap = fold ? "details" : "div";
          return (
          <section key={g || "_"} aria-label={g || w?.title}>
            <Wrap className={fold ? "group/fold" : undefined} {...(fold ? { open: screens.some((s) => s.group === g && tabGroupHas(s, activeKey(desk.activeId))) } : {})}>
            {g ? (fold ? <summary className="t12m mt-2 flex cursor-pointer list-none items-center gap-1.5 rounded-md px-3 py-1.5 text-muted-foreground outline-none select-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">{g}<span className="tnum opacity-70">{screens.filter((s) => s.group === g).length}</span><ChevronRight className="ml-auto size-3.5 transition-transform group-open/fold:rotate-90" aria-hidden /></summary> : <h3 className="t12m px-3 pt-3 pb-1 text-muted-foreground">{g}</h3>) : null}
            <ul>
              {screens
                .filter((s) => s.group === g)
                .map((s) => {
                  const id = screenItemId(s);
                  const on = desk.activeId === id || tabGroupHas(s, activeKey(desk.activeId));
                  return (
                    <li key={id}>
                      <button
                        type="button"
                        onClick={() => desk.openScreen(s)}
                        aria-current={on ? "true" : undefined}
                        className={cn(
                          "flex w-full items-center gap-2.5 rounded-[10px] px-2.5 py-[7px] text-left outline-none focus-visible:ring-2 focus-visible:ring-ring",
                          on ? "bg-primary/12" : "hover:bg-foreground/5",
                        )}
                      >
                        <IconTile icon={s.icon} tint={screenTint(s)} size={28} />
                        <span className={cn("min-w-0 flex-1 truncate text-[14px]", on ? "font-medium" : "font-normal")}>{s.title}</span>
                        {s.badge ? <span className="t12m shrink-0 rounded-full bg-primary/12 px-2 py-px text-primary">{s.badge}</span> : null}
                        {pinned.has(id) ? (
                          <Pin className="size-3 shrink-0 text-muted-foreground/70" fill="currentColor" aria-label="Màn ghim của vai">
                            <title>Màn ghim của vai</title>
                          </Pin>
                        ) : null}
                      </button>
                    </li>
                  );
                })}
            </ul>
            </Wrap>
          </section>
          );
        })}
      </div>
    </nav>
  );
}
