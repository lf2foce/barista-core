import { describe, expect, it } from "vitest";
import { reportTSV, analysisInput, fold, startAnalysis, type Source } from "@/components/blocks/studio-model";

const sales: Source = {
  dataset: "sales",
  title: "Đơn hàng",
  dates: { day: "Ngày bán" },
  measures: { amount: { label: "Giá trị" }, count: { label: "Số đơn" } },
  dims: { region: { label: "Vùng" }, stage: { label: "Trạng thái", values: { done: "Đã bán" } } },
};
const periods = { all: "Toàn bộ", last_month: "Tháng trước" };

describe("App của tôi V2", () => {
  it("uses one measure, period and filter across the three views", () => {
    const request = analysisInput(
      sales,
      { ...startAnalysis(sales), measure: "amount", period: "last_month", filter: { dim: "stage", value: "done" } },
      periods,
    );
    expect(request?.blocks[1].title).toContain("Đã bán");
    expect(analysisInput({ ...sales, title: "Báo cáo ".repeat(9) }, startAnalysis(sales), periods)?.title).toHaveLength(40);
    expect(request?.blocks.map((b) => b.kind)).toEqual(["kpi", "chart", "table"]);
    for (const block of request!.blocks)
      expect(block).toMatchObject({ dataset: "sales", measures: ["amount"], period: "last_month", where: { stage: "done" } });
    expect(request?.blocks[0]).not.toHaveProperty("by");
    expect(request?.blocks[1]).toMatchObject({ by: ["region"] });
  });
  it("discards old selections when switching sources and rejects stale keys", () => {
    const choice = startAnalysis(sales);
    expect(analysisInput(sales, { ...choice, filter: { dim: "stage", value: "retired" } }, periods)).toBeNull();
    expect(analysisInput(sales, { ...choice, dataset: "other" }, periods)).toBeNull();
    const changed = startAnalysis({ ...sales, dataset: "other", dims: { type: { label: "Loại" } }, measures: { price: { label: "Giá" } } });
    expect(changed).toEqual({ dataset: "other", by: "type", measure: "price", period: "all", chart: "bar" });
  });
  it("finds Vietnamese titles without accents", () => expect(fold("  Gội Đầu ")).toBe("goi dau"));
});

it("copies visible values as spreadsheet cells, escaping formulas in labels", () => {
  expect(
    reportTSV([
      ["Nguồn", "Giá trị"],
      [" =SUM(A2)", "-1.230,5"],
      ["Mới\tđến\nhôm nay", "0"],
    ]),
  ).toBe("Nguồn\tGiá trị\n' =SUM(A2)\t-1.230,5\nMới đến hôm nay\t0");
});
