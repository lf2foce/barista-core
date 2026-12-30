import type { Block, CardPage, TablePage } from "./types";
import { toNumber } from "./format";

type Chart = Extract<Block, { type: "chart" }>;

// Recognize complete compositions only. Unknown or rearranged blocks keep their authored layout.
export function reportLayout(page: CardPage) {
  const blocks = page.blocks;
  const [first, second] = blocks;
  if (!page.dash || !first || first.type !== "kpis") return;
  const amount = first.items.filter((k) => k.format === "money");
  if (
    first.source?.kind === "query" &&
    amount.length === 1 &&
    first.items.length > 1 &&
    !first.items.some((k) => k.drill) &&
    second?.type === "table" &&
    second.source?.label === first.source.label &&
    page.open[0]?.title?.includes(second.page.title) &&
    page.open.length === 1 &&
    blocks.slice(2).every((b) => b.type === "kpis" || b.type === "table")
  ) {
    return {
      kind: "work" as const,
      total: amount[0],
      status: first.items.filter((k) => k !== amount[0]),
      list: second,
      rest: blocks.slice(2),
    };
  }
  const metrics = blocks.slice(0, -3);
  const [a, b, detail] = blocks.slice(-3);
  if (
    !metrics.length ||
    !metrics.every((m) => m.type === "kpis") ||
    a?.type !== "chart" ||
    b?.type !== "chart" ||
    detail?.type !== "table"
  )
    return;
  const items = metrics.flatMap((m) => m.items);
  if (a.kind === "donut" && ["combo", "line", "area"].includes(b.kind))
    return { kind: "brief" as const, items, trend: b, split: a, detail };
  if (a.kind === "bar" && a.pick && b.kind === "donut") return { kind: "explore" as const, items, breakdown: a, split: b, detail };
}

// Match dimension keys, never row positions or translated labels. A partial table must not change chart totals.
export function comparisonSeries(chart: Chart, page: TablePage) {
  const pick = chart.pick;
  const [dim, ...measures] = page.columns;
  if (
    !pick ||
    dim?.key !== pick.param ||
    !chart.labels.length ||
    page.rows.length !== chart.labels.length ||
    pick.values.length !== page.rows.length
  )
    return [];
  const byKey = new Map(page.rows.map((r) => [r.values[dim.key], r.values]));
  if (byKey.size !== page.rows.length || new Set(pick.values).size !== byKey.size || !pick.values.every((k) => byKey.has(k)))
    return [];
  return measures
    .filter((m) => ["money", "number", "percent"].includes(m.format))
    .map((m) => ({
      key: m.key,
      name: m.label,
      unit: m.format === "money" ? "vnd" : m.format === "percent" ? "pct" : "count",
      values: pick.values.map((k) => toNumber(byKey.get(k)?.[m.key])),
    }));
}
