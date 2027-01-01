import { cell, compactMoney, text, toNumber } from "@/lib/format";
import { allowsEmpty } from "@/lib/remembered-filters";
import type { FieldSpec, Json, Option } from "@/lib/types";

/**
 * Bày bộ lọc của màn, MỘT cách cho mọi màn (anh Anh chốt 30/12/2026): từ ba điều kiện lọc trở lên thì ngoài chỉ còn ô tìm và nút "Bộ lọc" (mở nguyên bộ
 * form); điều kiện đang dùng — kể cả giá trị server đặt sẵn (vd tháng này) — hiện thành nhãn cạnh nút, để không ai đọc nhầm số của một phần thành số của
 * tất cả. Chỉ quyết CÁCH BÀY — giá trị lọc vẫn gửi nguyên cho server.
 */

/** Tới ngần này điều kiện (không kể ô tìm) thì bày hết ra ngoài, không cần nút. */
export const INLINE_MAX = 2;

export const isSearch = (f: FieldSpec) => f.kind === "text" && (f.key === "q" || f.label.startsWith("Tìm"));

/** Thứ tự ở mọi màn: ô tìm, rồi điều kiện lọc. `phone`: màn hẹp chỉ đủ một hàng ⇒ có ô tìm thì mọi điều kiện khác vào nút "Bộ lọc"; không có ô tìm thì một điều kiện đứng ngoài. */
export function splitFilters(fields: FieldSpec[], phone = false): { inline: FieldSpec[]; more: FieldSpec[] } {
  const max = !phone ? INLINE_MAX : fields.some(isSearch) ? 0 : 1;
  const out = fields.filter((f) => !isSearch(f)).length > max ? isSearch : (f: FieldSpec) => !f.group;
  const inline = fields.filter(out);
  return { inline: [...inline.filter(isSearch), ...inline.filter((f) => !isSearch(f))], more: fields.filter((f) => !out(f)) };
}

/** Điều kiện hiện thành nhãn: đang có giá trị, hoặc bị bỏ khỏi giá trị đặt sẵn ("Tất cả"). */
export const isShown = (f: FieldSpec, v: Json | undefined): boolean => !empty(v) || isActive(f, v);

const same = (a: Json | undefined, b: Json | undefined) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

const empty = (v: Json | undefined) => v === undefined || v === null || v === "" || v === false;

/** Ô đang thật sự lọc: khác mặc định server khai. Trống mà mặc định có giá trị (vd chọn "Tất cả" khi mặc định "Hiệu lực") cũng là đang lọc. */
export function isActive(f: FieldSpec, v: Json | undefined): boolean {
  if (empty(v)) return !empty(f.default);
  return !same(v, f.default);
}

/** Giá trị "bỏ lọc" của một ô: về mặc định server khai, không có thì bỏ trống (undefined = không gửi). */
export const cleared = (f: FieldSpec): Json | undefined => (f.default === undefined || f.default === null ? undefined : f.default);

/** Chữ trên chip: "Nhãn: giá trị" — lựa chọn ⇒ nhãn lựa chọn; tiền ⇒ gọn (4,5 tỷ); có / không ⇒ chỉ nhãn. */
export function chipText(f: FieldSpec, v: Json | undefined, options?: Option[]): string {
  if (f.kind === "bool") return f.label;
  const opt = (options ?? f.options)?.find((o) => o.value === text(v));
  if (opt) return `${f.label}: ${opt.label}`;
  if (v === "" || v === undefined || v === null) return `${f.label}: Tất cả`;
  const n = f.kind === "money" ? toNumber(v) : null;
  return `${f.label}: ${n !== null ? compactMoney(n) : cell(v, f.kind === "date" ? "date" : "text")}`;
}

/** Phụ đề đầu thẻ không nhắc lại điều kiện đã thành nhãn cạnh nút Bộ lọc ("Sổ giao dịch · 12 tháng qua" ⇒ "Sổ giao dịch"). */
export function unsaid(sub: string | null, fields: FieldSpec[], values: Record<string, Json | undefined>): string | null {
  const said = new Set(fields.map((f) => f.options?.find((o) => o.value === text(values[f.key]))?.label));
  return sub?.split(" · ").filter((x) => !said.has(x)).join(" · ") || null;
}

const FLAT_FIXED = 12;
const FLAT_DATA = 4;

/** Lựa chọn của một điều kiện, ô trống (không lọc) đứng đầu, giữ chữ server khai (vd "Theo phạm vi"); "—" thì không nói được gì ⇒ "Tất cả". */
export function choices(f: FieldSpec, options: Option[]): Option[] {
  const none = options.find((o) => o.value === "")?.label;
  const rest = options.filter((o) => o.value !== "");
  return allowsEmpty(f) ? [{ value: "", label: none && none !== "—" ? none : "Tất cả" }, ...rest] : rest;
}

/** Giá trị gửi lên khi chọn: ô số thì gửi số; chọn ô trống thì bỏ hẳn điều kiện, trừ khi server có mặc định cần ghi đè bằng "". */
export function picked(f: FieldSpec, v: string): Json | undefined {
  if (v === "") return empty(f.default) ? undefined : "";
  return f.kind === "number" ? Number(v) : v;
}

/** Bày phẳng thành nút hay để ô chọn có tìm: danh sách cố định (kỳ, trạng thái) là nút; dữ liệu của công ty (dự án, nhân viên) còn dài ra nên chỉ là
 * nút khi thật ít. */
export const isFlat = (f: FieldSpec, options?: Option[]): options is Option[] =>
  !!options && options.filter((o) => o.value !== "").length <= (f.options_query ? FLAT_DATA : FLAT_FIXED);

/** Ô kỳ có lựa chọn "Khoảng ngày" (`custom`): hai ô ngày là phần nối dài của nó. */
const rangeField = (fields: FieldSpec[]) => fields.find((f) => f.options?.some((o) => o.value === "custom"));

/** Ô ngày chỉ bày khi kỳ là "Khoảng ngày" (hoặc đang có giá trị) — bày sẵn thì người ta điền một ngày mà số không đổi. */
export function offered(fields: FieldSpec[], values: Record<string, Json | undefined>): FieldSpec[] {
  const range = rangeField(fields);
  if (!range || text(values[range.key]) === "custom") return fields;
  return fields.filter((f) => f.kind !== "date" || !empty(values[f.key]));
}

/** Đổi sang kỳ có sẵn ⇒ bỏ hai ngày đang điền, không thì server vẫn tính theo khoảng ngày cũ. */
export function withRange(fields: FieldSpec[], next: Record<string, Json | undefined>): Record<string, Json | undefined> {
  const range = rangeField(fields);
  if (!range || !(range.key in next) || next[range.key] === "custom") return next;
  return { ...Object.fromEntries(fields.filter((f) => f.kind === "date").map((f) => [f.key, undefined])), ...next };
}
