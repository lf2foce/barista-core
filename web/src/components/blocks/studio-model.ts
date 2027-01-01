export type Source = {
  dataset: string;
  title: string;
  measures: Record<string, { label: string; ratio?: string }>;
  dims: Record<string, { label: string; month?: boolean; values?: Record<string, string> }>;
  dates: Record<string, string>;
};
export type Catalog = { datasets: Source[]; periods: Record<string, string> };
export type Analysis = {
  dataset: string;
  measure: string;
  by: string;
  period: string;
  filter?: { dim: string; value: string };
  chart: "bar" | "line" | "hbar";
};

export function startAnalysis(ds: Source): Analysis {
  const first = (fields: Record<string, unknown>, preferred: string) =>
    Object.hasOwn(fields, preferred) ? preferred : Object.keys(fields)[0];
  return {
    dataset: ds.dataset,
    measure: first(ds.measures, "count"),
    by: first(ds.dims, "source"),
    period: "all",
    chart: "bar",
  };
}

// Only the current catalog supplies keys. The server checks access again on preview and save.
export function analysisInput(ds: Source, choice: Analysis, periods: Catalog["periods"]) {
  const { dataset, measure, by, period, chart } = choice;
  if (dataset !== ds.dataset || !ds.measures[measure] || !ds.dims[by] || !periods[period]) return null;
  const label = ds.measures[measure].label;
  const filter = choice.filter;
  const value = filter && ds.dims[filter.dim]?.values?.[filter.value];
  if (filter && !value) return null;
  // apps.answer uses a 40-character page title. The chart retains the entire scope on save.
  const heading = ds.title + " theo " + ds.dims[by].label.toLocaleLowerCase("vi");
  const title = [...heading].length <= 40 ? heading : [...heading].slice(0, 39).join("") + "…";
  const detail =
    label +
    " theo " +
    ds.dims[by].label.toLocaleLowerCase("vi") +
    " · " +
    periods[period] +
    (filter ? " · " + ds.dims[filter.dim].label + " = " + value : "");
  const common = { dataset, measures: [measure], period, where: filter ? { [filter.dim]: filter.value } : {} };
  return {
    title,
    blocks: [
      { ...common, kind: "kpi", title: label },
      { ...common, kind: "chart", by: [by], chart, title: detail },
      { ...common, kind: "table", by: [by], title: "Chi tiết theo nhóm" },
    ],
  };
}

export function fold(value: string) {
  return value
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replaceAll("đ", "d")
    .trim();
}

// One displayed cell per spreadsheet cell. Protect free-text labels from formula interpretation.
export function reportTSV(rows: string[][]) {
  return rows
    .map((row) =>
      row
        .map((raw, i) => {
          const s = raw.replace(/[\r\n\t]/g, " ");
          if (i === 1 && /^-\d[\d.,]*%?$/.test(s)) return s;
          return /^\s*[=+@-]/.test(s) ? "'" + s : s;
        })
        .join("\t"),
    )
    .join("\n");
}
