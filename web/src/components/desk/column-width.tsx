"use client";

import { useCallback, useState } from "react";
import { cn } from "@/lib/utils";

// Độ rộng CỘT GIỮA của khung (danh sách phân hệ / trò chuyện…): kéo mép phải để đổi, nhớ riêng cho từng loại cột trong trình duyệt.
// Cột trò chuyện cần rộng (mặc định như cũ); cột chọn màn của phân hệ chỉ là danh sách nút nên mặc định hẹp hơn.

export type ColumnKind = "chat" | "menu" | "word" | "builder";

const LIMITS: Record<ColumnKind, { min: number; max: number; def: string }> = {
  builder: { min: 290, max: 540, def: "clamp(300px,29%,400px)" },
  chat: { min: 300, max: 720, def: "clamp(330px,34%,440px)" },
  menu: { min: 200, max: 520, def: "264px" },
  word: { min: 300, max: 720, def: "368px" },   // ngăn trợ lý cạnh trang giấy (màn Văn bản)
};
const key = (k: ColumnKind) => `barista.col.${k}`;

function read(kind: ColumnKind): number | null {
  try {
    const v = Number(localStorage.getItem(key(kind)));
    return Number.isFinite(v) && v >= LIMITS[kind].min && v <= LIMITS[kind].max ? v : null;
  } catch {
    return null;
  }
}

/** Độ rộng đang dùng (`css` cho biến CSS) + tay nắm kéo; mặc định theo loại cột cho tới khi người dùng kéo. */
export function useColumnWidth(kind: ColumnKind) {
  // mọi loại cột đọc một lần khi mở khung (khung chỉ vẽ sau khi tải xong menu ⇒ không lệch với bản dựng sẵn); đổi loại cột ⇒ dùng giá trị của loại đó
  const [saved, setSaved] = useState<Record<ColumnKind, number | null>>(() => ({ chat: read("chat"), menu: read("menu"), word: read("word"), builder: read("builder") }));
  const px = saved[kind];

  const set = useCallback(
    (v: number | null) => {
      const next = v === null ? null : Math.min(LIMITS[kind].max, Math.max(LIMITS[kind].min, Math.round(v)));
      setSaved((cur) => ({ ...cur, [kind]: next }));
      try {
        if (next === null) localStorage.removeItem(key(kind));
        else localStorage.setItem(key(kind), String(next));
      } catch {
        /* không lưu được thì thôi — vẫn dùng trong phiên */
      }
    },
    [kind],
  );

  const css = px === null ? LIMITS[kind].def : `${px}px`;
  const onPointerDown = (e: React.PointerEvent<HTMLElement>) => {
    const col = e.currentTarget.parentElement;
    if (!col) return;
    e.preventDefault();
    const left = col.getBoundingClientRect().left;
    const move = (ev: PointerEvent) => set(ev.clientX - left);
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      document.body.style.removeProperty("cursor");
    };
    document.body.style.cursor = "col-resize";
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  const onKeyDown = (e: React.KeyboardEvent<HTMLElement>) => {
    const cur = px ?? (e.currentTarget.parentElement?.getBoundingClientRect().width ?? LIMITS[kind].min);
    if (e.key === "ArrowLeft") set(cur - 24);
    else if (e.key === "ArrowRight") set(cur + 24);
    else if (e.key === "Home") set(null);
    else return;
    e.preventDefault();
  };
  return { css, onPointerDown, onKeyDown, reset: () => set(null) };
}

/** Mép kéo ở bên phải cột (chỉ từ 980px — dưới đó cột chiếm cả màn). Nhấp đúp ⇒ về độ rộng mặc định; ← → chỉnh bằng bàn phím.
 *  `grip`: cột là một thẻ nổi (không có đường ngăn để nhìn ra mép) ⇒ vẽ sẵn tay nắm giữa khe. */
export function ColumnResizer({ w, grip = false, className }: { w: ReturnType<typeof useColumnWidth>; grip?: boolean; className?: string }) {
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Kéo để đổi độ rộng cột (nhấp đúp: về mặc định)"
      tabIndex={0}
      onPointerDown={w.onPointerDown}
      onKeyDown={w.onKeyDown}
      onDoubleClick={w.reset}
      className={cn("absolute inset-y-0 z-20 hidden cursor-col-resize touch-none outline-none after:absolute",
                    grip ? "-right-3.5 w-3.5 after:top-1/2 after:left-[5px] after:h-10 after:w-1 after:-translate-y-1/2 after:rounded-full after:bg-foreground/25 after:transition-all hover:after:h-16 hover:after:bg-primary focus-visible:after:bg-primary active:after:h-16 active:after:bg-primary"
                      : "-right-1 w-2 after:inset-y-0 after:left-[3px] after:w-px after:bg-transparent hover:after:bg-primary/40 focus-visible:after:bg-primary min-[980px]:block",
                    className)}
    />
  );
}
