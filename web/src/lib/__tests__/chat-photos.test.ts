import { describe, expect, it } from "vitest";
import { endsTurn, toRows } from "../album";
import { closeEmoticon, typeEmoticon } from "../emoji";
import { needsSlim, slimPhoto } from "../images";
import type { Outgoing } from "../outbox";
import type { ThreadMsg } from "../types";

const at = (min: number) => new Date(Date.UTC(2026, 0, 1, 8, min)).toISOString();
const msg = (id: number, over: Partial<ThreadMsg> & { photo?: boolean } = {}): ThreadMsg => {
  const { photo = true, ...rest } = over;
  return {
    id, author: "Lan", mine: true, body: photo ? "" : "chữ", at: at(id), mentions_me: false, card: null, edited: false, recalled: false, pinned: false, reply: null,
    attachments: photo ? [{ id: `f${id}`, filename: "a.jpg", content_type: "image/jpeg", size_bytes: 1, is_image: true }] : [],
    reactions: [], can_edit: false, history: null, actions: [], marks: [], ...rest,
  } as ThreadMsg;
};
const out = (key: string, over: Partial<Outgoing> = {}): Outgoing => ({
  key, subject: "s", input: {}, file: new File(["x"], "a.png", { type: "image/png" }), original: false, body: "", reply: null, at: at(4), error: null, messageId: null, ...over,
});
const shape = (rows: ReturnType<typeof toRows>) => rows.map((r) => [...r.messages.map((m) => m.id), ...r.outgoing.map((x) => x.key)]);

it("giờ tin trước không nháy khi tin mới nhận mã, kể cả lúc cách nhau hơn 5 phút", () => {
  const prev = msg(1, { photo: false });
  for (const minute of [6, 7]) {
    const atNext = at(minute);
    const pending = toRows([], [out("k", { file: null, body: "ok", at: atNext })])[0];
    const sent = toRows([msg(2, { at: atNext, photo: false })], [])[0];
    expect(endsTurn(prev, pending)).toBe(minute === 7);
    expect(endsTurn(prev, sent)).toBe(endsTurn(prev, pending));
    expect(endsTurn({ ...prev, mine: false }, pending)).toBe(true);
  }
});

describe("gom ảnh gửi liền nhau", () => {
  it("cùng người, sát giờ thì một cụm; ảnh đầu được mang chữ", () => {
    expect(shape(toRows([msg(1, { body: "ảnh công trình" }), msg(2), msg(3)], []))).toEqual([[1, 2, 3]]);
  });
  it("cùng tên vẫn tách theo người gửi, thiếu khoá ở lõi cũ cũng không gom nhầm", () => {
    const photo = (id: number, key?: string) => msg(id, { mine: false, author_key: key });
    expect(shape(toRows([photo(1, "a"), photo(2, "b"), photo(3, "b"), photo(4), photo(5)], []))).toEqual([[1], [2, 3], [4], [5]]);
  });
  it("tách khi khác người, cách lâu, có chữ, có trích dẫn, đã thu hồi hoặc là tin mới đầu tiên", () => {
    expect(shape(toRows([msg(1), msg(2, { author: "An", mine: false })], []))).toEqual([[1], [2]]);
    expect(shape(toRows([msg(1), msg(20)], []))).toEqual([[1], [20]]);
    expect(shape(toRows([msg(1), msg(2, { body: "xem kỹ" })], []))).toEqual([[1], [2]]);
    expect(shape(toRows([msg(1), msg(2, { reply: { id: 9, author: "An", body: "", recalled: false } })], []))).toEqual([[1], [2]]);
    expect(shape(toRows([msg(1), msg(2, { recalled: true, attachments: [] }), msg(3)], []))).toEqual([[1], [2], [3]]);
    expect(shape(toRows([msg(1, { mine: false }), msg(2, { mine: false })], [], 2))).toEqual([[1], [2]]);
    expect(shape(toRows([msg(1), msg(2, { photo: false }), msg(3)], []))).toEqual([[1], [2], [3]]);
  });
  it("ảnh đang gửi nằm chung cụm với ảnh vừa gửi xong", () => {
    expect(shape(toRows([msg(3)], [out("a"), out("b")]))).toEqual([[3, "a", "b"]]);
    expect(shape(toRows([msg(3, { mine: false })], [out("a", { body: "chú thích" }), out("b"), out("c", { file: null, body: "chữ" })]))).toEqual([[3], ["a", "b"], ["c"]]);
  });
});

describe("ký hiệu thành emoji", () => {
  it("đổi ký hiệu đứng riêng hoặc tiếng cười dính chữ", () => {
    expect(closeEmoticon("ok :)")).toBe("ok 🙂");
    expect(closeEmoticon("vui quá:))))")).toBe("vui quá😁");
    expect(closeEmoticon("=))")).toBe("🤣");
    expect(closeEmoticon("mệt :((")).toBe("mệt 😢");
  });
  it("không đụng chữ công việc", () => {
    for (const s of ["giá <3", "(xem ghi chú:)", "https://a.vn/x:D", "tỷ lệ 1:2", ""]) expect(closeEmoticon(s)).toBe(s);
  });
  it("đang gõ: đổi ở dấu cách, con trỏ ở đúng chỗ kể cả giữa câu", () => {
    expect(typeEmoticon("chào :) ", 8)).toEqual({ text: "chào 🙂 ", caret: 8 });
    expect(typeEmoticon("a =))  cuối", 6)).toEqual({ text: "a 🤣  cuối", caret: 5 });
    expect(typeEmoticon("chào :)", 7)).toEqual({ text: "chào :)", caret: 7 });
  });
});

describe("thu nhỏ ảnh trước khi gửi", () => {
  it("chỉ ảnh nặng hoặc HEIC; ảnh động, tệp khác giữ nguyên", () => {
    const MB = 1024 * 1024;
    expect(needsSlim({ type: "image/jpeg", size: 5 * MB })).toBe(true);
    expect(needsSlim({ type: "image/heic", size: 1000 })).toBe(true);
    expect(needsSlim({ type: "image/png", size: 200_000 })).toBe(false);
    expect(needsSlim({ type: "image/gif", size: 5 * MB })).toBe(false);
    expect(needsSlim({ type: "application/pdf", size: 5 * MB })).toBe(false);
  });
  it("trình duyệt không giải được ảnh thì gửi tệp gốc, lần sau vẫn đúng tệp đó", async () => {
    const f = new File([new Uint8Array(900 * 1024)], "a.jpg", { type: "image/jpeg" });
    expect(await slimPhoto(f)).toBe(f);
    expect(await slimPhoto(f)).toBe(f);
  });
});
