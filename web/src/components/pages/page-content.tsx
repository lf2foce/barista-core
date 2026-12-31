"use client";

import type { FrameHead } from "@/components/desk/frame-context";
import { Inbox } from "lucide-react";
import type { Page } from "@/lib/types";
import { LoadError, Spinner } from "@/components/primitives";
import { CardView } from "./card";
import { DetailView } from "./detail";
import { DataTable, KpiRow } from "./table";
import { TableNote } from "@/components/clamp-note";

/** Vẽ một trang theo `kind` (bảng tĩnh / chi tiết / thẻ) kèm trạng thái tải, lỗi, rỗng. Bảng có thao tác thì dùng ScreenView. */
export function PageContent({
  page,
  error,
  errorAt,
  loading,
  onChanged,
  onRetry,
  onMore,
  onClose,
  head,
}: {
  page: Page | null;
  error?: string | null;
  errorAt?: number | null;
  onMore?: () => Promise<void>;
  onRetry?: () => void;
  loading?: boolean;
  embedded?: boolean;
  onChanged?: () => void;
  onClose?: () => void;
  /** Hàng đầu của hộp thoại bọc ngoài: phụ đề và nút của thẻ lên đó. */
  head?: FrameHead | null;
}) {
  return (
    <div className="flex flex-col gap-3">
      {error ? <LoadError message={error} at={errorAt} busy={loading} compact={!!page} onRetry={onRetry} /> : null}
      {!page && loading ? <div className="grid place-items-center py-16"><Spinner className="size-6" /></div> : null}
      {page?.kind === "detail" ? <DetailView page={page} onClose={onClose} onChanged={onChanged} /> : null}
      {page?.kind === "card" ? <CardView page={page} head={head} onClose={onClose} onChanged={onChanged} /> : null}
      {page?.kind === "table" ? (
        <>
          <KpiRow kpis={page.kpis} inset />
          <TableNote page={page} at="top" />
          {page.rows.length ? (
            <div className="max-h-[60vh] overflow-auto rounded-[var(--panel-r)] border border-panel-line bg-surface"><DataTable page={page} onMore={onMore} /></div>
          ) : (
            <Empty text={page.empty} />
          )}
          <TableNote page={page} at="foot" />
        </>
      ) : null}
    </div>
  );
}

export function Empty({ text, children }: { text: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-12 text-center text-muted-foreground">
      <Inbox className="size-8" aria-hidden />
      <p className="t14 max-w-prose text-balance">{text}</p>
      {children ? <div className="mt-1 flex flex-wrap justify-center gap-2">{children}</div> : null}
    </div>
  );
}
