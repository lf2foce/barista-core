import { kindOfLabel, OWN, readClipboard, type ListKind, type PastedPara, type PastedRun } from "@/components/blocks/word-paste";
import { keepParagraph, readSegment } from "@/components/blocks/word-sheet";
import { listDef, listLabels, type Segment, type WordAlign, type WordData } from "@/lib/word";

/**
 * CÂY BÚT của trang giấy: mọi cách người dùng sửa một văn bản Word trên web — gõ, định dạng, danh sách, Tab, mũi tên qua bảng, dán, hoàn tác.
 * Trang giấy gồm nhiều vùng sửa (`[data-seg]`: thân văn bản, từng ô bảng); trình duyệt chỉ biết từng vùng ⇒ bút nối chúng lại thành MỘT văn bản.
 *  - Hoàn tác riêng của bút (chụp nội dung vùng vừa đổi): gồm cả danh sách, dán, chữ trợ lý viết — thứ lịch sử của trình duyệt không giữ nổi.
 *  - Không đụng vào trang khi bộ gõ tiếng Việt đang ghép chữ (`composing`).
 *  - Đoạn nào cũng có mã riêng (`data-id`; đoạn mới: `n1`, `n2`…) ⇒ trợ lý và danh sách rà soát trỏ đúng đoạn kể cả khi chưa lưu.
 */
export type PenState = {
  font: string; sz: number; color: string; b: boolean; i: boolean; u: boolean; align: WordAlign; line: number; list: ListKind | "";
  /** Đang bôi đen chữ. */
  some: boolean; undo: boolean; redo: boolean;
};
type Hooks = { change: () => void; state: (s: PenState) => void; save: () => void; say: (text: string) => void };
type Point = { seg: number; para: number; off: number };
type Caret = { from: Point; to: Point } | null;
type Step = { changes: { seg: HTMLElement; was: string; now: string }[]; before: Caret; after: Caret; weight: number };

const PAUSE = 700;             // ngưng gõ chừng này ⇒ bước hoàn tác mới
const LONG = 4_000;            // gõ liền tay: vẫn cắt bước ở khoảng trắng sau chừng này
const MAX_STEPS = 200;
const MAX_WEIGHT = 30_000_000; // tổng số ký tự giữ cho hoàn tác
const INDENT = 36;             // nửa inch, như Word
const MAX_LEVEL = 8;
/** Sự kiện phát trên trang giấy sau MỌI thay đổi (gõ, định dạng, hoàn tác, trợ lý viết). */
export const CHANGED = "word-change";

const textOf = (el: Node) => el.textContent ?? "";
const elementOf = (n: Node | null) => (n instanceof HTMLElement ? n : n?.parentElement ?? null);
const lineHeight = (x: number) => String(x * 1.17);

export class WordPen {
  private readonly segs: HTMLElement[];
  private readonly html = new Map<HTMLElement, string>();
  private readonly seen = new Map<HTMLElement, Segment>();
  private readonly touched = new Set<HTMLElement>();
  private readonly watcher: MutationObserver;
  private readonly off = new AbortController();
  private done: Step[] = [];
  private undone: Step[] = [];
  private before: Caret = null;
  private start = 0;
  private last = 0;
  private kind = "";
  private picked: Range | null = null;
  private all = false;
  private composing = false;
  private size: { pt: number; at: string } | null = null;   // cỡ chữ chọn khi chưa bôi đen gì: áp cho chữ gõ tiếp
  private fresh = 0;
  private shown = "";

  constructor(private readonly sheet: HTMLElement, private readonly doc: WordData, private readonly hooks: Hooks) {
    this.segs = [...sheet.querySelectorAll<HTMLElement>("[data-seg]")];
    for (const seg of this.segs) this.html.set(seg, seg.innerHTML);
    try {
      document.execCommand("defaultParagraphSeparator", false, "p");
    } catch {
      /* trình duyệt cũ */
    }
    this.watcher = new MutationObserver((r) => this.saw(r));
    // số thứ tự, mã đoạn, lớp hiển thị là thứ suy ra ⇒ không tính là người dùng sửa
    this.watcher.observe(sheet, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ["style", "data-num", "data-level", "data-align", "data-line", "data-indent"] });
    const on = <K extends keyof HTMLElementEventMap>(name: K, fn: (e: HTMLElementEventMap[K]) => void) => sheet.addEventListener(name, fn, { signal: this.off.signal });
    on("keydown", (e) => this.key(e));
    on("beforeinput", (e) => this.beforeInput(e as InputEvent));
    on("input", (e) => this.input(e as InputEvent));
    on("compositionstart", () => { this.open("gõ"); this.composing = true; });
    on("compositionend", () => { this.composing = false; this.settle(); });
    on("paste", (e) => { e.preventDefault(); if (e.clipboardData) this.paste(e.clipboardData); });
    on("copy", (e) => this.copy(e));
    on("cut", (e) => { if (this.copy(e)) this.command("cắt", () => this.erase()); });
    on("dragstart", (e) => e.preventDefault());   // kéo chữ trong trang dễ rơi nhầm chỗ ⇒ cắt / dán
    on("drop", (e) => this.drop(e));
    on("pointerdown", () => this.setAll(false));
    document.addEventListener("selectionchange", () => this.look(), { signal: this.off.signal });
    if (this.segs[0]) {   // như Word: vừa mở đã đứng ở đầu văn bản ⇒ thanh công cụ nói đúng phông, cỡ (không giành tiêu điểm của ô nhắn trợ lý)
      const r = document.createRange();
      r.setStart(firstText(this.around(this.segs[0])), 0);
      this.picked = r;
      this.look();
    }
  }

  destroy(): void {
    this.watcher.disconnect();
    this.off.abort();
  }

  // ── Đọc ──

  /** Các vùng sửa như đang thấy — chỉ đọc lại vùng đã đổi. */
  segments(): Segment[] {
    this.saw(this.watcher.takeRecords());
    return this.segs.map((seg) => {
      const now = this.seen.get(seg) ?? readSegment(seg);
      this.seen.set(seg, now);
      return now;
    });
  }

  /** Vùng chọn trong trang giấy: đang có thì lấy ngay (sự kiện đổi vùng chọn của trình duyệt đến trễ khi bấm phím nhanh); con trỏ đang ở nơi khác (ô cỡ chữ,
   *  ô nhờ trợ lý) thì lấy vùng gần nhất. */
  range(): Range | null {
    const now = this.live();
    if (now) this.picked = now.cloneRange();
    return this.picked && this.sheet.contains(this.picked.commonAncestorContainer) ? this.picked : null;
  }

  // ── Lệnh ──

  bold = () => this.format("bold");
  italic = () => this.format("italic");
  underline = () => this.format("underline");
  font = (name: string) => this.format("fontName", name);
  color = (hex: string) => this.format("foreColor", `#${hex}`);

  setSize(pt: number): void {
    const r = this.range();
    if (!r) return;
    this.command("lệnh", () => {
      this.exec("fontSize", "7");   // trình duyệt chỉ có 7 nấc cỡ: đánh dấu bằng nấc 7 rồi đổi thành cỡ pt thật
      this.realSize(pt);
    });
    this.size = r.collapsed && !this.all ? { pt, at: JSON.stringify(this.caret()) } : null;
    this.look();
  }

  align(to: WordAlign): void {
    this.each((p) => { p.style.textAlign = to; p.dataset.align = to; });
  }

  line(x: number): void {
    this.each((p) => { p.style.lineHeight = lineHeight(x); p.dataset.line = String(x); });
  }

  /** Thụt lề vào (+1) / ra (−1); mục danh sách ⇒ xuống / lên một cấp. */
  indent(by: 1 | -1): void {
    this.each((p) => this.shift(p, by));
  }

  /** Bật / tắt danh sách cho các đoạn đang chọn. Đoạn kề đang là danh sách cùng loại ⇒ nối tiếp số. */
  list(kind: ListKind): void {
    const ps = this.paras();
    if (!ps.length || !this.doc.listKinds.has(kind)) return;
    const off = ps.every((p) => this.kindOf(p) === kind);
    this.command("lệnh", () => {
      if (off) ps.forEach((p) => this.leave(p));
      else {
        const num = this.listNear(ps, kind);
        ps.forEach((p) => this.enter(p, num, Number(p.dataset.level) || 0));
      }
    });
  }

  undo = () => this.travel(this.done, this.undone, "was");
  redo = () => this.travel(this.undone, this.done, "now");

  /** Chữ do bên ngoài đặt lên trang (trợ lý viết, nhận chỗ rà soát): một bước hoàn tác. */
  write<T>(fn: () => T): T {
    let out!: T;
    this.command("trợ lý", () => { out = fn(); }, false);
    return out;
  }

  focus(): void {
    const r = this.range();
    if (r) this.select(r);
  }

  // ── Sự kiện ──

  private key(e: KeyboardEvent): void {
    if (e.isComposing || e.keyCode === 229) return;
    const mod = e.metaKey || e.ctrlKey;
    const key = e.key.toLowerCase();
    const take = (fn: () => void) => { e.preventDefault(); fn(); };
    if (mod && !e.altKey) {
      if (key === "z") return take(e.shiftKey ? this.redo : this.undo);
      if (key === "y") return take(this.redo);
      if (key === "s") return take(this.hooks.save);
      if (key === "a" && this.segs.length > 1) return take(() => this.setAll(true));
      if (e.shiftKey && e.code === "Digit7") return take(() => this.list("number"));
      if (e.shiftKey && e.code === "Digit8") return take(() => this.list("bullet"));
      return;
    }
    if (e.key === "Tab" && !e.altKey) return take(() => this.tab(e.shiftKey));
    if (e.key === "Escape" && this.all) return take(() => { e.stopPropagation(); this.setAll(false); });
    if (e.key.startsWith("Arrow")) {
      if (this.all) this.setAll(false);
      if (!e.shiftKey && !e.altKey && this.cross(e.key)) e.preventDefault();
    }
  }

  private beforeInput(e: InputEvent): void {
    const type = e.inputType;
    if (type === "historyUndo" || type === "historyRedo") {
      e.preventDefault();
      if (type === "historyUndo") this.undo();
      else this.redo();
      return;
    }
    const style = { formatBold: this.bold, formatItalic: this.italic, formatUnderline: this.underline }[type];
    if (style) {
      e.preventDefault();
      style();
      return;
    }
    if (this.composing || e.isComposing) return;
    if (this.all && /^(insert|delete)/.test(type)) {
      this.command("xoá", () => this.erase());
      if (type.startsWith("delete")) return e.preventDefault();
    }
    const p = this.para();
    const r = this.range();
    if (p?.dataset.num && r?.collapsed) {
      if (type === "insertParagraph" && !textOf(p)) {   // Enter ở mục trống ⇒ lùi một cấp, hết cấp thì thoát danh sách
        e.preventDefault();
        this.command("lệnh", () => this.shift(p, -1, true));
        return;
      }
      if (type === "deleteContentBackward" && this.offset(p, r) === 0) {
        e.preventDefault();
        this.command("lệnh", () => this.leave(p));
        return;
      }
    }
    this.open(type.startsWith("delete") ? "xoá" : type === "insertText" ? "gõ" : type, type === "insertText" && e.data === " ");
  }

  private input(e: InputEvent): void {
    if (this.size) {
      this.realSize(this.size.pt);
      this.size = null;
    }
    if (this.composing || e.isComposing) return;
    if (e.target) keepParagraph(e.target);
    this.settle();
    if (e.inputType === "insertText" && e.data === " ") this.autoList();
  }

  private tab(back: boolean): void {
    const p = this.para();
    const r = this.range();
    if (!p || !r) return;
    if (p.dataset.num || (!r.collapsed && this.paras().length > 1)) return this.indent(back ? -1 : 1);
    const cell = p.closest("td");
    if (cell) {
      const cells = [...cell.closest("table")!.querySelectorAll<HTMLElement>("td [data-seg]")].filter((s) => s.closest("table") === cell.closest("table"));
      const next = cells[cells.indexOf(p.closest<HTMLElement>("[data-seg]")!) + (back ? -1 : 1)];
      if (next) this.select(this.around(next));
      return;
    }
    if (back) return this.indent(-1);
    this.open("gõ");
    document.execCommand("insertText", false, "\t");
  }

  /** Mũi tên ở mép một vùng sửa ⇒ sang vùng kề (ô bảng, thân văn bản). Trả true khi đã tự đưa con trỏ đi. */
  private cross(key: string): boolean {
    const r = this.live();
    const seg = elementOf(r?.startContainer ?? null)?.closest<HTMLElement>("[data-seg]");
    if (!r?.collapsed || !seg) return false;
    const k = this.segs.indexOf(seg);
    if (key === "ArrowLeft" || key === "ArrowRight") {
      const right = key === "ArrowRight";
      const p = (right ? seg.lastElementChild : seg.firstElementChild) as HTMLElement | null;
      if (!p || !p.contains(r.startContainer) || this.offset(p, r) !== (right ? length(p) : 0)) return false;
      const next = this.segs[k + (right ? 1 : -1)];
      if (!next) return false;
      const to = document.createRange();
      const target = right ? next.firstElementChild : next.lastElementChild;
      const at = place(target ?? next, right ? 0 : length(target ?? next));
      to.setStart(...at);
      this.select(to);
      return true;
    }
    const down = key === "ArrowDown";
    const here = rectOf(r);
    const box = seg.getBoundingClientRect();
    if (down ? here.bottom + here.height * 0.6 < box.bottom : here.top - here.height * 0.6 > box.top) return false;
    // vùng gần nhất theo chiều dọc, ưu tiên vùng nằm đúng cột đang đứng
    let best: { seg: HTMLElement; score: number } | null = null;
    for (const s of this.segs) {
      if (s === seg) continue;
      const b = s.getBoundingClientRect();
      const gap = down ? b.top - box.bottom : box.top - b.bottom;
      if (gap < -2) continue;
      const side = here.left < b.left ? b.left - here.left : here.left > b.right ? here.left - b.right : 0;
      const score = gap * 4 + side;
      if (!best || score < best.score) best = { seg: s, score };
    }
    if (!best) return false;
    const b = best.seg.getBoundingClientRect();
    const x = Math.min(b.right - 1, Math.max(b.left + 1, here.left));
    best.seg.scrollIntoView({ block: "nearest" });
    const moved = best.seg.getBoundingClientRect();
    const at = fromPoint(x, down ? moved.top + here.height / 2 : moved.bottom - here.height / 2);
    if (at && best.seg.contains(at.startContainer)) this.select(at);
    else {
      const target = (down ? best.seg.firstElementChild : best.seg.lastElementChild) ?? best.seg;
      const to = document.createRange();
      to.setStart(...place(target, 0));
      this.select(to);
    }
    return true;
  }

  // ── Danh sách ──

  private kindOf(p: HTMLElement): ListKind | "" {
    if (!p.dataset.num) return "";
    const lv = listDef(this.doc, p.dataset.num)?.levels.get(0);
    if (!lv) return kindOfLabel(p.dataset.label ?? "");
    return lv.fmt === "bullet" ? (kindOfLabel(lv.text) === "dash" ? "dash" : "bullet") : "number";
  }

  /** Mã danh sách để dùng cho các đoạn `ps`: nối danh sách cùng loại ngay trên / ngay dưới, không có thì mở danh sách mới. */
  private listNear(ps: HTMLElement[], kind: ListKind): string {
    const near = [ps[0].previousElementSibling, ps[ps.length - 1].nextElementSibling].find((x): x is HTMLElement => x instanceof HTMLElement && this.kindOf(x) === kind);
    return near?.dataset.num ?? this.newList(kind);
  }

  private newList(kind: ListKind): string {
    return `new:${kind}:${Date.now().toString(36)}${(this.fresh += 1)}`;
  }

  private enter(p: HTMLElement, num: string, level: number): void {
    const lv = listDef(this.doc, num)?.levels.get(level);
    if (!lv) return;
    p.dataset.num = num;
    p.dataset.level = String(level);
    p.style.marginLeft = `${lv.indL}pt`;
    p.style.textIndent = `${-lv.hang}pt`;
    p.style.setProperty("--hang", `${lv.hang}pt`);
  }

  private leave(p: HTMLElement): void {
    delete p.dataset.num;
    delete p.dataset.level;
    delete p.dataset.label;
    p.classList.remove("word-li");
    p.dataset.indent = "0";
    p.style.marginLeft = "0pt";
    p.style.textIndent = "0pt";
    p.style.removeProperty("--hang");
  }

  private shift(p: HTMLElement, by: 1 | -1, out = false): void {
    if (p.dataset.num) {
      const level = (Number(p.dataset.level) || 0) + by;
      if (level >= 0 && level <= MAX_LEVEL) this.enter(p, p.dataset.num, level);
      else if (out) this.leave(p);
      return;
    }
    const next = Math.max(0, (Number.parseFloat(p.style.marginLeft) || 0) + by * INDENT);
    p.style.marginLeft = `${next}pt`;
    p.dataset.indent = String(next);
  }

  /** Gõ "- ", "* " hoặc "1. " ở đầu đoạn ⇒ thành danh sách; ⌘Z trả lại đúng chữ vừa gõ. */
  private autoList(): void {
    const r = this.live();
    const p = this.para();
    if (!r?.collapsed || !p || p.dataset.num) return;
    const mark = textOf(p).match(/^(-|–|\*|•|1[.)]) /);
    if (!mark || this.offset(p, r) !== mark[0].length) return;
    const kind: ListKind = /^1/.test(mark[1]) ? "number" : /^[-–]/.test(mark[1]) ? "dash" : "bullet";
    if (!this.doc.listKinds.has(kind)) return;
    this.command("lệnh", () => {
      const cut = document.createRange();
      cut.setStart(p, 0);
      cut.setEnd(r.startContainer, r.startOffset);
      cut.deleteContents();
      tidy(p);
      this.enter(p, this.listNear([p], kind), 0);
      const to = document.createRange();
      to.setStart(...place(p, 0));
      this.select(to);
    });
  }

  /** Đánh lại số mọi mục theo thứ tự trong văn bản. */
  private number(): void {
    const ps = [...this.sheet.querySelectorAll<HTMLElement>("p[data-num]")];
    if (!ps.length) return;
    listLabels(this.doc, ps.map((p) => ({ num: p.dataset.num!, level: Number(p.dataset.level) || 0 }))).forEach((label, k) => {
      const p = ps[k];
      if (label === null || p.dataset.label === label) return;
      p.dataset.label = label;
      p.classList.toggle("word-li", label !== "");
    });
  }

  // ── Chép / dán ──

  private copy(e: ClipboardEvent): boolean {
    const ranges = this.all ? this.segs.map((s) => this.around(s)) : [this.live()].filter((r): r is Range => !!r && !r.collapsed);
    if (!ranges.length || !e.clipboardData) return false;
    const box = document.createElement("div");
    box.setAttribute(OWN, "1");
    for (const r of ranges) {
      let part: Node = r.cloneContents();
      // chép một mẩu trong đoạn: bọc lại các lớp định dạng quanh nó, không thì mất cỡ / phông / đậm
      for (let el = elementOf(r.commonAncestorContainer); el && !el.matches("[data-seg], p"); el = el.parentElement) {
        const shell = el.cloneNode(false);
        shell.appendChild(part);
        part = shell;
      }
      box.appendChild(part);
    }
    e.clipboardData.setData("text/html", box.outerHTML);
    e.clipboardData.setData("text/plain", this.all ? this.segs.map((s) => s.innerText).join("\n") : String(window.getSelection() ?? ""));
    e.preventDefault();
    return true;
  }

  private paste(data: DataTransfer): void {
    const items = readClipboard(data);
    if (items.length) this.command("dán", () => this.insert(items));
    else if (data.files.length) this.hooks.say("Chưa chèn được hình vào văn bản ở đây");
  }

  private drop(e: DragEvent): void {
    e.preventDefault();
    const at = fromPoint(e.clientX, e.clientY);
    if (!e.dataTransfer || !at || !elementOf(at.startContainer)?.closest("[data-seg]")) return;
    this.select(at);
    this.paste(e.dataTransfer);
  }

  private insert(items: PastedPara[]): void {
    if (this.all || !this.live()?.collapsed) this.erase();
    const at = this.live();
    const p = this.para();
    if (!at || !p) return;
    const model = elementOf(at.startContainer)?.closest<HTMLElement>("span[data-pid]") ?? p.querySelector<HTMLElement>("span[data-pid]");
    const rest = document.createRange();
    rest.setStart(at.startContainer, at.startOffset);
    rest.setEnd(p, p.childNodes.length);
    const tail = rest.extractContents();
    const blank = !textOf(p);
    if (blank && !textOf(tail)) tail.querySelectorAll("br").forEach((x) => x.remove());
    const made = new Map<string, string>();   // danh sách của nguồn → danh sách trong văn bản này
    let to = p;
    items.forEach((it, k) => {
      if (k > 0) {
        const next = p.cloneNode(false) as HTMLElement;
        delete next.dataset.id;
        to.after(next);
        to = next;
      }
      if (!it.inline && (k > 0 || blank)) this.shape(to, it, made);
      for (const run of it.runs) to.append(...pieces(run, model));
    });
    const end = length(to);
    to.append(tail);
    for (let x: Element | null = p; x; x = x === to ? null : x.nextElementSibling) tidy(x as HTMLElement);
    const caret = document.createRange();
    caret.setStart(...place(to, end));
    this.select(caret);
  }

  /** Định dạng đoạn của thứ được dán: danh sách nhận từ nguồn; chép trong chính trang giấy thì giữ cả căn lề, giãn dòng, thụt lề. */
  private shape(p: HTMLElement, it: PastedPara, made: Map<string, string>): void {
    if (it.align) { p.dataset.align = it.align; p.style.textAlign = it.align; }
    if (it.line) { p.dataset.line = it.line; p.style.lineHeight = lineHeight(Number(it.line) || 1); }
    if (it.list) {
      const known = it.list.num && listDef(this.doc, it.list.num) ? it.list.num : null;
      const key = it.list.num ?? it.list.kind;
      const num = known ?? made.get(key) ?? (this.kindOf(p) === it.list.kind ? p.dataset.num! : this.listNear([p], it.list.kind));
      made.set(key, num);
      this.enter(p, num, Math.min(MAX_LEVEL, it.list.level));
    } else if (it.indent !== undefined) {   // chép từ trang giấy: đoạn nguồn không thuộc danh sách
      this.leave(p);
      p.dataset.indent = it.indent;
      p.style.marginLeft = `${Number(it.indent) || 0}pt`;
    }
  }

  /** Xoá thứ đang chọn; đang chọn cả văn bản ⇒ còn lại một đoạn trống trong mỗi vùng. */
  private erase(): void {
    if (!this.all) {
      document.execCommand("delete");
      return;
    }
    for (const seg of this.segs) {
      const p = seg.firstElementChild as HTMLElement | null;
      if (!p) continue;
      seg.replaceChildren(p);
      const keep = p.querySelector<HTMLElement>("span[data-pid]")?.cloneNode(false) ?? null;
      p.replaceChildren(...(keep ? [keep] : []));
      if (p.dataset.num) this.leave(p);
      tidy(p);
    }
    this.setAll(false);
    const first = document.createRange();
    first.setStart(...place(this.segs[0].firstElementChild ?? this.segs[0], 0));
    this.select(first);
  }

  // ── Hoàn tác ──

  private saw(records: MutationRecord[]): void {
    let any = false;
    for (const r of records) {
      const seg = elementOf(r.target)?.closest<HTMLElement>("[data-seg]");
      if (!seg || !this.html.has(seg) || (r.type === "attributes" && r.target === seg)) continue;   // tiện ích của trình duyệt hay gắn kiểu vào chính vùng sửa
      this.touched.add(seg);
      this.seen.delete(seg);
      any = true;
    }
    if (!any) return;
    this.undone = [];
    this.changed();
  }

  /** Sắp có thay đổi loại `kind`: cùng một mạch gõ thì gộp vào bước hoàn tác đang mở, không thì khép bước cũ. */
  private open(kind: string, space = false): void {
    this.saw(this.watcher.takeRecords());
    const now = Date.now();
    if (this.touched.size && (kind !== this.kind || now - this.last > PAUSE || (space && now - this.start > LONG))) this.close();
    if (!this.touched.size) {
      this.before = this.caret();
      this.start = now;
    }
    this.kind = kind;
    this.last = now;
  }

  private close(): void {
    this.saw(this.watcher.takeRecords());
    const changes = [...this.touched].map((seg) => ({ seg, was: this.html.get(seg)!, now: seg.innerHTML })).filter((c) => c.was !== c.now);
    this.touched.clear();
    if (!changes.length) return;
    for (const c of changes) this.html.set(c.seg, c.now);
    this.done.push({ changes, before: this.before, after: this.caret(), weight: changes.reduce((n, c) => n + c.was.length + c.now.length, 0) });
    let total = this.done.reduce((n, s) => n + s.weight, 0);
    while (this.done.length > MAX_STEPS || (total > MAX_WEIGHT && this.done.length > 1)) total -= this.done.shift()!.weight;
  }

  private travel(from: Step[], to: Step[], side: "was" | "now"): void {
    if (this.composing) return;
    this.close();
    const step = from.pop();
    if (!step) return;
    this.setAll(false);
    for (const c of step.changes) {
      c.seg.innerHTML = c[side];
      this.html.set(c.seg, c[side]);
      this.seen.delete(c.seg);
    }
    this.number();
    this.watcher.takeRecords();   // chính mình vừa đặt lại, không phải thay đổi mới
    to.push(step);
    this.put(side === "was" ? step.before : step.after);
    this.changed();
    this.look();
  }

  /** Một lệnh = một bước hoàn tác. `aim`: lệnh làm trên vùng chọn của người dùng (trợ lý viết thì không cần). */
  private command(kind: string, fn: () => void, aim = true): void {
    if (this.composing) return;
    if (aim) {
      const r = this.range();
      if (!r && !this.all) return;
      if (r) this.select(r);
    }
    this.close();
    this.open(kind);
    fn();
    this.settle();
    this.close();
    this.look();
  }

  /** Dọn sau mỗi thay đổi: đoạn nào cũng có mã riêng, số thứ tự đúng. */
  private settle(): void {
    const owner = new Map<string, HTMLElement>();
    const fresh = (p: HTMLElement) => { p.dataset.id = `n${(this.fresh += 1)}`; };
    for (const p of this.sheet.querySelectorAll<HTMLElement>("[data-seg] > *")) {
      const id = p.dataset.id;
      const twin = id ? owner.get(id) : undefined;
      if (!id) fresh(p);
      else if (!twin) owner.set(id, p);
      else if (!textOf(twin) && textOf(p)) {   // Enter ở ĐẦU đoạn: trình duyệt chép đoạn trống lên trên ⇒ mã gốc theo chữ, không theo chỗ trống
        fresh(twin);
        owner.set(id, p);
      } else fresh(p);
    }
    this.number();
    this.saw(this.watcher.takeRecords());
  }

  private changed(): void {
    this.sheet.dispatchEvent(new CustomEvent(CHANGED));
    this.hooks.change();
  }

  // ── Vùng chọn ──

  private live(): Range | null {
    const sel = window.getSelection();
    const r = sel?.rangeCount ? sel.getRangeAt(0) : null;
    return r && elementOf(r.commonAncestorContainer)?.closest("[data-seg]") && this.sheet.contains(r.commonAncestorContainer) ? r : null;
  }

  private look(): void {
    const r = this.live();
    if (r) this.picked = r.cloneRange();
    if (this.size && r && this.size.at !== JSON.stringify(this.caret())) this.size = null;
    const at = this.range();
    const el = at ? elementOf(firstText(at)) : null;
    if (!el || !at) return;
    const css = getComputedStyle(el);
    const p = this.para();
    const active = r !== null;
    const has = (cmd: string, own: boolean) => (active ? document.queryCommandState(cmd) : own);
    const next: PenState = {
      font: css.fontFamily.split(",")[0].trim().replace(/^["']|["']$/g, ""), sz: this.size?.pt ?? Math.round(Number.parseFloat(css.fontSize) * 0.75 * 2) / 2, color: css.color,
      b: has("bold", Number(css.fontWeight) >= 600), i: has("italic", css.fontStyle === "italic"), u: has("underline", !!el.closest('[style*="underline"]')),
      align: (p?.dataset.align as WordAlign) || "left", line: Number(p?.dataset.line) || 0, list: p ? this.kindOf(p) : "",
      some: this.all || !at.collapsed, undo: this.done.length > 0 || this.touched.size > 0, redo: this.undone.length > 0,
    };
    const key = JSON.stringify(next);
    if (key === this.shown) return;
    this.shown = key;
    this.hooks.state(next);
  }

  private select(r: Range): void {
    const sel = window.getSelection();
    if (!sel) return;
    const cur = sel.rangeCount ? sel.getRangeAt(0) : null;
    const same = cur && cur.startContainer === r.startContainer && cur.startOffset === r.startOffset && cur.endContainer === r.endContainer && cur.endOffset === r.endOffset;
    const seg = elementOf(r.startContainer)?.closest<HTMLElement>("[data-seg]");
    if (same && seg?.contains(document.activeElement)) return;   // đặt lại cùng vùng chọn sẽ xoá kiểu đang chờ gõ (⌘B rồi ⌘I)
    seg?.focus({ preventScroll: true });
    sel.removeAllRanges();
    sel.addRange(r);
    this.picked = r.cloneRange();
  }

  private around(seg: HTMLElement): Range {
    const r = document.createRange();
    r.selectNodeContents(seg);
    return r;
  }

  private setAll(on: boolean): void {
    if (this.all === on) return;
    this.all = on;
    this.sheet.classList.toggle("word-all", on);
    if (on) this.select(this.around(elementOf(this.range()?.startContainer ?? null)?.closest<HTMLElement>("[data-seg]") ?? this.segs[0]));
    this.look();
  }

  private para(): HTMLElement | null {
    let el = elementOf(this.range()?.startContainer ?? null);
    if (el?.matches("[data-seg]")) el = (el.children[Math.min(this.range()!.startOffset, el.children.length - 1)] as HTMLElement) ?? null;
    while (el && !el.parentElement?.matches("[data-seg]")) el = el.parentElement;
    return el;
  }

  private paras(): HTMLElement[] {
    const every = [...this.sheet.querySelectorAll<HTMLElement>("[data-seg] > *")];
    const r = this.range();
    if (this.all) return every;
    if (!r) return [];
    const hit = every.filter((p) => r.intersectsNode(p));
    // bôi đen tới ĐẦU đoạn sau (bấm ba lần) không tính đoạn sau
    const last = hit[hit.length - 1];
    if (hit.length > 1 && last.contains(r.endContainer) && this.measure(last, r.endContainer, r.endOffset) === 0) hit.pop();
    return hit;
  }

  private each(fn: (p: HTMLElement) => void): void {
    const ps = this.paras();
    if (ps.length) this.command("lệnh", () => ps.forEach(fn));
  }

  private format(cmd: string, value?: string): void {
    this.command("lệnh", () => this.exec(cmd, value));
  }

  private exec(cmd: string, value?: string): void {
    document.execCommand("styleWithCSS", false, "true");
    if (!this.all) {
      document.execCommand(cmd, false, value);
      return;
    }
    const back = this.range()?.cloneRange();
    const on = document.queryCommandState(cmd);   // bật / tắt đồng loạt theo vùng đang đứng, không đảo từng ô
    for (const seg of this.segs) {
      this.select(this.around(seg));
      if (value !== undefined || document.queryCommandState(cmd) === on) document.execCommand(cmd, false, value);
    }
    if (back) this.select(back);
  }

  private realSize(pt: number): void {
    this.sheet.querySelectorAll<HTMLElement>('font[size="7"], [style*="xxx-large"]').forEach((el) => {
      el.removeAttribute("size");
      el.style.fontSize = `${pt}pt`;
      el.querySelectorAll<HTMLElement>("[style]").forEach((inner) => { if (inner.style.fontSize) inner.style.fontSize = `${pt}pt`; });
    });
  }

  private offset(p: HTMLElement, r: Range): number {
    return this.measure(p, r.startContainer, r.startOffset);
  }

  private measure(p: Node, node: Node, offset: number): number {
    return measure(p, node, offset);
  }

  private caret(): Caret {
    const r = this.range();
    const seg = elementOf(r?.startContainer ?? null)?.closest<HTMLElement>("[data-seg]");
    if (!r || !seg) return null;
    const point = (node: Node, offset: number): Point => {
      const kids = [...seg.children];
      const k = node === seg ? Math.min(offset, kids.length - 1) : kids.findIndex((x) => x.contains(node));
      return { seg: this.segs.indexOf(seg), para: Math.max(0, k), off: node === seg || k < 0 ? 0 : measure(kids[k], node, offset) };
    };
    return { from: point(r.startContainer, r.startOffset), to: point(r.endContainer, r.endOffset) };
  }

  private put(c: Caret): void {
    if (!c) return;
    const at = (x: Point): [Node, number] => {
      const seg = this.segs[x.seg];
      return place(seg.children[Math.min(x.para, seg.children.length - 1)] ?? seg, x.off);
    };
    const r = document.createRange();
    r.setStart(...at(c.from));
    r.setEnd(...at(c.to));
    this.select(r);
    elementOf(r.startContainer)?.scrollIntoView({ block: "nearest" });
  }
}

// ── Vị trí trong một đoạn = số ký tự tính từ đầu đoạn (xuống dòng `<br>` = 1) ──

function measure(root: Node, node: Node, offset: number): number {
  let n = 0;
  const walk = (el: Node): boolean => {
    if (el === node && el.nodeType !== Node.TEXT_NODE && offset === 0) return true;
    let k = 0;
    for (const c of el.childNodes) {
      if (el === node && k === offset) return true;
      if (c.nodeType === Node.TEXT_NODE) {
        if (c === node) {
          n += offset;
          return true;
        }
        n += textOf(c).length;
      } else if (c.nodeName === "BR") {
        if (c === node) return true;
        n += 1;
      } else if (walk(c)) return true;
      k += 1;
    }
    return el === node;
  };
  walk(root);
  return n;
}

function length(p: Node): number {
  return measure(p, p, p.childNodes.length) - (textOf(p) ? 0 : p instanceof Element ? p.querySelectorAll("br").length : 0);
}

function place(root: Node, off: number): [Node, number] {
  let left = off;
  let end: [Node, number] = [root, 0];
  const walk = (el: Node): [Node, number] | null => {
    let k = 0;
    for (const c of el.childNodes) {
      if (c.nodeType === Node.TEXT_NODE) {
        const len = textOf(c).length;
        if (left <= len) return [c, left];
        left -= len;
        end = [c, len];
      } else if (c.nodeName === "BR") {
        if (left === 0) return [el, k];
        left -= 1;
        end = [el, k + 1];
      } else {
        const hit = walk(c);
        if (hit) return hit;
      }
      k += 1;
    }
    return null;
  };
  return walk(root) ?? end;
}

/** Nút chữ đầu tiên của vùng chọn — định dạng hiện trên dải công cụ lấy ở đây (bôi đen từ cuối chữ thường sang chữ đậm ⇒ hiện "đậm"). */
function firstText(r: Range): Node {
  const node = r.startContainer;
  if (r.collapsed || (node.nodeType === Node.TEXT_NODE && r.startOffset < textOf(node).length)) {
    if (node.nodeType === Node.TEXT_NODE || !node.childNodes.length) return node;
    return node.childNodes[Math.min(r.startOffset, node.childNodes.length - 1)];
  }
  const root = r.commonAncestorContainer;
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) if (textOf(n) && r.intersectsNode(n) && n !== node) return n;
  return node;
}

function fromPoint(x: number, y: number): Range | null {
  const at = document.caretPositionFromPoint?.(x, y);
  if (at) {
    const r = document.createRange();
    r.setStart(at.offsetNode, at.offset);
    return r;
  }
  return (document as unknown as { caretRangeFromPoint?: (x: number, y: number) => Range | null }).caretRangeFromPoint?.(x, y) ?? null;
}

function rectOf(r: Range): DOMRect {
  const own = r.getClientRects()[0];
  if (own?.height) return own;
  return (elementOf(r.startContainer) ?? document.body).getBoundingClientRect();   // đoạn trống: trình duyệt không cho khung của con trỏ
}

/** Lượt chữ dán ⇒ các `<span>` theo khuôn lượt chữ tại con trỏ; xuống dòng trong đoạn ⇒ `<br>`. */
function pieces(run: PastedRun, model: HTMLElement | null): Node[] {
  const span = (model?.cloneNode(false) as HTMLElement | undefined) ?? document.createElement("span");
  if (run.b !== undefined) span.style.fontWeight = run.b ? "700" : "400";
  if (run.i !== undefined) span.style.fontStyle = run.i ? "italic" : "normal";
  if (run.u !== undefined) span.style.textDecoration = run.u ? "underline" : "none";
  if (run.sz) span.style.fontSize = `${run.sz}pt`;
  if (run.font) span.style.fontFamily = run.font;
  if (run.color) span.style.color = run.color;
  run.text.split("\n").forEach((part, k) => {
    if (k) span.append(document.createElement("br"));
    if (part) span.append(part);
  });
  return [span];
}

/** Bỏ vỏ rỗng sau khi cắt / ghép; đoạn không còn chữ ⇒ giữ một chỗ gõ (`<br>`) cùng cỡ chữ. */
function tidy(p: HTMLElement): void {
  const spans = [...p.querySelectorAll<HTMLElement>("span")];
  if (textOf(p) || p.querySelector("img")) {
    spans.reverse().forEach((s) => { if (!textOf(s) && !s.querySelector("br, img")) s.remove(); });
    return;
  }
  const keep = (spans[0]?.cloneNode(false) as HTMLElement | undefined) ?? document.createElement("span");
  keep.append(document.createElement("br"));
  p.replaceChildren(keep);
}
