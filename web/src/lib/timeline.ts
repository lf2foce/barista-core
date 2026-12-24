import type { TimelineData, TimelineGroup, TimelineItem } from "./types";

// Dòng thời gian (0222): phần TOÁN VẼ (ngày → vị trí) — mọi dữ kiện (ngày, nhóm, mốc, ngày nghỉ, phụ thuộc) do server gửi, ở đây không tính nghiệp vụ.

export const ROW_H = 36;
export const GROUP_H = 44;
export const HEAD_H = 46;
const DAY_MS = 86_400_000;

export function dayNumber(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return Math.round(Date.UTC(y, m - 1, d) / DAY_MS);
}

export function daysBetween(a: string, b: string): number {
  return dayNumber(b) - dayNumber(a);
}

/** Số điểm ảnh một ngày: vừa bề rộng đang có (`avail`) nhưng không hẹp hơn 10 / rộng hơn 48 (dự án dài ⇒ cuộn ngang). */
export function pxPerDay(spanDays: number, avail = 960): number {
  return Math.max(10, Math.min(48, Math.floor(avail / Math.max(1, spanDays))));
}

export type Range = { start: string; days: number; px: number; width: number };

export function rangeOf(t: Pick<TimelineData, "start" | "end">, avail?: number): Range {
  const days = daysBetween(t.start, t.end) + 1;
  const px = pxPerDay(days, avail);
  return { start: t.start, days, px, width: days * px };
}

/** Vị trí ngang (px) của ĐẦU ngày `iso`; ngoài khoảng thì kẹp vào hai mép. */
export function xOf(r: Range, iso: string): number {
  return Math.max(0, Math.min(r.days, daysBetween(r.start, iso))) * r.px;
}

/** Thanh từ đầu ngày `start` tới HẾT ngày `end` (hạn là ngày phải xong ⇒ gồm cả ngày đó); rộng tối thiểu 1 ngày. */
export function barBox(r: Range, start: string, end: string | null): { left: number; width: number } {
  const left = xOf(r, start);
  const right = end ? xOf(r, end) + r.px : left + r.px;
  return { left, width: Math.max(r.px, right - left) };
}

export type FlatRow =
  | { kind: "group"; group: TimelineGroup; open: boolean; y: number }
  | { kind: "item"; item: TimelineItem; group: TimelineGroup; y: number };

/** Các hàng đang hiện (nhóm gấp ⇒ chỉ hàng tiêu đề), theo thứ tự vẽ; `y` = đỉnh hàng. */
export function flatten(groups: TimelineGroup[], opened: Record<string, boolean>): FlatRow[] {
  const out: FlatRow[] = [];
  let y = 0;
  for (const g of groups) {
    const open = opened[g.key] ?? !g.collapsed;
    out.push({ kind: "group", group: g, open, y });
    y += GROUP_H;
    if (open) {
      for (const item of g.items) {
        out.push({ kind: "item", item, group: g, y });
        y += ROW_H;
      }
    }
  }
  return out;
}

/** ``pre`` / ``next`` = mã việc trước / việc sau — để tô đậm mũi tên của việc đang rê chuột. */
export type Arrow = { from: { x: number; y: number }; to: { x: number; y: number }; pre: string; next: string };

/** Mũi tên phụ thuộc giữa các dòng ĐANG HIỆN: từ cuối thanh việc trước tới đầu thanh việc sau. Dòng không hiện (nhóm gấp) ⇒ không vẽ. */
export function arrows(rows: FlatRow[], r: Range): Arrow[] {
  const at = new Map<string, { item: TimelineItem; y: number }>();
  for (const row of rows) if (row.kind === "item") at.set(row.item.id, { item: row.item, y: row.y });
  const out: Arrow[] = [];
  for (const { item, y } of at.values()) {
    for (const id of item.after) {
      const pre = at.get(id);
      if (!pre) continue;
      const pb = barBox(r, pre.item.start, pre.item.end);
      const sb = barBox(r, item.start, item.end);
      out.push({ from: { x: pb.left + pb.width, y: pre.y + ROW_H / 2 }, to: { x: sb.left, y: y + ROW_H / 2 }, pre: id, next: item.id });
    }
  }
  return out;
}

/** Vạch đầu tuần (thứ Hai) trên trục: nhãn "d/M"; khung hẹp ⇒ cách tuần. */
export function weekTicks(r: Range): { x: number; label: string; month: boolean }[] {
  const out: { x: number; label: string; month: boolean }[] = [];
  const base = dayNumber(r.start);
  const every = r.px < 16 ? 2 : 1;
  let n = 0;
  for (let i = 0; i < r.days; i++) {
    const dt = new Date((base + i) * DAY_MS);
    if (dt.getUTCDay() !== 1) continue;
    if (n++ % every) continue;
    out.push({ x: i * r.px, label: `${dt.getUTCDate()}/${dt.getUTCMonth() + 1}`, month: dt.getUTCDate() <= 7 });
  }
  return out;
}

/** Vạch mốc chung của cả trục: mốc nghiệm thu trong các nhóm + mốc riêng của khối (hạn dự án). Nhãn ngắn ("MỐC 2") hoặc ngày; chỗ chật (sát nhãn trước hoặc
 *  sát "Hôm nay") thì giữ vạch, bỏ nhãn — tên đủ vẫn có khi rê chuột. */
export type Mark = { on: string; x: number; label: string; title: string; tone: string };
const LABEL_GAP = 62;

export function marksOf(t: TimelineData, r: Range): Mark[] {
  const all = [...t.groups.flatMap((g) => g.items.filter((i) => i.kind === "milestone" && i.end).map((i) => ({ on: i.end!, title: i.title, tone: i.tone }))), ...t.milestones]
    .filter((m) => m.on >= t.start && m.on <= t.end)
    .sort((a, b) => a.on.localeCompare(b.on));
  const now = t.today >= t.start && t.today <= t.end ? xOf(r, t.today) + r.px / 2 : -LABEL_GAP;
  let last = -LABEL_GAP;
  return all.map((m) => {
    const x = xOf(r, m.on) + r.px / 2;
    const room = x - last >= LABEL_GAP && Math.abs(x - now) >= LABEL_GAP;
    if (room) last = x;
    const short = m.title.split(/[.:–—-]/)[0].trim();
    return { ...m, x, label: room ? (short.length <= 9 && short ? short : `${m.on.slice(8)}/${m.on.slice(5, 7)}`) : "" };
  });
}

/** Việc đã xong: server tô "ok" cho việc xong / mốc đã ký. */
export const isDone = (i: TimelineItem): boolean => i.tone === "ok";

/** "x/y" của một nhóm: server gửi `done` thì đếm trên việc (không tính mốc); không gửi ⇒ chỉ số dòng. */
export function countOf(g: TimelineGroup): { text: string; share: number } {
  const n = g.items.filter((i) => i.kind === "bar").length;
  return g.done === undefined ? { text: String(g.items.length), share: 0 } : { text: `${g.done}/${n}`, share: n ? Math.min(1, g.done / n) : 0 };
}

/** Câu đọc cho trình đọc màn hình + chữ khi rê chuột: tên, người làm, ngày, trạng thái, cảnh báo. */
export function itemLabel(i: TimelineItem): string {
  return [i.title, i.who, i.kind === "milestone" ? `mốc ${i.dates}` : i.dates, i.status, i.flag].filter(Boolean).join(", ");
}
