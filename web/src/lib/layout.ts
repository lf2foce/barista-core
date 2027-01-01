import type { Block } from "./types";

// Chia hàng cho thẻ (0166): khối có `w` (1–12 trên lưới 12 cột) mà LIỀN NHAU và tổng ≤ 12 nằm cùng một hàng; hàng đầy (đủ 12) thì sang hàng mới.
// Khối không có `w` chiếm cả hàng (ngắt hàng đang dồn dở). Hàm thuần: một hàng chỉ có MỘT khối thì không thành lưới — vẽ như khối thường.

export type Placed = { index: number; block: Block };
export type Row = { cells: Placed[] };

export const GRID_COLUMNS = 12;

export function layoutRows(blocks: Block[]): Row[] {
  const rows: Row[] = [];
  let used = 0;
  blocks.forEach((block, index) => {
    const w = block.w;
    const last = rows[rows.length - 1];
    if (w === undefined) {
      rows.push({ cells: [{ index, block }] });
      used = GRID_COLUMNS;   // khối cả hàng: khối có `w` kế tiếp mở hàng mới
      return;
    }
    if (last && used + w <= GRID_COLUMNS && last.cells.every((c) => c.block.w !== undefined)) {
      last.cells.push({ index, block });
      used += w;
    } else {
      rows.push({ cells: [{ index, block }] });
      used = w;
    }
  });
  return rows;
}

/** Hàng có từ hai khối trở lên mới cần lưới. */
export const isGridRow = (r: Row): boolean => r.cells.length > 1;

/** Bề rộng tối thiểu của MỘT ô để đọc được (nhãn trục không dính vào nhau) và bề rộng tối thiểu của vùng để chia hai ô một hàng. */
export const MIN_CELL = 360;
const TWO_UP = 2 * MIN_CELL + 24;   // hai ô + khoảng cách

/** Hàng xếp chưa đủ 12 cột (vd bỏ bớt một khối) ⇒ giãn các ô theo tỉ lệ cho kín hàng, không để lỗ trống bên phải. */
export function fillSpans(ws: number[]): number[] {
  const sum = ws.reduce((a, b) => a + b, 0);
  if (!ws.length || sum >= GRID_COLUMNS) return ws;
  const exact = ws.map((w) => (w * GRID_COLUMNS) / sum), out = exact.map(Math.floor);
  // cột lẻ còn lại trao cho ô bị làm tròn xuống nhiều nhất: 4 + 5 ⇒ 5 + 7, không thành 6 + 6
  const byLoss = out.map((_, i) => i).sort((a, b) => exact[b] - out[b] - (exact[a] - out[a]));
  for (const i of byLoss.slice(0, GRID_COLUMNS - out.reduce((a, b) => a + b, 0))) out[i] += 1;
  return out;
}

/**
 * Bề rộng mỗi ô theo bề rộng CÓ SẴN của vùng chứa (không theo cửa sổ): mọi ô đủ ``MIN_CELL`` thì giữ bố cục của máy chủ (``w``); không thì hai ô một hàng (ô lẻ cuối
 * chiếm cả hàng), vùng còn hẹp hơn thì mỗi ô một hàng. ``width`` ≤ 0 (chưa đo) ⇒ giữ nguyên. Hàm thuần.
 */
export function effectiveSpans(ws: number[], width: number): number[] {
  if (width <= 0 || ws.length < 2) return ws;
  if (ws.every((w) => (width * w) / GRID_COLUMNS >= MIN_CELL)) return ws;
  if (width >= TWO_UP) return ws.map((_, i) => (ws.length % 2 === 1 && i === ws.length - 1 ? GRID_COLUMNS : GRID_COLUMNS / 2));
  return ws.map(() => GRID_COLUMNS);
}

/** Khối liền nhau có `fold` (ui.fold_row) gom thành các hàng gập; khối thường giữ nguyên đoạn. Tên khối trùng tên hàng thì bỏ, khỏi nhắc hai lần. */
export function foldRuns(blocks: Block[]): { blocks: Block[]; folds?: { title: string; text: string; blocks: Block[] }[] }[] {
  const out: ReturnType<typeof foldRuns> = [];
  for (const b of blocks) {
    let last = out[out.length - 1];
    if (!b.fold) {
      if (!last || last.folds) out.push(last = { blocks: [] });
      last.blocks.push(b);
      continue;
    }
    if (!last?.folds) out.push(last = { blocks: [], folds: [] });
    const { title, text } = b.fold;
    let row = last.folds!.find((f) => f.title === title);
    if (!row) last.folds!.push(row = { title, text, blocks: [] });
    row.blocks.push("title" in b && b.title === title ? { ...b, title: "" } : b);
  }
  return out;
}
