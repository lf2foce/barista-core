"use client";

import { ChevronRight, Phone } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import * as fmt from "@/lib/format";
import { openInput, opens } from "@/lib/form";
import type { Column, Json, Kpi, Row, TablePage } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Pill, Spinner } from "@/components/primitives";
import { useDesk } from "@/components/desk/desk-context";
import { EditButton } from "./edit-block";
import { WhyButton } from "./why-button";
import { ChartCard } from "@/components/blocks/chart";

/** `dash`: ô số của dashboard tự dựng — "hôm nay tiền về 0" là tin cần thấy nên ô 0 vẫn hiện, ô trải kín chỗ để thẳng hàng với biểu đồ bên dưới. */
export function KpiRow({ kpis: all, inset = false, dash = false, onChanged }: { kpis: Kpi[]; inset?: boolean; dash?: boolean; onChanged?: () => void }) {
  const desk = useDesk();
  const kpis = dash ? all : fmt.shownKpis(all);   // chưa có gì thì ẩn: ô 0 / trống không vẽ, cả hàng 0 thì không có hàng
  if (!kpis.length) return null;
  return (
    // một, hai ô số thì gọn (tối đa 280px mỗi ô — nửa màn cho một con số trông trống, rà 25/11 + 23/12); ≤ 6 ô thì giãn đều cùng một hàng khi đủ rộng (không để ô thứ năm rơi xuống hàng riêng — rà UI 18/11);
    // hẹp (điện thoại) vẫn ÍT NHẤT hai cột — ô tối thiểu là min(150px, nửa hàng), không để mỗi ô một hàng đẩy bảng xuống mấy màn (rà bố cục 18/11)
    // hai cột (thẻ hẹp hơn chỗ cho ba ô) mà số ô lẻ ⇒ ô cuối trải hết hàng, không để nửa hàng trống
    <div className="@container flex w-full min-w-0 flex-col self-stretch">
    <div className={cn("grid flex-1 gap-2.5", kpis.length === 1 ? (dash ? "grid-cols-1" : "grid-cols-1 sm:grid-cols-[minmax(0,280px)]") : kpis.length === 2 && !dash ? "grid-cols-2 sm:grid-cols-[repeat(2,minmax(0,280px))]" : kpis.length <= 6
      ? "grid-cols-[repeat(auto-fit,minmax(min(150px,calc(50%-5px)),1fr))] @max-[469px]:[&>*:last-child:nth-child(odd)]:col-span-2"
      : "grid-cols-[repeat(auto-fill,minmax(min(180px,calc(50%-5px)),1fr))] @max-[559px]:[&>*:last-child:nth-child(odd)]:col-span-2")}>
      {kpis.map((k) => {
        const box = cn(dash && "report-kpi", "flex min-w-0 flex-col gap-1 text-left", "rounded-[var(--panel-r)]", dash ? "p-3.5 sm:p-4" : "p-3 sm:p-3.5", inset ? "bg-panel" : "border border-panel-line bg-surface");
        const body = (
          <>
            <span className="t12 flex items-center gap-1 text-muted-foreground">
              <span className="line-clamp-2 [overflow-wrap:anywhere]" title={k.label}>{k.label}</span>
              {k.drill ? <ChevronRight className="size-3 shrink-0 opacity-60" aria-hidden /> : null}
            </span>
            <span className={cn("t20 tnum [overflow-wrap:anywhere]", dash && "sm:text-[26px] sm:leading-[1.2]", fmt.toneClass(k.tone))}>{fmt.kpi(k)}</span>
            {k.hint ? <span className="t12 line-clamp-2 text-muted-foreground/80">{k.hint}</span> : null}
          </>
        );
        // nguồn gốc con số (0097): bấm ô số ⇒ mở đúng các dòng tạo nên nó, bằng quyền người xem
        const cell = k.drill ? (
          <button
            key={k.label}
            type="button"
            className={cn(box, "outline-none hover:brightness-95 focus-visible:ring-2 focus-visible:ring-ring")}
            title={`${k.hint ? k.hint + " · " : ""}Bấm để xem các dòng tạo nên con số này`}
            onClick={() => void desk.openTarget(k.drill!.query, k.drill!.input, k.label)}
          >
            {body}
          </button>
        ) : (
          <div key={k.label} className={box} title={k.hint || undefined}>
            {body}
          </div>
        );
        // "Vì sao?" (0220 lát 7): nút riêng ở góc dưới ô số (không lồng trong nút mở dòng gốc)
        const withWhy = k.why ? (
          <div key={k.label} className="group/why relative flex flex-col [&>*:first-child]:flex-1">
            {cell}
            <WhyButton prompt={k.why} className="absolute bottom-2 right-2" />
          </div>
        ) : cell;
        // app tự ghép (0098): ô số có nút "Sửa khối này"
        return k.edit ? <div key={k.label} className="group relative flex flex-col [&>*]:flex-1">{withWhy}<EditButton edit={k.edit} onChanged={onChanged} /></div> : withWhy;
      })}
    </div>
    </div>
  );
}

const numeric = (c: Column) => c.format === "money" || c.format === "number" || c.format === "percent";
/** Cột chữ thường (không số / ngày / nhãn / SĐT): xuống dòng trong bề rộng tối đa (TEXT_MAX), tối đa 2 dòng — một cột mô tả dài không đẩy các cột sau
 *  ra khỏi khung (rà 06/12/2026: "Áp ở đâu" giấu cột vai, "Phiên bản đang dùng" bị cắt). Chữ đủ ở tooltip / trang chi tiết. */
const wraps = (c: Column) => !c.width && !["badge", "money", "number", "percent", "phone", "date", "datetime"].includes(c.format ?? "");

function Cell({ c, v }: { c: Column; v: Json | undefined }) {
  const t = fmt.cell(v, c.format, c.labels);
  switch (c.format) {
    case "badge":
      return <Pill text={t} tone={c.tones?.[fmt.text(v)]} />;
    case "money":
    case "number":
    case "percent": {
      const neg = (fmt.toNumber(v) ?? 0) < 0;
      return <span className={cn("tnum block text-right", neg && "text-bad")}>{t}</span>;
    }
    case "phone":
      // số đã che (lead chờ bấm nhận — 0214): chữ thường, không thành link gọi một số cụt
      if (t.includes("•")) return <span className="tnum whitespace-nowrap text-muted-foreground" title="Bấm Nhận lead để xem đủ số">{t}</span>;
      return t ? (
        <a href={`tel:${fmt.text(v).replace(/[^\d+]/g, "")}`} className="tnum inline-flex items-center gap-1 whitespace-nowrap hover:underline" onClick={(e) => e.stopPropagation()}>
          <Phone className="size-3 text-muted-foreground" aria-hidden />
          {t}
        </a>
      ) : null;
    case "date":
    case "datetime":
      return <span className="tnum whitespace-nowrap" title={t}>{t}</span>;
    default:
      return <span className="line-clamp-2 max-w-[18rem] whitespace-normal" title={t}>{t}</span>;
  }
}

/** Bảng dữ liệu: server mô tả cột + định dạng. Chọn dòng ⇒ thanh thao tác của màn; nhấp đúp / Enter ⇒ mở chi tiết. */
/** So chữ không phân biệt hoa / dấu (gõ "nguyen" khớp "Nguyễn"). */
const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();

export function DataTable({
  page,
  selected,
  onSelect,
  onOpen: openGiven,
  onActivate: activateGiven,
  onMore,
  findable = false,
}: {
  page: TablePage;
  selected?: string | null;
  onSelect?: (id: string | null) => void;
  onOpen?: (row: Row) => void;
  /** Bấm MỘT lần (màn khai `row_click`): chọn dòng rồi mở luôn. ⌘ / Ctrl / Shift-bấm hoặc phím cách: chỉ chọn / bỏ chọn như cũ. */
  onActivate?: (row: Row) => void;
  /** Bảng có trang phía server (`page.paging`): tải trang kế từ server. */
  onMore?: () => Promise<void>;
  /** Màn không có ô tìm phía máy chủ: bảng dài có ô lọc các dòng ĐÃ TẢI (như app Mac / iPhone). */
  findable?: boolean;
}) {
  const desk = useDesk();
  // bảng tự khai đường mở dòng (server `open`, 2.27) mà nơi vẽ không giao cách mở riêng ⇒ bấm một lần là mở: bảng trong thẻ, trang mở từ một con số
  const own = page.open && !openGiven ? (r: Row) => desk.openPage(page.open!.query, openInput(page.open!.bind, r), page.open!.title) : undefined;
  const onOpen = openGiven ?? own, onActivate = activateGiven ?? own;
  const canOpen = (r: Row) => !own || opens(page.open!.bind, r);
  const [busy, setBusy] = useState(false);
  const [term, setTerm] = useState("");
  // Vẽ dần (đo 18/11/2026: màn 1.000–2.000 dòng × 10+ cột = hàng chục nghìn ô DOM, trình duyệt khựng vài giây lúc mở). Dữ liệu vẫn đủ (ô số, xuất
  // Excel, tìm của màn dùng cả tập); chỉ phần VẼ theo từng mẻ. Trang mới (lọc lại) ⇒ về mẻ đầu.
  const [shown, setShown] = useState({ page, n: ROWS_STEP });
  const n = shown.page === page ? shown.n : ROWS_STEP;
  // Trang phía server (`paging`): mỗi lần server gửi một trang ⇒ vẽ hết dòng đã có, "Hiện thêm" xin trang kế; không có ⇒ vẽ dần dòng đã có sẵn.
  const server = page.paging && onMore ? page.paging : null;
  const total = page.paging?.total ?? page.rows.length;
  const canFind = findable && Math.max(page.rows.length, total) > 8;
  const needle = canFind ? plain(term.trim()) : "";
  const found = needle ? page.rows.filter((r) => Object.values(r.values).some((v) => plain(String(v ?? "")).includes(needle))) : page.rows;
  const rows = server ? found : found.length > n ? found.slice(0, n) : found;
  const rest = server ? Math.max(0, server.total - page.rows.length) : found.length - rows.length;
  const step = server ? server.limit : ROWS_STEP;
  async function showMore() {
    if (!server || !onMore) {
      setShown({ page, n: n + ROWS_STEP });
      return;
    }
    setBusy(true);
    try {
      await onMore();
    } finally {
      setBusy(false);
    }
  }
  const columns = fmt.shownColumns(page.columns, page.rows);   // cột trống ở mọi dòng ⇒ ẩn
  const { ref, more, onScroll } = useMoreRight();
  return (
    // bo góc theo khung chứa: nền của hàng đầu / dòng đang chọn không đè lên viền bo (trước đây viền đứt ở bốn góc)
    <div className="relative min-w-0 overflow-hidden rounded-[inherit]">
    {/* còn cột khuất bên phải ⇒ mép phải mờ dần: người xem biết là cuộn ngang được, không tưởng số bị cắt */}
    <div aria-hidden className={cn("pointer-events-none absolute inset-y-0 right-0 z-20 hidden w-10 bg-gradient-to-l from-surface to-transparent transition-opacity sm:block", more ? "opacity-100" : "opacity-0")} />
    <div ref={ref} onScroll={onScroll} className="overflow-auto">
      {canFind ? (
        <div className="sticky left-0 flex flex-wrap items-center gap-2 px-2 py-2">
          <input type="search" value={term} onChange={(e) => setTerm(e.target.value)} placeholder="Lọc các dòng đã tải" aria-label="Lọc các dòng đã tải"
            className="t14 h-8 w-64 max-w-full rounded-lg border border-border bg-surface px-3 outline-none focus-visible:ring-2 focus-visible:ring-ring" />
          {needle ? <span className="t12 text-muted-foreground">{found.length} / {page.rows.length} dòng đã tải{total > page.rows.length ? ` (cả bảng ${total})` : ""}</span> : null}
        </div>
      ) : null}
      {/* điện thoại: bảng nhiều cột chỉ thấy hai cột ⇒ mỗi dòng thành một khối gọn (như app iPhone); đủ cột xem khi mở dòng hoặc xoay ngang */}
      <ul className="divide-y divide-border sm:hidden">
        {rows.map((row) => {
          const cells = columns.map((c) => ({ c, v: row.values[c.key], text: fmt.cell(row.values[c.key], c.format, c.labels) })).filter((x) => x.text !== "" && x.text !== "—");
          // cột tên là tiêu đề của dòng, dù bảng xếp ngày / giờ đứng trước ("Chốt số cuối ngày", không phải "13:30–14:00")
          const head = cells.find((x) => x.c.key === "title" || x.c.key === "name") ?? cells.find((x) => !["badge", "money", "number", "percent", "date", "datetime"].includes(x.c.format ?? "")) ?? cells[0];
          const chips = cells.filter((x) => x.c.format === "badge" && x.text !== head?.text);
          const moneys = cells.filter((x) => x.c.format === "money");
          const money = fmt.leadMoney(moneys);
          // bảng nhiều cột tiền: số to phải kèm tên cột (không thì "Đầu kỳ" bị đọc thành "Cuối kỳ"); chỗ còn lại nhường cột khác 0
          const others = cells.filter((x) => x !== head && x !== money && x.c.format !== "badge");
          const rest = (moneys.length > 1 && others.length > 4 ? others.filter((x) => fmt.toNumber(x.v) !== 0) : others).slice(0, 4);
          const on = selected === row.id, openable = canOpen(row);
          return (
            <li key={row.id}>
              <button type="button" aria-pressed={onSelect ? on : undefined} className={cn("flex w-full flex-col gap-1 px-2 py-2.5 text-left outline-none focus-visible:bg-accent", on && "bg-primary/10")}
                onClick={() => {
                  if (onActivate && openable) { onSelect?.(row.id); onActivate(row); }
                  else if (onOpen && openable) { onSelect?.(row.id); onOpen(row); }
                  else onSelect?.(on ? null : row.id);
                }}>
                <span className="flex items-start justify-between gap-2">
                  <span className="t14m min-w-0 break-words">{head?.text}</span>
                  {money ? (
                    <span className="flex shrink-0 flex-col items-end">
                      <span className={cn("t14m tabular-nums", (fmt.toNumber(money.v) ?? 0) < 0 && "text-bad")}>{money.text}</span>
                      {moneys.length > 1 && money.c.label ? <span className="t12 text-muted-foreground">{money.c.label}</span> : null}
                    </span>
                  ) : null}
                </span>
                {chips.length ? <span className="flex flex-wrap gap-1">{chips.map((x) => <Cell key={x.c.key} c={x.c} v={x.v} />)}</span> : null}
                {rest.length ? <span className="t12 text-muted-foreground">{rest.map((x) => `${x.c.label ? `${x.c.label}: ` : ""}${x.text}`).join(" · ")}</span> : null}
              </button>
            </li>
          );
        })}
      </ul>
      <table className="t14 hidden w-full min-w-max border-separate border-spacing-0 sm:table">
        <thead className="sticky top-0 z-10 bg-surface">
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className={cn("t12m h-9 border-b border-border px-3 text-left text-muted-foreground", numeric(c) && "text-right")}>
                {c.label}
              </th>
            ))}
            {onOpen ? <th className="w-8 border-b border-border" aria-hidden /> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const on = selected === row.id, openable = canOpen(row);
            return (
              <tr
                key={row.id}
                tabIndex={onSelect || (onOpen && openable) ? 0 : undefined}
                aria-selected={onSelect ? on : undefined}
                onClick={(e) => {
                  if (onActivate && openable && !(e.metaKey || e.ctrlKey || e.shiftKey)) {
                    onSelect?.(row.id);   // vẫn chọn: thanh thao tác của dòng còn đó sau khi đóng chi tiết
                    onActivate(row);
                  } else onSelect?.(on ? null : row.id);
                }}
                onDoubleClick={() => !onActivate && openable && onOpen?.(row)}   // bấm-một-lần đã mở ⇒ bấm đúp không mở lần hai
                onKeyDown={(e) => {
                  if (e.key === "Enter" && onOpen && openable) onOpen(row);
                  if (e.key === " " && onSelect) {
                    e.preventDefault();
                    onSelect(on ? null : row.id);
                  }
                }}
                className={cn("group/row outline-none focus-visible:bg-accent", onActivate && openable ? "cursor-pointer" : onSelect && "cursor-default", on ? "bg-primary/10" : "hover:bg-accent/60")}
              >
                {columns.map((c) => (
                  <td key={c.key} className={cn("h-10 border-b border-border/60 px-3 py-1.5 align-middle group-last/row:border-b-0", !c.width && !wraps(c) && "whitespace-nowrap")} style={c.width ? { minWidth: Math.min(c.width, 240) } : undefined}>
                    <Cell c={c} v={row.values[c.key]} />
                  </td>
                ))}
                {onOpen ? (
                  <td className="border-b border-border/60 px-1 align-middle group-last/row:border-b-0">
                    {openable ? <button type="button" aria-label="Mở chi tiết" className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" onClick={(e) => { e.stopPropagation(); onOpen(row); }}>
                      <ChevronRight className="size-4" />
                    </button> : null}
                  </td>
                ) : null}
              </tr>
            );
          })}
        </tbody>
      </table>
      {rest > 0 ? (
        <button type="button" disabled={busy} onClick={() => void showMore()} className="t14m mx-auto my-2 flex items-center gap-2 rounded-lg px-3 py-1.5 text-primary hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60">
          {busy ? <Spinner className="size-4" /> : null}
          Hiện thêm {Math.min(rest, step).toLocaleString("vi-VN")} dòng (còn {rest.toLocaleString("vi-VN")})
        </button>
      ) : null}
    </div>
    </div>
  );
}

/** Vùng cuộn ngang còn nội dung khuất bên phải hay không — đo lúc gắn, lúc đổi cỡ và lúc cuộn. */
function useMoreRight() {
  const [more, setMore] = useState(false);
  const el = useRef<HTMLDivElement | null>(null);
  const onScroll = useCallback(() => {
    const e = el.current;
    if (e) setMore(e.scrollWidth - e.clientWidth - e.scrollLeft > 4);
  }, []);
  const ref = useCallback((node: HTMLDivElement | null) => {
    el.current = node;
    if (!node) return;
    const ro = new ResizeObserver(onScroll);
    ro.observe(node);
    const table = node.querySelector("table");
    if (table) ro.observe(table);
    return () => ro.disconnect();
  }, [onScroll]);
  return { ref, more, onScroll };
}

const ROWS_STEP = 300;

/** Biểu đồ server gửi kèm ĐẦU bảng (`header` — vd bảng tổng hợp một chiều của tập dữ liệu, 0220 lát 5): vẽ trên bảng, ở chat lẫn màn đầy đủ. */
export function HeaderCharts({ page }: { page: TablePage }) {
  const charts = (page.header ?? []).flatMap((b) => (b.type === "chart" ? [b] : []));
  if (!charts.length) return null;
  return <>{charts.map((b, i) => <ChartCard key={i} block={b} />)}</>;
}
