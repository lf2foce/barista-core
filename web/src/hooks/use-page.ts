"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { Input, Page } from "@/lib/types";

/** Tải một trang (bảng / chi tiết / thẻ) của truy vấn; đổi `input` hoặc gọi `reload` ⇒ tải lại. `initialPage`: bản chụp có sẵn (thẻ trợ lý). */
/** `sort` / `find`: server sắp theo một cột, tìm nhanh trên cả tập rồi mới cắt trang. */
/** `paged`: bảng xin trang phía server (`PAGE_ROWS` dòng / lần) — tắt khi đang ở góc nhìn cần đủ dòng (Kanban, lịch, dòng thời gian). */
export function usePage(query: string, input: Input, initialPage?: Page | null, paged = true, sort = "", find = "") {
  const [page, setPage] = useState<Page | null>(initialPage ?? null);
  const [error, setError] = useState<string | null>(null);
  const [errorAt, setErrorAt] = useState<number | null>(null);   // giờ lỗi — màn lỗi ghi "lúc 14:05" để người báo đúng lần hỏng
  const [loading, setLoading] = useState(!initialPage);
  // User Timing trong DevTools, không kèm bộ lọc, nội dung trang hay định danh người dùng.
  const timing = useRef<{ start: number; received: number; page: Page } | null>(null);
  useEffect(() => {
    const mark = timing.current;
    if (!mark || mark.page !== page) return;
    timing.current = null;
    if (typeof performance.measure !== "function") return;
    performance.clearMeasures("barista:page-request");
    performance.clearMeasures("barista:page-commit");
    performance.measure("barista:page-request", { start: mark.start, end: mark.received });
    performance.measure("barista:page-commit", { start: mark.received });
  }, [page]);
  const seq = useRef(0);
  const key = `${query}|${JSON.stringify(input)}|${paged}|${sort}|${find}`;
  const seed = useRef(initialPage ? key : null);   // bản chụp đúng cho trạng thái này ⇒ chưa phải tải
  const pagedRef = useRef(paged);
  const inputRef = useRef(input);
  const sortRef = useRef(sort);
  const findRef = useRef(find);
  useEffect(() => {
    inputRef.current = input;
    sortRef.current = sort;
    findRef.current = find;
    pagedRef.current = paged;
  });

  const load = useCallback(async (quiet: boolean) => {
    const n = ++seq.current;
    if (!quiet) setLoading(true);
    try {
      const start = performance.now();
      const p = await api.page(query, inputRef.current, undefined, pagedRef.current ? { offset: 0, limit: PAGE_ROWS } : undefined, sortRef.current, findRef.current);
      if (n !== seq.current) return;
      timing.current = { start, received: performance.now(), page: p };
      setPage(p);
      setErrorAt(null);
      setError(null);
    } catch (e) {
      if (n !== seq.current || quiet) return;   // tự tải lại: máy chủ có thể đang khởi động lại, giữ trang đang thấy và thử tiếp
      setError(e instanceof Error ? e.message : "Không tải được");
      setErrorAt(Date.now());
    } finally {
      if (n === seq.current) setLoading(false);
    }
  }, [query]);
  const reload = useCallback(() => load(false), [load]);

  /** Thẻ đang chờ một việc chạy xong (`refresh_s`): tự tải lại tới khi thẻ thôi yêu cầu. */
  const every = page?.kind === "card" ? page.refresh_s : undefined;
  useEffect(() => {
    if (!every) return;
    const t = setInterval(() => { if (!document.hidden) void load(true); }, every * 1000);
    return () => clearInterval(t);
  }, [every, load]);

  useEffect(() => {
    if (seed.current === key) return;
    seed.current = null;
    void reload();
  }, [key, reload]);

  /** Trang kế của bảng (trang phía server): tải `PAGE_ROWS` dòng tiếp theo, nối vào bảng đang thấy. Lọc / tải lại giữa chừng ⇒ bỏ kết quả cũ. */
  const more = useCallback(async () => {
    const cur = page;
    if (cur?.kind !== "table" || !cur.paging) return;
    const n = seq.current;
    const next = await api.page(query, inputRef.current, undefined, { offset: cur.rows.length, limit: PAGE_ROWS }, sortRef.current, findRef.current);
    if (n !== seq.current || next.kind !== "table") return;
    const seen = new Set(cur.rows.map((r) => r.id));
    setPage({ ...cur, rows: [...cur.rows, ...next.rows.filter((r) => !seen.has(r.id))], paging: next.paging ?? cur.paging });
  }, [page, query]);

  return { page, error, errorAt, loading, reload, more };
}

/** Số dòng một trang của bảng (server cắt — ô số vẫn tính trên cả tập, Excel xuất cả tập). */
export const PAGE_ROWS = 300;
