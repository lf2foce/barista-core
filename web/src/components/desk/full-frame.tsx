"use client";

import { RefreshCw } from "lucide-react";
import { createContext, useContext } from "react";
import { cn } from "@/lib/utils";
import { PANE_HEADER, RailToggle } from "./column";
import { useDesk } from "./desk-context";
import { ScreensMenu } from "./screens-menu";
import { useFullScreen, useSolo } from "./solo";

/**
 * Màn đang chiếm TRỌN khung làm việc (phân hệ chỉ có một màn — `useSolo`): khung không vẽ đầu riêng, màn tự vẽ các ngăn của mình (vd Soạn với AI vẽ y như
 * màn Trợ lý: ngăn trò chuyện + khung bản soạn) và mang nút ẩn / hiện thanh bên trái. Ngoài khung (hộp thoại) ⇒ false.
 */
const FullFrame = createContext(false);

export function FullFrameProvider({ children }: { children: React.ReactNode }) {
  return <FullFrame.Provider value>{children}</FullFrame.Provider>;
}

export function useFullFrame(): boolean {
  return useContext(FullFrame);
}

/**
 * Màn THƯỜNG (bảng, lịch, thẻ…) của phân hệ một màn: khung để trần là dành cho màn tự vẽ ngăn (Soạn với AI) — màn thường vẫn cần đầu khung (tên phân
 * hệ, ẩn / hiện thanh bên trái, tải lại) và thẻ bọc có lề như mọi màn khác, không thì nội dung dính sát mép và nút cuối hàng bị cắt.
 * Nội dung nằm trong thẻ lớn như mọi màn chuẩn (CardFrame).
 * `flush`: nội dung đã có khung riêng (Lịch) ⇒ thẻ bọc không vẽ thêm viền + lề lần nữa; `tools`: bộ lọc của màn, đặt cùng hàng tên màn.
 */
export function SoloScreenFrame({ tools, flush = false, center, children }: { tools?: React.ReactNode; flush?: boolean; center?: React.ReactNode; children: React.ReactNode }) {
  const desk = useDesk();
  // phân hệ một màn ⇒ tên phân hệ; màn THƯỜNG tự khai ``full_frame`` trong phân hệ nhiều màn (vd Lịch) ⇒ tên màn là menu sang các màn khác (ScreensMenu)
  const only = useSolo();
  const full = useFullScreen();
  const solo = only ?? full;
  return (
    <div className="@container flex h-full min-h-0 flex-col bg-canvas">
      {/* màn danh sách: cùng thanh trên với trang mở từ nó — tên bên trái, góc nhìn ở giữa, nút bên phải; hẹp thì xếp thành ba hàng */}
      <header className={!flush ? "grid min-h-16 shrink-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2.5 pr-3 pl-4 py-3 min-[980px]:pr-6 @min-[960px]:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] @min-[960px]:py-0" : cn(PANE_HEADER, "pr-3 pl-4 min-[980px]:pr-6")}>
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          {/* phân hệ nhiều màn: cột danh sách bên trái đã có nút này; chỉ màn hẹp (không có cột) mới cần thêm ở đây */}
          <span className={cn("contents", !only && !desk.menuAway && "min-[980px]:hidden")}><RailToggle /></span>
          <div className="min-w-0 flex-1">{only ? <h2 className="t16 truncate">{only.ws.title}</h2> : <ScreensMenu title={full?.screen.title ?? ""} />}</div>
        </div>
        {!flush && center ? <div className="col-span-2 row-start-3 @min-[640px]:row-start-2 @min-[960px]:col-span-1 @min-[960px]:col-start-2 @min-[960px]:row-start-1">{center}</div> : null}
        <div className={cn("flex items-center gap-2", !flush && "contents @min-[640px]:col-start-2 @min-[640px]:row-start-1 @min-[640px]:flex @min-[640px]:justify-end @min-[960px]:col-start-3")}>
          {tools ? <div className={cn("flex items-center gap-2", !flush && "@max-[640px]:col-span-2 @max-[640px]:row-start-2")}>{tools}</div> : null}
          {solo ? (
            <button type="button" onClick={() => desk.refreshItem(solo.id)} className="grid size-8 place-items-center rounded-full text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" aria-label="Tải lại" title="Tải lại">
              <RefreshCw className="size-4" />
            </button>
          ) : null}
        </div>
      </header>
      {/* thẻ VỪA một màn hình (rà UI 21/11): phần tự cuộn bên trong (lịch, bảng) có chiều cao giới hạn nên cuộn trong thẻ, không đội thẻ cao rồi cuộn cả trang;
          nội dung thường dài hơn màn hình thì chính thẻ cuộn. Lề trên nhỏ để thẻ sát tiêu đề. */}
      <div className="min-h-0 flex-1 overflow-hidden px-3 pb-3 pt-0.5 min-[980px]:px-4 min-[980px]:pb-4">
        <section className={cn("flex h-full min-h-0 min-w-0 flex-col gap-3 overflow-y-auto", !flush && "rounded-[20px] border border-border bg-surface p-3.5 min-[980px]:p-[18px]")} aria-label={solo?.screen.title}>
          {children}
        </section>
      </div>
    </div>
  );
}

