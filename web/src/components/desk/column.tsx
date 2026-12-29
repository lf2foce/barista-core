"use client";

import { ChevronLeft } from "lucide-react";
import { cn } from "@/lib/utils";
import { MenuGlyph } from "@/components/icons";
import { useDesk } from "./desk-context";

/** Quả cầu trợ lý, đúng hình của app iPhone (Orb.swift). `busy` ⇒ dải màu trôi (kiểu dáng ở globals.css). */
export function Orb({ size = 40, busy = false }: { size?: number; busy?: boolean }) {
  return <span className={cn("orb", busy && "orb-busy")} style={{ width: size, height: size }} aria-hidden />;
}

/** Nút đầu ngăn NỔI kiểu ChatGPT: viên tròn có nền + viền, cùng họ với nút viên ở đầu khung làm việc ("Người dùng", "Vai trò & quyền").
 *  Một nút đứng riêng ⇒ `headerBtn`; nhiều nút cùng việc (cuộc trò chuyện mới + cuộc trước) ⇒ gói chung một viên `HeaderGroup` với `pillBtn`. */
export const headerBtn =
  "grid size-8 shrink-0 place-items-center rounded-full border border-border bg-surface text-foreground/80 outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";

/** Nút trong viên `HeaderGroup`: không viền riêng — viên chung đã có viền. */
export const pillBtn =
  "grid h-full w-8 shrink-0 place-items-center rounded-full text-foreground/80 outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";

export function HeaderGroup({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("inline-flex h-8 shrink-0 items-center overflow-hidden rounded-full border border-border bg-surface", className)}>{children}</div>;
}

/** Ẩn / hiện thanh bên trái (Ctrl+Shift+S) — góc trên trái của cột, như nút sidebar của Notes / Finder. */
export function RailToggle() {
  const desk = useDesk();
  const label = desk.railHidden ? "Hiện thanh bên trái (Ctrl+Shift+S)" : "Ẩn thanh bên trái (Ctrl+Shift+S)";
  return (
    <button type="button" onClick={desk.toggleRail} className={headerBtn} aria-label={label} title={label} aria-pressed={!desk.railHidden}>
      <MenuGlyph className="size-5" />
    </button>
  );
}

/** Nút ☰ ở đầu KHUNG LÀM VIỆC: chỉ khi cột danh sách màn không đứng cạnh. Hẹp (< 980px) cột là một ngăn riêng đã có nút này ⇒ chỉ cần khi thanh bên đang ẩn. */
export function AwayToggle() {
  const desk = useDesk();
  return desk.menuAway ? <span className={cn("contents", !desk.railHidden && "max-[979px]:hidden")}><RailToggle /></span> : null;
}

/** MỌI đầu ngăn (cột, khung làm việc, ngăn tin nhắn / trò chuyện) dùng đúng lớp này: cao cố định 64px, NỔI trên nền của chính ngăn — không dải nền,
 *  không đường kẻ dưới (anh Anh 18/11: cùng kiểu ô nhập trợ lý / đầu khung làm việc). Đệm phải tuỳ nơi dùng; đệm TRÁI luôn 16px (``pl-4``) ở ngăn có nút ☰:
 *  đổi màn thì nút đứng yên một chỗ, thẳng mép thẻ trắng (gói tự vẽ: app-frame.tsx đặt cùng tâm). */
export const PANE_HEADER = "flex h-16 shrink-0 items-center gap-2.5 bg-transparent";

/** Đầu cột: cùng chiều cao với đầu khung làm việc (PANE_HEADER) ⇒ các đường kẻ ngang thẳng hàng. */
export function ColumnHeader({
  title,
  subtitle,
  back,
  leading,
  children,
}: {
  title: string;
  subtitle?: string;
  back?: () => void;
  leading?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <header className={cn(PANE_HEADER, "pr-3 pl-4")}>
      <RailToggle />
      {back ? (
        <button type="button" onClick={back} className={headerBtn} aria-label="Về danh sách" title="Về danh sách">
          <ChevronLeft className="size-4" />
        </button>
      ) : null}
      {leading}
      <div className="min-w-0 flex-1">
        <h2 className="t16 truncate">{title}</h2>
        {subtitle ? <p className="t12 truncate text-muted-foreground">{subtitle}</p> : null}
      </div>
      {children}
    </header>
  );
}
