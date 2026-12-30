import { describe, expect, it } from "vitest";
import { decodePage, decodeTable, decodeBlock } from "../decode";
import { comparisonSeries, reportLayout } from "../report-layout";

const metrics = { type: "kpis", items: [{ label: "A", value: 7, format: "number" }] };
const chart = {
  type: "chart",
  kind: "bar",
  labels: ["Một", "Hai"],
  series: [{ name: "A", values: [3, 4] }],
  pick: { param: "group", values: ["a", "b"] },
};
const ring = { ...chart, kind: "donut" };
const table = {
  type: "table",
  page: {
    columns: [
      { key: "group", label: "Nhóm" },
      { key: "rate", label: "Tỷ lệ", format: "percent" },
    ],
    rows: [
      { group: "b", rate: null },
      { group: "a", rate: 0 },
    ],
  },
};
function layout(blocks: unknown[], open: unknown[] = []) {
  const page = decodePage({ kind: "card", dash: { headline: [] }, blocks, open });
  if (page.kind !== "card") throw Error();
  return reportLayout(page)?.kind;
}
describe("dashboard presentation", () => {
  it("keeps an authored layout with extra blocks or no pick", () => {
    expect(layout([metrics, chart, ring, table])).toBe("explore");
    expect(layout([metrics, ring, { ...chart, kind: "combo" }, table])).toBe("brief");
    expect(layout([metrics, chart, ring, table, table])).toBeUndefined();
    expect(layout([metrics, { ...chart, pick: undefined }, ring, table])).toBeUndefined();
  });
  it("only promotes a single amount with its matching queue", () => {
    const source = { kind: "query", label: "Queue" };
    const m = { ...metrics, source, items: [...metrics.items, { format: "money", label: "Balance", value: 0 }] };
    const t = { ...table, source, page: { ...table.page, title: "Checks" } };
    const ref = { title: "Open Checks", query: "demo.list", input: {} };
    expect(layout([m, t], [ref])).toBe("work");
    expect(layout([m, t])).toBeUndefined();
    expect(layout([m, t], [{ ...ref, title: "Other" }])).toBeUndefined();
    expect(layout([{ ...m, items: [...m.items, m.items[1]] }, t], [ref])).toBeUndefined();
  });
  it("maps by category, keeps zero and null, rejects unmatched or repeated keys", () => {
    const c = decodeBlock(chart);
    if (c.type !== "chart") throw Error();
    const t = decodeTable(table.page);
    expect(comparisonSeries(c, t)[0]).toMatchObject({ values: [0, null], unit: "pct" });
    expect(comparisonSeries(c, { ...t, rows: t.rows.slice(1) })).toEqual([]);
    expect(comparisonSeries(c, { ...t, rows: [t.rows[0], t.rows[0]] })).toEqual([]);
    expect(comparisonSeries({ ...c, pick: { param: "other", values: ["a", "b"] } }, t)).toEqual([]);
  });
});

describe("app appearance", () => {
  function appearance(raw?: unknown) {
    const page = decodePage({ kind: "card", dash: { headline: [], appearance: raw }, blocks: [metrics] });
    if (page.kind !== "card") throw Error();
    return page.dash?.appearance;
  }
  it("keeps legacy dashboards untouched and accepts a design with arbitrary blocks", () => {
    expect(appearance()).toBeUndefined();
    const design = { accent: "#173242", secondary: "#eb9988", typography: "serif", banner: "orbit", layout: "compact" };
    expect(appearance(design)).toEqual(design);
  });
  it("only accepts internal artwork and literal RGB colours", () => {
    expect(appearance({ accent: "url(image)", secondary: "#123;display:none", banner: "https://example.org", typography: "url(font)" }))
      .toEqual({ accent: "#2756bc", secondary: "#db7846", typography: "sans", banner: "none", layout: "tiles" });
  });
});
