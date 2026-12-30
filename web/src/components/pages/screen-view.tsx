"use client";

import { ChevronDown, FileSpreadsheet, FileUp, Pencil, Search, Sparkles } from "lucide-react";
import { KbIntakeDialog } from "@/components/blocks/lazy";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "@/lib/api";
import { saveBlob } from "@/lib/download";
import { applies, openInput, opens, rowClick, tapsOnlyAction } from "@/lib/form";
import { ScreenFiltersContext } from "./filter-context";
import { text, number, titleTail, toNumber } from "@/lib/format";
import type { BoardCard, BoardViewSpec, FieldSpec, Input, Option, Page, ScreenSpec } from "@/lib/types";
import { cn } from "@/lib/utils";
import { actionClass, LoadError, Spinner } from "@/components/primitives";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { usePage } from "@/hooks/use-page";
import { Callout } from "@/components/blocks/misc";
import { useDesk } from "@/components/desk/desk-context";
import { useChat } from "@/components/desk/chat-context";
import { RowList } from "@/components/blocks/row-list";
import { SoloScreenFrame, useFullFrame } from "@/components/desk/full-frame";
import { FrameHeadProvider, isCalendarPage, isSelfFramed, useBareFrame, useFrameHead, useFrameSub } from "@/components/desk/frame-context";
import { selectClass } from "@/components/forms/form-body";
import { Segmented } from "@/components/ui/segmented";
import { DatePicker } from "@/components/forms/date-picker";
import { reportLayout } from "@/lib/report-layout";
import { DashboardLook } from "./dashboard-look";
import { CardView } from "./card";
import { DetailView } from "./detail";
import { Empty } from "./page-content";
import { DataTable, HeaderCharts, KpiRow } from "./table";
import { Agenda } from "./agenda";
import { Board } from "@/components/blocks/board";
import { TimelineBlock } from "@/components/blocks/timeline";
import { PickerBlock } from "@/components/blocks/picker";
import { boardFromRows, formActionFor, movePayload, needsForm } from "@/lib/board";
import { newKey } from "@/lib/idempotency";
import { allowsEmpty, clearedFilters, filterKey, recall, remember } from "@/lib/remembered-filters";
import { splitFilters } from "@/lib/filter-layout";
import { FilterChips, FilterPanel } from "./filter-panel";
import { UploadButton } from "./upload-button";
import { ClampNote } from "@/components/clamp-note";

/** Một màn: bộ lọc + nút lệnh + KPI + bảng (hoặc trang chi tiết / thẻ). Mọi thứ theo `ScreenSpec` server gửi (ScreenView.swift). */
export function ScreenView({
  spec,
  initialFilters = {},
  initialPage,
  onChanged,
  refresh,
}: {
  spec: ScreenSpec;
  initialFilters?: Input;
  initialPage?: Page | null;
  onChanged?: () => void;
  /** Tăng ⇒ tải lại tại chỗ (giữ nội dung đang thấy tới khi có bản mới) — trình tạo app vừa sửa xong một bước (0098). */
  refresh?: number;
}) {
  const desk = useDesk();
  const chat = useChat();
  // bộ lọc đã áp (gọi truy vấn) và bộ lọc đang gõ (ô chữ chỉ áp khi Enter / rời ô)
  // lựa chọn lọc người này dùng lần trước (rà vai 18/11/2026) — chỉ khi mở màn từ menu: mở từ chat / ô số mang đầu vào riêng thì không nhớ, không ghi
  const own = spec.filters.filter((fs) => !(fs.key in (spec.input ?? {})));
  const memoKey =
    desk.manifest && !initialPage && !Object.keys(initialFilters).length ? filterKey(desk.manifest.tenant.id, desk.manifest.user.id, spec.query, spec.input?.app_id) : null;
  const [filters, setFilters] = useState<Input>(() => {
    const f: Input = { ...(spec.input ?? {}) }; // đầu vào cố định của màn (0098); thẻ mở từ chat mang đầu vào riêng ⇒ ghi đè
    for (const [k, v] of Object.entries(initialFilters)) if (v !== null) f[k] = v;
    for (const fs of spec.filters) if (f[fs.key] === undefined && fs.default !== undefined && fs.default !== null && !initialPage) f[fs.key] = fs.default;
    return memoKey ? { ...f, ...recall(memoKey, own) } : f;
  });
  useEffect(() => {
    if (memoKey) remember(memoKey, own, filters);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- ghi khi bộ lọc đổi; danh sách ô lọc theo cùng màn
  }, [filters, memoKey]);
  const [options, setOptions] = useState<Record<string, Option[]>>({});
  const [selected, setSelected] = useState<string | null>(null);
  const full = useFullFrame();   // đang chiếm trọn khung (phân hệ một màn)
  // NHÓM TAB (rà màn 06/12/2026): màn có `tab_group` ⇒ thanh tab của cả nhóm; bấm tab = mở màn đó tại chỗ (mỗi tab là màn riêng: truy vấn, nút, quyền)
  const tabs = useMemo(() => {
    if (!spec.tab_group || spec.tab_group.length < 2) return null;
    const ws = desk.manifest?.workspaces.find((w) => w.screens.some((s) => s.key === spec.key && s.query === spec.query));
    const items = spec.tab_group.flatMap((t) => {
      const s = ws?.screens.find((x) => x.key === t.key);
      return s ? [{ title: t.title, spec: s }] : [];
    });
    return items.length > 1 ? items : null;
  }, [spec, desk.manifest]);
  const [mode, setMode] = useState("table");   // góc nhìn bảng: table | board | calendar | timeline (0087, 0222)
  const { page, error, errorAt, loading, reload, more } = usePage(spec.query, filters, initialPage, mode === "table");
  useBareFrame(isSelfFramed(page));   // trong thẻ của khung làm việc: khối tự vẽ khung ⇒ thẻ không vẽ đầu / viền (0231)
  const lastRefresh = useRef(refresh);
  useEffect(() => {
    if (refresh === lastRefresh.current) return;
    lastRefresh.current = refresh;
    void reload();
  }, [refresh, reload]);
  const [uploading, setUploading] = useState(false);
  const [panelOpen, setPanelOpen] = useState(false);
  const [sideOpen, setSideOpen] = useState(false);   // điện thoại: cột lọc của màn báo cáo gập lại, số hiện trước   // nút "Bộ lọc" (ô lọc phụ — rà bố cục 18/11)

  useEffect(() => {
    let alive = true;
    for (const f of spec.filters) {
      if (!f.options && f.options_query) {
        void api.options(f.options_query).then((o) => alive && setOptions((cur) => ({ ...cur, [f.key]: o })), () => null);
      }
    }
    return () => {
      alive = false;
    };
  }, [spec.filters]);

  const table = page?.kind === "table" ? page : null;
  const selectedRow = table?.rows.find((r) => r.id === selected) ?? null;
  // mở đúng tab đang có việc, một lần và chỉ khi người xem chưa tự chọn (đặt state ngay lúc vẽ — không qua effect)
  const [landed, setLanded] = useState(false);
  if (!landed && table) {
    setLanded(true);
    const t = table.tabs;
    const chosen = t ? filters[t.param] : undefined;
    const initial = t ? spec.filters.find((f) => f.key === t.param)?.default : undefined;
    if (t?.landing && t.landing !== t.current && (chosen === undefined || chosen === initial)) setFilters((cur) => ({ ...cur, [t.param]: t.landing! }));
  }
  const changed = () => {
    void reload();
    onChanged?.();
  };

  async function exportXlsx() {
    try {
      saveBlob(await api.xlsx(spec.query, filters), `${page?.title || spec.title}.xlsx`);
      desk.show("Đã xuất Excel");
    } catch (e) {
      desk.show(e instanceof Error ? e.message : "Xuất Excel lỗi", true);
    }
  }

  /** Kéo thẻ Kanban = chạy lệnh server khai (kiểm quyền / luật như mọi lệnh); cột cần hỏi thêm ⇒ form điền sẵn. */
  async function moveCard(b: BoardViewSpec, card: BoardCard, column: string): Promise<boolean> {
    if (!b.move) return false;
    if (needsForm(b.move, column)) {
      const col = b.columns.find((c) => c.key === column);
      desk.openForm(formActionFor(b.move, card, col ? { ...col, items: [] } : undefined), { onDone: changed });
      return false;
    }
    try {
      const r = await api.command(b.move.command, movePayload(b.move, card.id, column), newKey());
      if (r.status !== "ok") {
        desk.show(r.error || `Không đổi được (${r.status})`, true);
        return false;
      }
      changed();
      return true;
    } catch (e) {
      desk.show(e instanceof Error ? e.message : "Không đổi được", true);
      return false;
    }
  }

  function openRow(row: NonNullable<typeof selectedRow>) {
    if (!spec.open || !opens(spec.open.bind, row)) return;   // dòng chưa có gì để mở (vd đợt phí chưa giao ai)
    desk.openPage(spec.open.query, openInput(spec.open.bind, row), spec.open.title);
  }

  /** Bấm một lần (server khai `row_click`): mở chi tiết / form nút mặc định; dòng không thoả `when` của nút ⇒ chỉ chọn. */
  function activateRow(row: NonNullable<typeof selectedRow>) {
    const t = rowClick(spec, row);
    if (tapsOnlyAction(spec) && applies(spec.row_actions[0], row)) {
      desk.openForm(spec.row_actions[0], { row, onDone: changed });
      return;
    }
    if (t?.kind === "open") openRow(row);
    else if (t?.kind === "action") desk.openForm(t.action, { row, onDone: changed });
  }

  const applyFilter = (key: string) => (v: Input[string] | undefined) =>
    setFilters((cur) => {
      const next = { ...cur };
      if (v === undefined) delete next[key];
      else next[key] = v;
      return next;
    });
  // lọc chéo kiểu báo cáo BI (0173): biểu đồ trong thẻ đọc / đặt bộ lọc của MÀN này qua ngữ cảnh
  const bridge = useMemo(
    () => ({
      get: (k: string) => (typeof filters[k] === "string" ? (filters[k] as string) : undefined),
      set: (k: string, v: string | undefined) =>
        setFilters((cur) => {
          const next = { ...cur };
          if (v === undefined) delete next[k];
          else next[k] = v;
          return next;
        }),
    }),
    [filters],
  );
  // dashboard tự dựng: bộ lọc nằm cùng hàng tên (cột lọc riêng cho 1–4 ô bỏ trống cả chiều cao màn, đẩy số sang phải)
  const dash = page?.kind === "card" && !!page.dash;
  const appDashboard = dash && spec.query === "apps.open";
  const lookKey = appDashboard && desk.manifest && typeof filters.app_id === "string"
    ? `barista-layout:${desk.manifest.tenant.id}:${desk.manifest.user.id}:${filters.app_id}` : null;
  const side = !dash && spec.query !== "apps.open" && !!spec.filters_side && spec.filters.some((f) => !f.group);
  const head = useFrameHead();
  const tools = head?.tools ?? null;
  // tiêu đề server gửi mang kỳ / phạm vi ("Sổ giao dịch · năm 2026") ⇒ phần riêng thành phụ đề đầu thẻ (trước đây bị bỏ, chỉ hiện tên menu)
  // phụ đề: phần riêng của tiêu đề server (kỳ / phạm vi); không có ⇒ câu "màn này để làm gì" (G1) — người mở màn lần đầu biết mình đang ở đâu
  useFrameSub(tools ? head : null, (table ? titleTail(table.title, spec.title) : null) ?? spec.about ?? null);
  const renderFilter = (f: FieldSpec, stacked = false) => (
    <Filter key={f.key} f={f} value={filters[f.key]} options={f.options ?? options[f.key]} onApply={applyFilter(f.key)} stacked={stacked} />
  );
  // BỘ LỌC (rà bố cục 18/11, kiểu Linear / Notion / Airtable): ô CHÍNH ở ngoài (server khai `primary`, thiếu ⇒ đoán 2 ô đầu); màn > 3 ô thì mọi ô còn
  // lại — kể cả nhóm gấp `group` — vào nút "Bộ lọc" (mở nguyên bộ form, Áp dụng / Xoá lọc); ô phụ đang bật hiện thành chip dưới hàng đầu.
  // Màn kiểu báo cáo BI (`filters_side`): cột lọc bên trái giữ nguyên, chỉ nhóm gấp vào nút.
  const shownFilters = spec.filters.filter((f) => f.key !== table?.tabs?.param);   // đã là tab thì không lặp ô lọc
  const split = side ? { inline: [] as FieldSpec[], more: shownFilters.filter((f) => f.group) } : splitFilters(shownFilters);
  const applyMany = (next: Record<string, Input[string] | undefined>) =>
    setFilters((cur) => {
      const out = { ...cur };
      for (const [k, v] of Object.entries(next)) {
        if (v === undefined) delete out[k];
        else out[k] = v;
      }
      return out;
    });
  const panel = split.more.length ? (
    <FilterPanel key="filters" fields={split.more} values={filters} open={panelOpen} onOpenChange={setPanelOpen} onApply={applyMany}
                 render={(f, v, set) => <Filter f={f} value={v} options={f.options ?? options[f.key]} onApply={set} stacked />} />
  ) : null;

  // ĐẦU THẺ GỌN (rà bố cục 18/11): trong khung làm việc, bộ lọc chính + nút hỏi trợ lý (+ ít nút lệnh) lên hàng tên thẻ ⇒ ô số lên sát đầu.
  // Màn nhiều bộ lọc / nhiều nút thì chỉ nút hỏi trợ lý lên đầu, hàng lọc vẫn nằm trong thân như cũ (đầu thẻ không thành một bức tường ô).
  const primary = split.inline;
  // chỉ MỘT ô lọc chính (vd Kỳ) mới lên hàng tên thẻ; từ hai ô trở lên thì xuống hàng riêng dưới tên — trước đây tới ba ô + hai nút cùng chen hàng
  // tên làm tên thẻ bị bóp (rà giao diện 23/11/2026: Khoản phải thu, Tiền vào / ra theo tài khoản)
  // Màn CÓ nút lệnh ⇒ cũng xuống hàng riêng: lọc trái, lệnh phải, một hàng — lọc + lệnh + Excel chen hàng tên làm gãy dòng (rà 25/11/2026: Phí CĐT, Hàng ôm, Cá nhân & tổ chức)
  const inHead = !dash && !!tools && primary.length <= 1 && spec.actions.length === 0;
  const showAsk = !!spec.ask && !(page?.kind === "card" && page.blocks.some((b) => b.type === "prompt")) && !(spec.ask.app_id && chat.builder?.appId === spec.ask.app_id);
  const askNow = () => {
    if (spec.ask!.mode !== "builder") return desk.ask(spec.ask!.prompt);
    chat.openBuilder({ prompt: spec.ask!.prompt, appId: spec.ask!.app_id });
    // mở trình tạo chuyển khung sang cột Trợ lý — nói rõ để người đang ở cột giữa không tưởng bấm không ra gì (rà UI 20/11)
    desk.show(spec.ask!.app_id ? "Đã mở trình sửa app — nói với trợ lý điều cần đổi" : "Đã mở trình tạo app — nói với trợ lý bạn muốn xem gì, làm gì", false);
  };
  const askEl = showAsk && spec.ask ? (
    // nút của MÀN (vd "Tạo app" / "Sửa app" ⇒ trình tạo — 0098); đang sửa đúng app này trong trình tạo thì không cần. Trên đầu thẻ: nút phụ (viền), không giành mắt với số
    <button key="ask" type="button" className={cn(actionClass(spec.ask.app_id || tools ? "default" : "primary"), tools && !spec.ask.app_id && "[&>svg]:text-primary")}
            onClick={askNow}
            title={spec.ask.mode === "builder" ? "Mở trình tạo app" : "Nói với trợ lý điều bạn cần"}>
      {spec.ask.app_id ? <Pencil className="size-3.5" aria-hidden /> : <Sparkles className="size-3.5" aria-hidden />}
      {spec.ask.title}
    </button>
  ) : null;
  const actionEl = (a: (typeof spec.actions)[number]) =>
    a.command === "kb.add_document" ? (
      // 0225: Kho tài liệu — cửa chính là THẢ FILE (máy đọc + đoán, người xác nhận); dán chữ chỉ là lối phụ, nhỏ, cho ca hiếm
      <div key={a.command + a.title} className="flex items-center gap-2">
        <button type="button" className={actionClass(a.style)} onClick={() => setUploading(true)}>
          <FileUp className="size-3.5" aria-hidden />
          {a.title}
        </button>
        <button type="button" className="t12 text-muted-foreground underline-offset-2 hover:text-foreground hover:underline" onClick={() => desk.openForm(a, { onDone: changed })}>
          Dán chữ
        </button>
      </div>
    ) : a.upload ? (
      // NHẬN TỆP (ADR 0262): chọn nhiều tệp ⇒ mỗi tệp một lượt gửi vào lệnh — không mở form
      <UploadButton key={a.command + a.title} a={a} onDone={changed} />
    ) : a.importable ? (
      <div key={a.command + a.title} className="flex">
        <button type="button" className={cn(actionClass(a.style), "rounded-r-none")} onClick={() => desk.openForm(a, { onDone: changed })}>{a.title}</button>
        <DropdownMenu>
          <DropdownMenuTrigger className={cn(actionClass(a.style), "rounded-l-none px-1.5", a.style === "primary" ? "border-l border-white/30" : "border-l-0")} aria-label={`Thêm cách nhập: ${a.title}`}><ChevronDown className="size-3.5" aria-hidden /></DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44">
            <DropdownMenuItem onClick={() => desk.openForm(a, { onDone: changed })}>Nhập một</DropdownMenuItem>
            <DropdownMenuItem onClick={() => desk.openImport(a, changed)}>Nhập từ Excel…</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    ) : table?.unavailable?.[a.command] ? (
      // G2: lệnh chưa chạy được lúc này ⇒ nút mờ KÈM lý do (không để bấm rồi mới báo lỗi); lý do do truy vấn của màn nói
      <span key={a.command + a.title} className="inline-flex items-center gap-2">
        <button type="button" className={cn(actionClass(a.style), "cursor-not-allowed opacity-50")} disabled aria-disabled title={table.unavailable[a.command]}>{a.title}</button>
        <span className="t12 text-muted-foreground">{table.unavailable[a.command]}</span>
      </span>
    ) : (
      <button key={a.command + a.title} type="button" className={actionClass(a.style)} onClick={() => desk.openForm(a, { onDone: changed })}>{a.title}</button>
    );
  // bảng TRỐNG mà nút chính đã nằm giữa màn (ô trống) ⇒ không lặp lại trên hàng lệnh (rà 25/11/2026: Hàng ôm hiện cùng một nút hai lần)
  const emptyActs = table && table.rows.length === 0 ? (table.empty_actions?.length ? table.empty_actions : spec.actions.filter((a) => a.style === "primary").slice(0, 2)) : [];
  const upActs = spec.actions.filter((a) => !emptyActs.some((e) => e.command === a.command && e.title === a.title));
  const actionEls = upActs.map(actionEl);
  // Xuất Excel chỉ khi bảng CÓ dòng: bảng rỗng không có gì để xuất (rà UI 20/11: 20/46 màn rỗng vẫn hiện nút)
  // Thẻ khai `export` (vd bộ báo cáo tài chính): một tệp, mỗi bảng một trang tính
  const cardExport = page?.kind === "card" && !!page.export;
  const canExport = cardExport || (!!table && table.rows.length > 0);
  const exportButton = canExport ? (
    <button key="xlsx" type="button" className={actionClass("default")} onClick={() => void exportXlsx()} title={cardExport ? "Xuất mọi bảng trên thẻ ra một tệp Excel, mỗi bảng một trang tính" : "Xuất bảng đang xem ra tệp Excel"}>
      <FileSpreadsheet className="size-3.5" aria-hidden />
      Xuất Excel
    </button>
  ) : null;
  const headTools = tools ? createPortal(<>{inHead ? primary.map((f) => renderFilter(f)) : null}{inHead ? panel : null}{dash ? null : askEl}{inHead ? actionEls : null}</>, tools) : null;
  const selfFramed = isSelfFramed(page);
  // màn không có bộ lọc / nút nào (hoặc màn tự vẽ trọn khung như composer / frame — ADR 0283) ⇒ không để một hàng trắng chiếm chỗ trên đầu
  const flush = full && !tools && primary.length === 0 && isCalendarPage(page);
  // phân hệ một màn mà màn là danh sách / bảng ⇒ nội dung đứng thẳng trên nền, mặt trắng duy nhất là chính bảng; không có ô lọc thì nút của màn lên đầu ngăn
  const open = full && !flush && !selfFramed && !side && (!page || page.kind === "table");
  const actsUp = open && primary.length === 0 && !panel;
  const bar = !dash && !inHead && !flush && !selfFramed && !actsUp && (primary.length > 0 || !!panel || (!tools && showAsk) || spec.actions.length > 0);
  // Xuất Excel không có góc nhìn đi cùng ⇒ không đứng một mình một hàng: lên đầu thẻ (đầu thẻ đã cầm bộ lọc / thẻ không có hàng lọc) hoặc vào cuối hàng lọc
  const excelAt: "row" | "head" | "bar" | "up" = actsUp ? "up" : (!table && !cardExport) || table?.views ? "row" : tools && (inHead || !bar) ? "head" : bar ? "bar" : "row";
  // góc nhìn của CÙNG các dòng; chỉ một góc thì không có gì để chọn
  const alt = [...(table?.views?.board ? [{ key: "board", title: "Kanban" }] : []), ...(table?.views?.calendar ? [{ key: "calendar", title: "Lịch" }] : []),
               ...(table?.views?.timeline ? [{ key: "timeline", title: "Dòng thời gian" }] : [])];
  const views = alt.length ? [{ key: "table", title: table?.views?.rows ? "Danh sách" : "Bảng" }, ...alt] : [];
  const viewPick = views.length ? <Segmented label="Góc nhìn" size={open ? "md" : "sm"} value={mode} onChange={setMode} items={views} /> : null;
  const pageTabs = (page?.kind === "card" || page?.kind === "table") && page.tabs ? (
    // một màn, nhiều trang theo một tham số (thẻ app tự ghép — 0098; bảng chia theo tình trạng): tab = chạy lại truy vấn với tham số đó
    <Segmented label="Trang" value={page.tabs.current} items={page.tabs.items}
               onChange={(k) => { setSelected(null); setFilters((cur) => ({ ...cur, [page.tabs!.param]: k })); }} />
  ) : null;
  const clear = spec.filters.some((f) => (filters[f.key] ?? f.default ?? "") !== (f.default ?? "")) ? (
    <button key="clear" type="button" onClick={() => setFilters(clearedFilters(spec, filters, page && "tabs" in page ? page.tabs?.param : undefined))}
            className="t12m rounded px-1 text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring">Xoá lọc</button>
  ) : null;
  const card = page?.kind === "card" ? (
    <CardView page={page} onChanged={changed} head={head} tabs={dash ? pageTabs : undefined}
              controls={dash && primary.length + split.more.length ? <>{primary.map((f) => renderFilter(f))}{panel}{clear}</> : undefined}
              onAskEdit={dash && showAsk && spec.ask?.app_id ? askNow : undefined} />
  ) : null;
  const content = (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3">
      {headTools}
      {tabs ? (
        <Segmented label={spec.title} value={spec.key} items={tabs.map((t) => ({ key: t.spec.key, title: t.title }))}
                   onChange={(k) => { const t = tabs.find((x) => x.spec.key === k); if (t) desk.switchScreen(spec, t.spec); }} />
      ) : null}
      <div className={cn("flex flex-wrap items-center gap-x-2.5 gap-y-2", !bar && "hidden")}>
        {inHead ? null : primary.map((f) => renderFilter(f))}
        {inHead || flush ? null : panel}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {tools || flush || actsUp ? null : askEl}
          {inHead || flush || actsUp ? null : actionEls}
          {excelAt === "bar" ? exportButton : null}
        </div>
      </div>
      <FilterChips fields={split.more} values={filters} options={options} onEdit={() => setPanelOpen(true)} onApply={applyMany} />
      {error ? <LoadError message={error} at={errorAt} busy={loading} compact={!!page} onRetry={() => void reload()} /> : null}
      {!page && loading ? <div className="grid flex-1 place-items-center py-16"><Spinner className="size-6" /></div> : null}
      {page?.kind === "detail" ? <DetailView page={page} onChanged={changed} /> : null}
      {dash ? null : pageTabs}
      {cardExport && excelAt === "head" && tools ? createPortal(exportButton, tools) : null}
      {cardExport && excelAt === "row" ? <div className="flex justify-end">{exportButton}</div> : null}
      {appDashboard ? <DashboardLook suggested={page.dash?.appearance ? "custom" : reportLayout(page)?.kind} key={lookKey} storageKey={lookKey}>{card}</DashboardLook> : card}
      {table ? (
        <>
          {/* khối đầu bảng: "chọn mức" và CẢNH BÁO (kèm nút việc nên làm) — trước đây khối cảnh báo bị bỏ qua lặng lẽ nên nút trên đó không bao giờ hiện (rà UI 20/11) */}
          {table.header?.map((b, i) =>
            b.type === "picker" ? <PickerBlock key={i} block={b} onChanged={changed} />
            : b.type === "callout" ? <Callout key={i} {...b} onAction={(a) => desk.openForm(a, { onDone: changed })} />
            : null)}
          {table.views?.rows ? null : <KpiRow kpis={table.kpis} inset />}{/* danh sách đã gom nhóm kèm số đếm */}
          <HeaderCharts page={table} />
          {table.note ? <ClampNote text={table.note} /> : null}
          {/* hàng ngay TRÊN bảng: góc nhìn (nếu có) bên trái, Xuất Excel bên phải — nút thuộc về cái bảng nó xuất. Không có góc nhìn ⇒ `excelAt` */}
          {excelAt === "head" && tools ? createPortal(exportButton, tools) : null}
          <div className={cn("flex flex-wrap items-center justify-between gap-2", (excelAt !== "row" || (open ? !canExport : !table.views && !canExport)) && "hidden")}>
            {views.length && !open ? viewPick : <span />}
            {exportButton}
          </div>
          {table.rows.length === 0 ? (
            <Empty text={table.empty === "Chưa có dữ liệu" && spec.about ? spec.about : table.empty}>
              {emptyActs.map(actionEl)}
            </Empty>
          ) : mode === "board" && table.views?.board ? (
            <div className="min-h-0 flex-1 overflow-auto">
              <Board
                columns={boardFromRows(table.rows, table.views.board, (r) => (spec.open ? { query: spec.open.query, input: openInput(spec.open.bind, r), title: spec.open.title } : undefined))}
                move={table.views.board.move}
                onMove={(card, col) => moveCard(table.views!.board!, card, col)}
                onOpen={(o) => desk.openPage(o.query, o.input, o.title)}
              />
            </div>
          ) : mode === "timeline" && table.views?.timeline ? (
            <TimelineBlock data={table.views.timeline} onOpen={(o) => desk.openPage(o.query, o.input, o.title)} />
          ) : mode === "calendar" && table.views?.calendar ? (
            <div className={"min-h-0 flex-1 overflow-auto rounded-[var(--panel-r)] border border-panel-line bg-surface"}>
              <Agenda rows={table.rows} spec={table.views.calendar} onOpen={spec.open ? openRow : undefined} />
            </div>
          ) : table.views?.rows ? (
            <RowList page={table} view={table.views.rows} onOpen={spec.open ? (spec.row_click ? activateRow : openRow) : undefined} />
          ) : (
            // MỘT vùng cuộn dọc: bảng cao đúng theo số dòng, cả thẻ cuộn (bảng chỉ cuộn ngang) — không cuộn lồng cuộn
            <div className={"shrink-0 rounded-[var(--panel-r)] border border-panel-line bg-surface"}>
              <DataTable page={table} findable={!spec.filters.some((f) => f.key === "q" || f.label.startsWith("Tìm"))} selected={selected} onSelect={setSelected} onOpen={spec.open ? openRow : undefined} onActivate={spec.row_click || tapsOnlyAction(spec) ? activateRow : undefined}
                         onMore={more} />
            </div>
          )}
          {!selectedRow && table.rows.length > 0 && spec.row_actions.length > 0 && !spec.row_click && !tapsOnlyAction(spec) ? (
            <p className="t12 text-muted-foreground">Bấm một dòng để xem thao tác cho dòng đó.</p>
          ) : null}
          {selectedRow ? (
            <div className="sticky bottom-0 z-10 flex flex-wrap items-center gap-2 rounded-xl border border-border bg-surface px-3 py-2" role="toolbar" aria-label="Thao tác cho dòng đang chọn">
              <span className="t12 text-muted-foreground">Dòng đang chọn:</span>
              {spec.row_actions.filter((a) => applies(a, selectedRow)).map((a) => (
                <button key={a.command + a.title} type="button" className={cn(actionClass(a.style), "h-7 text-[13px]")} onClick={() => desk.openForm(a, { row: selectedRow, onDone: changed })}>{a.title}</button>
              ))}
              {spec.open && opens(spec.open.bind, selectedRow) ? <button type="button" className={cn(actionClass("default"), "h-7 text-[13px]")} onClick={() => openRow(selectedRow)}>{spec.open.title || "Mở"}</button> : null}
              {spec.row_actions.every((a) => !applies(a, selectedRow)) && !spec.open ? <span className="t12 text-muted-foreground/70">Không có thao tác cho dòng này</span> : null}
            </div>
          ) : null}
        </>
      ) : null}
      {uploading ? (
        <KbIntakeDialog
          onOpenChange={setUploading}
          onOpenSimilar={(id, title) => desk.openPage("kb.document", { document_id: id }, title)}
          onPasteText={() => {
            setUploading(false);
            const a = spec.actions.find((x) => x.command === "kb.add_document");
            if (a) desk.openForm(a, { onDone: changed });
          }}
          onDone={(m) => {
            desk.show(m);
            changed();
          }}
        />
      ) : null}
    </div>
  );
  // bộ lọc kiểu báo cáo BI (0166): cột bên trái, nội dung bên phải; hẹp (< md) thì cột lọc nằm trên
  // KHÔNG đặt min-h-0 / flex-1 theo chiều dọc ở đây: hàng phải cao BẰNG nội dung thì cột lọc (sticky) mới dính suốt chiều cuộn — bó vào chiều cao khung cuộn thì nó chỉ dính được một màn rồi trôi mất
  const body = side ? (
    <div className="flex w-full flex-col gap-3 md:flex-row md:gap-4">
      <aside className="flex shrink-0 flex-col gap-3 rounded-[var(--panel-r)] border border-panel-line bg-surface p-3 md:sticky md:top-0 md:max-h-[calc(100vh-140px)] md:w-[190px] md:self-start md:overflow-y-auto" aria-label="Bộ lọc">
        <div className="flex items-center justify-between gap-2">
          <button type="button" onClick={() => setSideOpen((v) => !v)} aria-expanded={sideOpen} className="t12m rounded px-1 text-left text-foreground md:pointer-events-none md:text-muted-foreground">
            Bộ lọc<ChevronDown className={cn("ml-1 inline size-3.5 text-muted-foreground transition-transform md:hidden", sideOpen && "rotate-180")} aria-hidden />
          </button>
          {clear}
        </div>
        <div className={cn("flex-col gap-3 md:flex", sideOpen ? "flex" : "hidden")}>{shownFilters.filter((f) => !f.group).map((f) => renderFilter(f, true))}</div>
      </aside>
      {content}
    </div>
  ) : (
    content
  );
  // đầu thẻ chỉ một màn nhận (màn này) ⇒ cây con (thẻ lồng, chi tiết…) thấy null
  const framed = <FrameHeadProvider value={null}><ScreenFiltersContext.Provider value={bridge}>{body}</ScreenFiltersContext.Provider></FrameHeadProvider>;
  // phân hệ một màn (khung để trần): chỉ màn tự vẽ ngăn (khối soạn với AI / khung app riêng) dùng trần; màn thường có đầu + thẻ bọc như mọi màn
  return full && !selfFramed ? <SoloScreenFrame flush={flush} center={open ? viewPick : null} tools={flush ? <>{panel}{askEl}{actionEls}</> : actsUp ? <>{excelAt === "up" ? exportButton : null}{askEl}{[...upActs].sort((a, b) => Number(a.style === "primary") - Number(b.style === "primary")).map(actionEl)}</> : null}>{framed}</SoloScreenFrame> : framed;
}

function Filter({ f, value, options, onApply, stacked = false }: { f: FieldSpec; value: Input[string] | undefined; options?: Option[]; onApply: (v: Input[string] | undefined) => void; stacked?: boolean }) {
  const [draft, setDraft] = useState<string | null>(null);
  const shown = useMemo(() => {
    if (draft !== null) return draft;
    if (f.kind === "money") {
      const n = toNumber(value);
      if (n !== null) return number(n);
    }
    return text(value);
  }, [draft, f.kind, value]);
  const id = `flt-${f.key}`;
  // cột lọc bên trái (`stacked`): nhãn trên, ô dưới, rộng hết cột. Hàng lọc trên đầu: nhãn nằm TRONG ô ("Trạng thái  Chưa thu") — một viên một điều kiện
  const row = stacked ? "t12 flex flex-col items-stretch gap-1 text-muted-foreground"
    : "t12 flex h-8 min-w-0 items-center gap-1.5 rounded-lg border border-input bg-field pl-2.5 text-muted-foreground focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/40";
  const bare = "h-full rounded-lg border-0 bg-transparent pl-0 focus-visible:ring-0";
  const name = <span className={stacked ? undefined : "shrink-0 whitespace-nowrap"}>{f.label}</span>;
  if (f.kind === "bool") {
    // vd kb.search include_history: "Gồm bản cũ / hết hiệu lực"
    return (
      <label className={stacked ? row : cn(row, "pr-2.5")} htmlFor={id}>
        <input id={id} type="checkbox" className="size-4 accent-[var(--primary)]" checked={value === true} onChange={(e) => onApply(e.target.checked ? true : undefined)} />
        {f.label}
      </label>
    );
  }
  if (options) {
    return (
      <label className={row} htmlFor={id}>
        {name}
        <select id={id} className={cn(selectClass, "t12m h-8 text-foreground", stacked ? "w-full" : cn(bare, "w-auto max-w-[220px]"))} value={text(value ?? f.default ?? "")} onChange={(e) => onApply(e.target.value)}>
          {allowsEmpty(f) && !options.some((o) => o.value === "") ? <option value="">Tất cả</option> : null}
          {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </label>
    );
  }
  if (f.kind === "date") {
    // ngày: ô chọn ngày dùng chung (lịch thả xuống); giá trị gửi lên là ISO yyyy-mm-dd (lõi nhận)
    return (
      <label className={row} htmlFor={id}>
        {name}
        <DatePicker id={id} size="sm" value={text(value)} placeholder={stacked ? "Chọn ngày" : "Tất cả"} onChange={(v) => onApply(v)} className={stacked ? "w-full" : cn(bare, "min-w-24 pr-2")} />
      </label>
    );
  }
  const commit = () => {
    if (draft === null) return;
    const t = draft.trim();
    setDraft(null);
    if (t === "") onApply(undefined);
    else if (f.kind === "number" && Number.isFinite(Number(t))) onApply(Number(t));
    else onApply(t);
  };
  // ô TÌM (kiểu Apple): kính lúp + tên ô làm chữ gợi ý, không nhãn riêng — trước đây ô tìm ghi "Tất cả"
  const search = !stacked && f.kind !== "number" && f.kind !== "money" && (f.key === "q" || /^Tìm/.test(f.label));
  return (
    <label className={row} htmlFor={id}>
      {search ? <Search className="size-3.5 shrink-0" aria-hidden /> : name}
      <input
        id={id}
        type={search ? "search" : undefined}
        aria-label={search ? f.label : undefined}
        value={shown}
        placeholder={f.placeholder || (f.kind === "money" ? "VD 4,5 tỷ" : search ? f.label : "Tất cả")}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && commit()}
        className={cn("t12 h-8 text-foreground outline-none", stacked ? "w-full rounded-lg border border-input bg-field px-2 focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40" : cn(bare, "pr-2.5", f.kind === "number" ? "t12m w-12" : search ? "w-48" : "w-32"))}
      />
    </label>
  );
}
