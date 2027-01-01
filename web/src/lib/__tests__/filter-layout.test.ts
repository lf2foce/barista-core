import { describe, expect, it } from "vitest";
import { chipText, choices, cleared, isActive, isFlat, isShown, offered, picked, splitFilters, unsaid, withRange } from "@/lib/filter-layout";
import type { FieldSpec } from "@/lib/types";

const f = (key: string, extra: Partial<FieldSpec> = {}) => ({ key, label: key, kind: "text", required: false, help: "", hidden: false, ...extra }) as FieldSpec;
const keys = (fs: FieldSpec[]) => fs.map((x) => x.key);

describe("bày bộ lọc: từ ba điều kiện trở lên thì gom vào một nút (30/12)", () => {
  it("hai điều kiện ⇒ bày hết, ô tìm không tính", () => {
    const r = splitFilters([f("q"), f("a"), f("b")]);
    expect(keys(r.inline)).toEqual(["q", "a", "b"]);
    expect(r.more).toEqual([]);
  });

  it("ba điều kiện ⇒ ngoài chỉ còn ô tìm, nút giữ đủ và đúng thứ tự", () => {
    const r = splitFilters([f("a"), f("name", { label: "Tìm (tên / SĐT)" }), f("b"), f("c", { group: "G" })]);
    expect(keys(r.inline)).toEqual(["name"]);
    expect(keys(r.more)).toEqual(["a", "b", "c"]);
  });

  it("ít điều kiện mà có nhóm gấp ⇒ nhóm gấp vào nút", () => {
    const r = splitFilters([f("stage"), f("q"), f("team", { group: "Theo đội" })]);
    expect(keys(r.inline)).toEqual(["q", "stage"]);   // ô tìm luôn đứng đầu, server khai thứ tự nào cũng vậy
    expect(keys(r.more)).toEqual(["team"]);
  });

  it("phụ đề không nhắc lại điều kiện đã thành nhãn", () => {
    const kỳ = [f("period", { default: "12m", options: [{ value: "12m", label: "12 tháng qua" }, { value: "all", label: "Toàn bộ lịch sử" }] as FieldSpec["options"] })];
    expect(unsaid("Sổ giao dịch · 12 tháng qua", kỳ, { period: "12m" })).toBe("Sổ giao dịch");
    expect(unsaid("12 tháng qua", kỳ, { period: "12m" })).toBeNull();
    expect(unsaid(null, kỳ, {})).toBeNull();
  });

  it("nhãn hiện cả giá trị đặt sẵn lẫn giá trị sẵn đã bỏ; ô trống thì không", () => {
    expect(isShown(f("s", { default: "active" }), "active")).toBe(true);
    expect(isShown(f("s", { default: "active" }), "")).toBe(true);
    expect(isShown(f("p"), "")).toBe(false);
    expect(isShown(f("p"), "VOP2")).toBe(true);
  });

  it("đang lọc = khác mặc định; chọn 'Tất cả' khi mặc định có giá trị cũng tính", () => {
    expect(isActive(f("s", { default: "active" }), "active")).toBe(false);
    expect(isActive(f("s", { default: "active" }), "")).toBe(true);
    expect(isActive(f("p"), "")).toBe(false);
    expect(isActive(f("p"), undefined)).toBe(false);
    expect(isActive(f("p"), "VOP2")).toBe(true);
    expect(isActive(f("b", { kind: "bool" }), false)).toBe(false);
    expect(cleared(f("s", { default: "active" }))).toBe("active");
    expect(cleared(f("p"))).toBeUndefined();
  });

  it("chữ chip: nhãn lựa chọn, tiền gọn, bool chỉ nhãn", () => {
    expect(chipText(f("st", { label: "Trạng thái", options: [{ value: "sold", label: "Đã bán" }] }), "sold")).toBe("Trạng thái: Đã bán");
    expect(chipText(f("p", { label: "Giá tối đa", kind: "money" }), 4500000000)).toBe("Giá tối đa: 4,5 tỷ");
    expect(chipText(f("c", { label: "Hiện lịch đã huỷ", kind: "bool" }), true)).toBe("Hiện lịch đã huỷ");
    expect(chipText(f("s", { label: "Trạng thái", options: [{ value: "active", label: "Hiệu lực" }] }), "")).toBe("Trạng thái: Tất cả");
  });

  it("lựa chọn: ô trống đứng đầu, giữ chữ server khai; có mặc định thì không có ô trống", () => {
    const o = [{ value: "a", label: "A" }];
    expect(choices(f("p"), [{ value: "", label: "—" }, ...o]).map((x) => x.label)).toEqual(["Tất cả", "A"]);
    expect(choices(f("ky"), [{ value: "", label: "Theo phạm vi" }, ...o])[0].label).toBe("Theo phạm vi");
    expect(choices(f("ky", { default: "a" }), o).map((x) => x.value)).toEqual(["a"]);
  });

  it("danh sách cố định là nút; dữ liệu công ty quá bốn mục thì là ô chọn có tìm", () => {
    const o = (n: number) => Array.from({ length: n }, (_, i) => ({ value: `v${i}`, label: `V${i}` }));
    const data = f("da", { options_query: "x.options" });
    expect(isFlat(f("huong"), [{ value: "", label: "Tất cả" }, ...o(12)])).toBe(true);
    expect(isFlat(f("dai"), o(13))).toBe(false);
    expect(isFlat(data, o(4))).toBe(true);
    expect(isFlat(data, o(5))).toBe(false);
    expect(isFlat(f("so"))).toBe(false);
  });

  it("ô ngày đi theo 'Khoảng ngày': chỉ bày khi chọn, đổi kỳ khác thì bỏ ngày", () => {
    const fs = [f("ky", { default: "month", options: [{ value: "month", label: "Tháng này" }, { value: "custom", label: "Khoảng ngày" }] }), f("tu", { kind: "date" }), f("den", { kind: "date" }), f("da")];
    expect(keys(offered(fs, { ky: "month" }))).toEqual(["ky", "da"]);
    expect(keys(offered(fs, { ky: "custom" }))).toEqual(["ky", "tu", "den", "da"]);
    expect(keys(offered(fs, { ky: "month", tu: "2026-01-01" }))).toEqual(["ky", "tu", "da"]);
    expect(withRange(fs, { ky: "month" })).toEqual({ ky: "month", tu: undefined, den: undefined });
    expect(withRange(fs, { ky: "custom" })).toEqual({ ky: "custom" });
    expect(withRange(fs, { da: "x" })).toEqual({ da: "x" });
    expect(keys(offered([f("tu", { kind: "date" })], {}))).toEqual(["tu"]);
  });

  it("giá trị gửi lên: ô số gửi số, ô trống bỏ điều kiện, có mặc định thì gửi rỗng để ghi đè", () => {
    expect(picked(f("pn", { kind: "number" }), "2")).toBe(2);
    expect(picked(f("pn", { kind: "number" }), "0")).toBe(0);
    expect(picked(f("pn", { kind: "number" }), "")).toBeUndefined();
    expect(picked(f("st", { default: "available" }), "")).toBe("");
    expect(picked(f("da"), "HSR")).toBe("HSR");
  });
});
