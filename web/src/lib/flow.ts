import type { FlowNode } from "@/lib/types";

/** Chỗ của một nhánh: dải chạy từ `from` (trên cạnh phải của nhánh cha) tới `y` (trên đầu nhánh), dày `h`. `mid`: giữa chỗ dành cho chữ. */
export type FlowPlace = { node: FlowNode; from: number; y: number; h: number; mid: number; kids: FlowPlace[] };

const BODY = 245, BODY_NARROW = 205;   // chiều cao nhánh gốc (px)
const GAP = 18, KID_GAP = 26;
const TEXT = 46, TEXT_WITH_LINK = 92, KID_TEXT = 42;   // chỗ tối thiểu cho chữ của một nhánh
const SPLIT = 56;   // nhánh mỏng hơn mức này không đủ chỗ cho chữ nằm trong dải ⇒ không chia tiếp, phần con thành một câu

/** Xếp nhánh theo giá trị. Khổ hẹp không vẽ tầng thứ hai (`kids` trống). Giá trị gốc 0 ⇒ null. */
export function placeFlow(nodes: FlowNode[], narrow: boolean): { root: FlowNode; top: number; body: number; height: number; places: FlowPlace[] } | null {
  const root = nodes.find((n) => !n.parent);
  if (!root || root.value <= 0) return null;
  const body = narrow ? BODY_NARROW : BODY;
  const k = body / root.value;
  const thick = (n: FlowNode) => Math.max(3, n.value * k);
  let at = 0;
  const places = nodes.filter((n) => n.parent === root.key && n.value > 0).map((node): FlowPlace => {
    const h = thick(node);
    const under = narrow || h < SPLIT ? [] : nodes.filter((n) => n.parent === node.key && n.value > 0);
    let kidAt = at, kidFrom = 0;
    const kids = under.map((n): FlowPlace => {
      const kh = thick(n), slot = Math.max(kh, KID_TEXT);
      const place = { node: n, from: kidFrom, y: kidAt + (slot - kh) / 2, h: kh, mid: kidAt + slot / 2, kids: [] };
      kidAt += slot + KID_GAP;
      kidFrom += kh;
      return place;
    });
    const slot = Math.max(h, narrow && node.cta ? TEXT_WITH_LINK : TEXT, kids.length ? kidAt - KID_GAP - at : 0);
    const y = at + (slot - h) / 2;
    const place = { node, from: 0, y, h, mid: at + slot / 2, kids: kids.map((c) => ({ ...c, from: c.from + y })) };
    at += slot + GAP;
    return place;
  });
  const height = Math.max(at - GAP, body);
  const top = (height - body) / 2;
  let from = top;
  for (const p of places) {
    p.from = from;
    from += p.h;
  }
  return { root, top, body, height, places };
}
