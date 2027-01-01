"use client";

import { useLayoutEffect, useRef } from "react";
import { cn } from "@/lib/utils";

/**
 * Thanh chọn một trong vài mục (segmented control của Apple): nền viên thuốc, mục đang chọn nổi lên. MỘT chỗ vẽ cho tab của màn, trang của thẻ,
 * góc nhìn Bảng / Kanban / Lịch, thanh Ngày / Tuần của lịch — sửa kiểu ở đây là mọi màn và mọi thẻ trong chat đổi theo.
 */
export function Segmented<K extends string>({ items, value, onChange, label, size = "md", className }: {
  items: readonly { key: K; title: string }[];
  value: K;
  onChange: (key: K) => void;
  label: string;
  size?: "sm" | "md";
  className?: string;
}) {
  const active = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const tab = active.current;
    const bar = tab?.parentElement;
    if (!tab || !bar || bar.scrollWidth <= bar.clientWidth) return;
    // Chỉ cuộn thanh tab, giữ nguyên vị trí của trang và khung chat.
    const { left, right } = tab.getBoundingClientRect();
    const bounds = bar.getBoundingClientRect();
    bar.scrollLeft += Math.min(0, left - bounds.left - 2) || Math.max(0, right - bounds.right + 2);
  }, [value]);

  return (
    <div className={cn("no-scrollbar flex w-fit max-w-full shrink-0 gap-0.5 overflow-x-auto rounded-full bg-foreground/[0.06] p-0.5", className)} role="tablist" aria-label={label}>
      {items.map((it) => {
        const on = it.key === value;
        return (
          <button key={it.key} ref={on ? active : undefined} type="button" role="tab" aria-selected={on} onClick={() => { if (!on) onChange(it.key); }}
                  className={cn("whitespace-nowrap rounded-full outline-none focus-visible:ring-2 focus-visible:ring-ring", size === "sm" ? "t12m px-3 py-1" : "t14m px-3.5 py-1.5 max-sm:px-2.5",
                    on ? "bg-surface text-foreground shadow-sm dark:bg-foreground/20" : "text-muted-foreground hover:text-foreground")}>
            {it.title}
          </button>
        );
      })}
    </div>
  );
}
