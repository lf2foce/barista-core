"use client";

import { Download, FileText, ImageIcon, MoreHorizontal, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useDesk } from "@/components/desk/desk-context";
import { actionClass, Spinner } from "@/components/primitives";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { api } from "@/lib/api";
import { saveBlob } from "@/lib/download";
import * as fmt from "@/lib/format";
import { linkUrl } from "@/lib/links";
import type { DetailPage } from "@/lib/types";
import { cn } from "@/lib/utils";

const ROUND = "grid size-9 shrink-0 place-items-center rounded-full text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring";
/** Trình xem PDF của trình duyệt: bỏ thanh công cụ và cột trang nhỏ, trang giấy vừa bề ngang. Trình duyệt không hiểu thì vẫn hiện như cũ. */
const PLAIN_PDF = "#toolbar=0&navpanes=0&view=FitH";

/** Xem MỘT tệp: một hàng đầu (tên, thông tin ngắn, tải về, thêm, đóng), còn lại là tệp. Thông tin ít dùng và nút gỡ nằm trong "Thêm". */
export function FileDialog({ page, guard, onChanged }: {
  page: DetailPage;
  guard: { onOpenChange: (open: boolean, details: { reason?: string }) => void; onMouseDownCapture: (e: React.MouseEvent) => void };
  onChanged: () => void;
}) {
  const desk = useDesk();
  const file = page.links[0];
  const view = page.original ?? page.preview;
  const image = !page.original && !!page.preview;
  const facts = page.sections.flatMap((s) => s.fields).map((f) => [f.label, fmt.cell(f.value, f.format)]).filter(([, v]) => v.trim());
  const save = async () => {
    try {
      saveBlob(await api.download(file.path), file.filename ?? page.title);
      desk.show("Đã tải xuống");
    } catch (e) {
      desk.show(e instanceof Error ? e.message : "Không tải được", true);
    }
  };
  return (
    <Dialog open onOpenChange={guard.onOpenChange}>
      <DialogContent showCloseButton={false} onMouseDownCapture={guard.onMouseDownCapture}
                     className={cn("flex flex-col gap-0 overflow-hidden p-0", view ? "h-[92vh] sm:max-w-[1040px]" : "sm:max-w-md")}>
        <header className="flex h-16 shrink-0 items-center gap-3 border-b border-hairline pr-3 pl-4">
          <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
            {image ? <ImageIcon className="size-[18px]" aria-hidden /> : <FileText className="size-[18px]" aria-hidden />}
          </span>
          <div className="min-w-0 flex-1">
            <DialogTitle className="t16 truncate leading-snug" title={page.title}>{page.title}</DialogTitle>
            <DialogDescription className="t12 truncate">{page.subtitle}</DialogDescription>
          </div>
          {file ? <button type="button" className={ROUND} onClick={() => void save()} aria-label="Tải về" title="Tải về"><Download className="size-[18px]" /></button> : null}
          <DropdownMenu>
            <DropdownMenuTrigger className={ROUND} aria-label="Thêm" title="Thêm"><MoreHorizontal className="size-[18px]" /></DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-80 max-w-[calc(100vw-2rem)]">
              {facts.length ? (
                <DropdownMenuGroup>
                  <DropdownMenuLabel className="font-normal">
                    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1.5 py-1">
                      {facts.map(([label, value]) => (
                        <div key={label} className="contents">
                          <dt className="t12 text-muted-foreground">{label}</dt>
                          <dd className="t12 break-words text-foreground">{value}</dd>
                        </div>
                      ))}
                    </dl>
                  </DropdownMenuLabel>
                </DropdownMenuGroup>
              ) : null}
              {view ? (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem className="t14 min-h-9 px-2.5" onClick={() => window.open(linkUrl(view), "_blank", "noopener")}>Mở trong tab mới để tìm chữ, in</DropdownMenuItem>
                </>
              ) : null}
              {page.actions.map((a) => (
                <DropdownMenuItem key={a.command} className={cn("t14 min-h-9 px-2.5", a.style === "destructive" && "text-bad")} onClick={() => desk.openForm(a, { onDone: onChanged })}>{a.title}</DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
          <DialogClose className={ROUND} aria-label="Đóng" title="Đóng"><X className="size-5" /></DialogClose>
        </header>
        {view ? <Preview path={view.path} image={image} title={page.title} /> : (
          <div className="flex flex-col items-center gap-4 px-6 py-10 text-center">
            <p className="t14 text-muted-foreground">Loại tệp này chưa xem được ngay tại đây.</p>
            {file ? <button type="button" className={actionClass("primary")} onClick={() => void save()}><Download className="size-3.5" aria-hidden />Tải về để mở</button> : null}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Tải trước để biết lỗi: hỏng thì nói lý do, không để khung trống. */
function Preview({ path, image, title }: { path: string; image: boolean; title: string }) {
  const [got, setGot] = useState<{ url?: string; error?: string }>({});
  useEffect(() => {
    let alive = true;
    let made = "";
    api.download(path).then((b) => {
      if (!alive) return;
      made = URL.createObjectURL(b.type ? b : new Blob([b], image ? {} : { type: "application/pdf" }));
      setGot({ url: made });
    }).catch((e: unknown) => alive && setGot({ error: e instanceof Error ? e.message : "Chưa xem được tệp" }));
    return () => {
      alive = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [path, image]);
  const box = "min-h-0 w-full flex-1 bg-surface2";
  if (got.error) return <div className={cn(box, "grid place-items-center p-6 text-center")}><p className="t14 text-muted-foreground">{got.error}</p></div>;
  if (!got.url) return <div className={cn(box, "grid place-items-center")}><Spinner className="size-6" /></div>;
  // eslint-disable-next-line @next/next/no-img-element -- ảnh đã tải về trình duyệt (blob), không qua trình tối ưu ảnh của Next
  if (image) return <div className={cn(box, "grid place-items-center overflow-auto p-4")}><img src={got.url} alt={title} className="max-h-full max-w-full rounded-lg object-contain" /></div>;
  return <iframe src={`${got.url}${PLAIN_PDF}`} title={title} className={cn(box, "border-0")} />;
}
