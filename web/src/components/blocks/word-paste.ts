// Đọc thứ người dùng DÁN vào văn bản (Word, Google Docs, trang web, chữ trơn, hay chính trang giấy này) thành các đoạn trung tính: chữ + đậm / nghiêng /
// gạch chân + danh sách. Trang giấy tự dựng phần tử từ các đoạn này — không bao giờ chèn thẳng HTML lạ vào văn bản.

export type ListKind = "bullet" | "dash" | "number";
export type PastedRun = { text: string; b?: boolean; i?: boolean; u?: boolean; sz?: number; font?: string; color?: string };
export type PastedPara = {
  runs: PastedRun[];
  /** `num`: mã danh sách của chính văn bản này (chép trong trang giấy); không có ⇒ loại danh sách nhận ra từ nguồn. */
  list?: { kind: ListKind; num?: string; level: number };
  align?: string; line?: string; indent?: string;
  /** Mảnh chữ trong một đoạn (không phải trọn đoạn) ⇒ chỉ chèn chữ, giữ định dạng đoạn đang đứng. */
  inline?: boolean;
};

/** Dấu nhận ra HTML chép từ chính trang giấy: khi đó giữ cả cỡ, phông, màu, căn lề. */
export const OWN = "data-word-sheet";

const BLOCK = new Set(["P", "DIV", "H1", "H2", "H3", "H4", "H5", "H6", "LI", "BLOCKQUOTE", "PRE", "ARTICLE", "SECTION", "HEADER", "FOOTER", "DD", "DT", "FIGCAPTION", "TR"]);
const SKIP = new Set(["SCRIPT", "STYLE", "HEAD", "TITLE", "META", "LINK", "TEMPLATE", "IMG", "SVG", "IFRAME", "OBJECT", "BUTTON"]);

export function readClipboard(data: DataTransfer): PastedPara[] {
  const html = data.getData("text/html");
  const paras = html ? fromHtml(html) : [];
  return paras.length ? paras : fromText(data.getData("text/plain"));
}

export function fromText(text: string): PastedPara[] {
  const lines = text.replace(/\r\n?/g, "\n").replace(/\n+$/, "").split("\n");
  if (lines.length === 1) return lines[0] ? [{ runs: [{ text: lines[0] }], inline: true }] : [];
  return lines.map((t) => ({ runs: t ? [{ text: t }] : [] }));
}

type Look = { b: boolean; i: boolean; u: boolean; sz?: number; font?: string; color?: string };

function fromHtml(html: string): PastedPara[] {
  const body = new DOMParser().parseFromString(html, "text/html").body;
  const own = body.querySelector(`[${OWN}]`) !== null;
  const out: PastedPara[] = [];
  let cur: PastedPara | null = null;
  const open = (extra: Partial<PastedPara> = {}) => { cur = { runs: [], ...extra }; out.push(cur); };

  const walk = (node: Node, look: Look, depth: number) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const raw = (node.textContent ?? "").replace(/\u00a0/g, " ");
      const text = own ? raw : raw.replace(/[\t\n\r ]+/g, " ");   // HTML thường: khoảng trắng gộp lại như trình duyệt vẽ
      if (!text || (!own && !text.trim() && !cur?.runs.length)) return;
      if (!cur) open({ inline: true });
      cur!.runs.push({ text, ...look });
      return;
    }
    if (!(node instanceof HTMLElement) || SKIP.has(node.tagName)) return;
    if (/mso-list:\s*ignore/i.test(node.getAttribute("style") ?? "")) return;   // số / dấu đầu dòng Word vẽ sẵn thành chữ
    if (node.tagName === "BR") {
      if (cur) cur.runs.push({ text: "\n", ...look });
      return;
    }
    const next = lookOf(node, look, own);
    if (node.tagName === "UL" || node.tagName === "OL") {
      node.childNodes.forEach((c) => walk(c, next, depth + 1));
      cur = null;
      return;
    }
    if (node.tagName === "TD" || node.tagName === "TH") {   // ô bảng ⇒ chữ trong một dòng, cách nhau bằng tab
      if (node.previousElementSibling && cur) cur.runs.push({ text: "\t", ...look });
      inlineCell(node, next);
      return;
    }
    if (!BLOCK.has(node.tagName) || (node.tagName === "DIV" && node.hasAttribute(OWN))) {
      node.childNodes.forEach((c) => walk(c, next, depth));
      return;
    }
    open(paraOf(node, depth, own));
    const mine = cur;
    node.childNodes.forEach((c) => walk(c, next, depth));
    // vỏ bọc rỗng (div chứa toàn đoạn con) không phải một đoạn; đoạn trống thật (<p></p>) thì giữ
    if (mine && !(mine as PastedPara).runs.length && [...node.children].some((c) => BLOCK.has(c.tagName) || c.tagName === "UL" || c.tagName === "OL" || c.tagName === "TABLE")) out.splice(out.indexOf(mine), 1);
    cur = null;
  };
  const inlineCell = (cell: HTMLElement, look: Look) => {
    const text = (cell.textContent ?? "").replace(/\s+/g, " ").trim();
    if (!cur) open();
    if (text) cur!.runs.push({ text, ...look });
  };
  walk(body, { b: false, i: false, u: false }, -1);
  return out.map(own ? (p) => p : tidy).filter((p, k, all) => p.runs.length > 0 || own || (k > 0 && k < all.length - 1));
}

/** Bỏ khoảng trắng thừa đầu / cuối đoạn và xuống dòng cuối đoạn (HTML thường). */
function tidy(p: PastedPara): PastedPara {
  const runs = p.runs.map((r) => ({ ...r }));
  if (p.inline) return { ...p, runs };
  while (runs.length && !runs[runs.length - 1].text.trim() && runs[runs.length - 1].text !== "\t") runs.pop();
  if (runs.length) {
    runs[0].text = runs[0].text.replace(/^ +/, "");
    const last = runs[runs.length - 1];
    last.text = last.text.replace(/[ \n]+$/, "");
  }
  return { ...p, runs: runs.filter((r) => r.text) };
}

function lookOf(el: HTMLElement, from: Look, own: boolean): Look {
  const next = { ...from };
  const st = el.style;
  if (/^(B|STRONG|H[1-6]|TH)$/.test(el.tagName)) next.b = true;
  if (/^(I|EM)$/.test(el.tagName)) next.i = true;
  if (/^(U|INS)$/.test(el.tagName)) next.u = true;
  if (st.fontWeight) next.b = st.fontWeight === "bold" || Number(st.fontWeight) >= 600;
  if (st.fontStyle) next.i = st.fontStyle !== "normal";
  const deco = st.textDecorationLine || st.textDecoration;
  if (deco && el.tagName !== "A") next.u = deco.includes("underline");
  if (own) {
    const pt = st.fontSize.match(/^([\d.]+)pt$/);
    if (pt) next.sz = Number(pt[1]);
    if (st.fontFamily) next.font = st.fontFamily;
    if (st.color) next.color = st.color;
  }
  return next;
}

function paraOf(el: HTMLElement, depth: number, own: boolean): Partial<PastedPara> {
  if (own) {
    const { num, level, label, align, line, indent } = el.dataset;
    return { align, line, indent, ...(num ? { list: { kind: kindOfLabel(label ?? ""), num, level: Number(level) || 0 } } : {}) };
  }
  if (el.tagName === "LI") return { list: { kind: el.parentElement?.tagName === "OL" ? "number" : "bullet", level: Math.min(8, Math.max(0, depth)) } };
  const mso = (el.getAttribute("style") ?? "").match(/mso-list:\s*l\d+\s+level(\d)/i);   // Word: đoạn danh sách là <p> kèm mso-list
  if (mso) return { list: { kind: kindOfLabel(markOf(el)), level: Number(mso[1]) - 1 } };
  return {};
}

/** Chữ Word vẽ sẵn làm số / dấu đầu dòng ("1.", "·", "-"). */
function markOf(el: HTMLElement): string {
  const mark = [...el.querySelectorAll<HTMLElement>("[style]")].find((x) => /mso-list:\s*ignore/i.test(x.getAttribute("style") ?? ""));
  return (mark?.textContent ?? "").trim();
}

export function kindOfLabel(label: string): ListKind {
  if (/^[-–—]/.test(label)) return "dash";
  return /[\p{L}\p{N}]/u.test(label) && !/^o$/.test(label) ? "number" : "bullet";   // "o" = dấu tròn rỗng của Word (phông Courier)
}
