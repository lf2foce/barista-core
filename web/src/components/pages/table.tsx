"use client";

import { ArrowDown, ArrowUp, ArrowUpDown, ChevronDown, ChevronRight, Phone } from "lucide-react";
import { useCallback, useLayoutEffect, useRef, useState } from "react";
import * as fmt from "@/lib/format";
import { openInput, opens } from "@/lib/form";
import { nextSort, sortDir, sortKey } from "@/lib/open-view";
import type { Column, Json, Kpi, Row, TablePage } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Pill, Spinner } from "@/components/primitives";
import { useDesk } from "@/components/desk/desk-context";
import { EditButton } from "./edit-block";
import { WhyButton } from "./why-button";
import { ChartCard } from "@/components/blocks/chart";

/** Hàng số của màn danh sách: một hàng gọn, tối đa KPI_MAX số; "Xem đủ" mở phần còn lại cùng lời giải thích từng số.
 *  `dash`: ô số của dashboard — "hôm nay tiền về 0" là tin cần thấy nên hiện đủ, mỗi số một ô để thẳng hàng với biểu đồ bên dưới. */
export function KpiRow({ kpis: all, inset = false, dash = false, onChanged }: { kpis: Kpi[]; inset?: boolean; dash?: boolean; onChanged?: () => void }) {
  const desk = useDesk();
  const [open, setOpen] = useState(false);
  const kpis = dash ? all : fmt.shownKpis(all);   // chưa có gì thì ẩn: ô 0 / trống không vẽ, cả hàng 0 thì không có hàng
  if (!kpis.length) return null;
  const lead = dash ? kpis : fmt.leadKpis(kpis);
  const folds = !dash && (lead.length < kpis.length || kpis.some((k) => !fmt.shortHint(k.hint)));
  const one = (k: Kpi) => {
    const hint = k.hint && (dash || open || fmt.shortHint(k.hint)) ? k.hint : "";
    const box = cn(dash && "report-kpi", "flex min-w-0 flex-col rounded-[var(--panel-r)] text-left", dash ? "gap-1 p-3.5 sm:p-4" : "gap-0.5 px-2.5 py-2 sm:px-3 sm:py-2.5", inset ? "bg-panel" : "border border-panel-line bg-surface");
    const body = (
      <>
        <span className="t12 flex items-center gap-1 text-muted-foreground">
          <span className="line-clamp-2 [overflow-wrap:anywhere]" title={k.label}>{k.label}</span>
          {k.drill ? <ChevronRight className="size-3 shrink-0 opacity-60" aria-hidden /> : null}
        </span>
        <span className={cn("tnum [overflow-wrap:anywhere]", dash ? "t20 sm:text-[26px] sm:leading-[1.2]" : "t16 sm:text-[18px]", fmt.toneClass(k.tone))}>{fmt.kpi(k)}</span>
        {hint ? <span className={cn("t12 text-muted-foreground/80", !open && "line-clamp-2")}>{hint}</span> : null}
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
  };
  if (dash)
    return (
      // ≤ 6 ô thì giãn đều cùng một hàng khi đủ rộng; hẹp (điện thoại) vẫn ÍT NHẤT hai cột, số ô lẻ ⇒ ô cuối trải hết hàng (rà bố cục 18/11)
      <div className="@container flex w-full min-w-0 flex-col self-stretch">
        <div className={cn("grid flex-1 gap-2.5", kpis.length === 1 ? "grid-cols-1" : kpis.length <= 6
          ? "grid-cols-[repeat(auto-fit,minmax(min(140px,calc(50%-5px)),1fr))] @max-[449px]:[&>*:last-child:nth-child(odd)]:col-span-2"
          : "grid-cols-[repeat(auto-fill,minmax(min(180px,calc(50%-5px)),1fr))] @max-[559px]:[&>*:last-child:nth-child(odd)]:col-span-2")}>
          {kpis.map(one)}
        </div>
      </div>
    );
  return (
    // thu gọn: MỘT hàng ô đều nhau, một hai số thì ô không kéo dài hết màn; mở đủ: lưới. Nút mở là ô cuối của hàng.
    <div style={{ "--kpi": folds ? `repeat(${Math.min(lead.length, 3)},minmax(0,1fr)) 28px` : `repeat(${Math.min(lead.length, 3)},minmax(0,1fr))` } as React.CSSProperties}
         className={cn("grid w-full min-w-0 gap-2 self-stretch", open ? "grid-cols-2" : lead.length <= 3 ? "grid-cols-(--kpi)" : "grid-cols-2", open ? "sm:grid-cols-[repeat(auto-fill,minmax(160px,1fr))]" : "sm:flex sm:[&>*]:max-w-[240px] sm:[&>*]:flex-1")}>
      {(open ? kpis : lead).map(one)}
      {folds ? (
        <button type="button" aria-expanded={open} aria-label={open ? "Thu gọn các con số" : "Xem đủ các con số và cách tính"} title={open ? "Thu gọn" : "Xem đủ các con số và cách tính"} onClick={() => setOpen(!open)}
                className={cn("t12m flex min-h-10 items-center justify-center gap-0.5 rounded-[var(--panel-r)] text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring", open ? "max-sm:col-span-2" : "sm:max-w-14!")}>
          {open ? "Thu gọn" : lead.length < kpis.length ? `+${kpis.length - lead.length}` : null}
          <ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} aria-hidden />
        </button>
      ) : null}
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
      return t ? <span className="flex"><Pill text={t} tone={c.tones?.[fmt.text(v)]} /></span> : null;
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
export function DataTable({
  page,
  selected,
  onSelect,
  onOpen: openGiven,
  onActivate: activateGiven,
  onMore,
  sort = "",
  onSort,
  marks,
}: {
  page: TablePage;
  selected?: string | null;
  onSelect?: (id: string | null) => void;
  onOpen?: (row: Row) => void;
  /** Bấm MỘT lần (màn khai `row_click`): chọn dòng rồi mở luôn. ⌘ / Ctrl / Shift-bấm hoặc phím cách: chỉ chọn / bỏ chọn như cũ. */
  onActivate?: (row: Row) => void;
  /** Bảng có trang phía server (`page.paging`): tải trang kế từ server. */
  onMore?: () => Promise<void>;
  /** Cách sắp đang áp và nơi đổi (server sắp cả tập): có `onSort` thì tiêu đề cột bấm được. */
  sort?: string;
  onSort?: (sort: string) => void;
  /** Dòng nằm trong đề xuất đang chờ xác nhận: tô lên để người thấy lệnh sẽ chạy trên dòng nào. */
  marks?: Set<string>;
}) {
  const desk = useDesk();
  // bảng tự khai đường mở dòng (server `open`, 2.27) mà nơi vẽ không giao cách mở riêng ⇒ bấm một lần là mở: bảng trong thẻ, trang mở từ một con số
  const own = page.open && !openGiven ? (r: Row) => desk.openPage(page.open!.query, openInput(page.open!.bind, r), page.open!.title) : undefined;
  const onOpen = openGiven ?? own, onActivate = activateGiven ?? own;
  const canOpen = (r: Row) => !own || opens(page.open!.bind, r);
  const [busy, setBusy] = useState(false);
  // Vẽ dần (đo 18/11/2026: màn 1.000–2.000 dòng × 10+ cột = hàng chục nghìn ô DOM, trình duyệt khựng vài giây lúc mở). Dữ liệu vẫn đủ (ô số, xuất
  // Excel, tìm của màn dùng cả tập); chỉ phần VẼ theo từng mẻ. Trang mới (lọc lại) ⇒ về mẻ đầu.
  const [shown, setShown] = useState({ page, n: ROWS_STEP });
  const n = shown.page === page ? shown.n : ROWS_STEP;
  // Trang phía server (`paging`): mỗi lần server gửi một trang ⇒ vẽ hết dòng đã có, "Hiện thêm" xin trang kế; không có ⇒ vẽ dần dòng đã có sẵn.
  const server = page.paging && onMore ? page.paging : null;
  const rows = server || page.rows.length <= n ? page.rows : page.rows.slice(0, n);
  const rest = (server ? server.total : page.rows.length) - rows.length;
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
  const { ref: tableRef, fits, wide, spill, toggle: toggleWide } = useFitColumns(columns, page.rows);
  const shownCols = fits ? columns.filter((c) => fits.has(c.key)) : columns;
  const folded = columns.filter((c) => !shownCols.includes(c));
  return (
    // bo góc theo khung chứa: nền của hàng đầu / dòng đang chọn không đè lên viền bo (trước đây viền đứt ở bốn góc)
    // `clip` chứ không `hidden` / `auto`: khung cuộn riêng ở đây làm hàng tiêu đề không dính được lên đầu thẻ; chỉ khi bảng rộng hơn khung mới cuộn ngang,
    // lúc đó khung này cuộn cả dọc (cao tối đa bằng phần thẻ thấy được) để hàng tiêu đề vẫn đứng yên
    <div className="relative min-w-0 overflow-clip rounded-[inherit]">
    {/* còn cột khuất bên phải ⇒ mép phải mờ dần: người xem biết là cuộn ngang được, không tưởng số bị cắt */}
    <div aria-hidden className={cn("pointer-events-none absolute inset-y-0 right-0 z-20 hidden w-10 bg-gradient-to-l from-surface to-transparent transition-opacity sm:block", more && !wide ? "opacity-100" : "opacity-0")} />
    <div ref={ref} onScroll={onScroll} className={spill ? "overflow-x-auto sm:max-h-[calc(100dvh-9rem)] sm:overflow-y-auto" : "overflow-x-clip"}>
      {/* điện thoại: bảng nhiều cột chỉ thấy hai cột ⇒ mỗi dòng thành một khối gọn (như app iPhone); đủ cột xem khi mở dòng hoặc xoay ngang */}
      {onSort && rows.length > 1 ? (
        <div className="t12 flex items-center gap-1.5 bg-head px-[max(0.5rem,var(--edge,0px))] py-0.5 text-muted-foreground sm:hidden">
          <label className="relative flex min-h-8 items-center gap-1">
            Sắp theo <span className="t12m text-foreground">{columns.find((c) => c.key === sortKey(sort))?.label ?? "mặc định"}</span><ChevronDown className="size-3.5" aria-hidden />
            <select aria-label="Sắp theo" value={sortKey(sort)} onChange={(e) => { const c = columns.find((x) => x.key === e.target.value); onSort(c ? nextSort("", c) : ""); }} className="absolute inset-0 opacity-0">
              <option value="">Mặc định</option>
              {columns.filter((c) => c.label).map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
            </select>
          </label>
          {sort ? (
            <button type="button" onClick={() => onSort(sort.startsWith("-") ? sortKey(sort) : `-${sort}`)} className="grid size-8 place-items-center rounded-full text-foreground hover:bg-accent" aria-label={sort.startsWith("-") ? "Đang giảm dần, đổi sang tăng dần" : "Đang tăng dần, đổi sang giảm dần"}>
              {sort.startsWith("-") ? <ArrowDown className="size-3.5" /> : <ArrowUp className="size-3.5" />}
            </button>
          ) : null}
        </div>
      ) : null}
      <ul className="divide-y divide-border sm:hidden">
        {rows.map((row) => {
          const cells = columns.map((c) => ({ c, v: row.values[c.key], text: fmt.cell(row.values[c.key], c.format, c.labels) })).filter((x) => x.text !== "" && x.text !== "—");
          // cột tên là tiêu đề của dòng, dù bảng xếp ngày / giờ đứng trước ("Chốt số cuối ngày", không phải "13:30–14:00")
          const head = cells.find((x) => x.c.key === "title" || x.c.key === "name") ?? cells.find((x) => !["badge", "money", "number", "percent", "date", "datetime"].includes(x.c.format ?? "")) ?? cells[0];
          // hai nhãn đầu là đủ nhận ra dòng (thường là trạng thái); nhãn đỏ đứng sau vẫn hiện
          const chips = cells.filter((x) => x.c.format === "badge" && x.text !== head?.text).filter((x, i) => i < 2 || x.c.tones?.[fmt.text(x.v)] === "red");
          const moneys = cells.filter((x) => x.c.format === "money");
          const money = fmt.leadMoney(moneys.filter((x) => !fmt.zeroColumn(x.c, rows)));
          // bảng nhiều cột tiền: số to phải kèm tên cột (không thì "Đầu kỳ" bị đọc thành "Cuối kỳ"); chỗ còn lại nhường cột khác 0
          const others = cells.filter((x) => x !== head && x !== money && x.c.format !== "badge");
          const rest = (moneys.length > 1 && others.length > 4 ? others.filter((x) => fmt.toNumber(x.v) !== 0) : others).slice(0, 4);
          const on = selected === row.id, openable = canOpen(row);
          return (
            <li key={row.id}>
              <button type="button" aria-pressed={onSelect ? on : undefined} className={cn("flex w-full flex-col gap-1 px-[max(0.5rem,var(--edge,0px))] py-2.5 text-left outline-none focus-visible:bg-accent", on ? "bg-primary/10" : marks?.has(row.id) && "bg-primary/5 shadow-[inset_3px_0_0_var(--primary)]")}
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
      <table ref={tableRef} className="t14 hidden w-full min-w-max border-separate border-spacing-0 sm:table">
        <thead className="sticky top-0 z-10">
          <tr>
            {shownCols.map((c) => (
              <th key={c.key} scope="col" aria-sort={onSort ? sortDir(sort, c.key) : undefined} className={cn("t12m h-9 bg-head px-3 text-left text-foreground first:pl-[max(0.75rem,var(--edge,0px))] last:pr-[max(0.75rem,var(--edge,0px))]", numeric(c) && "text-right")}>
                {onSort && c.label ? <SortHead c={c} sort={sort} onSort={onSort} /> : c.label}
              </th>
            ))}
            {wide || folded.length > 0 ? (
              // cột không vừa khung: gập sau một nút ở cuối hàng đầu; mở chi tiết một dòng vẫn thấy đủ
              <th className={cn(spill && "sticky right-0", "h-9 w-14 bg-head px-1 text-right last:pr-[max(0.25rem,var(--edge,0px))]")}>
                <button type="button" aria-expanded={wide} onClick={toggleWide} title={wide ? "Thu gọn cột" : `Hiện thêm ${folded.length} cột: ${folded.map((c) => c.label).join(", ")}`}
                        className="t12m inline-flex h-7 items-center gap-0.5 rounded-lg px-1.5 whitespace-nowrap text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                  {wide ? "Gọn" : `+${folded.length} cột`}
                </button>
              </th>
            ) : null}
            {onOpen ? <th className="w-8 bg-head" aria-hidden /> : null}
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
                className={cn("group/row outline-none focus-visible:bg-accent", onActivate && openable ? "cursor-pointer" : onSelect && "cursor-default", on ? "bg-primary/10" : marks?.has(row.id) ? "bg-primary/5 [&>td:first-child]:shadow-[inset_3px_0_0_var(--primary)]" : "hover:bg-accent/60")}
              >
                {shownCols.map((c) => (
                  <td key={c.key} className={cn("h-10 border-b border-border/60 px-3 py-1.5 align-middle first:pl-[max(0.75rem,var(--edge,0px))] last:pr-[max(0.75rem,var(--edge,0px))] group-last/row:border-b-0", !c.width && !wraps(c) && "whitespace-nowrap")} style={c.width ? { minWidth: Math.min(c.width, 240) } : undefined}>
                    <Cell c={c} v={row.values[c.key]} />
                  </td>
                ))}
                {wide || folded.length > 0 ? <td className="border-b border-border/60 group-last/row:border-b-0" aria-hidden /> : null}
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

/** Tiêu đề cột bấm để sắp: mũi tên chỉ hiện ở cột đang sắp (hoặc khi rê chuột) — hàng tiêu đề không thành một hàng mũi tên. Mũi tên đứng ngoài dòng
 *  chữ nên bật / tắt không làm cột đổi bề rộng. */
function SortHead({ c, sort, onSort }: { c: Column; sort: string; onSort: (sort: string) => void }) {
  const dir = sortDir(sort, c.key);
  const Icon = dir === "descending" ? ArrowDown : dir === "ascending" ? ArrowUp : ArrowUpDown;
  return (
    <button type="button" onClick={() => onSort(nextSort(sort, c))} title={dir === "none" ? `Sắp theo ${c.label}` : dir === "descending" ? "Đang giảm dần" : "Đang tăng dần"}
            className={cn("group/sort relative -mx-1.5 inline-flex h-7 items-center rounded-md px-1.5 whitespace-nowrap outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring", numeric(c) ? "pl-4" : "pr-4", dir !== "none" && "text-foreground")}>
      {c.label}
      <Icon aria-hidden className={cn("absolute size-3", numeric(c) ? "left-0.5" : "right-0.5", dir === "none" && "opacity-0 group-hover/sort:opacity-60 group-focus-visible/sort:opacity-60")} />
    </button>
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

/** Cột nào vừa bề rộng khung (`fitColumns`). Lần đầu vẽ đủ để đo từng cột (trong layout effect nên mắt không thấy), sau đó khung đổi cỡ chỉ tính lại.
 *  Bảng đang ẩn (điện thoại dùng danh sách khối) đo ra 0 ⇒ giữ đủ cột. */
function useFitColumns(columns: Column[], rows: Row[]) {
  const signature = columns.map((c) => c.key).join();
  const [state, setState] = useState<{ signature: string; widths: number[]; room: number } | null>(null);
  const [wide, setWide] = useState(false);
  const [spill, setSpill] = useState(false);
  const table = useRef<HTMLTableElement | null>(null);
  const measured = state?.signature === signature ? state : null;
  useLayoutEffect(() => {
    const el = table.current, box = el?.parentElement;
    if (!el || !box || wide) return;
    const apply = () => {
      const room = box.clientWidth;
      if (!room || !el.offsetWidth) return;
      const widths = measured?.widths ?? [...el.querySelectorAll<HTMLElement>("thead th[scope=col]")].map((th) => th.offsetWidth);
      if (measured?.room !== room) setState({ signature, widths, room });
    };
    apply();
    const ro = new ResizeObserver(apply);
    ro.observe(box);
    return () => ro.disconnect();
  }, [signature, measured, wide]);
  useLayoutEffect(() => {   // bảng rộng hơn khung (người mở đủ cột, khung quá hẹp) ⇒ cho cuộn ngang
    const el = table.current, box = el?.parentElement;
    if (!el || !box) return;
    const look = () => setSpill(el.offsetWidth > box.clientWidth + 1);
    look();
    const ro = new ResizeObserver(look);
    ro.observe(box);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const fits = wide || !measured ? null : fmt.fitColumns(columns, measured.widths, measured.room, (c) => fmt.zeroColumn(c, rows));
  return { ref: table, fits, wide, spill, toggle: () => setWide(!wide) };
}

const ROWS_STEP = 300;

/** Biểu đồ server gửi kèm ĐẦU bảng (`header` — vd bảng tổng hợp một chiều của tập dữ liệu, 0220 lát 5): vẽ trên bảng, ở chat lẫn màn đầy đủ. */
export function HeaderCharts({ page }: { page: TablePage }) {
  const charts = (page.header ?? []).flatMap((b) => (b.type === "chart" ? [b] : []));
  if (!charts.length) return null;
  return <>{charts.map((b, i) => <ChartCard key={i} block={b} />)}</>;
}
