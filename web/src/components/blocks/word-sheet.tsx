"use client";

import { createContext, memo, useContext, useMemo } from "react";
import { datetime } from "@/lib/format";
import {
  type EditedPara, type EditedRun, type Segment, type WordAlign, type WordBlock, type WordCell, type WordData, type WordFormat, type WordPara, type WordRevision,
  type WordRun, type WordTable, DELETED, INSERTED,
} from "@/lib/word";

// ── Trang giấy: vẽ MỘT lần từ mô hình, sau đó trình duyệt giữ nội dung người gõ (React không vẽ lại — memo + key theo phiên bản) ──

const HIGHLIGHT: Record<string, string> = {
  yellow: "#ffff00", green: "#00ff00", cyan: "#00ffff", magenta: "#ff00ff", blue: "#0000ff", red: "#ff0000", darkBlue: "#000080", darkCyan: "#008080",
  darkGreen: "#008000", darkMagenta: "#800080", darkRed: "#800000", darkYellow: "#808000", darkGray: "#808080", lightGray: "#c0c0c0", black: "#000000",
};

function runStyle(f: WordFormat): React.CSSProperties {
  const deco = [f.u ? "underline" : "", f.s ? "line-through" : ""].filter(Boolean).join(" ");
  return {
    fontWeight: f.b ? 700 : 400, fontStyle: f.i ? "italic" : "normal", textDecoration: deco || "none",
    ...(f.sz ? { fontSize: `${f.va ? f.sz * 0.7 : f.sz}pt` } : {}), ...(f.color ? { color: `#${f.color}` } : {}),
    ...(f.font ? { fontFamily: `"${f.font}", "Times New Roman", serif` } : {}), ...(f.hl && HIGHLIGHT[f.hl] ? { backgroundColor: HIGHLIGHT[f.hl] } : {}),
    ...(f.va ? { verticalAlign: f.va === "sup" ? "super" : "sub" } : {}),
  };
}

function paraStyle(p: WordPara): React.CSSProperties {
  const s = p.style;
  const indL = s.indL || p.list?.indL || 0;
  const first = s.indFirst || (p.list?.hang ? -p.list.hang : 0);
  return {
    margin: `${s.spBefore}pt 0 ${s.spAfter}pt`, marginLeft: `${indL}pt`, marginRight: `${s.indR}pt`, textIndent: `${first}pt`,
    textAlign: (s.align || "left") as React.CSSProperties["textAlign"], lineHeight: s.linePt ? `${s.linePt}pt` : (s.line ?? 1) * 1.17,
    whiteSpace: "pre-wrap", overflowWrap: "anywhere", tabSize: "36pt", minHeight: "1em",
    ...(p.list ? { "--hang": `${Math.max(0, -first)}pt` } : {}),   // bề ngang chỗ đặt số / dấu đầu dòng
    ...(s.rule ? { borderBottom: "0.75pt solid #000", minHeight: 0, lineHeight: 0.4 } : {}),
  };
}

// ── Thay đổi có theo dõi (ADR 0292): vẽ như Word — chữ thêm gạch chân, chữ xoá gạch ngang, mỗi người sửa một màu; di chuột thấy ai sửa, lúc nào ──

const REV_COLORS = ["#B3261E", "#1B5FAA", "#7A3E9D", "#18794E", "#A15C07", "#B0306A"];
export type RevInfo = { byId: Map<string, WordRevision>; color: (author: string) => string };
const RevContext = createContext<RevInfo>({ byId: new Map(), color: () => REV_COLORS[0] });

export function revInfo(revisions: WordRevision[]): RevInfo {
  const byId = new Map(revisions.map((r) => [r.id, r]));
  const authors = [...new Set(revisions.map((r) => r.author))];
  return { byId, color: (a) => REV_COLORS[Math.max(0, authors.indexOf(a)) % REV_COLORS.length] };
}

export function when(iso: string): string {
  return iso && !Number.isNaN(Date.parse(iso)) ? datetime(iso) : "";
}

function revTitle(r: WordRevision | undefined, fallback: string): string {
  if (!r) return fallback;
  const label = r.label || fallback;
  return [label.charAt(0).toUpperCase() + label.slice(1), r.author || "Không rõ người sửa", when(r.date)].filter(Boolean).join(" · ");
}

export function revStyle(kind: string, color: string): React.CSSProperties {
  if (DELETED.has(kind)) return { color, textDecoration: "line-through", textDecorationColor: color };
  if (INSERTED.has(kind)) return { color, textDecoration: "underline", textDecorationColor: color };
  return {};
}

function Runs({ p }: { p: WordPara }) {
  const info = useContext(RevContext);
  if (!p.runs.length && !p.mark) return <span data-pid={p.id} data-src={0} style={runStyle(p.base)}><br /></span>;   // đoạn trống: giữ chiều cao + cỡ chữ để gõ
  const mark = p.mark ? info.byId.get(p.mark.rev) : undefined;
  return (
    <>
      {p.runs.map((r, i) => {
        if (r.img !== null) return <Img key={i} r={r} />;
        const rev = r.rev ? info.byId.get(r.rev) : undefined;
        const fmt = !r.rev && r.revFmt ? info.byId.get(r.revFmt) : undefined;
        const color = info.color((rev ?? fmt)?.author ?? "");
        return (
          <span key={i} data-pid={p.id} data-src={r.src} data-rev={r.rev || r.revFmt || undefined}
            title={r.rev ? revTitle(rev, "Thay đổi") : fmt ? revTitle(fmt, "Đổi định dạng") : undefined}
            style={{ ...runStyle(r), ...(r.rev ? revStyle(r.revKind, color) : {}), ...(fmt ? { outline: `1px dotted ${color}`, outlineOffset: "1px" } : {}) }}>
            {r.text}
          </span>
        );
      })}
      {p.mark ? <span title={revTitle(mark, "Đổi dấu xuống dòng")} style={{ color: info.color(mark?.author ?? ""), fontFamily: "Arial, sans-serif" }}>¶</span> : null}
    </>
  );
}

function Img({ r }: { r: WordRun }) {
  const size = { width: r.w ? `${r.w}pt` : undefined, height: r.h ? `${r.h}pt` : undefined, maxWidth: "100%" };
  // eslint-disable-next-line @next/next/no-img-element -- ảnh nhúng sẵn trong file Word (data URI), không qua trình tối ưu ảnh
  if (r.img) return <img src={r.img} alt="" style={size} />;
  return <span style={{ ...size, display: "inline-block", minWidth: "24pt", minHeight: "18pt", border: "1px dashed #a1a1aa", color: "#71717a", fontSize: "9pt", textAlign: "center" }}>Hình</span>;
}

/** Đoạn mang sẵn thuộc tính của nó (`data-…`): trình duyệt chép theo khi bấm Enter, bộ đọc so với bản gốc để biết người sửa đổi gì. */
function Para({ p }: { p: WordPara }) {
  const s = p.style;
  return (
    <p data-id={p.id} data-align={s.align || "left"} data-line={s.linePt ? undefined : s.line ?? 1} data-indent={s.indL} data-num={p.list?.num || undefined}
       data-level={p.list?.num ? p.list.level : undefined} data-label={p.list?.label || undefined} className={p.list?.label ? "word-li" : undefined} style={paraStyle(p)}>
      <Runs p={p} />
    </p>
  );
}

type Group = { kind: "seg"; paras: WordPara[] } | { kind: "locked"; p: WordPara } | { kind: "table"; t: WordTable };

function groups(blocks: WordBlock[]): Group[] {
  const out: Group[] = [];
  for (const b of blocks) {
    if (b.t === "table") out.push({ kind: "table", t: b });
    else if (b.locked) out.push({ kind: "locked", p: b });
    else {
      const last = out[out.length - 1];
      if (last?.kind === "seg") last.paras.push(b);
      else out.push({ kind: "seg", paras: [b] });
    }
  }
  return out;
}

function Blocks({ blocks, editable }: { blocks: WordBlock[]; editable: boolean }) {
  return (
    <>
      {groups(blocks).map((g, i) => {
        if (g.kind === "table") return <Table key={i} t={g.t} editable={editable} />;
        if (g.kind === "locked") {
          const changed = Boolean(g.p.mark) || g.p.runs.some((r) => r.rev || r.revFmt);   // vạch đậm bên lề như Word đánh dấu dòng có thay đổi
          return (
            <div key={i} title={changed ? "Có thay đổi theo dõi — nhận hoặc bỏ ở nút “Thay đổi” rồi mới sửa chữ đoạn này" : `Chỉ xem: ${g.p.locked}`}
              style={changed ? { position: "relative" } : { boxShadow: "-3px 0 0 #e4e4e7" }}>
              {changed ? <span aria-hidden style={{ position: "absolute", left: "-14pt", top: 2, bottom: 2, width: 2, background: "#52525b" }} /> : null}
              <Para p={g.p} />
            </div>
          );
        }
        return (
          <div key={i} data-seg={g.paras.map((p) => p.id).join(",")} contentEditable={editable} suppressContentEditableWarning spellCheck={false}
            style={{ outline: "none" }}>
            {g.paras.map((p) => <Para key={p.id} p={p} />)}
          </div>
        );
      })}
    </>
  );
}

function Table({ t, editable }: { t: WordTable; editable: boolean }) {
  const total = t.cols.reduce((a, b) => a + b, 0) || 1;   // cột luôn là tỷ lệ của bảng ⇒ màn điện thoại bảng co theo, không tràn trang
  const line = (on: boolean) => (on ? "1px solid #000" : "1px dotted var(--cell-line, transparent)");   // ô không viền: nét chấm mờ chỉ hiện khi rê chuột / đang sửa bảng đó (không có trong file)
  return (
    <table className="hover:[--cell-line:#d4d4d8] focus-within:[--cell-line:#d4d4d8]" style={{ borderCollapse: "collapse", tableLayout: t.cols.length ? "fixed" : "auto", margin: t.wPct ? 0 : "0 0 0 -5.4pt",
      ...(t.wPct ? { width: `${t.wPct}%` } : t.cols.length ? { width: `${total}pt`, maxWidth: "calc(100% + 10.8pt)" } : {}) }}>
      {t.cols.length > 0 && <colgroup>{t.cols.map((w, i) => <col key={i} style={{ width: `${(w / total) * 100}%` }} />)}</colgroup>}
      <tbody>
        {t.rows.map((r, i) => (
          <tr key={i}>
            {r.cells.map((c: WordCell, j) => (
              <td key={j} colSpan={c.span} rowSpan={c.rowspan}
                style={{ border: line(c.borders ?? t.borders), padding: "0 5.4pt", verticalAlign: c.valign === "center" ? "middle" : c.valign || "top", backgroundColor: c.fill ? `#${c.fill}` : undefined }}>
                <Blocks blocks={c.blocks} editable={editable} />
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Trang giấy. React vẽ đúng một lần cho mỗi mô hình; gõ / định dạng / dán / hoàn tác do `WordPen` lo trên chính các phần tử này. */
export const Sheet = memo(function Sheet({ data, sheetRef }: { data: WordData; sheetRef: React.RefObject<HTMLDivElement | null> }) {
  const pg = data.page;
  const info = useMemo(() => revInfo(data.revisions), [data.revisions]);
  return (
    <div ref={sheetRef} className="word-sheet mx-auto"
      style={{ width: `${pg.w}pt`, minHeight: `${Math.min(pg.h, 1200)}pt`, padding: `${pg.mt}pt ${pg.mr}pt ${pg.mb}pt ${pg.ml}pt`, background: "#fff", color: "#000",
        borderRadius: "3px", boxShadow: "0 0 0 .5px rgb(0 0 0 / .08), 0 1px 2px rgb(0 0 0 / .05), 0 10px 28px rgb(0 0 0 / .08)", fontFamily: '"Times New Roman", serif', fontSize: "11pt", boxSizing: "border-box" }}>
      <style>{`.word-sheet p.word-li::before{content:attr(data-label);display:inline-block;min-width:var(--hang,0);padding-right:.35em;box-sizing:border-box;text-indent:0;white-space:pre}
.word-sheet ::selection{background:#b3d7ff;color:inherit} .word-sheet.word-all [data-seg]{background:#b3d7ff}
.word-fluid .word-sheet{width:auto!important;min-height:100%!important;padding:20px 18px 48px!important;box-shadow:none!important;border-radius:0!important}`}</style>
      <style>{`.word-sheet [data-id].word-flash{animation:word-flash 1.6s ease-out} @keyframes word-flash{0%{background:#fde68a}100%{background:transparent}}`}</style>
      <RevContext.Provider value={info}><Blocks blocks={data.blocks} editable={data.editable} /></RevContext.Provider>
    </div>
  );
});

/** Cuộn tới đoạn / bảng mang mã ``id`` và nháy nền một lần (bấm một thay đổi / ghi chú trong danh sách). */
export function focusBlock(sheet: HTMLElement | null, id: string) {
  if (!sheet || !id) return;
  const el = sheet.querySelector<HTMLElement>(`[data-id="${CSS.escape(id)}"]`) ?? sheet.querySelector<HTMLElement>(`[data-id^="${CSS.escape(id)}."]`);
  if (!el) return;
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  el.classList.remove("word-flash");
  void el.offsetWidth;
  el.classList.add("word-flash");
}

/** Vùng sửa bị xoá sạch ⇒ trả lại một đoạn trống để còn chỗ gõ. */
export function keepParagraph(target: EventTarget) {
  const seg = target instanceof Element ? target.closest<HTMLElement>("[data-seg]") : null;
  if (seg && !seg.querySelector("p, div")) {
    const p = document.createElement("p");
    p.appendChild(document.createElement("br"));
    while (seg.firstChild) p.insertBefore(seg.firstChild, p.firstChild);
    seg.appendChild(p);
  }
}

// ── Đọc lại trang giấy sau khi người sửa ──

type Inherit = { pid: string; src: number; b: boolean; i: boolean; u: boolean };

function inherit(el: HTMLElement, from: Inherit): Inherit {
  const next = { ...from };
  const tag = el.tagName;
  if (tag === "B" || tag === "STRONG") next.b = true;
  if (tag === "I" || tag === "EM") next.i = true;
  if (tag === "U") next.u = true;
  const st = el.style;
  if (st.fontWeight) next.b = st.fontWeight === "bold" || Number(st.fontWeight) >= 600;
  if (st.fontStyle) next.i = st.fontStyle === "italic" || st.fontStyle === "oblique";
  const deco = st.textDecorationLine || st.textDecoration;
  if (deco) next.u = deco.includes("underline");
  if (el.dataset.src !== undefined && el.dataset.pid !== undefined) {
    next.pid = el.dataset.pid;
    next.src = Number.parseInt(el.dataset.src, 10);
    if (!Number.isFinite(next.src)) next.src = -1;
  }
  return next;
}

/** Màu CSS (`rgb(…)` / `#rrggbb`) ⇒ sáu chữ số hex viết hoa; không đọc được ⇒ rỗng. */
function hexColor(css: string): string {
  const m = css.match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)/);
  if (m) return [m[1], m[2], m[3]].map((n) => Number(n).toString(16).padStart(2, "0")).join("").toUpperCase();
  return /^#[0-9a-fA-F]{6}$/.test(css) ? css.slice(1).toUpperCase() : "";
}

function readPara(el: HTMLElement): EditedRun[] {
  const runs: EditedRun[] = [];
  let endsWithBr = false;
  const walk = (node: Node, from: Inherit) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = (node.textContent ?? "").replace(/ /g, " ").replace(/\r/g, "");
      if (text) {
        // Cỡ / màu / phông = thứ ĐANG HIỂN THỊ của chữ: trình duyệt hay bỏ hẳn thuộc tính khi người chọn trùng giá trị kế thừa (vd chọn đen trên trang
        // chữ đen ⇒ không còn ghi màu) — đọc kiểu đã tính mới biết. Chỉ số trên / dưới vẽ nhỏ đi nên không đọc cỡ.
        const cs = node.parentElement ? getComputedStyle(node.parentElement) : null;
        const sz = cs && cs.verticalAlign !== "super" && cs.verticalAlign !== "sub" ? Math.round(Number.parseFloat(cs.fontSize) * 0.75 * 2) / 2 : 0;
        const font = cs ? cs.fontFamily.split(",")[0].trim().replace(/^["']|["']$/g, "") : "";
        runs.push({ pid: from.pid, src: from.src, text, b: from.b, i: from.i, u: from.u, sz: sz > 0 ? sz : null, color: (cs && hexColor(cs.color)) || null, font: font || null });
        endsWithBr = false;
      }
      return;
    }
    if (!(node instanceof HTMLElement)) return;
    if (node.tagName === "BR") {
      runs.push({ pid: from.pid, src: from.src, text: "\n", b: from.b, i: from.i, u: from.u });
      endsWithBr = true;
      return;
    }
    if (node.tagName === "IMG") return;
    const next = inherit(node, from);
    node.childNodes.forEach((c) => walk(c, next));
  };
  walk(el, { pid: "", src: -1, b: false, i: false, u: false });
  if (endsWithBr) runs.pop();   // <br> cuối đoạn là chỗ giữ dòng của trình duyệt, không phải xuống dòng người gõ
  return runs;
}

const ALIGNS: WordAlign[] = ["left", "center", "right", "justify"];

/** Một vùng sửa của trang giấy ⇒ dãy đoạn như người dùng đang thấy. */
export function readSegment(seg: HTMLElement): Segment {
  const paras: EditedPara[] = [];
  const num = (v: string | undefined) => (v !== undefined && Number.isFinite(Number(v)) ? Number(v) : null);
  seg.childNodes.forEach((n) => {
    if (n instanceof HTMLElement) {
      const { id, align, line, indent, num: list, level } = n.dataset;
      paras.push({
        id: id ?? null, runs: readPara(n), align: ALIGNS.includes(align as WordAlign) ? (align as WordAlign) : null, line: num(line), indent: num(indent),
        // danh sách không rõ mã (đánh số kiểu lạ trong file): để nguyên như bản gốc
        list: list ? { num: list, level: num(level) ?? 0 } : n.dataset.label ? undefined : null,
      });
    } else if (n.nodeType === Node.TEXT_NODE && (n.textContent ?? "").trim()) {
      paras.push({ id: null, runs: [{ pid: "", src: -1, text: n.textContent ?? "", b: false, i: false, u: false }] });
    }
  });
  return { ids: (seg.dataset.seg ?? "").split(",").filter(Boolean), paras };
}
