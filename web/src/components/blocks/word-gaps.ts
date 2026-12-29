// Chỗ "……" còn phải điền trong văn bản: khung thể thức (backend modules/word/forms.py) và trợ lý đều để dấu này ở nơi thiếu thông tin.

const GAP = /(?:…{2,}|\.{5,})(?:\s?[/–-]\s?(?:…{2,}|\.{5,}))*/g;
const MARK = "word-gap";   // vệt vàng (globals.css) — CSS Custom Highlight, không chèn thẻ vào trang giấy

export function gapsOf(text: string): { from: number; to: number }[] {
  return [...text.matchAll(GAP)].map((m) => ({ from: m.index, to: m.index + m[0].length }));
}

/** Các chỗ còn trống theo thứ tự trên trang — trừ ô họ tên dưới chữ ký (cả đoạn chỉ có dấu chấm, nằm trong bảng): điền lúc ký, không phải việc còn thiếu. */
export function findGaps(sheet: HTMLElement): Range[] {
  const out: Range[] = [];
  const walk = document.createTreeWalker(sheet, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const p = n.parentElement?.closest("p");
    if (p?.closest("td") && !/[^….\s]/.test(p.textContent ?? "")) continue;
    for (const g of gapsOf(n.nodeValue ?? "")) {
      const r = document.createRange();
      r.setStart(n, g.from);
      r.setEnd(n, g.to);
      out.push(r);
    }
  }
  return out;
}

export function paintGaps(gaps: Range[]): void {
  if (typeof CSS === "undefined" || !("highlights" in CSS)) return;
  if (gaps.length) CSS.highlights.set(MARK, new Highlight(...gaps));
  else CSS.highlights.delete(MARK);
}

/** Chọn chỗ trống kế tiếp sau con trỏ (hết thì quay lại chỗ đầu) — gõ là thay luôn dấu chấm. */
export function selectNextGap(sheet: HTMLElement): void {
  const gaps = findGaps(sheet);
  const sel = window.getSelection();
  if (!gaps.length || !sel) return;
  const at = sel.rangeCount && sheet.contains(sel.anchorNode) ? sel.getRangeAt(0) : null;
  const next = (at && gaps.find((g) => g.compareBoundaryPoints(Range.START_TO_START, at) > 0)) || gaps[0];
  const host = next.startContainer.parentElement;
  host?.closest<HTMLElement>("[contenteditable]")?.focus({ preventScroll: true });
  sel.removeAllRanges();
  sel.addRange(next);
  host?.scrollIntoView({ block: "center", behavior: "smooth" });
}
