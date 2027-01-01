import { describe, expect, it } from "vitest";
import { aboutFilters, nextSort, pendingRows, rowTitle, sameView, sortDir } from "../open-view";
import { opensOnCanvas } from "../chat";
import { shownColumns } from "../format";
import type { ChatCard, Column, FieldSpec, Row } from "../types";

const col = (key: string, format = "text", label = key): Column => ({ key, label, format });
const row = (id: string, values: Row["values"]): Row => ({ id, values });

describe("sắp theo cột", () => {
  it("số: lớn nhất trước; chữ: từ đầu; bấm lần ba về thứ tự của màn", () => {
    const money = col("amount", "money"), name = col("name");
    expect([nextSort("", money), nextSort("-amount", money), nextSort("amount", money)]).toEqual(["-amount", "amount", ""]);
    expect([nextSort("", name), nextSort("name", name), nextSort("-name", name)]).toEqual(["name", "-name", ""]);
    expect(nextSort("-amount", name)).toBe("name");
    expect(nextSort("", { ...col("stock"), sort: "available" })).toBe("-stock");
    expect([sortDir("-amount", "amount"), sortDir("amount", "amount"), sortDir("", "amount")]).toEqual(["descending", "ascending", "none"]);
  });
  it("cột nhãn chỉ toàn chữ rỗng thì ẩn", () => {
    const star: Column = { ...col("following", "badge", ""), labels: { yes: "Theo dõi", no: "" } };
    expect(shownColumns([star, col("name")], [row("1", { following: "no", name: "A" })]).map((c) => c.key)).toEqual(["name"]);
    expect(shownColumns([star, col("name")], [row("1", { following: "yes", name: "A" })])).toHaveLength(2);
  });
});

describe("màn đang mở", () => {
  it("ô trống không tính là lọc", () => {
    expect(sameView({ input: { a: "1", b: "", c: null }, sort: "" }, { input: { a: "1" }, sort: "" })).toBe(true);
    expect(sameView({ input: { a: "1" }, sort: "x" }, { input: { a: "1" }, sort: "" })).toBe(false);
    expect(sameView({ input: {}, sort: "", find: "" }, { input: {}, sort: "" })).toBe(true);
    expect(sameView({ input: {}, sort: "", find: "sao" }, { input: {}, sort: "" })).toBe(false);
    expect(sameView(undefined, { input: {}, sort: "" })).toBe(false);
  });
  it("gọi tên dòng bằng cột tên và mã", () => {
    const columns = [col("remaining", "money"), col("party"), col("code")];
    expect(rowTitle(columns, row("1", { remaining: 5, party: "Sao Việt", code: "HD-1" }))).toBe("Sao Việt · HD-1");
  });
  it("điều kiện lọc viết ngắn", () => {
    const f = (o: Partial<FieldSpec>): FieldSpec => ({ key: "x", label: "X", kind: "text", required: false, help: "", ...o }) as FieldSpec;
    const fields = [f({ key: "party", label: "Chủ đầu tư" }), f({ key: "owner", label: "Người thu", options: [{ value: "none", label: "Chưa giao ai" }] }), f({ key: "late", label: "Trễ từ", kind: "number" }), f({ key: "q" })];
    expect(aboutFilters(fields, { party: "Sao Việt", owner: "none", late: 30, q: "" }, {})).toBe("Sao Việt · Chưa giao ai · Trễ từ: 30");
  });
  it("tô đúng dòng trong phiếu đang chờ, không tô dòng khác", () => {
    const rows = [row("1", { code: "HD-1" }), row("2", { code: "HD-2" }), row("3", { code: "HD-3" })];
    const act = [{ command: "fee.assign", bind: { code: "code" } }];
    const slip = (input: ChatCard["input"], command = "fee.assign"): ChatCard => ({ id: "c", kind: "proposal", title: "", command, input });
    expect([...pendingRows(rows, act, [slip({ codes: ["HD-2", "HD-3"], code: "" })])]).toEqual(["2", "3"]);
    expect([...pendingRows(rows, act, [slip({ code: "HD-1" })])]).toEqual(["1"]);
    expect(pendingRows(rows, act, [slip({ code: "HD-1" }, "khác")]).size).toBe(0);
  });
  it("thẻ đổi màn đang mở luôn áp, thẻ một con số ở lại trong chat", () => {
    const empty = { kind: "table", rows: [] } as unknown as ChatCard["page"];
    expect(opensOnCanvas({ id: "1", kind: "page", title: "", page: empty, into: "screen:x" })).toBe(true);
    expect(opensOnCanvas({ id: "1", kind: "page", title: "", page: empty })).toBe(false);
    expect(opensOnCanvas({ id: "1", kind: "page", title: "", inline: true })).toBe(false);
  });
});
