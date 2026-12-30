"use client";

import { useState, type ReactNode } from "react";
import { ArrowUpRight, ChevronDown, Layers3, ListFilter, Sparkles, TriangleAlert } from "lucide-react";
import type { Block, CardPage } from "@/lib/types";
import { kpi, number, toNumber } from "@/lib/format";
import { comparisonSeries, type reportLayout } from "@/lib/report-layout";
import { useDesk } from "@/components/desk/desk-context";
import { KpiRow } from "./table";
import { EditFrame } from "./edit-block";
import { SourceLine } from "./source-line";

type Composition = NonNullable<ReturnType<typeof reportLayout>>;
type Props = {
  page: CardPage;
  plan: Composition;
  render: (block: Block) => ReactNode;
  onChanged?: () => void;
};

function Summary({ page }: { page: CardPage }) {
  return page.dash?.headline.map((h, i) => (
    <p key={i} className="canvas-line">
      {h.tone === "bad" && <TriangleAlert className="text-bad" aria-label="Cần chú ý" size={19} />}
      {h.text}
    </p>
  ));
}

function Worklist({ page, plan, render, onChanged }: Props & { plan: Extract<Composition, { kind: "work" }> }) {
  const desk = useDesk();
  const ref = page.open[0];
  const value = toNumber(plan.total.value);
  const why = plan.total.why;
  return (
    <>
      <Summary page={page} />
      <EditFrame edit={plan.total.edit} onChanged={onChanged}>
        <section className="work-focus">
          <div>
            <h2>{plan.total.label}</h2>
            <strong>{value === null ? kpi(plan.total) : number(value) + " đ"}</strong>
            {plan.total.hint && <p>{plan.total.hint}</p>}
            <div className="work-actions">
              <button type="button" onClick={() => desk.openPage(ref.query, ref.input, ref.title)}>
                {"Mở " + plan.list.source?.label.replace(/^./, (c) => c.toLocaleLowerCase("vi"))}
                <ArrowUpRight size={17} />
              </button>
              {why && (
                <button type="button" onClick={() => desk.ask(why)}>
                  <Sparkles size={15} />
                  Hỏi trợ lý
                </button>
              )}
            </div>
          </div>
          <div className="work-status">
            {plan.status.map((k, i) => (
              <div key={i} title={k.hint || undefined}>
                <span>{k.label}</span>
                <b data-tone={toNumber(k.value) ? k.tone : undefined}>{kpi(k)}</b>
              </div>
            ))}
          </div>
        </section>
      </EditFrame>
      <SourceLine source={page.blocks[0].source} />
      <div className="work-list">{render(plan.list)}</div>
      <div className="work-totals">
        {plan.rest.map((b, i) =>
          b.type === "table" ? (
            <details key={i} className="work-fold" open={b.source?.warn ? true : undefined}>
              <summary>
                <Layers3 size={17} />
                {b.page.title || b.source?.label || "Chi tiết"}
                <ChevronDown size={16} />
              </summary>
              {render(b)}
            </details>
          ) : (
            b.type === "kpis" && (
              <div key={i}>
                <KpiRow kpis={b.items} dash onChanged={onChanged} />
                <SourceLine source={b.source} />
              </div>
            )
          ),
        )}
      </div>
    </>
  );
}

function ExploreChart({ plan, render }: Pick<Props, "render"> & { plan: Extract<Composition, { kind: "explore" }> }) {
  const [key, select] = useState("");
  const { breakdown, detail } = plan;
  const measures = comparisonSeries(breakdown, detail.page);
  const metric = measures.find((m) => m.key === key);
  const chart = metric
    ? {
        ...breakdown,
        title: metric.name + " theo " + detail.page.columns[0].label.toLocaleLowerCase("vi"),
        series: [{ name: metric.name, values: metric.values }],
        unit: metric.unit,
        why: undefined,
        note: "",
        edit: undefined,
        source: detail.source,
      }
    : breakdown;
  return (
    <section className="explore-main">
      {!!measures.length && (
        <label className="measure-select">
          <ListFilter size={15} />
          So sánh theo
          <span>
            <select aria-label="Chỉ số so sánh" value={metric?.key ?? ""} onChange={(e) => select(e.target.value)}>
              <option value="">Biểu đồ gốc</option>
              {measures.map((m) => (
                <option key={m.key} value={m.key}>
                  {m.name}
                </option>
              ))}
            </select>
            <ChevronDown size={14} />
          </span>
        </label>
      )}
      {render(chart)}
    </section>
  );
}

export function ReportCanvas(props: Props) {
  const { page, plan, render, onChanged } = props;
  const desk = useDesk();
  if (plan.kind === "work") return <Worklist {...props} plan={plan} />;
  const why = plan.kind === "brief" ? plan.trend.why : plan.breakdown.why;
  const warnings = Array.from(
    new Set(
      page.blocks
        .filter((b) => b.type === "kpis")
        .map((b) => b.source?.warn)
        .filter(Boolean),
    ),
  );
  const summary = !!page.dash?.headline.length;
  return (
    <>
      {warnings.map((text) => (
        <p key={text} className="t12 text-warn">
          {text}
        </p>
      ))}
      <div className="canvas-intro">
        <div>
          <span className="canvas-label">
            {plan.kind === "brief" ? "Báo cáo quản trị" : "Phân tích"}　/　{plan.split.source?.label || page.title}
          </span>
          {summary ? <Summary page={page} /> : <p className="canvas-line">{page.title}</p>}
        </div>
        {why && (
          <button type="button" title={why} onClick={() => desk.ask(why)}>
            <Sparkles size={15} />
            Hỏi trợ lý
          </button>
        )}
      </div>
      <div className="canvas-metrics">
        <KpiRow kpis={plan.items} dash onChanged={onChanged} />
      </div>
      <div className="canvas-plots">
        {plan.kind === "explore" ? <ExploreChart plan={plan} render={render} /> : render(plan.trend)}
        {render(plan.split)}
      </div>
      {render(plan.detail)}
    </>
  );
}
