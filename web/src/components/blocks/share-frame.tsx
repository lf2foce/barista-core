"use client";

import { X } from "lucide-react";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Initials, actionClass } from "@/components/primitives";
import type { Look } from "@/lib/look";
import { cn } from "@/lib/utils";

/**
 * Vỏ của mọi hộp chia sẻ (ADR 0299, 0303), xếp theo lối quen của Google Drive: một ô thêm người ở trên, dưới là người đang có quyền, đổi quyền ngay trên dòng, xong thì
 * bấm Xong. Đã chọn người thì phần dưới nhường chỗ cho quyền và nút Chia sẻ (`acts`).
 */
export function ShareFrame({ title, sub, look, focus, acts, onClose, children }: {
  title: string; sub?: string; look?: Look | null; focus?: React.RefObject<HTMLElement | null>; acts?: React.ReactNode; onClose: () => void; children: React.ReactNode;
}) {
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent showCloseButton={false} initialFocus={focus} style={look?.vars as React.CSSProperties | undefined}
                     className={cn("flex max-h-[min(44rem,calc(100dvh-2rem))] flex-col gap-0 overflow-hidden p-0 sm:max-w-lg", look ? "rounded-[20px]" : "rounded-2xl", look?.dark && "dark")}>
        <header className={cn("flex items-start gap-3 px-5 pt-5", look?.wash ? "mb-4 pb-4" : "pb-3")} style={look?.wash ? { background: look.wash } : undefined}>
          <div className="min-w-0 flex-1">
            <DialogTitle className={cn("line-clamp-2 break-words", look ? "text-[22px] leading-7 font-extrabold tracking-[-0.01em]" : "t16m")}>{title}</DialogTitle>
            {sub ? <p className={cn("t14 truncate", look?.wash ? "text-foreground/80" : "text-muted-foreground")}>{sub}</p> : null}
          </div>
          <button type="button" onClick={onClose} aria-label="Đóng" className="grid size-9 shrink-0 place-items-center rounded-full text-muted-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring"><X className="size-5" /></button>
        </header>
        <div className="flex min-h-0 flex-col gap-4 overflow-y-auto px-5 pb-5">{children}</div>
        <footer className="flex justify-end gap-2 border-t border-hairline px-5 py-3">
          {acts ?? <button type="button" onClick={onClose} className={cn(actionClass("primary"), "h-10 rounded-xl px-6")}>Xong</button>}
        </footer>
      </DialogContent>
    </Dialog>
  );
}

/** Một dòng trong "Người có quyền": ai, vì sao, và bên phải là quyền. */
export function AccessRow({ name, note, mark, children }: { name: string; note?: React.ReactNode; mark?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3 py-2">
      {mark ?? <Initials name={name} size={36} />}
      <div className="min-w-0 flex-1">
        <p className="t14 truncate font-medium">{name}</p>
        {note ? <p className="t12 truncate text-muted-foreground">{note}</p> : null}
      </div>
      {children}
    </div>
  );
}
