"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, FileText } from "lucide-react";
import { applyAll } from "@/components/blocks/word-apply";
import { collect, SourcesLine } from "@/components/blocks/word-assist";
import { ReviewList } from "@/components/blocks/word-review";
import { loadWord, WordEditor, type WordHandle } from "@/components/blocks/word-editor";
import { useNewDocument } from "@/components/blocks/word-new";
import { CopyButton, Failed, UserBubble, type KbRef } from "@/components/blocks/composer";
import { AskBox } from "@/components/blocks/studio-ask";
import { shortLabel, StudioHome } from "@/components/blocks/studio-home";
import { PanelIcon } from "@/components/icons";
import { ColumnResizer, useColumnWidth } from "@/components/desk/column-width";
import { useDesk } from "@/components/desk/desk-context";
import { useFrameActions, useFrameBack, useFrameTitle } from "@/components/desk/frame-context";
import { useFullFrame } from "@/components/desk/full-frame";
import { useFullScreen, useSolo } from "@/components/desk/solo";
import { AwayToggle, headerBtn, Orb, RailToggle } from "@/components/desk/column";
import { api } from "@/lib/api";
import { newKey } from "@/lib/idempotency";
import type { StudioData } from "@/lib/types";
import { cn } from "@/lib/utils";
import { decodeAssist, writtenSummary, type AssistResult, type AssistSource, type WordData } from "@/lib/word";

/** ``review``: lượt RÀ SOÁT — các chỗ trợ lý thấy sai, người Nhận / Bỏ từng chỗ ngay dưới câu trả lời (chỉ lượt rà gần nhất còn bấm được). */
type Msg = { role: "user" | "agent"; text: string; note?: string; error?: boolean; review?: Pick<AssistResult, "edits" | "checks">; sources?: AssistSource[] };
type DocRef = WordData["documents"][number];

/** Tên loại in hoa giữa trang ("GIẤY ĐỀ NGHỊ TẠM ỨNG") ⇒ tên văn bản; công văn, thư không có dòng này ⇒ rỗng. */
function headline(sheet: HTMLElement): string {
  const p = [...sheet.querySelectorAll<HTMLElement>("[data-seg] > p[data-id]")].find((x) => {
    const t = x.innerText.trim();
    return t.length > 3 && t.length <= 120 && !t.includes("…") && t === t.toLocaleUpperCase("vi") && /\p{L}/u.test(t) && !x.closest("td") && getComputedStyle(x).textAlign === "center"
      && !/CỘNG HÒA XÃ HỘI/.test(t);
  });
  const t = p?.innerText.replace(/\s+/g, " ").trim().toLocaleLowerCase("vi") ?? "";
  return t && t.charAt(0).toLocaleUpperCase("vi") + t.slice(1);
}

const RING = "outline-none focus-visible:ring-2 focus-visible:ring-ring";
const chatMsg = (t: WordData["chat"][number]): Msg => ({ role: t.role, text: t.text, ...(t.note ? { note: t.note } : {}), ...(t.sources ? { sources: t.sources } : {}) });

/** Chờ trình soạn vừa mở xong (trang giấy đã vẽ, tay cầm đã gắn) — tối đa ~3 giây. */
async function ready(handle: React.RefObject<WordHandle | null>): Promise<WordHandle | null> {
  for (let i = 0; i < 60; i++) {
    const h = handle.current;
    if (h?.sheet()?.querySelector("[data-seg]")) return h;
    await new Promise((r) => setTimeout(r, 50));
  }
  return handle.current;
}

/**
 * MÀN VĂN BẢN (29/12/2026 — anh Anh chọn bố cục kiểu ChatGPT / Claude): trang đầu (StudioHome) → trò chuyện với trợ lý bên TRÁI (ẩn được), trang giấy bên PHẢI.
 * Màn dùng trọn khung với bộ màu riêng (`.paper-app`), không có hàng màn ghim. Câu đầu tiên tạo văn bản (`doc.create` server gửi), agent viết thẳng vào trang
 * giấy (`doc.assist` — model chỉ đề xuất chữ cho các đoạn, web áp lên trang) rồi chốt thành một phiên bản; ⌘Z trả lại ngay tại chỗ. Bôi đen một đoạn rồi nhắn
 * ⇒ sửa đúng đoạn đó. Khung hẹp (< 1024px): một ngăn một lúc, nút Trợ lý / Văn bản đổi qua lại.
 */
/** ``initial``: văn bản mở sẵn (mở từ "Văn bản Word", vừa tải lên…) — vào thẳng màn này với văn bản đó và cuộc trò chuyện đã lưu của nó. */
export function StudioBlock({ block, initial }: { block: StudioData; initial?: WordData }) {
  const desk = useDesk();
  const full = useFullFrame();
  const fullScreen = useFullScreen();
  const solo = useSolo();
  const frameActions = useFrameActions();
  const frameTitle = useFrameTitle();
  const frameBack = useFrameBack();
  const [word, setWord] = useState<WordData | null>(initial ?? null);
  const [msgs, setMsgs] = useState<Msg[]>(() => (initial?.chat ?? []).map(chatMsg));
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState<"chat" | "draft">(initial ? "draft" : "chat");
  const [agentHidden, setAgentHidden] = useState(false);   // màn rộng: ẩn cột trợ lý ⇒ văn bản chiếm trọn bề ngang
  const [homeError, setHomeError] = useState("");
  const [docs, setDocs] = useState<DocRef[]>([]);
  const [uploadUrl, setUploadUrl] = useState("");
  const handle = useRef<WordHandle | null>(null);
  const [sources, setSources] = useState<KbRef[]>([]);   // tài liệu kho làm nguồn — gửi kèm MỌI lượt nhắn tới khi bỏ chọn (tối đa 3)
  const chatW = useColumnWidth("word");     // bề ngang ngăn trò chuyện — kéo mép phải như trang Trợ lý, nhớ cho lần sau
  const end = useRef<HTMLDivElement>(null);
  const say = (m: Msg) => setMsgs((x) => [...x, m]);

  const refreshDocs = useCallback(async () => {
    if (!block.doc.home) return;
    const d = await loadWord(block.doc.home, {}).catch(() => null);
    if (d) setDocs(d.documents);
  }, [block.doc.home]);
  useEffect(() => {
    let alive = true;   // tải danh sách lúc mở (cập nhật trạng thái sau khi tải xong, không đồng bộ trong effect)
    if (block.doc.home) void loadWord(block.doc.home, {}).then((d) => { if (alive && d) { setDocs(d.documents); setUploadUrl(d.uploadUrl); } }).catch(() => null);
    return () => { alive = false; };
  }, [block.doc.home]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs.length, busy]);
  useEffect(() => {
    document.body.dataset.tone = "paper";   // bảng chọn, hộp thoại vẽ ngoài cây ⇒ nhận bộ màu của màn (globals.css)
    return () => { delete document.body.dataset.tone; };
  }, []);

  async function openDoc(id: string, title?: string, restore = true): Promise<WordData | null> {
    const data = await loadWord(block.doc.view, { document_id: id });
    if (!data) setHomeError(`Không mở được “${title ?? "văn bản"}”`);
    else setHomeError("");
    setWord(data);
    if (data) {
      setView("draft");
      if (restore) setMsgs(data.chat.map(chatMsg));   // cuộc trò chuyện đã lưu của văn bản này
    }
    return data;
  }

  /** `form`: mẫu người bấm chọn; rỗng ⇒ máy chủ nhận khung thể thức theo lời mô tả (code chọn, AI chỉ viết chữ vào khung). */
  async function createDoc(title: string, form = ""): Promise<WordData | null> {
    const r = await api.command(block.doc.create, { title: title.slice(0, 80), form, brief: form ? "" : title.slice(0, 2000) }, newKey());
    const id = (r.output as { document_id?: unknown } | null)?.document_id;
    if (r.status !== "ok" || typeof id !== "string") {
      setHomeError(r.error || "Không tạo được văn bản mới");
      return null;
    }
    const data = await openDoc(id, title, false);   // văn bản vừa tạo: giữ câu vừa gửi trên khung (chưa có gì đã lưu)
    void refreshDocs();
    return data;
  }

  async function fromForm(f: { key: string; label: string }) {
    if (busy) return;
    setBusy(true);
    try {
      await createDoc(shortLabel(f.label), f.key);
    } catch (e) {
      setHomeError(e instanceof Error ? e.message : "Không tạo được văn bản mới");
    } finally {
      setBusy(false);
    }
  }

  const add = useNewDocument((id, title) => { void openDoc(id, title); void refreshDocs(); });

  /** Nhờ trợ lý viết / sửa. `here`: gọi từ thanh nổi trên trang giấy ⇒ người dùng ở lại trang, kết quả báo ngắn tại chỗ. */
  async function send(raw: string, here = false) {
    const text = raw.trim();
    if (!text || busy) return;
    setBusy(true);
    setHomeError("");
    const fresh = !word;
    if (!fresh) say({ role: "user", text });
    const fail = (why: string) => {
      say({ role: "agent", text: why, error: true });
      if (here) desk.show(why, true);
    };
    try {
      const doc = word ?? (await createDoc(text));
      if (!doc) return;
      if (fresh) setMsgs([{ role: "user", text }]);
      if (!here) setView("chat");
      const h = await ready(handle);
      const root = h?.sheet();
      if (!h || !root) return fail("Trình soạn chưa sẵn sàng — thử lại");
      const { paras, scope } = collect(root, h.range());
      const r = await api.command(block.doc.assist, { document_id: doc.documentId, instruction: text, paragraphs_json: JSON.stringify(paras), scope,
                                                     sources_json: JSON.stringify(sources.map((x) => x.id)) }, newKey());
      if (r.status !== "ok") return fail(r.error || "Trợ lý chưa trả lời được");
      const result = decodeAssist(r.output);
      // đoạn người dùng vừa tự sửa trong lúc trợ lý viết: chữ của người thắng, trợ lý không ghi đè
      const sent = new Map(paras.map((p) => [p.id, p.text]));
      const current = new Map(collect(root, null, Infinity).paras.map((p) => [p.id, p.text]));
      const edits = result.edits.filter((e) => (current.get(e.id) ?? "") === (sent.get(e.id) ?? ""));
      const kept = result.edits.length - edits.length;
      const n = h.write(() => applyAll(root, { edits, additions: result.additions }));
      const named = fresh && n ? headline(root) : "";   // văn bản tạo từ một câu nhờ: lấy tên loại trên giấy làm tên, thay cho câu nhờ
      if (named) h.rename(named);
      if (n) void h.commit("Trợ lý viết").then(refreshDocs);   // chữ đã lên trang ⇒ không bắt người dùng chờ lưu; lưu hỏng thì trình soạn tự báo
      say({
        role: "agent",
        text: result.reply || (n ? "Đã viết vào văn bản." : "Không có gì cần đổi."),
        note: [n ? `${writtenSummary({ ...result, edits })}${scope === "selection" ? " ở phần đang chọn" : ""} · ⌘Z để trả lại` : "",
               kept ? `Giữ nguyên ${kept} đoạn anh/chị vừa tự sửa` : ""].filter(Boolean).join(" · ") || undefined,
        sources: result.sources,
      });
      if (here) desk.show(n ? "Trợ lý đã sửa đoạn này — ⌘Z để trả lại" : result.reply || "Không có gì cần đổi");
    } catch (e) {
      const why = e instanceof Error ? e.message : "Trợ lý chưa trả lời được";
      if (fresh && !handle.current) setHomeError(why);   // hỏng từ lúc tạo: vẫn đang ở trang đầu
      else fail(why);
    } finally {
      setBusy(false);
    }
  }

  const getSheet = useCallback(() => handle.current?.sheet() ?? null, []);
  const write = useCallback((fn: () => void) => handle.current?.write(fn), []);

  /** RÀ SOÁT văn bản đang mở (cả văn bản, hoặc đoạn đang bôi đen): KHÔNG tự ghi — trợ lý chỉ chỉ chỗ sai; người nhận chỗ nào thì chữ đổi trên trang. */
  async function review() {
    if (!word || busy) return;
    setBusy(true);
    setView("chat");   // màn hẹp đang ở "Bản xem" ⇒ sang trò chuyện để thấy tiến độ + thẻ nhận / bỏ (vệt gạch vẫn ở trang khi quay lại)
    setAgentHidden(false);   // màn rộng đang ẩn agent ⇒ hiện lại: thẻ rà soát nằm ở cột agent
    // tích tài liệu tham chiếu ⇒ rà soát kiêm ĐỐI CHIẾU: nói rõ ngay ở lời nhắn (cùng chữ máy chủ lưu vào cuộc trò chuyện)
    say({ role: "user", text: sources.length ? `Rà soát văn bản · đối chiếu ${sources.length} tài liệu` : "Rà soát văn bản" });
    try {
      const h = await ready(handle);
      const root = h?.sheet();
      if (!h || !root) {
        say({ role: "agent", text: "Trình soạn chưa sẵn sàng — thử lại", error: true });
        return;
      }
      const { paras, scope } = collect(root, h.range());
      const r = await api.command(block.doc.assist, { document_id: word.documentId, instruction: "", paragraphs_json: JSON.stringify(paras), scope, mode: "review",
                                                     sources_json: JSON.stringify(sources.map((x) => x.id)) }, newKey());
      if (r.status !== "ok") {
        say({ role: "agent", text: r.error || "Trợ lý chưa rà soát được", error: true });
        return;
      }
      const result = decodeAssist(r.output);
      const n = result.edits.length + result.checks.length;
      say({ role: "agent", text: result.reply || (n ? `Có ${n} chỗ cần xem.` : "Không thấy lỗi cần sửa."),
            note: n ? `Rà soát ${scope === "selection" ? "đoạn đang chọn" : "cả văn bản"}${sources.length ? ` · đối chiếu ${sources.length} tài liệu` : ""} · bấm Nhận để sửa ngay trên văn bản` : undefined,
            review: { edits: result.edits, checks: result.checks }, sources: result.sources });
    } catch (e) {
      say({ role: "agent", text: e instanceof Error ? e.message : "Trợ lý chưa rà soát được", error: true });
    } finally {
      setBusy(false);
    }
  }
  const lastReview = msgs.findLastIndex((m) => !!m.review);

  function home() {
    if (busy) return;
    setWord(null);
    setMsgs([]);
    setHomeError("");
    setView("chat");
    setAgentHidden(false);
    setTimeout(() => void refreshDocs(), 600);   // rời trang giấy thì chữ vừa gõ mới được chốt ⇒ đợi một nhịp rồi đọc lại danh sách
  }

  const framed = full || !!frameBack;
  // ☰ chỉ khi cột danh sách màn không đứng cạnh (cột đã có nút này)
  const rail = full ? <span className={cn("contents", fullScreen && !solo && !desk.canvasMax && !desk.menuAway && "min-[1280px]:hidden")}><RailToggle /></span> : frameBack ? <AwayToggle /> : null;

  if (!word) {
    return <StudioHome block={block} docs={docs} busy={busy} error={homeError} lead={rail} uploading={add.busy} uploadUrl={uploadUrl} sources={sources} setSources={setSources}
                       onAsk={(t) => void send(t)} onForm={(f) => void fromForm(f)} onOpen={(d) => void openDoc(d.id, d.title)}
                       onBlank={() => void add.blank(block.doc.create)} onUpload={(f) => void add.upload(uploadUrl, f)} />;
  }

  const back = frameBack ?? (full ? home : null);
  const showChat = () => { setAgentHidden(false); setView("chat"); };

  const chat = (
    <section aria-label="Trợ lý" style={{ "--chat": chatW.css } as React.CSSProperties}
             className={cn("relative mx-3 mb-3 flex min-h-0 min-w-0 flex-1 flex-col rounded-[18px] bg-surface shadow-[0_1px_4px_rgb(23_22_58/0.1)] @5xl/studio:mr-0 @5xl/studio:w-(--chat) @5xl/studio:max-w-[calc(100%-43rem)] @5xl/studio:flex-none",
                           view === "draft" && "@max-5xl/studio:hidden", agentHidden && "@5xl/studio:hidden")}>
      <ColumnResizer w={chatW} grip className="@5xl/studio:block" />
      <header className="flex h-14 shrink-0 items-center gap-2.5 pr-3 pl-4">
        <Orb busy={busy} size={26} />
        <h2 className="t16 min-w-0 flex-1 truncate">Trợ lý</h2>
        <button type="button" onClick={() => setView("draft")} className={cn("t14m inline-flex h-8 items-center gap-1.5 rounded-lg bg-primary/10 px-2.5 text-primary hover:bg-primary/16 @5xl/studio:hidden", RING)}>
          <FileText className="size-4" aria-hidden />Văn bản
        </button>
        <button type="button" onClick={() => setAgentHidden(true)} aria-label="Ẩn trợ lý" title="Ẩn trợ lý"
                className={cn("hidden size-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground @5xl/studio:grid", RING)}><PanelIcon className="size-5" /></button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-1 pb-4" role="log" aria-live="polite" aria-label="Hội thoại với trợ lý soạn thảo">
        <div className="mx-auto flex w-full max-w-2xl flex-col gap-4">
          {msgs.map((m, i) =>
            m.role === "user" ? <UserBubble key={i} text={m.text} block="" mode="" />
            : m.error ? <Failed key={i} text={m.text} />
            : (
              <div key={i} className="flex flex-col gap-1.5">
                <p className="t14 whitespace-pre-wrap select-text">{m.text}</p>
                {m.note ? <p className="t12 text-muted-foreground">{m.note}</p> : null}
                {m.sources?.length ? <SourcesLine sources={m.sources} /> : null}
                {m.review && m.review.edits.length + m.review.checks.length > 0 ? (
                  i === lastReview
                    ? <ReviewList edits={m.review.edits} checks={m.review.checks} sheet={getSheet} write={write} />
                    : <p className="t12 text-muted-foreground">Lượt rà soát cũ — rà lại để xem trên văn bản hiện tại</p>
                ) : null}
                <div className="-ml-1"><CopyButton text={m.text} /></div>
              </div>
            ))}
          {busy ? (
            <p role="status" className="t14 w-fit animate-[barista-shimmer_1.6s_linear_infinite] bg-[linear-gradient(90deg,var(--muted-foreground)_40%,var(--foreground)_50%,var(--muted-foreground)_60%)] bg-[length:200%_100%] bg-clip-text text-transparent">Đang viết…</p>
          ) : null}
          <div ref={end} />
        </div>
      </div>
      <div className="px-3 pb-3">
        <AskBox placeholder="Nhờ trợ lý sửa…" label="Muốn sửa gì" busy={busy} kb={block.doc.kb_documents} sources={sources} setSources={setSources} onSend={(t) => void send(t)} />
      </div>
    </section>
  );

  return (
    <div className={cn("paper-app @container/studio relative flex min-h-0 flex-1", framed ? "" : "min-h-[min(75vh,680px)] overflow-hidden rounded-xl border border-hairline")}>
      <WordEditor key={word.documentId} initial={word} notify={desk.show} handleRef={handle} onReview={() => void review()} reviewRefs={sources.length}
                  busy={busy} onAsk={(t) => void send(t, true)} trail={frameActions}
                  onTitle={(title) => { setWord((w) => (w ? { ...w, title } : w)); frameTitle(title); void refreshDocs(); }}
                  maximize={framed ? { on: desk.canvasMax, toggle: desk.toggleCanvasMax } : undefined}
                  lead={<>
                    {rail}
                    {back ? <button type="button" onClick={back} disabled={busy} className={headerBtn} aria-label="Quay lại" title="Quay lại"><ChevronLeft className="size-[18px]" /></button> : null}
                  </>}
                  assistant={<AssistantButton onPress={showChat} className={cn("inline-flex", view === "chat" && "@max-5xl/studio:hidden", !agentHidden && "@5xl/studio:hidden")} />}
                  sheetClass={view === "chat" ? "@max-5xl/studio:hidden" : ""} aside={chat} />
    </div>
  );
}

function AssistantButton({ onPress, className }: { onPress: () => void; className: string }) {
  return (
    <button type="button" onClick={onPress} title="Mở trợ lý" aria-label="Trợ lý"
            className={cn("t14m h-9 shrink-0 items-center gap-2 whitespace-nowrap rounded-xl px-2.5 hover:bg-foreground/6", RING, className)}>
      <Orb size={20} /><span className="@max-3xl:hidden">Trợ lý</span>
    </button>
  );
}
