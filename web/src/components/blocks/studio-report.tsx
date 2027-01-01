"use client";

import { reportTSV } from "./studio-model";
import { useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, Check, Copy, Sparkles } from "lucide-react";
import { cell, kpi, toNumber } from "@/lib/format";
import type { CardPage, TablePage } from "@/lib/types";
import { useDesk } from "@/components/desk/desk-context";
import { SourcesLine } from "@/components/pages/source-line";
import { LabeledPlot } from "./chart-plot";

function Breakdown({ data }: { data: TablePage }) {
  const [order, setOrder] = useState<"up" | "down" | null>(null);
  const [copy, setCopy] = useState<"ok" | "error" | null>(null);
  const [group, measure] = data.columns;
  const rows = data.rows.map(({ id, values }) => ({
    id,
    label: cell(values[group.key], group.format, group.labels) || "—",
    value: toNumber(values[measure.key]),
    display: values[measure.key] == null ? "—" : cell(values[measure.key], measure.format, measure.labels),
  }));
  if (order)
    rows.sort((a, b) =>
      a.value === null ? Number(b.value !== null) : b.value === null ? -1 : (a.value - b.value) * (order === "up" ? 1 : -1),
    );
  const maximum = rows.some((r) => r.value !== null && r.value < 0) ? 0 : Math.max(0, ...rows.map((r) => r.value ?? 0));
  const Icon = order === "up" ? ArrowUp : order === "down" ? ArrowDown : ArrowUpDown;
  async function copyTable() {
    try {
      await navigator.clipboard.writeText(reportTSV([[group.label, measure.label], ...rows.map((r) => [r.label, r.display])]));
      setCopy("ok");
    } catch {
      setCopy("error");
    }
    setTimeout(() => setCopy(null), 2400);
  }
  return (
    <section className="appstudio-breakdown">
      <div className="appstudio-row">
        <h3>{data.title}</h3>
        {!!rows.length && (
          <button onClick={copyTable} aria-live="polite">
            {copy === "ok" ? <Check size={15} /> : <Copy size={15} />}
            {copy === "ok" ? "Đã sao chép" : copy === "error" ? "Không thể sao chép" : "Sao chép bảng"}
          </button>
        )}
      </div>
      {rows.length ? (
        <table>
          <thead>
            <tr>
              <th scope="col">{group.label}</th>
              <th scope="col" aria-sort={order === "up" ? "ascending" : order === "down" ? "descending" : "none"}>
                <button onClick={() => setOrder(order === "up" ? "down" : "up")}>
                  {measure.label}
                  <Icon size={14} />
                </button>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.label}</td>
                <td>
                  <div>
                    {maximum > 0 && r.value !== null && (
                      <span aria-hidden>
                        <i style={{ width: (r.value / maximum) * 100 + "%" }} />
                      </span>
                    )}
                    {r.display}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p>{data.empty}</p>
      )}
      {data.note && <p>{data.note}</p>}
    </section>
  );
}

export function StudioReport({
  page,
  period,
  controls,
  fallback,
}: {
  page: CardPage;
  period: string;
  controls: ReactNode;
  fallback: (page: CardPage) => ReactNode;
}) {
  const desk = useDesk();
  const [summary, chart, details] = page.blocks;
  if (
    page.blocks.length !== 3 ||
    summary?.type !== "kpis" ||
    summary.items.length !== 1 ||
    chart?.type !== "chart" ||
    details?.type !== "table" ||
    details.page.columns.length !== 2 ||
    details.page.open ||
    details.page.row_actions?.length
  ) {
    return (
      <>
        {controls}
        {fallback({ ...page, actions: page.actions.filter((a) => a.command !== "apps.keep") })}
      </>
    );
  }
  const metric = summary.items[0];
  const why = chart.why || metric.why;
  const notes = new Set(
    [page.subtitle, page.dash?.note, metric.hint, chart.note, ...page.blocks.map((b) => b.source?.warn)].filter(Boolean),
  );
  return (
    <>
      <div className="appstudio-report">
        <section className="appstudio-metric">
          <div>
            {metric.label} <small>{period}</small>
          </div>
          <strong>{kpi(metric)}</strong>
          {page.dash?.headline.map((h, i) => (
            <p key={i}>{h.text}</p>
          ))}
          {why && (
            <button title={why} onClick={() => desk.ask(why)}>
              <Sparkles size={15} />
              Hỏi trợ lý
            </button>
          )}
        </section>
        <figure className="appstudio-figure" aria-label={chart.title}>
          <div className="appstudio-row">
            <figcaption>{chart.title}</figcaption>
            {controls}
          </div>
          <div className="appstudio-graph">
            <LabeledPlot chart={chart} />
          </div>
        </figure>
      </div>
      {notes.size > 0 && (
        <div className="appstudio-notes">
          {[...notes].map((n) => (
            <p key={n}>{n}</p>
          ))}
        </div>
      )}
      <Breakdown data={details.page} />
      <SourcesLine blocks={page.blocks} />
    </>
  );
}
