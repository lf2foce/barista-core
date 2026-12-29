import { describe, expect, it } from "vitest";
import { xAxisFit } from "@/components/blocks/chart-body";

describe("xAxisFit", () => {
  it("dãy tháng nằm ngang, chỉ ghi năm ở tháng đầu và tháng Một", () => {
    const labels = ["11/2026", "12/2026", "01/2027", "02/2027"];
    const fit = xAxisFit(labels);
    expect(fit.angle).toBeUndefined();
    expect(labels.map((l) => fit.tickFormatter!(l))).toEqual(["T11/26", "T12", "T1/27", "T2"]);
  });
  it("nhãn chữ dài vẫn nghiêng", () => {
    expect(xAxisFit(["Nguyễn Văn Bình An", "Trần Thị Mai"]).angle).toBe(-40);
  });
});
