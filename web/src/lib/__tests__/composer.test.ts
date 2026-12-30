import { describe, expect, it } from "vitest";
import { applyComposeEvent, currentOverflow, groupSteps, liveTurn, overflowActions, paperOf, pickDocs, retryTarget, splitPlaceholders, startBody } from "../composer";
import { decodePage } from "../decode";

describe("composer", () => {
  it("bản tạm được thay theo luồng, dừng thì bỏ, không ghi đè bản đã lưu", () => {
    const part = { type: "preview", blocks: [{ id: "b1", type: "heading", text: "Góc" }] };
    const first = applyComposeEvent(liveTurn("soạn"), part);
    expect(first.preview[0].text).toBe("Góc");
    expect(first.blocks).toBeNull();
    const next = applyComposeEvent(first, { type: "preview", blocks: [{ ...part.blocks[0], text: "Góc đọc" }] });
    expect(next.preview.map(b => b.text)).toEqual(["Góc đọc"]);
    expect(applyComposeEvent(next, { type: "done", status: "stopped" }).preview).toEqual([]);
    expect(applyComposeEvent(next, { type: "error" }).preview).toEqual([]);
    const saved = applyComposeEvent(next, { type: "blocks", blocks: next.preview });
    expect(saved.preview).toEqual([]);
    expect(applyComposeEvent(saved, part)).toBe(saved);
  });

  it("tách chỗ giữ cần số liệu", () => {
    expect(splitPlaceholders("Có [cần số liệu: số căn] căn.")).toEqual([
      { text: "Có ", hole: false },
      { text: "[cần số liệu: số căn]", hole: true },
      { text: " căn.", hole: false },
    ]);
  });

  it("giải mã khối composer dung thứ, khối con có trang bảng", () => {
    const page = decodePage({
      kind: "card", title: "Bản", blocks: [
        { type: "composer", session_id: "s1", kind: "slides", brief: "x", brand: { color: "zz", logo: "javascript:alert(1)" },
          blocks: [{ id: "b1", type: "data", origin: "data", page: { kind: "table", columns: [{ key: "a", label: "A", format: "number" }], rows: [{ id: "0", a: 3 }] } },
                   { id: "b2", type: "paragraph", text: "Chào", flags: ["Số “9”…"] }] },
        { type: "text", markdown: "dự phòng" },
      ],
    });
    if (page.kind !== "card") throw new Error("card");
    const c = page.blocks[0];
    if (c.type !== "composer") throw new Error("composer");
    expect(c.brand.color).toBe("1F4E79");
    expect(c.brand.logo).toBe("");
    expect(c.blocks[0].page?.rows.length).toBe(1);
    expect(c.blocks[1].flags).toHaveLength(1);
    expect(c.stats.flagged).toBe(0);
  });

  it("giải mã bố cục tờ giới thiệu: phần lạ bị bỏ, khối có chỗ đứng + đoạn chữ, lần chia sẻ", () => {
    const page = decodePage({
      kind: "card", title: "Tờ", blocks: [{
        type: "composer", session_id: "s1", kind: "brochure",
        blocks: [{ id: "b1", type: "image", slot: "cover", document_id: "d1", caption: "Phối cảnh" },
                 { id: "b2", type: "data", slot: "tiles", page: { kind: "table", columns: [], rows: [] }, texts: [{ title: "Chính sách", text: "Chiết khấu 2%" }, { title: "x", text: "" }] }],
        layout: { template: "brochure", templates: [{ key: "brochure", label: "Tờ giới thiệu", about: "Bìa ảnh" }], slots: [{ key: "cover", label: "Bìa" }],
                  sections: [{ kind: "cover", style: "hero", hero: "b1", text: [] },
                             { kind: "tiles", cols: 9, items: [{ block: "b2", label: "Căn còn bán", value: "12" }], ids: ["b2"] },
                             { kind: "columns", cols: 2, columns: [["b3"], []] }, { kind: "sau-nay" },
                             { kind: "footer", ids: ["b4"], lines: { b4: ["Chuyên viên: An", 7] } }] },
        document_kind: "compose.piece",
      }],
    });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    const c = page.blocks[0];
    expect(c.blocks[0]).toMatchObject({ slot: "cover", document_id: "d1" });
    expect(c.blocks[1].texts).toEqual([{ title: "Chính sách", text: "Chiết khấu 2%" }]);
    expect(c.layout.template).toBe("brochure");
    expect(c.layout.sections.map((x) => x.kind)).toEqual(["cover", "tiles", "columns", "footer"]);   // loại lạ bỏ qua, không vỡ
    expect(c.layout.sections[3]).toMatchObject({ lines: { b4: ["Chuyên viên: An", "7"] } });
    const tiles = c.layout.sections[1];
    expect(tiles.kind === "tiles" && tiles.cols).toBe(4);                                   // chặn số cột ngoài khoảng
    expect(c.document_kind).toBe("compose.piece");
  });

  it("bản soạn cũ (không bố cục, không chia sẻ) ⇒ mặc định rỗng", () => {
    const page = decodePage({ kind: "card", title: "Cũ", blocks: [{ type: "composer", session_id: "s", blocks: [{ id: "b1", type: "paragraph", text: "x" }] }] });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    expect(page.blocks[0].layout).toEqual({ template: "", templates: [], slots: [], sections: [], html: "" });
    expect(page.blocks[0].document_kind).toBe("");
    expect(page.blocks[0].blocks[0].slot).toBe("");
  });

  it("ấn phẩm gắn hồ sơ (0249): hồ sơ / khách / công thức / mẫu + định dạng theo loại; bản cũ thiếu ⇒ rỗng", () => {
    const page = decodePage({
      kind: "card", title: "Ấn phẩm", blocks: [{
        type: "composer", session_id: "s", kind: "flyer", from_record: true,
        subject: { kind: "orderdesk.order", id: "o1", label: "DH-1 · Tư vấn" }, customer: { kind: "crm.lead", id: "l1", label: "Khách Một" },
        recipes: [{ key: "demo_order", label: "Tờ rơi một đơn", piece: "flyer", needs_subject: true, customer: true }, { label: "thiếu khoá" }],
        kinds: [{ key: "flyer", label: "Tờ rơi", templates: [{ key: "flyer", label: "Tờ rơi" }], formats: [{ key: "pdf", label: "PDF" }] }],
        formats: [{ key: "pdf", label: "PDF" }, { key: "html", label: "Trang web (.html)" }],
      }],
    });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    const c = page.blocks[0];
    expect(c.subject).toEqual({ kind: "orderdesk.order", id: "o1", label: "DH-1 · Tư vấn" });
    expect(c.customer.label).toBe("Khách Một");
    expect(c.from_record).toBe(true);
    expect(c.recipes).toEqual([{ key: "demo_order", label: "Tờ rơi một đơn", about: "", piece: "flyer", needs_subject: true, customer: true }]);
    expect(c.kinds[0].templates.map((t) => t.key)).toEqual(["flyer"]);
    expect(c.formats[0].key).toBe("pdf");
    const old = decodePage({ kind: "card", title: "Cũ", blocks: [{ type: "composer", session_id: "s" }] });
    if (old.kind !== "card" || old.blocks[0].type !== "composer") throw new Error("composer");
    expect(old.blocks[0].subject).toEqual({ kind: "", id: "", label: "" });
    expect(old.blocks[0].recipes).toEqual([]);
    expect(old.blocks[0].from_record).toBe(false);
  });

  it("loại ấn phẩm do máy chủ mô tả: cách vẽ, câu gợi ý, loại mặc định, đường luồng bắt buộc; bản cũ thiếu ⇒ loại đầu + tờ giấy", () => {
    const page = decodePage({
      kind: "card", title: "Ấn phẩm", blocks: [{
        type: "composer", session_id: "", kind: "", default_kind: "b", stream: "/v1/x/stream",
        kinds: [{ key: "a", label: "Trình chiếu", paper: "deck", example: "Làm bộ trình chiếu" }, { key: "b", label: "Tờ", paper: "lạ" }, { label: "thiếu khoá" }],
        recipes: [{ key: "r", label: "Công thức" }],
      }],
    });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    const c = page.blocks[0];
    expect(c.kinds.map((k) => [k.key, k.paper, k.example])).toEqual([["a", "deck", "Làm bộ trình chiếu"], ["b", "page", ""]]);
    expect([c.kind, c.default_kind, c.stream, c.recipes[0].piece]).toEqual(["b", "b", "/v1/x/stream", "b"]);
    expect(paperOf({ ...c, kind: "a" })).toBe("deck");
    expect(paperOf({ ...c, kind: "lạ" })).toBe("page");
    const old = decodePage({ kind: "card", title: "Cũ", blocks: [{ type: "composer", session_id: "s", stream: "http://evil/x", kinds: [{ key: "a", label: "A" }] }] });
    if (old.kind !== "card" || old.blocks[0].type !== "composer") throw new Error("composer");
    expect([old.blocks[0].default_kind, old.blocks[0].kind, old.blocks[0].stream, old.blocks[0].kinds[0].paper]).toEqual(["a", "a", "", "page"]);
  });

  it("thân lượt soạn mới: loại chỉ khi người chọn, tài liệu kho bằng mã, lời mô tả giữ nguyên", () => {
    expect(startBody("Soạn tờ", null, [])).toEqual({ brief: "Soạn tờ" });
    expect(startBody("Soạn tờ", "a", ["d1"])).toEqual({ brief: "Soạn tờ", kind: "a", kb_documents: ["d1"] });
  });

  it("lọc tài liệu kho: bỏ dấu, từng từ, hiện tối đa N dòng và đếm phần còn ẩn", () => {
    const docs = Array.from({ length: 60 }, (_, i) => ({ id: `d${i}`, title: `Chính sách bán hàng ${i}`, shelf: i % 2 ? "Kinh doanh" : "Chung" }));
    expect(pickDocs(docs, "").shown).toHaveLength(50);
    expect(pickDocs(docs, "").more).toBe(10);
    expect(pickDocs(docs, "chinh sach kinh").shown).toHaveLength(30);
    expect(pickDocs(docs, "ban hang 59").shown.map((d) => d.id)).toEqual(["d59"]);
  });

  it("giải mã lượt trò chuyện + lịch sử, thiếu trường ⇒ mặc định", () => {
    const page = decodePage({
      kind: "card", title: "Soạn", blocks: [{ type: "composer", session_id: "", turns: [{ role: "user", text: "Báo cáo" }, { role: "assistant", status: "failed", text: "Chưa cấu hình mô hình AI — báo quản trị", steps: [{ title: "Giao dịch" }] }, { role: "lạ" }],
                                              history: [{ id: "s1", title: "Bản 1", status: "failed" }] }],
    });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    const c = page.blocks[0];
    expect(c.turns.map((t) => t.role)).toEqual(["user", "assistant", "assistant"]);
    expect(c.turns[1].steps).toEqual([{ title: "Giao dịch", status: "ok" }]);
    expect(c.history[0]).toMatchObject({ id: "s1", status: "failed" });
    expect(c.kind).toBe("");   // thiếu loại + máy chủ không mời loại nào ⇒ rỗng (web không tự biết khoá loại — rà 22/11)
    expect(retryTarget(c.turns.slice(0, 2))?.text).toBe("Báo cáo");
    expect(retryTarget(c.turns.slice(0, 1))).toBeNull();
  });

  it("ghép luồng soạn: bước chạy → xong, bảng vừa lấy, bản đầy đủ, lỗi", () => {
    let t = liveTurn("Báo cáo tháng");
    for (const ev of [
      { type: "session", session_id: "s1" },
      { type: "status", text: "Đang lập dàn ý" },
      { type: "step", title: "Giao dịch", status: "running" },
      { type: "step", title: "Giao dịch", status: "ok" },
      { type: "step", title: "Công nợ", status: "running" },
      { type: "step", title: "Công nợ", status: "error" },
      { type: "data", block: { id: "d1", type: "data", origin: "data", page: { kind: "table", columns: [], rows: [] } } },
      { type: "blocks", title: "Báo cáo", blocks: [{ id: "b1", type: "heading", text: "Tình hình" }] },
      { type: "done", status: "ready" },
    ]) t = applyComposeEvent(t, ev);
    expect(t.sessionId).toBe("s1");
    expect(t.status).toBe("Đang lập dàn ý");
    expect(t.steps).toEqual([{ title: "Giao dịch", status: "ok" }, { title: "Công nợ", status: "error" }]);
    expect(t.data[0].page?.kind).toBe("table");
    expect(t.blocks?.[0].text).toBe("Tình hình");
    expect(t.done && t.error === "").toBe(true);
    const failed = applyComposeEvent(liveTurn("x"), { type: "error", message: "Công ty đang soạn 2 bản khác" });
    expect(failed.sessionId).toBe("");
    expect(failed.error).toBe("Công ty đang soạn 2 bản khác");
    expect(applyComposeEvent(liveTurn("x"), { type: "done", status: "failed" }).error).toBe("Chưa soạn được — thử lại");
  });

  it("giải mã lý do của bước lỗi + lượt dở / đã dừng; thử lại cũng áp cho lượt đã dừng", () => {
    const page = decodePage({
      kind: "card", title: "Soạn", blocks: [{ type: "composer", session_id: "s1", turns: [
        { role: "user", text: "Báo cáo" },
        { role: "assistant", status: "stopped", text: "Đã dừng", partial: true, steps: [{ title: "Giao dịch", status: "error", reason: "AI gửi đầu vào chưa đúng với truy vấn này" }] },
      ] }],
    });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    const turns = page.blocks[0].turns;
    expect(turns[1]).toMatchObject({ status: "stopped", partial: true });
    expect(turns[1].steps[0].reason).toContain("đầu vào");
    expect(retryTarget(turns)?.text).toBe("Báo cáo");
    expect(retryTarget([{ ...turns[1], status: "ready" }])).toBeNull();
    // bước lỗi trong luồng mang lý do
    let t = liveTurn("x");
    for (const ev of [{ type: "step", title: "G", status: "running" }, { type: "step", title: "G", status: "error", reason: "không có quyền" }]) t = applyComposeEvent(t, ev);
    expect(t.steps).toEqual([{ title: "G", status: "error", reason: "không có quyền" }]);
    expect(applyComposeEvent(t, { type: "done", status: "stopped" }).error).toBe("");   // "đã dừng" không phải lỗi
  });

  it("giải mã ảnh trích từ PDF (bản thu nhỏ) và chỗ giữ ảnh chỉ ở màn soạn", () => {
    const page = decodePage({
      kind: "card", title: "Tờ", blocks: [{
        type: "composer", session_id: "s1", kind: "brochure",
        blocks: [{ id: "b1", type: "placeholder", slot: "cover", text: "Cần ảnh dự án", caption: "Tải ảnh vào Kho tài liệu" },
                 { id: "b2", type: "image", slot: "grid", document_id: "d9", derived: true, thumb: "data:image/jpeg;base64,AAAA" },
                 { id: "b3", type: "image", slot: "grid", document_id: "d1" }],
        layout: { template: "editorial", templates: [], slots: [], sections: [] },
      }],
    });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    const [ph, pdf, lib] = page.blocks[0].blocks;
    expect(ph).toMatchObject({ type: "placeholder", text: "Cần ảnh dự án", derived: false, thumb: "" });
    expect(pdf).toMatchObject({ derived: true, thumb: "data:image/jpeg;base64,AAAA" });
    expect(lib).toMatchObject({ derived: false, thumb: "" });
  });

  it("bước lấy số liệu lỗi rồi AI tự sửa đầu vào lấy được ⇒ gỡ dòng lỗi; lỗi chưa gỡ được vẫn giữ", () => {
    let t = liveTurn("Báo cáo tháng");
    for (const ev of [
      { type: "step", title: "Tổng hợp lead", status: "running" }, { type: "step", title: "Tổng hợp lead", status: "error", reason: "AI gửi đầu vào chưa đúng" },
      { type: "step", title: "Doanh số", status: "running" }, { type: "step", title: "Doanh số", status: "error", reason: "chưa có quyền" },
      { type: "step", title: "Tổng hợp lead", status: "running" }, { type: "step", title: "Tổng hợp lead", status: "ok" },
    ]) t = applyComposeEvent(t, ev as never);
    expect(t.steps).toEqual([{ title: "Doanh số", status: "error", reason: "chưa có quyền" }, { title: "Tổng hợp lead", status: "ok" }]);
  });
});

describe("groupSteps", () => {
  it("gộp bước giống hệt thành một dòng có số lần, giữ thứ tự lần đầu; khác trạng thái / lý do thì tách; bước đang chạy giữ riêng", () => {
    const s = (title: string, status: string, reason?: string) => ({ title, status, ...(reason ? { reason } : {}) });
    const out = groupSteps([
      s("Tìm trong tài liệu công ty", "ok"), s("Doanh thu theo dự án", "ok"), s("Tìm trong tài liệu công ty", "ok"), s("Tìm trong tài liệu công ty", "ok"),
      s("Doanh thu theo dự án", "error", "không tìm thấy dữ liệu"), s("Doanh thu theo dự án", "running"), s("Doanh thu theo dự án", "running"),
    ]);
    expect(out.map((x) => [x.title, x.status, x.count])).toEqual([
      ["Tìm trong tài liệu công ty", "ok", 3], ["Doanh thu theo dự án", "ok", 1], ["Doanh thu theo dự án", "error", 1],
      ["Doanh thu theo dự án", "running", 1], ["Doanh thu theo dự án", "running", 1],
    ]);
  });
});

describe("vòng vừa trang: lời báo tràn + nút bấm", () => {
  const act = (block: string) => ({ command: "compose.revise", label: "Rút gọn khối này", input: { session_id: "s1", block, mode: "rewrite", instruction: `Rút gọn khối ${block}` } });
  const turn = (version: number) => ({
    role: "assistant", text: "Chưa vừa khung in — Trang 7 tràn khung", version, status: "ready",
    overflow: [{ page: 7, lines: 3, axis: "h", blocks: [
      { id: "b3", kind: "bảng", label: "Cơ cấu", culprit: false, action: { ...act("b3"), command: "compose.remove_block" } },   // lệnh lạ ⇒ không nút
      { id: "b2", kind: "đoạn", label: "Bối cảnh", culprit: true, action: act("b2") },
      { id: "b1", kind: "ảnh", label: "", culprit: true, action: null },
      { id: "", kind: "đoạn", label: "thiếu mã", culprit: true, action: act("") }] }],
  });

  it("giải mã trang tràn dung thứ: chỉ nhận compose.revise đủ mã + lời dặn, khối không mã bị bỏ", () => {
    const page = decodePage({ kind: "card", title: "x", blocks: [{ type: "composer", session_id: "s1", version: 2, fitting: "shorten", turns: [turn(2)] }] });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    const c = page.blocks[0];
    expect(c.fitting).toBe("shorten");
    const pg = c.turns[0].overflow[0];
    expect(pg.page).toBe(7);
    expect(pg.blocks.map((b) => b.id)).toEqual(["b3", "b2", "b1"]);
    expect(pg.blocks.map((b) => b.action?.input.block ?? null)).toEqual([null, "b2", null]);
  });

  it("nút chỉ cho khối có hành động, khối gây tràn trước; lời báo chỉ đúng với phiên bản hiện hành", () => {
    const page = decodePage({ kind: "card", title: "x", blocks: [{ type: "composer", session_id: "s1", version: 2, turns: [turn(2)] }] });
    if (page.kind !== "card" || page.blocks[0].type !== "composer") throw new Error("composer");
    const c = page.blocks[0];
    const now = currentOverflow(c.turns, 2);
    expect(overflowActions(now[0]).map((b) => b.id)).toEqual(["b2"]);
    expect(currentOverflow(c.turns, 3)).toEqual([]);   // sửa tiếp ⇒ phiên bản mới ⇒ không vẽ nút cũ
    expect(currentOverflow([], 1)).toEqual([]);
  });
});
