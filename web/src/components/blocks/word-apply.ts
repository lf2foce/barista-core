import { type LineLook, lineLook, splitParagraphs, type AssistResult } from "@/lib/word";

// Đặt chữ trợ lý đề xuất lên TRANG GIẤY (trình soạn tự lưu như chữ người gõ). Dùng chung: màn Soạn thảo (studio) và rà soát (word-review).

const BODY = "[Nội dung]";   // chỗ viết nội dung trong khung thể thức (máy chủ: word/forms.py)

/** Đặt chữ mới cho một đoạn trên trang giấy: giữ định dạng của lượt chữ đầu (mã nguồn + kiểu), bỏ phần còn lại. */
export function setText(p: HTMLElement, text: string) {
  const first = p.querySelector<HTMLElement>("span[data-pid]");
  const span = first ? (first.cloneNode(false) as HTMLElement) : document.createElement("span");
  span.textContent = text;
  p.replaceChildren(span);
}

/** Đoạn MỚI ngay sau ``ref`` (chép định dạng đoạn + lượt chữ đầu của ``model``; bỏ mã ⇒ lúc lưu là đoạn mới). */
export function newParaAfter(ref: HTMLElement, model: HTMLElement, text: string): HTMLElement {
  const p = model.cloneNode(false) as HTMLElement;
  delete p.dataset.id;
  const first = model.querySelector<HTMLElement>("span[data-pid]");
  const span = first ? (first.cloneNode(false) as HTMLElement) : document.createElement("span");
  span.textContent = text;
  p.appendChild(span);
  ref.after(p);
  return p;
}

/** Đoạn trợ lý viết mới: định dạng theo LOẠI DÒNG (``lineLook``), không theo đoạn được chép — sau tên điều in đậm là nội dung chữ thường. */
function dress(p: HTMLElement, look: LineLook) {
  const span = p.querySelector<HTMLElement>("span");
  if (!span) return;
  span.style.fontWeight = look.b ? "700" : "400";
  span.style.fontStyle = look.i ? "italic" : "normal";
  if (!look.center) return;
  p.dataset.align = "center";
  p.style.textAlign = "center";
}

/** Áp TẤT CẢ đề xuất lên trang giấy (màn "Soạn": agent viết thẳng, người hoàn tác bằng phiên bản) — cùng cách đặt chữ / thêm đoạn như "Áp dụng". Trả số mục đã áp. */
export function applyAll(root: HTMLElement, result: Pick<AssistResult, "edits" | "additions">): number {
  const find = (id: string) => root.querySelector<HTMLElement>(`[data-seg] > p[data-id="${CSS.escape(id)}"]`);
  let n = 0;
  for (const e of result.edits) {
    const p = find(e.id);
    if (!p) continue;
    const [head, ...rest] = splitParagraphs(e.text);
    const fresh = !e.before.trim() || e.before.trim() === BODY;   // chỗ trống để viết nội dung; đoạn đã có chữ thì giữ định dạng của người viết
    const model = p.cloneNode(true) as HTMLElement;
    const page = !root.querySelector("table");   // trang trắng: chưa có khung thể thức, trợ lý tự viết cả tên văn bản
    setText(p, head);
    if (fresh) dress(p, lineLook(head, page));
    flash(p);
    let tail = p;
    for (const line of rest) {
      tail = newParaAfter(tail, model, line);
      if (fresh) dress(tail, lineLook(line, page));
      flash(tail);
    }
    n += 1;
  }
  const tail = new Map<string, HTMLElement>();
  const page = !root.querySelector("table");
  for (const a of result.additions) {
    const ref = tail.get(a.after) ?? find(a.after);
    const model = find(a.after) ?? ref;
    if (!ref || !model) continue;
    let last = ref;
    for (const line of splitParagraphs(a.text)) {
      last = newParaAfter(last, model, line);
      dress(last, lineLook(line, page));
      flash(last);
    }
    tail.set(a.after, last);
    n += 1;
  }
  return n;
}

export function flash(el: HTMLElement) {
  el.animate([{ backgroundColor: "#fef08a" }, { backgroundColor: "transparent" }], { duration: 1600 });
}
