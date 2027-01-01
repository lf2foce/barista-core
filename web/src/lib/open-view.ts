import { isActive, chipText } from "./filter-layout";
import * as fmt from "./format";
import type { ChatCard, Column, FieldSpec, Input, Json, Option, Row, ViewState } from "./types";

/** MÀN ĐANG MỞ: bộ lọc, cách sắp, dòng đang chọn — một trạng thái, chuột và trợ lý cùng đổi; gửi kèm câu hỏi để "chỉ lấy…", "3 dòng đầu" là về nó. */

// cột chữ có khoá sắp riêng ("Còn 12 / 300 căn", "3 tỷ – 5,5 tỷ") là số đã ghép thành chữ ⇒ cũng lớn nhất trước
const numeric = (c: Pick<Column, "format" | "sort">) => !!c.sort || ["money", "number", "percent"].includes(c.format);

/** Lần bấm đầu: số ⇒ lớn nhất trước, chữ / ngày / nhãn ⇒ từ đầu; lần hai đảo chiều; lần ba về thứ tự của màn. */
export function nextSort(sort: string, c: Pick<Column, "key" | "format" | "sort">): string {
  const first = numeric(c) ? `-${c.key}` : c.key;
  const second = numeric(c) ? c.key : `-${c.key}`;
  return sort === first ? second : sort === second ? "" : first;
}

export const sortKey = (sort: string) => sort.replace(/^-/, "");
export const sortDir = (sort: string, key: string): "ascending" | "descending" | "none" => (sortKey(sort) !== key || !sort ? "none" : sort.startsWith("-") ? "descending" : "ascending");

const clean = (i: Input) => JSON.stringify(Object.entries(i).filter(([, v]) => v !== undefined && v !== null && v !== "" && v !== false).sort(([a], [b]) => (a < b ? -1 : 1)));
/** Hai trạng thái cho cùng một bảng (ô trống = không lọc). */
export const sameView = (a: ViewState | null | undefined, b: ViewState | null | undefined) => !!a && !!b && a.sort === b.sort && (a.find ?? "") === (b.find ?? "") && clean(a.input) === clean(b.input);

/** Trạng thái TRỢ LÝ vừa đặt cho một bảng; `n` tăng mỗi lần để màn biết có thay đổi mới. */
export type Pushed = ViewState & { n: number };

/** Tên một dòng để người và trợ lý cùng gọi: cột tên / cột chữ đầu tiên, thêm mã nếu có. */
export function rowTitle(columns: Column[], row: Row): string {
  const say = (c?: Column) => (c ? fmt.cell(row.values[c.key], c.format, c.labels) : "");
  const head = columns.find((c) => c.key === "title" || c.key === "name") ?? columns.find((c) => c.format === "text" && fmt.text(row.values[c.key]));
  const code = columns.find((c) => c.key === "code" && c !== head);
  return [say(head), say(code)].filter((x) => x && x !== "—").join(" · ");
}

/** "Sao Việt · Chưa giao ai" — điều kiện đang lọc viết ngắn cho dòng "Về: …". */
export function aboutFilters(fields: FieldSpec[], input: Input, options: Record<string, Option[]>): string {
  return fields
    .filter((f) => isActive(f, input[f.key]) && fmt.text(input[f.key]) !== "")
    .map((f) => { const t = chipText(f, input[f.key], f.options ?? options[f.key]); return f.options || options[f.key] || f.kind === "text" ? t.replace(`${f.label}: `, "") : t; })
    .join(" · ");
}

/** Dòng nằm trong một đề xuất đang chờ bấm (vd "giao Minh 3 khoản"): ô nút của dòng dùng để gọi lệnh trùng giá trị trong phiếu ⇒ tô dòng đó lên. */
export function pendingRows(rows: Row[], actions: { command: string; bind: Record<string, string> }[], waiting: ChatCard[]): Set<string> {
  const out = new Set<string>();
  for (const card of waiting) {
    const given = new Set(Object.values(card.input ?? {}).flatMap((v: Json) => (Array.isArray(v) ? v : [v])).filter((v) => typeof v === "string" && v).map(String));
    for (const a of actions.filter((x) => x.command === card.command)) {
      const keys = Object.values(a.bind);
      if (keys.length) for (const r of rows) if (keys.every((k) => given.has(fmt.text(r.values[k])))) out.add(r.id);
    }
  }
  return out;
}
