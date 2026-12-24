import type { FieldSpec, Input } from "@/lib/types";

/** Bộ lọc NGƯỜI NÀY chọn lần trước trên một màn (rà vai 18/11/2026: kỳ, trạng thái…) — tiện ích riêng từng người ở trình duyệt, không phải cài đặt
 * công ty: mặc định vẫn do server khai (ô lọc `default`), web chỉ nhớ lựa chọn của người đó theo công ty × người × truy vấn. Chỉ nhớ ô LỌC của màn
 * (không đầu vào cố định `input`, không giá trị mở từ chat / ô số). Kho trình duyệt có thể trống / bị chặn ⇒ coi như chưa nhớ gì. */
const PREFIX = "barista-filters:";
const MAX_CHARS = 4000;

export interface Store {
  getItem(k: string): string | null;
  setItem(k: string, v: string): void;
  removeItem(k: string): void;
}

function store(): Store | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** Mọi app tự dựng chung truy vấn `apps.open` ⇒ thêm mã app, không thì kỳ chọn ở dashboard này áp sang dashboard kia. */
export const filterKey = (tenant: string, user: string, query: string, app?: unknown) => `${PREFIX}${tenant}:${user}:${query}${typeof app === "string" && app ? `:${app}` : ""}`;

/** Danh sách cố định có mặc định cụ thể (vd Kỳ) chỉ nhận các lựa chọn server khai.
 * Danh sách tra cứu có thể được xoá nếu trường cho phép trống. */
export function allowsEmpty(f: FieldSpec): boolean {
  if (f.options?.some(o => o.value === "")) return true;
  return !f.required && (f.default == null || f.default === "");
}

/** "Xoá lọc": về mặc định server khai, nhưng GIỮ đầu vào cố định của màn (vd mã app — thiếu là máy chủ từ chối) và tab đang xem. */
export function clearedFilters(spec: { input?: Input | null; filters: FieldSpec[] }, current: Input, tab?: string): Input {
  const out: Input = { ...(spec.input ?? {}) };
  for (const f of spec.filters) if (out[f.key] === undefined && f.default !== undefined && f.default !== null) out[f.key] = f.default;
  if (tab && current[tab] !== undefined) out[tab] = current[tab];
  return out;
}

/** Lựa chọn đã nhớ — chỉ ô lọc màn còn khai (ô đã bỏ / đổi tên thì quên). */
export function recall(key: string, fields: FieldSpec[], s: Store | null = store()): Input {
  try {
    const raw = s?.getItem(key);
    const saved = raw ? (JSON.parse(raw) as unknown) : null;
    if (!saved || typeof saved !== "object" || Array.isArray(saved)) return {};
    const known = new Map(fields.map(f => [f.key, f]));
    return Object.fromEntries(Object.entries(saved as Input).filter(([k, v]) => {
      const f = known.get(k);
      if (!f) return false;
      if (!f.options?.length) return true;
      return (v === "" && allowsEmpty(f)) || f.options.some(o => o.value === String(v));
    }));
  } catch {
    return {};
  }
}

/** Ghi lựa chọn: chỉ ô khác mặc định của server; không còn ô nào khác mặc định ⇒ xoá (lần sau mở theo mặc định). */
export function remember(key: string, fields: FieldSpec[], filters: Input, s: Store | null = store()): void {
  const picked: Input = {};
  for (const f of fields) {
    const v = filters[f.key];
    if (v !== undefined && JSON.stringify(v) !== JSON.stringify(f.default ?? null)) picked[f.key] = v;
  }
  try {
    const text = JSON.stringify(picked);
    if (!Object.keys(picked).length || text.length > MAX_CHARS) s?.removeItem(key);
    else s?.setItem(key, text);
  } catch {
    /* kho trình duyệt bị chặn — bỏ qua, màn vẫn chạy */
  }
}
