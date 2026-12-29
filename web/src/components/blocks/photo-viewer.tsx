"use client";

import { Dialog } from "@base-ui/react/dialog";
import { ChevronLeft, ChevronRight, Download, X } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import * as fmt from "@/lib/format";
import { talkFileUrl } from "@/lib/talk";
import { cn } from "@/lib/utils";
import { Spinner } from "@/components/primitives";

export type Photo = { id: string; filename: string; author: string; at: string };

const ZOOM = 2.5;
const ROUND = "grid size-10 place-items-center rounded-full bg-white/12 text-white outline-none hover:bg-white/22 focus-visible:ring-2 focus-visible:ring-white";

/**
 * Xem ảnh của cuộc trao đổi ngay trên màn đang mở: bấm ảnh để phóng to / thu lại, ← → hoặc vuốt để qua ảnh khác, bấm ra ngoài hoặc Esc để đóng.
 * Ảnh bị thu hồi lúc đang xem ⇒ không còn trong `photos` ⇒ tự đóng.
 */
export function PhotoViewer({ photos, id, onShow }: { photos: Photo[]; id: string | null; onShow: (id: string | null) => void }) {
  const at = photos.findIndex((p) => p.id === id);
  const photo = photos[at];
  const prev = photos[at - 1]?.id;
  const next = photos[at + 1]?.id;
  useEffect(() => {
    if (!photo) return;
    const onKey = (e: KeyboardEvent) => {
      const to = e.key === "ArrowLeft" ? prev : e.key === "ArrowRight" ? next : undefined;
      if (to) onShow(to);
    };
    // capture: hộp thoại chặn phím mũi tên lan ra ngoài
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [photo, prev, next, onShow]);
  return (
    <Dialog.Root open={!!photo} onOpenChange={(open) => !open && onShow(null)}>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-50 bg-black/95 duration-100 data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0" />
        <Dialog.Popup className="fixed inset-0 z-50 flex flex-col text-white outline-none duration-150 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95">
          {photo ? (
            <>
              <div className="flex items-center gap-2 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <Dialog.Title className="t14m truncate">{photo.author}</Dialog.Title>
                  <p className="t12 truncate text-white/70">{fmt.datetime(photo.at)}{photos.length > 1 ? ` · ảnh ${at + 1}/${photos.length}` : ""}</p>
                </div>
                <a href={talkFileUrl(photo.id)} download={photo.filename} className={ROUND} aria-label="Tải ảnh về" title="Tải về"><Download className="size-5" /></a>
                <Dialog.Close className={ROUND} aria-label="Đóng" title="Đóng (Esc)"><X className="size-5" /></Dialog.Close>
              </div>
              <Stage key={photo.id} photo={photo} onClose={() => onShow(null)} onSwipe={(back) => {
                const to = back ? prev : next;
                if (to) onShow(to);
              }} />
              {prev ? <button type="button" onClick={() => onShow(prev)} className={cn(ROUND, "absolute left-4 top-1/2 max-sm:hidden")} aria-label="Ảnh trước" title="Ảnh trước (←)"><ChevronLeft className="size-6" /></button> : null}
              {next ? <button type="button" onClick={() => onShow(next)} className={cn(ROUND, "absolute right-4 top-1/2 max-sm:hidden")} aria-label="Ảnh sau" title="Ảnh sau (→)"><ChevronRight className="size-6" /></button> : null}
            </>
          ) : null}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Stage({ photo, onClose, onSwipe }: { photo: Photo; onClose: () => void; onSwipe: (back: boolean) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState<{ width: number; x: number; y: number } | null>(null);
  const [state, setState] = useState<"loading" | "ok" | "error">("loading");
  const touch = useRef<{ x: number; y: number } | null>(null);
  // phóng quanh đúng chỗ vừa bấm
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || !zoom) return;
    el.scrollLeft = zoom.x * el.scrollWidth - el.clientWidth / 2;
    el.scrollTop = zoom.y * el.scrollHeight - el.clientHeight / 2;
  }, [zoom]);
  return (
    <div
      ref={box}
      className={cn("relative min-h-0 flex-1", zoom ? "overflow-auto" : "flex items-center justify-center px-4 pb-6 sm:px-20")}
      onClick={(e) => e.target === e.currentTarget && onClose()}
      onTouchStart={(e) => {
        touch.current = !zoom && e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
      }}
      onTouchEnd={(e) => {
        const from = touch.current;
        const to = e.changedTouches[0];
        touch.current = null;
        if (!from || !to) return;
        const dx = to.clientX - from.x;
        if (Math.abs(dx) > 50 && Math.abs(dx) > 2 * Math.abs(to.clientY - from.y)) onSwipe(dx > 0);
      }}
    >
      {state === "loading" ? <span className="absolute inset-0 grid place-items-center" aria-hidden><Spinner className="size-7" /></span> : null}
      {state === "error" ? <p className="t14 text-white/80" role="alert">Không tải được ảnh này.</p> : (
        // eslint-disable-next-line @next/next/no-img-element -- ảnh qua BFF có cookie, không qua bộ tối ưu ảnh
        <img
          src={talkFileUrl(photo.id)}
          alt={photo.filename}
          onLoad={() => setState("ok")}
          onError={() => setState("error")}
          onClick={(e) => {
            if (zoom) return setZoom(null);
            const r = e.currentTarget.getBoundingClientRect();
            setZoom({ width: r.width * ZOOM, x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height });
          }}
          style={zoom ? { width: zoom.width } : undefined}
          className={zoom ? "mx-auto max-w-none cursor-zoom-out" : "max-h-full max-w-full cursor-zoom-in rounded-lg object-contain"}
        />
      )}
    </div>
  );
}
