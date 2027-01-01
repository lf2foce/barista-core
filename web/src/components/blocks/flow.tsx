"use client";

import { useId, useLayoutEffect, useRef, useState } from "react";
import { actionClass } from "@/components/primitives";
import { placeFlow, type FlowPlace } from "@/lib/flow";
import { moneyWords, number } from "@/lib/format";
import type { Flow, FlowNode } from "@/lib/types";
import { cn } from "@/lib/utils";

// Dòng chảy (ui.b_flow): một lượng chia dần, bề dày dải = giá trị. Dải vẽ bằng SVG đúng bề rộng đo được; chữ và nút là HTML nằm trên, nên đọc và bấm như mọi chỗ khác.
// Màu theo ý nghĩa: xanh là đã vào sổ, vàng cam và đỏ là phần cần xử lý, nhạt là chưa tới lúc. Khoản chưa chắc (`maybe`) là ô nét đứt bên dưới, không nối vào dòng.

const MIX = (pct: number, into: string) => `color-mix(in oklab, var(--primary) ${pct}%, ${into})`;
const ROOT = MIX(88, "white"), DEEP = MIX(90, "black");
const ENDS: Record<string, string> = { warn: "var(--warn)", bad: "var(--bad)", muted: MIX(30, "var(--surface)"), "": DEEP };

const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const lower = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);

export function FlowBlock({ flow, onRun }: { flow: Flow; onRun: (node: FlowNode) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [W, setW] = useState(0);
  const [on, setOn] = useState<string | null>(null);
  const id = useId();
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    setW(el.getBoundingClientRect().width);
    const ro = new ResizeObserver((entries) => setW(entries[0]?.contentRect.width ?? 0));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const narrow = W < 620;
  const f = W ? placeFlow(flow.nodes, narrow) : null;
  const show = (v: number) => (flow.unit === "vnd" ? moneyWords(v) : number(v));
  const x1 = narrow ? 88 : Math.round(W * 0.225), x2 = narrow ? 146 : Math.round(W * 0.49), x3 = Math.round(W * 0.665);
  const text = x2 + (narrow ? 12 : 18);

  const ribbon = (p: FlowPlace, a: number, b: number, key: string, tone: string, start: string) => {
    const m = (a + b) / 2, l = a - 0.5;   // gối nửa điểm ảnh vào nhánh trước để không hở vạch
    return (
      <g key={p.node.key} className="transition-opacity duration-200" opacity={on && on !== key ? 0.22 : 1} onMouseEnter={() => setOn(key)} onMouseLeave={() => setOn(null)}>
        <linearGradient id={`${id}-${p.node.key}`}>
          <stop offset="0" style={{ stopColor: start }} />
          <stop offset="1" style={{ stopColor: ENDS[tone] ?? DEEP }} />
        </linearGradient>
        <path fill={`url(#${id}-${p.node.key})`}
              d={`M${l} ${p.from}C${m} ${p.from} ${m} ${p.y} ${b} ${p.y}V${p.y + p.h}C${m} ${p.y + p.h} ${m} ${p.from + p.h} ${l} ${p.from + p.h}Z`} />
      </g>
    );
  };
  const side = (node: FlowNode, mid: number, title: string, note: string) => (
    <div key={node.key} className="absolute right-0 flex -translate-y-1/2 items-center gap-4" style={{ left: text, top: mid }}>
      <div className="min-w-0 flex-1">
        <p className={cn("t16", node.tone === "bad" && "text-bad")}>{title}</p>
        <p className="t14 text-muted-foreground">{note}</p>
        {node.cta && narrow ? <button type="button" onClick={() => onRun(node)} className="t14m rounded text-primary outline-none focus-visible:ring-2 focus-visible:ring-ring">{node.cta}</button> : null}
      </div>
      {node.cta && !narrow ? <button type="button" onClick={() => onRun(node)} className={cn(actionClass("primary"), "shrink-0")}>{node.cta}</button> : null}
    </div>
  );
  return (
    <section aria-label={flow.title} ref={box} className="min-w-0">
      {f ? (
        <div className="relative" style={{ height: f.height }}>
          <svg width={W} height={f.height} className="absolute inset-0 overflow-visible" aria-hidden>
            <path d={`M16 ${f.top}H${x1}V${f.top + f.body}H16Q0 ${f.top + f.body} 0 ${f.top + f.body - 16}V${f.top + 16}Q0 ${f.top} 16 ${f.top}Z`} fill={ROOT} />
            {f.places.map((p) => ribbon(p, x1, x2, p.node.key, p.kids.length ? "" : p.node.tone, ROOT))}
            {f.places.flatMap((p) => p.kids.map((c) => ribbon(c, x2, x3, p.node.key, c.node.tone, DEEP)))}
          </svg>
          <div className={cn("pointer-events-none absolute -translate-y-1/2 text-white", narrow ? "left-2.5" : "left-5")} style={{ top: f.top + f.body / 2, width: x1 - (narrow ? 14 : 28) }}>
            <p className={narrow ? "t12m" : "t14m"}>{f.root.label}</p>
            <p className={cn("tnum font-semibold", narrow ? "text-[18px]/6" : "text-[30px]/9")}>{show(f.root.value)}</p>
            {narrow ? null : <p className="t12 opacity-85">{f.root.note}</p>}
          </div>
          {f.places.map((p) => p.kids.length ? (
            <div key={p.node.key} className="pointer-events-none absolute -translate-y-1/2 text-right text-white" style={{ top: p.y + p.h / 2, right: W - x2 + 12 }}>
              <p className="t12m">{p.node.label}</p>
              <p className="t16 tnum">{show(p.node.value)}</p>
            </div>
          ) : side(p.node, p.mid, `${show(p.node.value)} ${lower(p.node.label)}`, p.node.note || upper(flow.nodes.filter((n) => n.parent === p.node.key).map((n) => `${lower(n.label)} ${show(n.value)}`).join(", "))))}
          {f.places.flatMap((p) => p.kids.map((c) => (
            <div key={c.node.key} className="absolute right-0 -translate-y-1/2" style={{ left: x3 + 14, top: c.mid }}>
              <p className="t16">{c.node.label} {show(c.node.value)}</p>
              <p className="t14 text-muted-foreground">{c.node.note}</p>
            </div>
          )))}
        </div>
      ) : null}
      {f ? flow.maybe.map((n) => (
        <div key={n.key} className={cn("relative mt-4", narrow ? "h-24" : "h-12")}>
          <div className="t14m absolute top-1/2 left-0 flex min-h-10 -translate-y-1/2 items-center rounded-xl border-2 border-dotted border-primary/40 bg-primary/[0.04] px-2.5 text-muted-foreground @min-[620px]:px-5" style={{ width: x2 }}>{n.label}</div>
          {side(n, narrow ? 48 : 24, `Thêm ${show(n.value)} nếu xong`, n.note)}
        </div>
      )) : null}
    </section>
  );
}
