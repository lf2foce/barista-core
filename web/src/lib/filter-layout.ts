import { iso, today } from "@/lib/dates";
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

/** Thứ tự ở mọi màn: ô tìm, rồi điều kiện lọc. `phone`: màn hẹp chỉ đủ một hàng ⇒ có ô tìm thì mọi điều kiện khác vào nút "Bộ lọc"; không có ô tìm thì một điều kiện đứng ngoài. `time`: nút thời gian đã chiếm một chỗ. */
export function splitFilters(fields: FieldSpec[], phone = false, time = false): { inline: FieldSpec[]; more: FieldSpec[] } {
  const max = Math.max(0, (!phone ? INLINE_MAX : fields.some(isSearch) ? 0 : 1) - (time ? 1 : 0));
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

/** Khoảng thời gian của màn: ô Kỳ nếu có, và hai ô ngày (`span`). Vẽ thành MỘT nút, luôn đứng ngoài. */
export type TimeFields = { pick?: FieldSpec; from: FieldSpec; to: FieldSpec };

type Values = Record<string, Json | undefined>;

export function timeFields(fields: FieldSpec[]): TimeFields | null {
  const from = fields.find((f) => f.span === "from"), to = fields.find((f) => f.span === "to");
  return from && to ? { pick: fields.find((f) => f.options?.some((o) => o.value === "custom")), from, to } : null;
}

export const isTime = (t: TimeFields | null, f: FieldSpec) => !!t && [t.pick?.key, t.from.key, t.to.key].includes(f.key);

const period = (t: TimeFields, v: Values) => (t.pick ? text(v[t.pick.key] ?? t.pick.default ?? "") : "");

/** Đang xem theo khoảng ngày riêng. */
export const isCustom = (t: TimeFields, v: Values) => (t.pick ? period(t, v) === "custom" : !empty(v[t.from.key]) || !empty(v[t.to.key]));

/** Chữ trên nút: "Tháng trước", hoặc "01/11/2026 – 15/12/2026"; đầu nào trống thì nói máy chủ hiểu là gì ("Đầu năm"). */
export function timeText(t: TimeFields, v: Values): string {
  if (t.pick && !isCustom(t, v)) return t.pick.options?.find((o) => o.value === period(t, v))?.label ?? "Tất cả";
  return [t.from, t.to].map((f) => (empty(v[f.key]) ? f.placeholder || "…" : cell(v[f.key], "date"))).join(" – ");
}

/** Chọn kỳ có sẵn ⇒ bỏ hai ngày; chọn ngày ⇒ kỳ là "custom". */
export const byPeriod = (t: TimeFields, value: string): Values => ({ ...(t.pick && { [t.pick.key]: value }), [t.from.key]: undefined, [t.to.key]: undefined });
export const byDays = (t: TimeFields, from?: string, to?: string): Values => ({ ...(t.pick && { [t.pick.key]: "custom" }), [t.from.key]: from, [t.to.key]: to });

export type TimeChoice = { label: string; on: boolean; next: Values };

/** Các dòng chọn nhanh: kỳ server khai; màn chỉ có hai ô ngày thì vài khoảng hay dùng. */
export function timeChoices(t: TimeFields, v: Values, now = new Date()): TimeChoice[] {
  if (t.pick) return (t.pick.options ?? []).filter((o) => o.value !== "custom").map((o) => ({ label: o.label, on: period(t, v) === o.value, next: byPeriod(t, o.value) }));
  const y = now.getFullYear(), m = now.getMonth(), q = m - (m % 3);
  const months = (label: string, a: number, n: number): TimeChoice => {
    const from = iso(today(new Date(y, a, 1))), to = iso(today(new Date(y, a + n, 0)));
    return { label, on: v[t.from.key] === from && v[t.to.key] === to, next: byDays(t, from, to) };
  };
  const usual = [t.from.placeholder, t.to.placeholder].filter(Boolean).join(" – ") || "Tất cả";
  return [{ label: usual, on: !isCustom(t, v), next: byDays(t) }, months("Tháng này", m, 1), months("Tháng trước", m - 1, 1), months("Quý này", q, 3), months("Năm nay", 0, 12)];
}
