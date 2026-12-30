"use client";

import { useEffect, useState } from "react";
import {
  ArrowLeft,
  Layers,
  Database,
  Hash,
  ChevronDown,
  CalendarDays,
  Funnel,
  ChevronRight,
  SlidersHorizontal,
  ChartColumn,
  ChartBar,
  ChartLine,
  BookmarkPlus,
  LoaderCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import type { CardPage } from "@/lib/types";
import { StudioReport } from "./studio-report";
import { useDesk } from "@/components/desk/desk-context";
import { analysisInput, startAnalysis, type Catalog, type Analysis } from "./studio-model";

type Props = { catalog: Catalog; initial: Analysis; back: () => void; changed?: () => void; render: (page: CardPage) => React.ReactNode };
export function StudioAnalysis({ catalog, initial, back, changed, render }: Props) {
  const desk = useDesk();
  const [expanded, setExpanded] = useState(false);
  const [choice, setChoice] = useState(initial);
  const [result, setResult] = useState<{ for: Analysis; page?: CardPage; error?: string }>();
  const [retry, setRetry] = useState(0);
  const ds = catalog.datasets.find((d) => d.dataset === choice.dataset);
  const facets = ds && Object.entries(ds.dims).filter(([, dim]) => dim.values && Object.keys(dim.values).length);
  const display = result?.for === choice ? result : undefined;
  const plot = display?.page?.blocks.find((block) => block.type === "chart");
  const lineHint = !ds?.dims[choice.by]?.month
    ? "Chọn nhóm theo tháng để xem xu hướng"
    : (plot?.labels.length ?? 0) < 2
      ? "Cần dữ liệu của ít nhất hai tháng"
      : "";
  const save = display?.page?.actions.find((a) => a.command === "apps.keep");
  useEffect(() => {
    const input = ds && analysisInput(ds, choice, catalog.periods);
    if (!input) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const page = await api.query("apps.answer", input, controller.signal);
        if (page.kind !== "card") throw new Error("Không đọc được bản phân tích.");
        if (!controller.signal.aborted) setResult({ for: choice, page });
      } catch (error) {
        if (!controller.signal.aborted)
          setResult({ for: choice, error: error instanceof Error ? error.message : "Không đọc được dữ liệu" });
      }
    }, 160);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [ds, choice, catalog.periods, retry]);
  const icons = { dataset: Database, measure: Hash, by: Layers, period: CalendarDays };
  const field = (label: string, key: keyof Omit<Analysis, "chart" | "filter">, options: Record<string, string>) => {
    const Icon = icons[key];
    return (
      <label title={label + " · " + options[choice[key]]}>
        <Icon size={16} />
        <span>{label}</span>
        <ChevronDown size={14} />
        <select
          aria-label={label}
          value={choice[key]}
          onChange={(e) => {
            const value = e.target.value;
            if (key === "dataset") setChoice(startAnalysis(catalog.datasets.find((d) => d.dataset === value)!));
            else if (key === "by" && choice.chart === "line" && !ds?.dims[value].month) setChoice({ ...choice, by: value, chart: "bar" });
            else setChoice({ ...choice, [key]: value });
          }}
        >
          {Object.entries(options).map(([key, text]) => (
            <option key={key} value={key}>
              {text}
            </option>
          ))}
        </select>
      </label>
    );
  };
  const labels = (r: Record<string, { label: string }>) => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, v.label]));
  return (
    <section className="appstudio-analysis">
      <div className="appstudio-crumb">
        <button className="appstudio-back" onClick={back}>
          <ArrowLeft size={16} /> App của tôi
        </button>
        <ChevronRight size={14} /> Phân tích
      </div>
      <div className="appstudio-row">
        <h2>{ds ? ds.title + " theo " + ds.dims[choice.by].label.toLocaleLowerCase("vi") : "Phân tích dữ liệu"}</h2>
        <button
          className="appstudio-save"
          aria-label="Lưu vào dashboard"
          disabled={!save}
          onClick={() =>
            save &&
            desk.openForm(save, {
              initial: { title: display?.page?.title.slice(0, 80) ?? "" },
              onDone: () => {
                changed?.();
                void desk.reloadManifest();
                back();
              },
            })
          }
        >
          <BookmarkPlus size={17} /> Lưu<span> vào dashboard</span>
        </button>
      </div>
      {ds && (
        <>
          <button className="appstudio-tune" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            <SlidersHorizontal size={16} />
            <span>
              {ds.measures[choice.measure].label} · {catalog.periods[choice.period]}
              {choice.filter && " · " + ds.dims[choice.filter.dim].values?.[choice.filter.value]}
            </span>
            <ChevronDown size={16} />
          </button>
          <div className="appstudio-fields" data-open={expanded}>
            {field("Nguồn dữ liệu", "dataset", Object.fromEntries(catalog.datasets.map((d) => [d.dataset, d.title])))}
            {field("Chỉ số", "measure", labels(ds.measures))}
            {field("Nhóm theo", "by", labels(ds.dims))}
            {field(
              Object.values(ds.dates)[0] || "Khoảng thời gian",
              "period",
              Object.keys(ds.dates).length ? catalog.periods : { all: "Toàn bộ" },
            )}
            {!!facets?.length && (
              <label data-filter={!!choice.filter}>
                <Funnel size={16} />
                <span>Lọc dữ liệu</span>
                <ChevronDown size={14} />
                <select
                  aria-label="Lọc dữ liệu"
                  value={choice.filter ? JSON.stringify([choice.filter.dim, choice.filter.value]) : ""}
                  onChange={(event) => {
                    const pair = event.target.value ? (JSON.parse(event.target.value) as [string, string]) : null;
                    setChoice({ ...choice, filter: pair ? { dim: pair[0], value: pair[1] } : undefined });
                  }}
                >
                  <option value="">Tất cả</option>
                  {facets.map(([dim, field]) => (
                    <optgroup key={dim} label={field.label}>
                      {Object.entries(field.values ?? {}).map(([id, name]) => (
                        <option key={id} value={JSON.stringify([dim, id])}>
                          {field.label} · {name}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </label>
            )}
          </div>
        </>
      )}
      {!ds ? (
        <p role="alert">Nguồn này không còn khả dụng.</p>
      ) : display?.error ? (
        <div className="appstudio-notice" role="alert">
          {display.error}{" "}
          <button
            onClick={() => {
              setResult(undefined);
              setRetry((n) => n + 1);
            }}
          >
            Thử lại
          </button>
        </div>
      ) : display?.page ? (
        <StudioReport
          page={display.page}
          fallback={render}
          period={catalog.periods[choice.period]}
          controls={
            <div className="appstudio-segment">
              {(
                [
                  ["bar", ChartColumn, "Cột"],
                  ["line", ChartLine, "Đường"],
                  ["hbar", ChartBar, "Thanh ngang"],
                ] as const
              ).map(([key, Icon, text]) => (
                <button
                  key={key}
                  title={key === "line" && lineHint ? lineHint : text}
                  disabled={key === "line" && !!lineHint}
                  aria-label={text}
                  aria-pressed={(plot?.kind ?? choice.chart) === key}
                  onClick={() => {
                    if (choice.chart !== key) setChoice({ ...choice, chart: key });
                  }}
                >
                  <Icon size={18} />
                </button>
              ))}
            </div>
          }
        />
      ) : (
        <div className="appstudio-wait" role="status">
          <LoaderCircle className="animate-spin" size={20} /> Đang tính số liệu…
        </div>
      )}
    </section>
  );
}
