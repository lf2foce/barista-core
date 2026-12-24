import { describe, expect, it } from "vitest";
import { decodePage } from "@/lib/decode";
import { leadMoney } from "@/lib/format";
import { fillSpans } from "@/lib/layout";
import { clearedFilters, filterKey } from "@/lib/remembered-filters";
import type { CardPage, FieldSpec } from "@/lib/types";

const f = (key: string, dflt?: string) => ({ key, label: key, kind: "select", ...(dflt === undefined ? {} : { default: dflt }) }) as unknown as FieldSpec;

describe("dashboard tự dựng (rà 24/12/2026)", () => {
  it("Xoá lọc giữ mã app và tab đang xem — thiếu mã app thì máy chủ từ chối, số cũ ở lại dưới bộ lọc mới", () => {
    const spec = { input: { app_id: "a1" }, filters: [f("ky", "this_year"), f("kenh")] };
    expect(clearedFilters(spec, { app_id: "a1", ky: "last_year", kenh: "facebook", page: "tien" }, "page")).toEqual({ app_id: "a1", ky: "this_year", page: "tien" });
    expect(clearedFilters({ filters: [f("ky", "this_month")] }, { ky: "all" })).toEqual({ ky: "this_month" });
  });

  it("mỗi app nhớ bộ lọc riêng, màn thường giữ khoá cũ", () => {
    expect(filterKey("t", "u", "apps.open", "a1")).not.toBe(filterKey("t", "u", "apps.open", "a2"));
    expect(filterKey("t", "u", "crm.deals")).toBe("barista-filters:t:u:crm.deals");
  });

  it("điện thoại: số tiền in to là cột server khai chính, không có thì cột tiền đầu", () => {
    const opening = { c: { key: "opening", main: false } }, closing = { c: { key: "closing", main: true } };
    expect(leadMoney([opening, closing])).toBe(closing);
    expect(leadMoney([opening])).toBe(opening);
    expect(leadMoney([])).toBeUndefined();
  });

  it("hàng thiếu cột được giãn kín 12, giữ tỉ lệ; hàng đủ thì để nguyên", () => {
    expect(fillSpans([4, 4])).toEqual([6, 6]);
    expect(fillSpans([3, 3, 3])).toEqual([4, 4, 4]);
    expect(fillSpans([8, 4])).toEqual([8, 4]);
    expect(fillSpans([4, 5])).toEqual([5, 7]);
    for (const ws of [[2, 3], [5], [2, 2, 3], [1, 4]]) expect(fillSpans(ws).reduce((a, b) => a + b, 0)).toBe(12);
  });

  it("đọc câu kết luận và nút chia sẻ; trang thường không có thì không thành dashboard", () => {
    const base = { kind: "card", title: "T", blocks: [] };
    expect((decodePage(base) as CardPage).dash).toBeUndefined();
    const p = decodePage({ ...base, dash: { headline: [{ tone: "bad", text: "Cuối kỳ âm" }, { tone: "" }], share: { command: "mgmt.publish", title: "Đưa vào", preset: { publish: true } } } }) as CardPage;
    expect(p.dash?.headline).toEqual([{ tone: "bad", text: "Cuối kỳ âm" }]);
    expect(p.dash?.share?.command).toBe("mgmt.publish");
  });
});
