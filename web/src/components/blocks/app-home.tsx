"use client";

import {
  ArrowUp,
  ArrowUpRight,
  ChevronDown,
  ChartNoAxesCombined,
  Ellipsis,
  FileChartColumn,
  LayoutDashboard,
  LayoutGrid,
  List,
  LockKeyhole,
  Pencil,
  Pin,
  PinOff,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useChat } from "@/components/desk/chat-context";
import { useDesk } from "@/components/desk/desk-context";
import { api } from "@/lib/api";
import * as fmt from "@/lib/format";
import type { AppTile, CardPage, PromptData, Tile } from "@/lib/types";
import { StudioAnalysis } from "./studio-analysis";
import { fold, startAnalysis, type Analysis, type Catalog } from "./studio-model";
import { SampleCover, SavedCover } from "./studio-covers";
import "./studio.css";

type HomeProps = {
  b: PromptData;
  items: Tile[];
  onChanged?: () => void;
  renderPreview: (p: CardPage) => React.ReactNode;
};

export function AppHome({ b, items, onChanged, renderPreview }: HomeProps) {
  const chat = useChat();
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [current, setCurrent] = useState("dashboard");
  const [expanded, setExpanded] = useState(false);
  const [catalog, setCatalog] = useState<Catalog>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [analysis, setAnalysis] = useState<Analysis>();
  const box = useRef<HTMLTextAreaElement>(null);
  const home = useRef<HTMLDivElement>(null);
  const text = drafts[current] ?? "";
  const ready = text.trim().length >= 2 && !b.off && !chat.live;
  useEffect(() => {
    let live = true;
    api
      .queryRaw<Catalog>("apps.catalog")
      .then((data) => {
        const datasets = data.datasets.filter((d) => Object.keys(d.dims).length && Object.keys(d.measures).length);
        if (live) setCatalog({ ...data, datasets });
      })
      .catch(() => {
        if (live) setFailed(true);
      });
    return () => {
      live = false;
    };
  }, [attempt]);
  function submit() {
    if (!ready) return;
    const prompt = current === "report"
      ? "Tạo báo cáo nội bộ theo yêu cầu dưới đây. Có bộ lọc thời gian, chỉ tiêu tổng hợp, so sánh theo kỳ và bảng chi tiết khi nguồn cho phép.\n" + text.trim()
      : text.trim();
    chat.openBuilder({ prompt, brief: text.trim(), report: current === "report" });
  }
  function choose(key: string, sample?: string) {
    setCurrent(key);
    if (sample !== undefined) setDrafts((d) => ({ ...d, [key]: sample }));
    box.current?.focus({ preventScroll: true });
    home.current?.scrollIntoView({ block: "start" });
  }
  const sources = catalog?.datasets ?? [];
  const source = sources.find((d) => d.dims.source && d.dims.source.values) ?? sources[0];
  function inspect(ds: typeof source) {
    setAnalysis(startAnalysis(ds));
    home.current?.scrollIntoView({ block: "start" });
  }
  const kinds = [
    { key: "dashboard", label: "Dashboard", Icon: LayoutDashboard },
    { key: "report", label: "Báo cáo", Icon: FileChartColumn },
  ];
  const dashboards = b.ideas.map((brief) => ({
    type: "dashboard",
    title: brief.split(":")[0],
    label: kinds[0].label,
    key: "dashboard",
    brief,
  }));
  if (!dashboards.length)
    dashboards.push({
      type: "dashboard",
      title: "Tổng quan hoạt động",
      label: "Dashboard",
      key: "dashboard",
      brief: "Dựng dashboard tổng quan từ dữ liệu tôi được xem, có bộ lọc thời gian, chỉ số chính và xu hướng theo tháng.",
    });
  const studies = sources
    .slice()
    .sort((a, b) => Number(b === source) - Number(a === source))
    .map((ds) => {
      const choice = startAnalysis(ds);
      return { type: "analysis", title: ds.title + " theo " + ds.dims[choice.by].label.toLocaleLowerCase("vi"), label: "Phân tích", ds };
    });
  const report = {
    type: "report", key: "report", label: "Báo cáo",
    title: source ? source.title + " theo kỳ" : "Tổng kết tháng",
    brief: source ? "Tổng hợp " + source.title + " tháng này, so sánh với tháng trước và cho xem chi tiết."
      : "Tổng kết hoạt động tháng này, so sánh theo tuần và liệt kê các mục cần xem lại.",
  };
  const examples = [dashboards[0], report, ...studies.slice(0, 1), ...dashboards.slice(1), ...studies.slice(1)]
    .filter((e) => !b.off || e.type === "analysis");
  return (
    <div ref={home} className="appstudio-home">
      {analysis && catalog ? (
        <StudioAnalysis
          catalog={catalog}
          initial={analysis}
          back={() => setAnalysis(undefined)}
          changed={onChanged}
          render={renderPreview}
        />
      ) : (
        <>
          <section className="appstudio-hero" aria-label={b.title}>
            <h2>Hôm nay bạn muốn tạo app gì?</h2>
            <div className="appstudio-composer">
              <textarea
                id="app-prompt"
                aria-label={b.title}
                rows={2}
                value={text}
                disabled={b.off}
                maxLength={1500}
                placeholder={
                  b.off ? b.note : current === "report" ? "Bạn cần báo cáo gì, cho kỳ nào? Ví dụ “So sánh doanh số hai quý gần nhất…”"
                    : "Mô tả dashboard bạn muốn tạo, ví dụ “Theo dõi doanh số theo từng chi nhánh…”"
                }
                onChange={(e) => setDrafts({ ...drafts, [current]: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    submit();
                  }
                }}
              />
              <div className="appstudio-row">
                <div className="appstudio-modes">
                  {kinds.map(({ key, label, Icon }) => {
                    return (
                      <button key={key} aria-pressed={current === key} disabled={b.off} onClick={() => choose(key)}>
                        <Icon size={16} />
                        {label}
                      </button>
                    );
                  })}
                  {source && (
                    <button title="Mở phân tích nhanh từ dữ liệu Barista" onClick={() => inspect(source)}>
                      <ChartNoAxesCombined size={17} />
                      Phân tích
                    </button>
                  )}
                </div>
                <button className="appstudio-go" onClick={submit} disabled={!ready} aria-label={b.submit} title={b.submit}>
                  <ArrowUp size={21} />
                </button>
              </div>
            </div>
            <div className="appstudio-hint">
              <LockKeyhole size={13} />
              {b.off ? "Bạn vẫn mở được các app đã lưu." : "App nội bộ · Chỉ bạn thấy app mới. Dữ liệu theo quyền của bạn."}
            </div>
          </section>
          <div className="appstudio-inner">
            {failed && (
              <p className="appstudio-notice">
                Chưa tải được nguồn phân tích.{" "}
                <button
                  onClick={() => {
                    setFailed(false);
                    setAttempt((a) => a + 1);
                  }}
                >
                  Thử lại
                </button>
              </p>
            )}
            {examples.length > 0 && (
              <section className="appstudio-samples">
                <div className="appstudio-row">
                  <h3>Bắt đầu từ mẫu</h3>
                  {examples.length > 3 && (
                    <button className="appstudio-more" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
                      {expanded ? "Thu gọn" : "Xem tất cả"}
                      <ChevronDown size={16} />
                    </button>
                  )}
                </div>
                <div className="appstudio-examples">
                  {(expanded ? examples : examples.slice(0, 3)).map((e, i) => (
                    <button key={e.type + i} onClick={() => ("ds" in e ? inspect(e.ds) : choose(e.key, e.brief))}>
                      <SampleCover type={e.type} index={i} />
                      <span className="appstudio-meta">
                        <strong>{e.title}</strong>
                        <small>{e.label}</small>
                      </span>
                      <ArrowUpRight size={17} />
                    </button>
                  ))}
                </div>
              </section>
            )}
            <AppTiles title="App của tôi" items={items} onChanged={onChanged} />
          </div>
        </>
      )}
    </div>
  );
}

type ShelfProps = { title: string; items: Tile[]; onChanged?: () => void };

export function AppTiles({ title, items, onChanged }: ShelfProps) {
  const [query, setQuery] = useState("");
  const [pins, setPins] = useState(false);
  const [list, setList] = useState(false);
  const apps = items.flatMap((tile) => (tile.app ? [{ tile, app: tile.app }] : []));
  const shown = apps.filter(
    ({ tile, app }) =>
      (!pins || app.pinned) && fold([tile.title, tile.subtitle, tile.badge, "Dashboard"].join(" ")).includes(fold(query)),
  );
  return (
    <section className="appstudio-shelf">
      <div className="appstudio-row">
        <h3>
          {title} <small>{apps.length}</small>
        </h3>
        {apps.length > 0 && (
          <div className="appstudio-filters">
            <label>
              <Search size={15} />
              <input aria-label="Tìm app" placeholder="Tìm app" value={query} onChange={(e) => setQuery(e.target.value)} />
              {query && (
                <button onClick={() => setQuery("")} aria-label="Xóa tìm kiếm">
                  <X size={14} />
                </button>
              )}
            </label>
            <button aria-label="Chỉ hiện app đã ghim" title="Đã ghim" aria-pressed={pins} onClick={() => setPins(!pins)}>
              <Pin size={16} />
            </button>
            <div className="appstudio-segment">
              <button aria-pressed={!list} title="Dạng lưới" aria-label="Dạng lưới" onClick={() => setList(false)}>
                <LayoutGrid size={16} />
              </button>
              <button aria-pressed={list} title="Dạng danh sách" aria-label="Dạng danh sách" onClick={() => setList(true)}>
                <List size={17} />
              </button>
            </div>
          </div>
        )}
      </div>
      {shown.length ? (
        <ul className={list ? "appstudio-list" : "appstudio-grid"}>
          {shown.map(({ tile, app }) => (
            <AppCard key={app.key} app={app} tile={tile} onChanged={onChanged} />
          ))}
        </ul>
      ) : (
        <div className="appstudio-empty">
          <Sparkles size={19} />
          {apps.length ? "Không có app phù hợp." : "App bạn tạo sẽ xuất hiện ở đây."}
          {!!apps.length && (
            <button
              onClick={() => {
                setPins(false);
                setQuery("");
              }}
            >
              Bỏ lọc
            </button>
          )}
        </div>
      )}
    </section>
  );
}

function AppCard({ tile, app, onChanged }: { tile: Tile; app: AppTile; onChanged?: () => void }) {
  const desk = useDesk();
  const chat = useChat();
  const open = () => {
    const spec = desk.screenByKey(app.key);
    if (spec) desk.openScreen(spec);
    else if (tile.open) desk.openPage(tile.open.query, tile.open.input, tile.title);
  };
  return (
    <li>
      <button onClick={open} className="appstudio-open" aria-label={`Mở app ${tile.title}`}>
        <SavedCover app={app} />
        <span className="appstudio-meta">
          <strong>
            {app.pinned && <Pin size={13} fill="currentColor" aria-label="Đã ghim" />}
            {tile.title}
          </strong>
          <small>{[tile.badge || "Dashboard", tile.subtitle, app.at && fmt.date(app.at)].filter(Boolean).join(" · ")}</small>
        </span>
      </button>
      <DropdownMenu>
        <DropdownMenuTrigger className="appstudio-menu" aria-label={`Thao tác với ${tile.title}`}>
          <Ellipsis size={18} />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-48">
          <DropdownMenuGroup>
            <DropdownMenuItem onClick={() => chat.openBuilder({ appId: app.id })}>
              <Pencil size={16} />
              Sửa app
            </DropdownMenuItem>
            {app.actions.map((a) => (
              <DropdownMenuItem
                key={a.command}
                variant={a.style === "destructive" ? "destructive" : "default"}
                onClick={() =>
                  desk.openForm(a, {
                    onDone: () => {
                      onChanged?.();
                      void desk.reloadManifest();
                    },
                  })
                }
              >
                {a.style === "destructive" ? <Trash2 size={16} /> : app.pinned ? <PinOff size={16} /> : <Pin size={16} />}
                {a.title}
              </DropdownMenuItem>
            ))}
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
    </li>
  );
}
