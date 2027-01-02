import { describe, expect, it } from "vitest";
import { byDays, byPeriod, chipText, choices, cleared, isActive, isFlat, isShown, isTime, picked, splitFilters, timeChoices, timeFields, timeText, unsaid } from "@/lib/filter-layout";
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

  const days = [f("tu", { kind: "date", span: "from", placeholder: "Đầu năm" }), f("den", { kind: "date", span: "to", placeholder: "Hôm nay" })];
  const ky = f("ky", { default: "month", options: [{ value: "month", label: "Tháng này" }, { value: "custom", label: "Khoảng ngày" }] });

  it("kỳ và hai ô ngày là một nút; chọn kỳ có sẵn thì bỏ ngày", () => {
    const t = timeFields([ky, ...days, f("da")])!;
    expect([ky, ...days, f("da")].filter((x) => !isTime(t, x)).map((x) => x.key)).toEqual(["da"]);
    expect(timeText(t, {})).toBe("Tháng này");
    expect(timeText(t, { ky: "custom", tu: "2026-11-01", den: "2026-12-15" })).toBe("01/11/2026 – 15/12/2026");
    expect(timeText(t, { ky: "custom", tu: "2026-11-01" })).toBe("01/11/2026 – Hôm nay");
    expect(byPeriod(t, "month")).toEqual({ ky: "month", tu: undefined, den: undefined });
    expect(byDays(t, "2026-11-01")).toEqual({ ky: "custom", tu: "2026-11-01", den: undefined });
    expect(timeChoices(t, {}).map((c) => [c.label, c.on])).toEqual([["Tháng này", true]]);
    expect(timeFields([f("ngay", { kind: "date" })])).toBeNull();
  });

  it("màn chỉ có hai ô ngày: có sẵn vài khoảng hay dùng", () => {
    const t = timeFields(days)!, c = timeChoices(t, { tu: "2026-12-01", den: "2026-12-31" }, new Date(2027, 0, 2));
    expect(c.map((x) => x.label)).toEqual(["Đầu năm – Hôm nay", "Tháng này", "Tháng trước", "Quý này", "Năm nay"]);
    expect(c.filter((x) => x.on).map((x) => x.label)).toEqual(["Tháng trước"]);
    expect(c[3].next).toEqual({ tu: "2027-01-01", den: "2027-03-31" });
  });

  it("nút thời gian chiếm một chỗ: còn một điều kiện thì đứng cạnh, từ hai thì vào nút", () => {
    expect(keys(splitFilters([f("a")], false, true).inline)).toEqual(["a"]);
    expect(keys(splitFilters([f("a"), f("b")], false, true).more)).toEqual(["a", "b"]);
  });

  it("giá trị gửi lên: ô số gửi số, ô trống bỏ điều kiện, có mặc định thì gửi rỗng để ghi đè", () => {
    expect(picked(f("pn", { kind: "number" }), "2")).toBe(2);
    expect(picked(f("pn", { kind: "number" }), "0")).toBe(0);
    expect(picked(f("pn", { kind: "number" }), "")).toBeUndefined();
    expect(picked(f("st", { default: "available" }), "")).toBe("");
    expect(picked(f("da"), "HSR")).toBe("HSR");
  });
});
