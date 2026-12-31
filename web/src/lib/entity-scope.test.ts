import { describe, expect, it } from "vitest";
import { ENTITY_QUERY, entitiesOf, entityNames, withEntity } from "./entity-scope";
import { factsOf } from "./facts";
import type { FieldSpec, FormSpec } from "./types";

const field = (x: Partial<FieldSpec>): FieldSpec => ({ key: "entity_code", label: "Pháp nhân", kind: "text", required: false, help: "", hidden: false, options_query: ENTITY_QUERY, ...x });
const form = (...fields: FieldSpec[]): FormSpec => ({ command: "acct.x", title: "Ghi", description: "", importable: false, fields });

describe("pháp nhân đang xem", () => {
  it("đọc mã, tên, pháp nhân mặc định từ danh sách chọn", () => {
    expect(entitiesOf([{ value: "", label: "Tất cả" }, { value: "A", label: "A — Công ty A (mặc định)" }, { value: "B", label: "B — Công ty B" }]))
      .toEqual([{ code: "A", name: "Công ty A", main: true }, { code: "B", name: "Công ty B", main: false }]);
  });
  it("tên pháp lý dài thì gọi bằng mã, tên đầy đủ xuống dòng phụ", () => {
    expect(entityNames({ code: "MAU_MN", name: "Công ty Cổ phần Kinh doanh Mẫu Miền Nam", main: false })).toEqual({ title: "MAU MN", sub: "Công ty Cổ phần Kinh doanh Mẫu Miền Nam" });
    expect(entityNames({ code: "A", name: "Công ty A", main: true })).toEqual({ title: "Công ty A", sub: "A · Mặc định" });
  });
  it("công ty nhiều pháp nhân: ô bỏ trống là vào mặc định thì phải chọn, đang xem một pháp nhân thì điền sẵn", () => {
    const f = form(field({ placeholder: "Pháp nhân mặc định", group: "Thêm chi tiết" }));
    const all = withEntity(f, "", true);
    expect(all.spec.fields[0]).toMatchObject({ required: true, group: undefined });
    expect(all.values).toEqual({});
    expect(withEntity(f, "B", true).values).toEqual({ entity_code: "B" });
  });
  it("một pháp nhân, hoặc ô tự suy theo chỗ khác: giữ nguyên form", () => {
    const f = form(field({ placeholder: "Pháp nhân mặc định" }));
    expect(withEntity(f, "", false).spec).toBe(f);
    const byBank = form(field({ placeholder: "Theo tài khoản ngân hàng / mặc định" }));
    expect(withEntity(byBank, "B", true).spec).toBe(byBank);
  });
});

describe("mục nhãn · giá trị", () => {
  it("chỉ nhận khi mọi dòng đều là nhãn: giá trị", () => {
    expect(factsOf("- **Mã:** BC\n- **Giá:** 3 tỷ – 5 tỷ")).toEqual([["Mã", "BC"], ["Giá", "3 tỷ – 5 tỷ"]]);
    expect(factsOf("- **Mã:** BC\nMột câu")).toBeNull();
    expect(factsOf("")).toBeNull();
  });
});
