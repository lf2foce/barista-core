"use client";

import { useState } from "react";
import { ChartColumn, Table2, X } from "lucide-react";
import { type ChartData, chartValue, hasChartData } from "@/lib/chart";
import { number } from "@/lib/format";
import { ChartBody } from "./lazy";
import { usePick } from "./chart-pick";
import "./chart-plot.css";

// Use direct labels for short unsigned series. Other charts keep their axes and legend.
export function LabeledPlot({ chart }: { chart: ChartData }) {
  const { clickable, sel, pickAt } = usePick(chart);
  if (!hasChartData(chart))
    return (
      <p className="m-auto text-center text-muted-foreground">
        {chart.labels.length ? "Chưa đủ dữ liệu để tính chỉ số" : "Không có dữ liệu trong kỳ này"}
      </p>
    );
  const values = chart.series[0].values;
  if (
    chart.kind !== "bar" ||
    chart.series.length !== 1 ||
    values.length > 10 ||
    values.some((v) => v !== null && v < 0) ||
    (chart.series[0].tone && chart.series[0].tone !== "blue")
  )
    return <ChartBody block={chart} />;
  const peak = Math.max(0, ...values.map((v) => v ?? 0));
  return (
    <div className="labeled-plot">
      <div className="plot-bars">
        {chart.labels.map((name, i) => {
          const value = values[i];
          const text = value == null ? "—" : chartValue(value, chart.unit);
          const active = clickable && chart.pick?.values[i] !== undefined;
          const Bar = active ? "button" : "div";
          return (
            <Bar
              key={i}
              {...(active ? { type: "button" as const, "aria-pressed": sel === i, onClick: () => pickAt(i) } : {})}
              className="plot-bar"
              style={text.length > 7 ? { minWidth: text.length * 8 + 6 } : undefined}
              title={name + " · " + text}
            >
              <span data-strong={sel >= 0 ? sel === i : value === peak} style={{ height: ((value ?? 0) / (peak || 1)) * 100 + "%" }}>
                <b>{text}</b>
              </span>
              <span>{name}</span>
            </Bar>
          );
        })}
      </div>
    </div>
  );
}

// Read the same points without rounding amounts to millions. No new query or client aggregation.
export function ExplorerPlot({ chart }: { chart: ChartData }) {
  const [table, setTable] = useState(false);
  const { clickable, sel, pickAt } = usePick(chart);
  if (chart.kind === "scatter") return <ChartBody block={chart} />;
  return (
    <>
      {table ? (
        <div className="plot-values">
          <table aria-label={chart.title}>
            <thead>
              <tr>
                <th scope="col">Nhóm</th>
                {chart.series.map((s, i) => (
                  <th key={i} scope="col">
                    {s.name && s.name !== chart.title ? s.name : "Giá trị"}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {chart.labels.map((name, i) => (
                <tr key={i} data-picked={sel === i}>
                  <th scope="row">
                    {clickable && chart.pick?.values[i] !== undefined ? (
                      <button type="button" aria-pressed={sel === i} onClick={() => pickAt(i)}>
                        {name}
                      </button>
                    ) : (
                      name
                    )}
                  </th>
                  {chart.series.map((s, j) => {
                    const value = s.values[i];
                    const unit = s.axis === "right" ? (chart.unit_right ?? chart.unit) : chart.unit;
                    return <td key={j}>{value == null ? "—" : number(value) + (unit === "vnd" ? " đ" : unit === "pct" ? "%" : "")}</td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <LabeledPlot chart={chart} />
      )}
      <div className="plot-tools">
        {sel >= 0 && (
          <button type="button" onClick={() => pickAt(sel)} aria-label={"Bỏ lọc " + chart.labels[sel]}>
            <X size={13} />
            {chart.labels[sel]}
          </button>
        )}
        <button type="button" onClick={() => setTable(!table)}>
          {table ? (
            <>
              <ChartColumn size={14} />
              Biểu đồ
            </>
          ) : (
            <>
              <Table2 size={14} />
              Xem số liệu
            </>
          )}
        </button>
      </div>
    </>
  );
}
