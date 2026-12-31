import type { FieldSpec, FormSpec, Input, Option } from "@/lib/types";

/** Pháp nhân đang xem: MỘT lựa chọn dùng chung cho mọi màn tiền. Chỉ là tiện ích lọc của người xem (nhớ ở trình duyệt), không phải phân quyền. */
export const ENTITY_QUERY = "admin.entity_options";
/** Ô ghi để trống là vào pháp nhân mặc định — chỗ dễ ghi nhầm công ty nhất. */
const TO_DEFAULT = "Pháp nhân mặc định";

export type Entity = { code: string; name: string; main: boolean };

/** "MG — Công ty Mẫu (mặc định)" ⇒ mã, tên, có phải mặc định. */
export function entitiesOf(options: Option[]): Entity[] {
  return options.filter((o) => o.value !== "").map((o) => {
    const main = o.label.endsWith(" (mặc định)");
    const full = main ? o.label.slice(0, -" (mặc định)".length) : o.label;
    return { code: o.value, name: full.startsWith(`${o.value} — `) ? full.slice(o.value.length + 3) : full, main };
  });
}

/** Tên gọi trên nút và dòng phụ trong danh sách: tên pháp lý dài thì gọi bằng mã ("MAU_MN" ⇒ "MAU MN"), tên đầy đủ xuống dòng dưới. */
export function entityNames(e: Entity): { title: string; sub: string } {
  const code = e.code.replaceAll("_", " ");
  const [title, rest] = e.name.length > 24 ? [code, e.name] : [e.name, e.name === code ? "" : code];
  return { title, sub: [rest, e.main ? "Mặc định" : ""].filter(Boolean).join(" · ") };
}

/** Ô lọc pháp nhân của màn (mỗi màn tối đa một). */
export const entityFilter = (filters: FieldSpec[]): FieldSpec | null => filters.find((f) => f.options_query === ENTITY_QUERY && !f.hidden) ?? null;

export const fallsToDefault = (f: FieldSpec): boolean => f.options_query === ENTITY_QUERY && !f.required && !f.hidden && !!f.placeholder?.startsWith(TO_DEFAULT);

/** Form ghi tiền ở công ty nhiều pháp nhân: ô pháp nhân ra ngoài và phải chọn; đang xem một pháp nhân thì điền sẵn pháp nhân đó. */
export function withEntity(spec: FormSpec, scope: string, many: boolean): { spec: FormSpec; values: Input } {
  if (!many || !spec.fields.some(fallsToDefault)) return { spec, values: {} };
  const values: Input = {};
  const fields = spec.fields.map((f) => {
    if (!fallsToDefault(f)) return f;
    if (scope) values[f.key] = scope;
    return { ...f, required: true, group: undefined, placeholder: "Chọn pháp nhân" };
  });
  return { spec: { ...spec, fields }, values };
}
