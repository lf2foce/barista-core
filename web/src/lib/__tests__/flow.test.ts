import { describe, expect, it } from "vitest";
import { decodePage } from "@/lib/decode";
import { placeFlow } from "@/lib/flow";
import { foldRuns } from "@/lib/layout";
import type { Block, FlowNode } from "@/lib/types";

const node = (key: string, value: number, parent = "", more: Partial<FlowNode> = {}): FlowNode => ({ key, label: key, value, parent, tone: "", note: "", ...more });
const NODES = [node("all", 1320), node("in", 734, "all"), node("wait", 229, "all", { cta: "Giao" }), node("late", 126, "all"), node("soon", 231, "all"), node("out", 489, "in"), node("kept", 245, "in")];

describe("placeFlow", () => {
  it("các dải nối liền nhau trên nhánh gốc và không đè lên nhau ở đầu kia", () => {
    for (const narrow of [false, true]) {
      const f = placeFlow(NODES, narrow)!;
      let from = f.top;
      for (const p of f.places) {
        expect(p.from).toBeCloseTo(from);
        from += p.h;
      }
      expect(from).toBeCloseTo(f.top + f.body);
      for (let i = 1; i < f.places.length; i++) expect(f.places[i].y).toBeGreaterThanOrEqual(f.places[i - 1].y + f.places[i - 1].h);
      const last = f.places[f.places.length - 1];
      expect(last.y + last.h).toBeLessThanOrEqual(f.height + 0.01);
    }
  });
  it("khổ hẹp không vẽ tầng hai, khổ rộng thì con cộng đúng bằng cha", () => {
    expect(placeFlow(NODES, true)!.places[0].kids).toEqual([]);
    const p = placeFlow(NODES, false)!.places[0];
    expect(p.kids.reduce((s, c) => s + c.h, 0)).toBeCloseTo(p.h);
  });
  it("chưa có tiền thì không vẽ", () => {
    expect(placeFlow([node("all", 0)], false)).toBeNull();
  });
});

describe("hàng gập", () => {
  it("khối liền nhau cùng tên về một hàng, khối ngoài giữ chỗ, tên trùng không nhắc lại", () => {
    const note = (title: string, fold?: string): Block => ({ type: "list", title, items: [], ...(fold ? { fold: { title: fold, text: "câu" } } : {}) }) as Block;
    const runs = foldRuns([note("đầu"), note("x", "Bán hàng"), note("Bán hàng", "Bán hàng"), note("y", "Khách"), note("cuối")]);
    expect(runs.map((r) => r.folds?.map((f) => [f.title, f.blocks.length]) ?? r.blocks.length)).toEqual([1, [["Bán hàng", 2], ["Khách", 1]], 1]);
    expect(runs[1].folds![0].blocks.map((b) => ("title" in b ? b.title : ""))).toEqual(["x", ""]);
  });
});

describe("giải mã khối của màn Tổng quan", () => {
  it("headline, flow, ô việc, hàng gập và ô lọc không dùng", () => {
    const page = decodePage({ kind: "card", title: "Tổng quan", tabs: { param: "view", current: "dong", items: [{ key: "tin", title: "Bản tin" }, { key: "dong", title: "Dòng chảy" }], unused: ["period"] }, blocks: [
      { type: "headline", parts: [{ text: "Ký 3 căn. " }, { text: "962 triệu", pick: { param: "view", value: "dong" } }] },
      { type: "flow", title: "Tiền", unit: "vnd", nodes: [{ key: "all", label: "Phí", value: 5 }], maybe: [{ key: "m", label: "Giữ chỗ", value: 2, cta: "Hỏi", ask: "sao?" }] },
      { type: "list", title: "", style: "decide", items: [{ title: "Trễ", badge: "126 triệu", cta: "Giao", action: { command: "flow.create_task", title: "Giao" } }], fold: { title: "Việc", text: "một" } },
    ] });
    if (page.kind !== "card") throw new Error("không phải thẻ");
    expect(page.tabs?.unused).toEqual(["period"]);
    const [h, f, l] = page.blocks;
    expect(h).toMatchObject({ type: "headline", parts: [{ text: "Ký 3 căn. " }, { pick: { param: "view", value: "dong" } }] });
    expect(f).toMatchObject({ type: "flow", nodes: [{ key: "all", parent: "", value: 5 }], maybe: [{ cta: "Hỏi", ask: "sao?" }] });
    expect(l).toMatchObject({ style: "decide", fold: { title: "Việc", text: "một" }, items: [{ cta: "Giao", action: { command: "flow.create_task" } }] });
  });
});
